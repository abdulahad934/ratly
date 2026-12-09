"""Small SVG charts drawn on the server: no chart library to download, and they work without JavaScript.
dashboard.js adds the hover/keyboard tooltip using the data-points attribute."""
import json
import math
from decimal import Decimal

from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from apps.core.templatetags.store import bdt

W, H = 720, 240
PAD_L, PAD_R, PAD_T, PAD_B = 64, 12, 14, 26


def nice_ticks(peak, count=4):
    if peak <= 0:
        return [0, 1]
    raw = peak / count
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw)
    return [step * i for i in range(int(math.ceil(peak / step)) + 1)]


def short_money(value):
    value = float(value)
    if value >= 10_000_000:
        return f"৳{value / 10_000_000:.1f}cr".replace(".0cr", "cr")
    if value >= 100_000:
        return f"৳{value / 100_000:.1f}L".replace(".0L", "L")
    if value >= 1000:
        return f"৳{value / 1000:.1f}k".replace(".0k", "k")
    return f"৳{value:.0f}"


def _xy(i, n, value, top):
    plot_w, plot_h = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    x = PAD_L + (plot_w * i / (n - 1) if n > 1 else plot_w / 2)
    y = PAD_T + plot_h - (plot_h * float(value) / top if top else 0)
    return round(x, 1), round(y, 1)


def _axes(ticks, top, labels, money):
    parts = []
    for t in ticks:
        _, y = _xy(0, 2, t, top)
        parts.append(f'<line class="grid" x1="{PAD_L}" x2="{W - PAD_R}" y1="{y}" y2="{y}"/>'
                     f'<text class="tick" x="{PAD_L - 8}" y="{y + 4}" text-anchor="end">'
                     f'{escape(short_money(t) if money else int(t))}</text>')
    n = len(labels)
    every = max(1, math.ceil(n / 6))
    for i in range(0, n, every):
        x, _ = _xy(i, n, 0, top)
        anchor = "start" if i == 0 else "middle"
        parts.append(f'<text class="tick" x="{x}" y="{H - 6}" text-anchor="{anchor}">{escape(labels[i])}</text>')
    return "".join(parts)


def line_chart(rows, label="Sales", money=True, compare=True, title="Sales by day"):
    """rows: [{"day", "value", optional "previous"}]."""
    n = len(rows)
    if not n:
        return ""
    values = [r["value"] for r in rows]
    previous = [r.get("previous") for r in rows] if compare and "previous" in rows[0] else None
    peak = max(values + (previous or []) + [Decimal(0)])
    ticks = nice_ticks(float(peak))
    top = ticks[-1] or 1
    labels = [f"{r['day'].day} {r['day']:%b}" for r in rows]
    line = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in
                    enumerate(_xy(i, n, v, top) for i, v in enumerate(values)))
    base_y = _xy(0, 2, 0, top)[1]
    area = f"{line} L{_xy(n - 1, n, 0, top)[0]},{base_y} L{_xy(0, n, 0, top)[0]},{base_y} Z"
    prev = ""
    if previous:
        prev = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in
                        enumerate(_xy(i, n, v, top) for i, v in enumerate(previous)))
    fmt = bdt if money else (lambda v: f"{v}")
    points = [{"x": _xy(i, n, 0, top)[0], "y": _xy(i, n, v, top)[1], "label": f"{r['day']:%a} {labels[i]}",
               "value": fmt(v), "previous": fmt(previous[i]) if previous else None}
              for i, (r, v) in enumerate(zip(rows, values))]
    svg = (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{escape(title)}" preserveAspectRatio="xMidYMid meet">'
           f'{_axes(ticks, top, labels, money)}'
           f'<path class="area" d="{area}"/>'
           + (f'<path class="line line--prev" d="{prev}"/>' if prev else "")
           + f'<path class="line" d="{line}"/>'
           f'<line class="cross" x1="0" x2="0" y1="{PAD_T}" y2="{base_y}" hidden/>'
           f'<circle class="dot" r="4.5" cx="0" cy="0" hidden/></svg>')
    legend = ""
    if previous:
        legend = ('<ul class="legend"><li><i class="key key--now"></i>This period</li>'
                  '<li><i class="key key--prev"></i>Previous period</li></ul>')
    return format_html('<div class="viz" tabindex="0" data-points="{}" aria-describedby="viz-hint">{}{}'
                       '<div class="viz__tip" hidden></div></div>',
                       json.dumps(points), mark_safe(legend), mark_safe(svg))


def bar_chart(rows, title="", money=False, width=W):
    """Vertical bars for counts per day. rows: [{"day", "value"}]. A smaller width keeps labels readable in narrow cards."""
    n = len(rows)
    if not n:
        return ""
    peak = max((r["value"] for r in rows), default=0)
    ticks = nice_ticks(float(peak))
    if not money:  # counts: whole numbers only, so small values do not repeat "0, 0, 1"
        ticks = sorted({int(math.ceil(t)) for t in ticks})
    top = ticks[-1] or 1
    left = 36 if width < W else PAD_L
    plot_w = width - left - PAD_R
    slot = plot_w / n
    bar_w = max(2.0, min(22.0, slot - 2))  # at least a 2px gap between bars
    labels = [f"{r['day'].day} {r['day']:%b}" for r in rows]
    bars, points = [], []
    base_y = _xy(0, 2, 0, top)[1]
    for i, r in enumerate(rows):
        x = left + slot * i + (slot - bar_w) / 2
        _, y = _xy(0, 2, r["value"], top)
        h = base_y - y
        if h > 0:
            radius = min(4, bar_w / 2, h)
            bars.append(f'<path class="bar" d="M{x:.1f},{base_y} V{y + radius:.1f} Q{x:.1f},{y:.1f} {x + radius:.1f},{y:.1f} '
                        f'H{x + bar_w - radius:.1f} Q{x + bar_w:.1f},{y:.1f} {x + bar_w:.1f},{y + radius:.1f} V{base_y} Z"/>')
        points.append({"x": round(x + bar_w / 2, 1), "y": round(y, 1), "label": f"{r['day']:%a} {labels[i]}",
                       "value": bdt(r["value"]) if money else str(r["value"])})
    axis_labels = []
    every = max(1, math.ceil(n / (6 if width >= W else 3)))
    for i in range(0, n, every):
        axis_labels.append(f'<text class="tick" x="{left + slot * i + slot / 2:.1f}" y="{H - 6}" text-anchor="middle">'
                           f'{escape(labels[i])}</text>')
    grid = "".join(f'<line class="grid" x1="{left}" x2="{width - PAD_R}" y1="{_xy(0, 2, t, top)[1]}" '
                   f'y2="{_xy(0, 2, t, top)[1]}"/><text class="tick" x="{left - 8}" y="{_xy(0, 2, t, top)[1] + 4}" '
                   f'text-anchor="end">{escape(short_money(t) if money else int(t))}</text>' for t in ticks)
    svg = (f'<svg viewBox="0 0 {width} {H}" role="img" aria-label="{escape(title)}">{grid}{"".join(axis_labels)}'
           f'{"".join(bars)}<line class="cross" x1="0" x2="0" y1="{PAD_T}" y2="{base_y}" hidden/></svg>')
    return format_html('<div class="viz viz--bars" tabindex="0" data-points="{}">{}<div class="viz__tip" hidden></div></div>',
                       json.dumps(points), mark_safe(svg))
