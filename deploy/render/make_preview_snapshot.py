"""Build the demo snapshot that a Render preview website starts from (run on your computer, in the project folder):

    .venv\\Scripts\\python deploy\\render\\make_preview_snapshot.py

Works in a temporary folder with a new, empty database: your own db.sqlite3 and media folder are only read
(never changed). It loads the demo catalogue (seed_demo), visits every shop page once so all photo sizes are made,
then writes:
    deploy/render/preview/data.json   demo catalogue, settings and pages (no accounts, no orders)
    deploy/render/preview/photos/     the matching photos and their resized copies
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "deploy" / "render" / "preview"

CRAWL = r"""
from django.test import Client
from django.urls import reverse
from apps.catalog.models import Category, Collection, Product
c = Client()
paths = ["/", "/new-arrivals/", "/best-sellers/", "/popular/", "/sale/", "/search/?q=a", "/cart/", "/wishlist/"]
paths += [x.get_absolute_url() for x in Category.objects.filter(is_active=True)]
paths += [f"/collections/{x.slug}/" for x in Collection.objects.all()]
paths += [f"/product/{x.slug}/" for x in Product.objects.all()]
bad = [(p, r.status_code) for p in paths for r in [c.get(p, HTTP_HOST="localhost")] if r.status_code != 200]
print(f"Visited {len(paths)} pages; not 200: {bad}")
"""


def main():
    work = Path(tempfile.mkdtemp(prefix="preview-snapshot-"))
    env = {**os.environ, "DEBUG": "True", "PREVIEW_MODE": "False", "SQLITE_PATH": str(work / "preview.sqlite3"),
           "MEDIA_ROOT": str(work / "media"), "BACKUP_DIR": str(work / "backups"), "PRIVATE_DIR": str(work / "private"),
           "DATABASE_URL": "", "POSTGRES_DB": "", "JOBS_IN_PROCESS": "False", "ALLOWED_HOSTS": "localhost,testserver",
           "PYTHONUTF8": "1"}

    def manage(*args):
        subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env, check=True)

    try:
        manage("migrate", "--noinput", "-v", "0")
        manage("seed_demo")
        manage("shell", "-c", CRAWL)
        manage("export_shop_data", str(work / "data.json"))
        records = json.loads((work / "data.json").read_text(encoding="utf-8"))
        private = [r["model"] for r in records if r["model"] in ("accounts.user", "orders.order", "accounts.customerprofile")]
        if private:
            raise SystemExit(f"Snapshot would contain private records ({set(private)}); stopped.")
        if OUT.exists():
            shutil.rmtree(OUT)
        OUT.mkdir(parents=True)
        shutil.copy2(work / "data.json", OUT / "data.json")
        shutil.copytree(work / "media", OUT / "photos")
        files = [p for p in (OUT / "photos").rglob("*") if p.is_file()]
        size = sum(p.stat().st_size for p in files) / 1024 / 1024
        print(f"Snapshot ready: {len(records)} records, {len(files)} photos ({size:.1f} MB) in {OUT}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
