"""The product photo preview: a centred box (at most 760px wide and 85% of the screen height) that shows the whole
photo, opened from the main photo or the zoom icon. Run with: python manage.py test tests.test_photo_preview"""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class PhotoPreviewTests(SimpleTestCase):
    css = Path(settings.BASE_DIR, "static/css/market.css").read_text(encoding="utf-8")
    js = Path(settings.BASE_DIR, "static/js/product.js").read_text(encoding="utf-8")
    page = Path(settings.BASE_DIR, "templates/catalog/product.html").read_text(encoding="utf-8")

    def rule(self, selector):
        return re.search(re.escape(selector) + r" \{([^}]*)\}", self.css).group(1)

    def test_the_box_is_centred_and_capped(self):
        box = self.rule(".pdp-full")
        self.assertIn("--pv: min(760px, 100vw - 32px, 85dvh)", box)
        self.assertIn("margin: auto", box)
        self.assertNotIn("100vw;", box)  # no longer full screen

    def test_the_whole_photo_fits(self):
        img = self.rule(".pdp-full__slide img")
        self.assertIn("object-fit: contain", img)
        self.assertIn("max-height: 100%", img)

    def test_photo_or_icon_opens_it_and_closing_returns_to_the_same_place(self):
        self.assertIn('e.target.closest("[data-fullscreen]") || e.target.matches("[data-zoom-img]")', self.js)
        self.assertIn("back = { x: scrollX, y: scrollY }", self.js)
        self.assertIn("e.target === dialog) dialog.close()", self.js)
        self.assertIn('aria-label="Close photo preview"', self.page)
        self.assertIn('aria-label="Photo preview"', self.page)
