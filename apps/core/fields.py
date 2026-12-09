"""Image field that validates and re-encodes every upload."""
import io
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.validators import FileExtensionValidator
from django.db import models
from PIL import Image, ImageOps

FORMATS = ("JPEG", "PNG", "WEBP")
MAX_SIDE = 2400
THUMB_WIDTHS = (200, 700, 1000, 1400)  # the sizes used in templates
MAX_PIXELS = 50_000_000


def validate_image(f):
    if getattr(f, "_committed", False):  # already stored earlier
        return
    if f.size > settings.MAX_IMAGE_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"Image is too large (maximum {settings.MAX_IMAGE_UPLOAD_MB} MB).")
    try:
        f.seek(0)
        im = Image.open(f, formats=FORMATS)
        width, height = im.size
    except Exception as exc:
        raise ValidationError("Upload a valid JPG, PNG or WebP image.") from exc
    finally:
        f.seek(0)
    if width * height > MAX_PIXELS:
        raise ValidationError("Image dimensions are too large.")


def make_thumb(im, name, width):
    """Store a smaller WebP copy and return its name."""
    copy = im.copy()
    copy.thumbnail((width, width * 3))
    buf = io.BytesIO()
    copy.save(buf, "WEBP", quality=82)
    return default_storage.save(f"cache/{width}/{name}", ContentFile(buf.getvalue()))


class SafeImageField(models.ImageField):
    """Stores uploads as fresh WebP files with random names.

    Re-encoding removes metadata (such as GPS location) and anything hidden in the file.
    """

    default_validators = [FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), validate_image]

    def pre_save(self, instance, add):
        f = getattr(instance, self.attname)
        if f and not f._committed:
            f.file.seek(0)
            im = ImageOps.exif_transpose(Image.open(f.file, formats=FORMATS))
            im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=86)
            f.save(f"{uuid.uuid4().hex}.webp", ContentFile(buf.getvalue()), save=False)
            for width in THUMB_WIDTHS:  # made now so that no visitor waits for them
                make_thumb(im, f.name, width)
        return super().pre_save(instance, add)
