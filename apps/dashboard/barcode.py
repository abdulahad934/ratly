"""Code 128 (set B) barcodes as SVG, for shipping labels and product tags. Readable by ordinary barcode scanners."""
from django.utils.html import escape
from django.utils.safestring import mark_safe

PATTERNS = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 "
    "113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 "
    "212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 "
    "113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
    "314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 "
    "241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 "
    "214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 "
    "211232 2331112"
).split()
START_B, STOP = 104, 106


def code128_svg(text, height=56, module=2):
    text = "".join(ch for ch in str(text) if 32 <= ord(ch) <= 126)[:40]
    codes = [START_B] + [ord(ch) - 32 for ch in text]
    checksum = (START_B + sum(i * c for i, c in enumerate(codes[1:], 1))) % 103
    codes += [checksum, STOP]
    x, bars = 10 * module, []  # quiet zone
    for code in codes:
        for n, width in enumerate(PATTERNS[code]):
            w = int(width) * module
            if n % 2 == 0:
                bars.append(f'<rect x="{x}" y="0" width="{w}" height="{height}"/>')
            x += w
    total = x + 10 * module
    return mark_safe(f'<svg class="barcode" viewBox="0 0 {total} {height}" width="{total}" height="{height}" role="img" '
                     f'aria-label="Barcode {escape(text)}" fill="#000">{"".join(bars)}</svg>')
