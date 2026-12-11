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


def _day(d):
    return f"{d:%b} {d.day}"


def combo_chart(rows, title="Revenue and orders"):
    """Revenue as a line over the money axis, orders as light bars behind it.
    The bars share the plot but not the axis: their exact counts are in the tooltip, so no second scale is drawn.
    rows: [{"day", "value", "orders", optional "label"}]."""
    n = len(rows)
    if not n:
        return ""
    w, h, left, right, top_pad, bottom = 660, 190, 50, 14, 12, 24
    plot_w, plot_h = w - left - right, h - top_pad - bottom
    base_y = top_pad + plot_h
    ticks = nice_ticks(float(max([r["value"] for r in rows] + [Decimal(0)])), 5)
    top = ticks[-1] or 1
    most = max(r["orders"] for r in rows) or 1
    slot = plot_w / n

    def x(i):
        return left + slot * i + slot / 2

    def y(value):
        return round(top_pad + plot_h - plot_h * float(value) / top, 1)

    parts = []
    for t in ticks:
        parts.append(f'<line class="grid" x1="{left}" x2="{w - right}" y1="{y(t)}" y2="{y(t)}"/>'
                     f'<text class="tick" x="{left - 8}" y="{y(t) + 4}" text-anchor="end">{escape(short_money(t))}</text>')
    every = max(1, math.ceil(n / 9))
    for i in range(0, n, every):
        parts.append(f'<text class="tick" x="{x(i):.1f}" y="{h - 6}" text-anchor="middle">'
                     f'{escape(rows[i].get("label") or _day(rows[i]["day"]))}</text>')
    bar_w = max(1.5, min(16.0, slot * .55))
    for i, r in enumerate(rows):
        bh = plot_h * .7 * r["orders"] / most
        if bh > 0:
            radius = min(4, bar_w / 2, bh)
            bx, by = x(i) - bar_w / 2, base_y - bh
            parts.append(f'<path class="bar bar--soft" d="M{bx:.1f},{base_y} V{by + radius:.1f} Q{bx:.1f},{by:.1f} '
                         f'{bx + radius:.1f},{by:.1f} H{bx + bar_w - radius:.1f} Q{bx + bar_w:.1f},{by:.1f} '
                         f'{bx + bar_w:.1f},{by + radius:.1f} V{base_y} Z"/>')
        else:
            parts.append('<path class="bar bar--soft" d=""/>')  # keeps bars and points in step for the hover
    line = " ".join(f"{'M' if i == 0 else 'L'}{x(i):.1f},{y(r['value'])}" for i, r in enumerate(rows))
    area = f"{line} L{x(n - 1):.1f},{base_y} L{x(0):.1f},{base_y} Z"
    parts.append(f'<path class="area" d="{area}"/><path class="line" d="{line}"/>')
    if n <= 45:
        parts.extend(f'<circle class="pt" cx="{x(i):.1f}" cy="{y(r["value"])}" r="2.6"/>' for i, r in enumerate(rows))
    parts.append(f'<circle class="pt pt--last" cx="{x(n - 1):.1f}" cy="{y(rows[-1]["value"])}" r="4.5"/>')
    points = [{"x": round(x(i), 1), "y": y(r["value"]), "label": r.get("tip") or f"{_day(r['day'])}, {r['day'].year}",
               "lines": [["Revenue", bdt(r["value"])], ["Orders", str(r["orders"])]]} for i, r in enumerate(rows)]
    svg = (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}" preserveAspectRatio="xMidYMid meet">'
           + "".join(parts) + f'<line class="cross" x1="0" x2="0" y1="{top_pad}" y2="{base_y}" hidden/>'
           f'<circle class="dot" r="5" cx="0" cy="0" hidden/></svg>')
    return format_html('<div class="viz viz--combo" tabindex="0" data-points="{}" aria-describedby="viz-hint">{}'
                       '<div class="viz__tip" hidden></div></div>', json.dumps(points), mark_safe(svg))


def spark(rows, kind="area", fmt=str, title=""):
    """A small chart without axes for the compact cards. rows: [{"label", "value"}]; kind: area or bars."""
    n = len(rows)
    if not n:
        return ""
    w, h, pad = 200, 64, 4
    peak = float(max(r["value"] for r in rows)) or 1
    slot = (w - 2 * pad) / n

    def y(v):
        return round(h - pad - (h - 2 * pad) * float(v) / peak, 1)

    points, parts = [], []
    if kind == "bars":
        bar_w = max(2.0, slot - 4)
        for i, r in enumerate(rows):
            bx = pad + slot * i + (slot - bar_w) / 2
            by = min(y(r["value"]), h - pad - 2)  # a stub shows an empty day as a day
            radius = min(3, bar_w / 2)
            parts.append(f'<path class="bar" d="M{bx:.1f},{h - pad} V{by + radius:.1f} Q{bx:.1f},{by:.1f} {bx + radius:.1f},'
                         f'{by:.1f} H{bx + bar_w - radius:.1f} Q{bx + bar_w:.1f},{by:.1f} {bx + bar_w:.1f},{by + radius:.1f} '
                         f'V{h - pad} Z"/>')
            points.append({"x": round(bx + bar_w / 2, 1), "y": by, "label": r.get("tip") or r["label"], "value": fmt(r["value"])})
    else:
        xs = [pad + ((w - 2 * pad) * i / (n - 1) if n > 1 else (w - 2 * pad) / 2) for i in range(n)]
        line = " ".join(f"{'M' if i == 0 else 'L'}{xs[i]:.1f},{y(r['value'])}" for i, r in enumerate(rows))
        if kind == "area":
            parts.append(f'<path class="area" d="{line} L{xs[-1]:.1f},{h - pad} L{xs[0]:.1f},{h - pad} Z"/>')
        parts.append(f'<path class="line" d="{line}"/>')
        points = [{"x": round(xs[i], 1), "y": y(r["value"]), "label": r.get("tip") or r["label"], "value": fmt(r["value"])}
                  for i, r in enumerate(rows)]
    svg = (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}" preserveAspectRatio="none">'
           + "".join(parts) + (f'<circle class="dot" r="3.5" cx="0" cy="0" hidden/>' if kind != "bars" else "")
           + '</svg>')
    return format_html('<div class="viz viz--spark viz--{}" tabindex="0" data-points="{}">{}<div class="viz__tip" hidden>'
                       '</div></div>', kind, json.dumps(points), mark_safe(svg))


def donut(segments, label="", center="", sub="", size=150, width=22):
    """segments: [(value, css modifier, name)]. A 2px gap separates the slices."""
    r = (100 - width) / 2
    circ = 2 * math.pi * r
    total = sum(float(v) for v, _, _ in segments)
    parts = [f'<circle class="donut__track" cx="50" cy="50" r="{r}" stroke-width="{width}"/>']
    shown = [s for s in segments if float(s[0]) > 0]
    gap = .9 if len(shown) > 1 else 0
    start = 0.0
    for value, css, name in shown:
        length = circ * float(value) / total
        parts.append(f'<circle class="donut__seg donut__seg--{css}" cx="50" cy="50" r="{r}" stroke-width="{width}" '
                     f'stroke-dasharray="{max(length - gap, .1):.2f} {circ:.2f}" stroke-dashoffset="{-start:.2f}">'
                     f'<title>{escape(name)}: {escape(value)}</title></circle>')
        start += length
    text = ""
    if center:
        text = (f'<text class="donut__num" x="50" y="{50 if sub else 54}" text-anchor="middle">{escape(center)}</text>'
                + (f'<text class="donut__sub" x="50" y="63" text-anchor="middle">{escape(sub)}</text>' if sub else ""))
    return format_html('<svg class="donut" viewBox="0 0 100 100" width="{}" height="{}" role="img" aria-label="{}">'
                       '<g transform="rotate(-90 50 50)">{}</g>{}</svg>', size, size, label, mark_safe("".join(parts)),
                       mark_safe(text))
