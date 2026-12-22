"""Reads .env into the process environment.

A variable really set outside (the shell, Render) always wins over .env, even an empty one. "runserver"
starts a second process for every code change, and that process inherits what the first one read from .env, so the
names that came from the file are remembered and read again: otherwise an edited .env would look ignored.
"""
import os

from dotenv import dotenv_values

NAMES = "SHOP_ENV_FILE_NAMES"  # names only, never values


def read(path):
    return {k: v or "" for k, v in dotenv_values(path, encoding="utf-8-sig").items()} if path.exists() else {}


def load(path):
    values = read(path)
    inherited = set(filter(None, os.environ.get(NAMES, "").split(",")))
    if os.environ.get("RUN_MAIN") == "true":  # the process that runserver restarts
        for name in inherited:
            os.environ.pop(name, None)
    for name, value in values.items():
        if name not in os.environ:
            os.environ[name] = value
            inherited.add(name)
    os.environ[NAMES] = ",".join(sorted(inherited))


def outside(path, name):
    """True when a value set outside .env (for example by an old terminal) hides a different one in it."""
    return name in os.environ and os.environ[name].strip() != read(path).get(name, "").strip()


def watch(sender, **kwargs):
    """runserver restarts by itself when .env is saved."""
    from django.conf import settings
    sender.watch_dir(settings.BASE_DIR, ".env")
