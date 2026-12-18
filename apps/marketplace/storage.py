"""Private files, stored outside the public media folder: message attachments.

PrivateStorage and PrivateImageField are also named by the first marketplace migrations (they held the documents of
the removed supplier verification), so they must stay importable for those migrations to load.
"""
import io
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils.deconstruct import deconstructible
from PIL import Image, ImageOps

from apps.core.fields import FORMATS, MAX_SIDE, validate_image


@deconstructible
class PrivateStorage(FileSystemStorage):
    """Read at use time, so tests and each server can point PRIVATE_DIR elsewhere."""

    def __init__(self):
        super().__init__(location=None, base_url=None)

    @property
    def base_location(self):
        return settings.PRIVATE_DIR / "verification"

    @property
    def location(self):
        return str(self.base_location)

    def url(self, name):
        raise ValueError("Private files have no public address.")


private_storage = PrivateStorage()


@deconstructible
class MessageStorage(PrivateStorage):
    """Message attachments: private, sent only to the people in the conversation (see trade.attachment)."""

    @property
    def base_location(self):
        return settings.PRIVATE_DIR / "messages"


message_storage = MessageStorage()


class PrivateImageField(models.ImageField):
    """A scan or photo of a document, re-encoded (removing hidden data) and kept private."""

    default_validators = [FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), validate_image]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("storage", private_storage)
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        kwargs.pop("storage", None)
        return name, path, args, kwargs

    def pre_save(self, instance, add):
        f = getattr(instance, self.attname)
        if f and not f._committed:
            f.file.seek(0)
            im = ImageOps.exif_transpose(Image.open(f.file, formats=FORMATS)).convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=90)
            f.save(f"{uuid.uuid4().hex}.webp", ContentFile(buf.getvalue()), save=False)
        return super().pre_save(instance, add)
