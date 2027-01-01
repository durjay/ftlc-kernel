"""Draws what jup::plot sends (see plot.hpp): SVG for people, a line of text for agents."""
from __future__ import annotations
import html, json, math
from array import array

MIME = "application/x-jup-plot"
WIDTH, HEIGHT, TOP, BOTTOM, RIGHT = 640, 280, 26, 28, 16
# A notebook shows SVG as an image that cannot know the theme, so these colors have to be readable on white and on black.
# VS Code paints a white background behind every SVG, unless the picture says something else itself.
BLUE, INK, LINE = "#338ced", "#7a7a7a", "#808080"
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"


# Values from low to high. All of medium lightness, for the same reason.
RAMP = (0x33, 0x8c, 0xed), (0x9a, 0x74, 0xe8), (0xd9, 0x5f, 0xa6), (0xe0, 0x7a, 0x2e)


def ramp(t: float) -> str:
    k = min(int(t * 3), 2)
    return "#" + "".join(f"{round(a + (b - a) * (t * 3 - k)):02x}" for a, b in zip(RAMP[k], RAMP[k + 1]))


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
        _, self.kind, n, *size = mime.split(";")
        size = int(size[0]) if size else 0
        self.count, self.raw = int(n), data
        self.options = json.loads(data[:size].decode(errors="replace")) if size else {}
        flat = array("d", data[size:])
        self.points = list(zip(flat[::2], flat[1::2]))
        self.family = []                                     # (plot, color) of the other curves, see Family
        self.pick = None                                     # what a click on each point writes into the cell
        self.good = [(x, y) for x, y in self.points if math.isfinite(x) and math.isfinite(y) and abs(x) < 8e307 and abs(y) < 8e307]
        # The curve this one replaced. Running the same thing again keeps the one from before.
        if before and before.raw == data: before = before.before
        self.before = before if before and before.kind == self.kind and before.good and self.good and (before._x() == self._x() or self.kind in ("data", "list")) else None
        if self.before: self.before.before = None

    @property
    def title(self): return self.options.get("title", "")

    def _x(self):
        xs = [x for x, _ in (self.points if self.kind == "curve" else self.good)]     # a curve keeps the range it was asked for
        return min(xs), max(xs)

    def svg(self) -> str:
        esc, o, bars = html.escape, self.options, self.kind == "bars"
        try: high = min(2000, max(120, int(o.get("height", HEIGHT))))
        except ValueError: high = HEIGHT
        top = TOP + (20 if self.title else 0)
        bottom = BOTTOM + (18 if o.get("xlabel") else 0)
        y0, y1 = span([y for p in (self, self.before, *(q for q, _ in self.family)) if p for _, y in p.good] + [0.0] * bars, 0.05)
        if bars: y0, y1 = (0.0 if min((y for _, y in self.good), default=0) >= 0 else y0), (0.0 if max((y for _, y in self.good), default=1) <= 0 else y1)
        x0, x1 = span([x for p in (self, self.before, *(q for q, _ in self.family)) if p and p.good for x in p._x()], 0) if self.good else (0.0, 1.0)
        xs = sorted({x for x, _ in self.good})
        slot = min((b - a for a, b in zip(xs, xs[1:])), default=1.0) or 1.0
        if bars and xs: x0, x1 = xs[0] - slot / 2, xs[-1] + slot / 2
        yt = ticks(y0, y1, 5) if self.good else []
        yl = labels(yt)
        left = 14 + 7 * max(map(len, yl), default=1) + (18 if o.get("ylabel") else 0)
        sx, sy = (WIDTH - left - RIGHT) / (x1 / 2 - x0 / 2) / 2, (high - top - bottom) / (y1 / 2 - y0 / 2) / 2
        def px(x): return left + (x - x0) * sx
        def py(y): return top + (y1 - y) * sy

        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{high}" viewBox="0 0 {WIDTH} {high}" role="img" style="background:none" font-family="{FONT}" font-size="12" fill="{INK}">',
               f"<title>{esc(self.text(0))}</title>"]
        self.box = [left, top, WIDTH - left - RIGHT, high - top - bottom, x0, x1, y0, y1]
        if self.title: out.append(f'<text x="{left}" y="16" font-size="14" font-weight="600">{esc(self.title)}</text>')
        if o.get("xlabel"): out.append(f'<text x="{(left + WIDTH - RIGHT) / 2:.0f}" y="{high - 6}" text-anchor="middle">{esc(o["xlabel"])}</text>')
        if o.get("ylabel"): out.append(f'<text transform="translate(12 {(top + high - bottom) / 2:.0f}) rotate(-90)" text-anchor="middle">{esc(o["ylabel"])}</text>')
        said = [f"{y:,.4g}" if abs(y) < 1e4 else f"{y:,.0f}" if abs(y) < 1e7 else f"{y:.3g}" for _, y in self.good] if bars and not self.before and not self.family and len(self.good) <= 16 else []
        if max(map(len, said), default=0) * 7 >= slot * sx - 4: said = []      # the values above the bars, where there is room for all; then they need no scale
        for v, s in zip(yt, yl) if not said else [(0.0, "0")]:
            out.append(f'<path d="M{left} {py(v):.1f}H{WIDTH - RIGHT}" stroke="{LINE}" stroke-opacity="{0.18 if v else 0.55}"/>'
                       f'<text x="{left - 8}" y="{py(v) + 4:.1f}" text-anchor="end">{s}</text>')
        for most in (10, 5, 2):                              # fewer where they are long
            xt = ticks(x0, x1, most, self.kind == "list") if self.good else []
            xl = labels(xt)
            if len(xt) * (7 * max(map(len, xl), default=0) + 14) < WIDTH - left: break
        named = o.get("names")
        if named:                                            # a name under every bar, or under every second, third, ... one
            every = max(1, math.ceil(len(named) * (7 * max(map(len, named)) + 10) / (WIDTH - left)))
            xt, xl = list(range(0, len(named), every)), [esc(n if len(n) < 24 else n[:22] + "...") for n in named[::every]]
        elif bars and len(xs) <= 24 and all(x == int(x) for x in xs) and xs:
            every = max(1, math.ceil(len(xs) * (7 * max(len(f"{x:,.0f}") for x in xs) + 10) / (WIDTH - left)))
            xt, xl = xs[::every], [f"{x:,.0f}" for x in xs[::every]]
        for v, s in zip(xt, xl):
            out.append(f'<text x="{min(px(v), WIDTH - 2 - 3.5 * len(s)):.1f}" y="{high - bottom + 20}" text-anchor="middle">{s}</text>')

        def line(p, style):
            runs, run, good = [], [], set(p.good) if len(p.good) < len(p.points) else None
            for q in p.points:
                if good is None or q in good: run.append(q)
                elif run: runs.append(run); run = []         # a gap where there is no value
            if run: runs.append(run)
            d = "".join("M" + "L".join(f"{px(x):.1f} {py(y):.1f}" for x, y in r) for r in runs)
            if d: out.append(f'<path d="{d}" fill="none" stroke-linejoin="round" stroke-linecap="round" {style}/>')
            return runs
        if self.family:
            for p, color in self.family: line(p, f'stroke="{color}" stroke-width="1.5" stroke-opacity="0.8"')
        elif bars:
            wide = min(max(1.0, slot * sx - 2), 48)          # 2 pixels of air between bars
            for x, y in self.good:
                a, b = sorted((py(y), py(0)))
                r = min(4, wide / 2, b - a)
                d = f"M{px(x) - wide / 2:.1f} {py(0):.1f}" + (f"V{a + r:.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}h{wide - 2 * r:.1f}q{r:.1f} 0 {r:.1f} {r:.1f}" if y >= 0 else f"V{b - r:.1f}q0 {r:.1f} {r:.1f} {r:.1f}h{wide - 2 * r:.1f}q{r:.1f} 0 {r:.1f} {-r:.1f}") + f"V{py(0):.1f}z"
                out.append(f'<path d="{d}" fill="url(#bar)"/>')
            out.append(f'<linearGradient id="bar" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="{top}" y2="{high - bottom}"><stop stop-color="{BLUE}"/><stop offset="1" stop-color="{BLUE}" stop-opacity=".7"/></linearGradient>')
            if said: out += [f'<text x="{px(x):.1f}" y="{py(y) + (-6 if y >= 0 else 15):.1f}" text-anchor="middle" font-weight="600">{s}</text>' for (x, y), s in zip(self.good, said)]
            if self.before:                                  # where each bar ended before
                out += [f'<path d="M{px(x) - wide / 2:.1f} {py(y):.1f}h{wide:.1f}" stroke="{LINE}" stroke-width="1.5"/>' for x, y in self.before.good]
        else:
            if self.before: line(self.before, f'stroke="{LINE}" stroke-opacity="0.85" stroke-width="1.5"')
            at = len(out)
            runs = line(self, f'stroke="{BLUE}" stroke-width="2.25"')
            if self.kind in ("curve", "list") and y0 <= 0 <= y1 and len(self.good) > 1:      # a veil down to zero, only where zero is in the picture: it says how much
                zero, far = py(0), max(py(0) - top, high - bottom - py(0))
                d = "".join(f"M{px(r[0][0]):.1f} {zero:.1f}L" + "L".join(f"{px(x):.1f} {py(y):.1f}" for x, y in r) + f"L{px(r[-1][0]):.1f} {zero:.1f}z" for r in runs if len(r) > 1)
                stops = "".join(f'<stop offset="{t}" stop-color="{BLUE}" stop-opacity="{a}"/>' for t, a in ((0, .3), (.5, .02), (1, .3)))
                name = f"veil{zero:.0f}-{far:.0f}"
                out.insert(at, f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="{zero - far:.1f}" y2="{zero + far:.1f}">{stops}</linearGradient><path d="{d}" fill="url(#{name})"/>')
        if self.kind in ("data", "list") and self.count <= 40 and not self.family:
            out += [f'<circle cx="{px(x):.1f}" cy="{py(y):.1f}" r="4" fill="{BLUE}"/>' for x, y in self.good]
        if self.before:
            for x, name, style in ((WIDTH - 186, o.get("name") or "this run", f'stroke="{BLUE}" stroke-width="2"'), (WIDTH - 104, "before", f'stroke="{LINE}" stroke-opacity="0.85" stroke-width="1.5"')):
                out.append(f'<path d="M{x} 11h18" {style}/><text x="{x + 24}" y="15">{esc(name if len(name) < 10 else name[:8] + "...")}</text>')
        elif o.get("name"): out.append(f'<path d="M{left} {top - 15}h18" stroke="{BLUE}" stroke-width="2"/><text x="{left + 24}" y="{top - 11}">{esc(o["name"])}</text>')
        if not self.good: out.append(f'<text x="{(WIDTH + left) / 2:.0f}" y="{high / 2:.0f}" text-anchor="middle">no finite values to draw</text>')
        return "".join(out) + "</svg>"

    def bundle(self) -> dict:
        svg = self.svg()
        g = "{:.6g}".format
        self.hover = hover = dict(box=self.box, y=[g(y) for _, y in self.points] if self.good else [])
        if self.kind == "data" or len(self.points) != self.count: hover["x"] = [g(x) for x, _ in self.points]
        elif self.kind == "bars": hover["x"], hover["names"] = [g(x) for x, _ in self.points], self.options.get("names")
        elif self.kind == "curve" and self.points: hover["from"], hover["to"] = self.points[0][0], self.points[-1][0]
        if self.pick: hover["pick"] = self.pick
        # The JupyterLab extension takes the second, which needs the first; everything else shows the first.
        return {"image/svg+xml": svg, "application/vnd.ftlc.plot+json": hover, "text/plain": self.text()}

    def text(self, samples: int = 11) -> str:
        """The plot in words, with a few of its points."""
        if not self.good: return f"plot of {self.count} points, none of which can be drawn"
        (x0, x1), low, high = self._x(), min(self.good, key=lambda p: p[1]), max(self.good, key=lambda p: p[1])
        s = f"{'bars' if self.kind == 'bars' else 'plot'} of {self.count} points: x from {x0:.4g} to {x1:.4g}, lowest y {low[1]:.4g} at x = {low[0]:.4g}, highest y {high[1]:.4g} at x = {high[0]:.4g}"
        if len(self.good) < len(self.points): s += ", with gaps where y is not finite"
        if samples:
            n = min(samples, len(self.points))
            some = [self.points[k * (len(self.points) - 1) // max(1, n - 1)] for k in range(n)]
            named = self.options.get("names")
            if named and len(named) == len(self.points): s += "\n" + ", ".join(f"{n}: {y:.4g}" for n, (_, y) in zip(named[:40], self.points))
            else: s += "\n(x, y): " + " ".join(f"({x:.4g}, {y:.4g})" for x, y in some)
        return s


class Stat:
    """stat(): a number in large type."""
    def __init__(self, data: bytes):
        d = json.loads(data.decode(errors="replace"))
        self.label, self.value = d["label"], d["value"]

    def text(self) -> str: return f"{self.label}: {self.value}"

    def bundle(self) -> dict:
        return {"text/html": f'<div style="opacity: 0.7">{html.escape(self.label)}</div><div style="font-size: 28px; font-weight: 600; line-height: 1.3">{html.escape(self.value)}</div>',
                "application/vnd.ftlc.stat+json": dict(label=self.label, value=self.value), "text/plain": self.text()}


class Slider:
    """slider(): the JupyterLab extension draws it and runs the cell again when it moves."""
    def __init__(self, data: bytes):
        self.data = json.loads(data.decode(errors="replace"))
        self.label = self.data["label"]

    def text(self) -> str: return f"{self.label} = {self.data['value']:g} (from {self.data['lo']:g} to {self.data['hi']:g})"

    def bundle(self) -> dict: return {"application/vnd.ftlc.slider+json": self.data, "text/plain": self.text()}


def against(name: str, label: str, some: list) -> Plot:
    """A number that a cell shows, for each value of an input: some is [(text, value, number)]."""
    options = json.dumps(dict(xlabel=name, title=label)).encode()
    p = Plot(f"{MIME};data;{len(some)};{len(options)}", options + array("d", [z for _, v, y in some for z in (v, y)]).tobytes())
    p.pick = [text for text, *_ in some]
    return p


class Family:
    """The same plot for many values of an input: some is [(text, value, Plot)]."""
    def __init__(self, name: str, some: list):
        self.name, self.some = name, some

    def text(self) -> str: return f"{len(self.some)} plots, {self.name} from {self.some[0][0]} to {self.some[-1][0]}"

    def bundle(self) -> dict:
        values = [v for _, v, _ in self.some]
        lo, wide = min(values), (max(values) - min(values)) or 1.0
        with_points = [(text, thin(p), ramp((v - lo) / wide)) for text, v, p in self.some if p.good]
        first = with_points[0][1] if with_points else self.some[0][2]
        whole = Plot(f"{MIME};{'data' if first.kind == 'bars' else first.kind};0", b"")
        whole.options, whole.points, whole.good, whole.count = {k: v for k, v in first.options.items() if k != "name"}, first.points, first.good, first.count
        whole.family = [(p, color) for _, p, color in with_points]
        svg = whole.svg()
        left, top, width, height, x0, x1, y0, y1 = whole.box
        # Which color is which value.
        a, b = html.escape(self.some[0][0]), html.escape(self.some[-1][0])
        x = WIDTH - RIGHT - 7 * len(b) - 6
        key = "".join(f'<path d="M{x - 90 + 9 * i} 11h9.5" stroke="{ramp(i / 9)}" stroke-width="4"/>' for i in range(10))
        name = html.escape(self.name if len(self.name) < 24 else self.name[:22] + "...")
        key += f'<text x="{x - 96}" y="15" text-anchor="end">{name} {a}</text><text x="{x + 6}" y="15">{b}</text>'
        curves = [dict(text=text, color=color, points=[[round(left + (x - x0) / (x1 - x0) * width, 1), round(top + (y1 - y) / (y1 - y0) * height, 1)] for x, y in p.good])
                  for text, p, color in with_points]
        return {"image/svg+xml": svg.replace("</svg>", key + "</svg>"), "application/vnd.ftlc.family+json": dict(name=self.name, curves=curves), "text/plain": self.text()}


def thin(p: Plot, most: int = 160) -> Plot:
    """With fewer points, for a picture of many curves."""
    if len(p.points) <= most: return p
    q = Plot(f"{MIME};{p.kind};0", b"")
    q.options, q.count = p.options, most
    q.points = [p.points[i * (len(p.points) - 1) // (most - 1)] for i in range(most)]
    keep = set(p.good) if len(p.good) < len(p.points) else None
    q.good = [z for z in q.points if keep is None or z in keep]
    return q if q.good else p
