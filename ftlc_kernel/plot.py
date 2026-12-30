"""Draws what jup::plot sends (see plot.hpp): SVG for people, a line of text for agents."""
from __future__ import annotations
import math
from array import array

MIME = "application/x-jup-plot"
WIDTH, HEIGHT, TOP, BOTTOM, RIGHT = 640, 280, 26, 28, 16
# A notebook shows SVG as an image that cannot know the theme, so these colors have to be readable on white and on black.
BLUE, INK, LINE = "#338ced", "#7a7a7a", "#808080"
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"


def ticks(lo: float, hi: float, most: int, whole: bool = False) -> list[float]:
    """At most about `most` round numbers from lo to hi."""
    raw = max(hi / most - lo / most, 1e-300)
    size = 10.0 ** math.floor(math.log10(raw))
    step = size * next(m for m in (1, 2, 5, 10) if m * size >= raw * (1 - 1e-9))
    if whole: step = max(step, 1.0)
    first = math.ceil(lo / step - 1e-9)
    return [k * step for k in range(first, math.floor(hi / step + 1e-9) + 1)]


def labels(at: list[float]) -> list[str]:
    """All with the same number of digits, just enough to tell them apart."""
    most = max(map(abs, at), default=0)
    if not most: return ["0"] * len(at)
    step = at[1] - at[0] if len(at) > 1 else most
    e = math.floor(math.log10(step) + 1e-9)
    if 1e-4 <= most < 1e6: return [f"{v:,.{max(0, -e)}f}" if v else "0" for v in at]
    digits = max(0, math.floor(math.log10(most)) - e)
    return ["0" if not v else "{}e{}".format(*(lambda a, b: (a, int(b)))(*f"{v:.{digits}e}".split("e"))) for v in at]


def span(values: list[float], pad: float) -> tuple[float, float]:
    lo, hi = min(values, default=0.0), max(values, default=1.0)
    if hi - lo <= max(1e-12 * max(abs(lo), abs(hi)), 1e-290):                # one value: some room around it
        room = abs(lo) * 0.1 or 1.0
        return lo - room, hi + room
    room = min(hi / 2 - lo / 2, 1e307) * 2 * pad
    return max(lo - room, -8e307), min(hi + room, 8e307)


class Plot:
    def __init__(self, mime: str, data: bytes, before: "Plot | None" = None):
        _, self.kind, n = mime.split(";")
        self.count, self.raw = int(n), data
        flat = array("d", data)
        self.points = list(zip(flat[::2], flat[1::2]))
        self.good = [(x, y) for x, y in self.points if math.isfinite(x) and math.isfinite(y) and abs(x) < 8e307 and abs(y) < 8e307]
        # The curve this one replaced. Running the same thing again keeps the one from before.
        if before and before.raw == data: before = before.before
        self.before = before if before and before.kind == self.kind and before.good and self.good and before._x() == self._x() else None
        if self.before: self.before.before = None

    def _x(self):
        xs = [x for x, _ in (self.points if self.kind == "curve" else self.good)]     # a curve keeps the range it was asked for
        return min(xs), max(xs)

    def svg(self) -> str:
        y0, y1 = span([y for p in (self, self.before) if p for _, y in p.good], 0.05)
        x0, x1 = span(list(self._x()), 0) if self.good else (0.0, 1.0)
        yt = ticks(y0, y1, 5) if self.good else []
        yl = labels(yt)
        left = 14 + 7 * max(map(len, yl), default=1)
        sx, sy = (WIDTH - left - RIGHT) / (x1 / 2 - x0 / 2) / 2, (HEIGHT - TOP - BOTTOM) / (y1 / 2 - y0 / 2) / 2
        def px(x): return left + (x - x0) * sx
        def py(y): return TOP + (y1 - y) * sy

        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" font-family="{FONT}" font-size="12" fill="{INK}">',
               f"<title>{self.text(0)}</title>"]
        for v, s in zip(yt, yl):
            out.append(f'<path d="M{left} {py(v):.1f}H{WIDTH - RIGHT}" stroke="{LINE}" stroke-opacity="{0.25 if v else 0.6}"/>'
                       f'<text x="{left - 8}" y="{py(v) + 4:.1f}" text-anchor="end">{s}</text>')
        for most in (10, 5, 2):                              # fewer where they are long
            xt = ticks(x0, x1, most, self.kind == "list") if self.good else []
            xl = labels(xt)
            if len(xt) * (7 * max(map(len, xl), default=0) + 14) < WIDTH - left: break
        for v, s in zip(xt, xl):
            out.append(f'<text x="{min(px(v), WIDTH - 2 - 3.5 * len(s)):.1f}" y="{HEIGHT - 8}" text-anchor="middle">{s}</text>')

        def line(p, style):
            runs, run, good = [], [], set(p.good) if len(p.good) < len(p.points) else None
            for q in p.points:
                if good is None or q in good: run.append(q)
                elif run: runs.append(run); run = []         # a gap where there is no value
            if run: runs.append(run)
            d = "".join("M" + "L".join(f"{px(x):.1f} {py(y):.1f}" for x, y in r) for r in runs)
            if d: out.append(f'<path d="{d}" fill="none" stroke-linejoin="round" stroke-linecap="round" {style}/>')
        if self.before: line(self.before, f'stroke="{LINE}" stroke-opacity="0.85" stroke-width="1.5"')
        line(self, f'stroke="{BLUE}" stroke-width="2"')
        if self.kind != "curve" and self.count <= 30:
            out += [f'<circle cx="{px(x):.1f}" cy="{py(y):.1f}" r="4" fill="{BLUE}"/>' for x, y in self.good]
        if self.before:
            for x, name, style in ((WIDTH - 186, "this run", f'stroke="{BLUE}" stroke-width="2"'), (WIDTH - 104, "before", f'stroke="{LINE}" stroke-opacity="0.85" stroke-width="1.5"')):
                out.append(f'<path d="M{x} 11h18" {style}/><text x="{x + 24}" y="15">{name}</text>')
        if not self.good: out.append(f'<text x="{(WIDTH + left) / 2:.0f}" y="{HEIGHT / 2:.0f}" text-anchor="middle">no finite values to draw</text>')
        return "".join(out) + "</svg>"

    def bundle(self) -> dict: return {"image/svg+xml": self.svg(), "text/plain": self.text()}

    def text(self, samples: int = 11) -> str:
        """The plot in words, with a few of its points."""
        if not self.good: return f"plot of {self.count} points, none of which can be drawn"
        (x0, x1), low, high = self._x(), min(self.good, key=lambda p: p[1]), max(self.good, key=lambda p: p[1])
        s = f"plot of {self.count} points: x from {x0:.4g} to {x1:.4g}, lowest y {low[1]:.4g} at x = {low[0]:.4g}, highest y {high[1]:.4g} at x = {high[0]:.4g}"
        if len(self.good) < len(self.points): s += ", with gaps where y is not finite"
        if samples:
            n = min(samples, len(self.points))
            some = [self.points[k * (len(self.points) - 1) // max(1, n - 1)] for k in range(n)]
            s += "\n(x, y): " + " ".join(f"({x:.4g}, {y:.4g})" for x, y in some)
        return s
