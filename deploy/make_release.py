"""Package the shop for the server (run on your computer, in the project folder):

    .venv\\Scripts\\python deploy\\make_release.py              code only (for updates)
    .venv\\Scripts\\python deploy\\make_release.py --with-data  also the data and photos (first move only)

Writes to the "dist" folder:
    shop-release-<date>.tar.gz   the code. Never contains .env, the database, photos, backups or the virtualenv.
    shop-data-<date>.json        (--with-data) accounts, orders, products, settings: PRIVATE, contains customer data
    shop-media-<date>.tar.gz     (--with-data) uploaded photos, logos and banners
"""
import argparse
import io
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
SKIP_DIRS = {".venv", "venv", "media", "backups", "private", "staticfiles", "dist", "__pycache__", ".git",
             ".vscode", ".idea", "node_modules", ".pytest_cache", "demo_assets"}
SKIP_FILES = {".env", "db.sqlite3", "db.sqlite3-journal", "db.sqlite3-wal", "db.sqlite3-shm"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".sqlite3", ".log", ".bat", ".dump", ".pem", ".key"}
LF_SUFFIXES = {".sh", ".conf", ".service", ".timer", ".py", ".example", ".txt"}
LF_NAMES = {"shop-manage", "shop-backup"}


def wanted(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in rel.parts[:-1]) or rel.name in SKIP_DIRS:
        return False
    return rel.name not in SKIP_FILES and path.suffix.lower() not in SKIP_SUFFIXES and not rel.name.startswith(".env")


def add_file(tar, path: Path, arcname: str):
    data = path.read_bytes()
    if path.suffix in LF_SUFFIXES or path.name in LF_NAMES:
        data = data.replace(b"\r\n", b"\n")  # Windows line endings would break the shell scripts on Linux
    info = tarfile.TarInfo(arcname)
    info.size, info.mtime, info.mode = len(data), int(path.stat().st_mtime), 0o644
    tar.addfile(info, io.BytesIO(data))


def make_code(stamp):
    target = DIST / f"shop-release-{stamp}.tar.gz"
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and wanted(p))
    with tarfile.open(target, "w:gz") as tar:
        for path in files:
            add_file(tar, path, path.relative_to(ROOT).as_posix())
    names = set(tarfile.open(target).getnames())
    assert ".env" not in names and "db.sqlite3" not in names, "secret or database file in the release"
    return target, len(files)


def make_data(stamp):
    data = DIST / f"shop-data-{stamp}.json"
    subprocess.run([sys.executable, "-X", "utf8", "manage.py", "export_shop_data", str(data)], cwd=ROOT, check=True)
    media = DIST / f"shop-media-{stamp}.tar.gz"
    with tarfile.open(media, "w:gz") as tar:
        for path in sorted((ROOT / "media").rglob("*")):
            if path.is_file():
                tar.add(path, arcname=path.relative_to(ROOT / "media").as_posix(), recursive=False)
    return data, media


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--with-data", action="store_true", help="also export the data and photos (first move)")
    args = parser.parse_args()
    DIST.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M")
    code, count = make_code(stamp)
    print(f"Code:   {code}  ({count} files, {code.stat().st_size // 1024} KB)")
    if args.with_data:
        data, media = make_data(stamp)
        print(f"Data:   {data}  (PRIVATE: customer data and password hashes)")
        print(f"Photos: {media}  ({media.stat().st_size // (1024 * 1024)} MB)")
    print("\nUpload with (replace SERVER_IP):")
    print(f"  scp dist\\{code.name} root@SERVER_IP:/root/")
    if args.with_data:
        print(f"  scp dist\\{data.name} dist\\{media.name} root@SERVER_IP:/root/")


if __name__ == "__main__":
    main()
