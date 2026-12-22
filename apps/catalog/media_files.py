"""Media files left behind when a product photo is replaced or removed.

A file is deleted only when no record anywhere still points at it: another product photo, a banner, a collection,
a category, or the product snapshot kept with a customer conversation. Its resized copies (cache/<width>/<name>,
made by the thumb filter) go with it.
"""
import logging

from django.apps import apps
from django.core.files.storage import default_storage
from django.db import models

log = logging.getLogger(__name__)


def in_use(name):
    """True when any file or image field of any record holds this file name."""
    for model in apps.get_models():
        for field in model._meta.get_fields():
            if isinstance(field, models.FileField) and not field.many_to_many and field.concrete:
                if model._default_manager.filter(**{field.name: name}).exists():
                    return True
    return False


def delete_unused(names):
    """Deletes the files among these names that nothing uses any more, with their resized copies.
    Returns the names deleted. Call it after the records have been changed (transaction.on_commit)."""
    try:
        widths = default_storage.listdir("cache")[0]
    except (FileNotFoundError, NotImplementedError, OSError):
        widths = []
    deleted = []
    for name in sorted({n for n in names if n}):
        if in_use(name):
            continue
        for path in [name] + [f"cache/{width}/{name}" for width in widths]:
            try:
                if default_storage.exists(path):
                    default_storage.delete(path)
            except OSError:
                log.warning("Could not delete the unused file %s", path)
        deleted.append(name)
    return deleted
