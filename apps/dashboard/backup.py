"""Database backups. SQLite: a consistent online copy. PostgreSQL: pg_dump, if it is installed."""
import os
import shutil
import sqlite3
import subprocess
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

KEEP = 14  # newest backups kept; older ones are deleted


def backup_files():
    folder = settings.BACKUP_DIR
    if not folder.exists():
        return []
    return sorted((p for p in folder.glob("db-*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)


def backup_due():
    """One automatic backup a day."""
    files = backup_files()
    return not files or timezone.now().timestamp() - files[0].stat().st_mtime > timedelta(hours=23).total_seconds()


def make_backup():
    settings.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    db = settings.DATABASES["default"]
    if db["ENGINE"].endswith("sqlite3"):
        target = settings.BACKUP_DIR / f"db-{stamp}.sqlite3"
        source = sqlite3.connect(str(db["NAME"]))
        copy = sqlite3.connect(str(target))
        with copy:
            source.backup(copy)  # safe while the shop is running
        copy.close()
        source.close()
    else:
        if not shutil.which("pg_dump"):
            raise RuntimeError("pg_dump is not installed on this server. Use your database host's backups.")
        target = settings.BACKUP_DIR / f"db-{stamp}.dump"
        env = {**os.environ, "PGPASSWORD": db["PASSWORD"]}
        subprocess.run(["pg_dump", "-Fc", "-h", db["HOST"], "-p", str(db["PORT"]), "-U", db["USER"], "-f", str(target),
                        db["NAME"]], check=True, env=env, timeout=1800)
    for old in backup_files()[KEEP:]:
        old.unlink(missing_ok=True)
    return target
