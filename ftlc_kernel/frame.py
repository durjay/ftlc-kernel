"""surface() and animate() for cells in Python, JavaScript and Lua. A Frame here writes what the one of scene.hpp writes."""
from __future__ import annotations
import json, math, re, struct
from array import array

NAMES = ["ink", "muted", "paper", "blue", "orange", "aqua", "yellow", "magenta", "green", "violet", "red"]
ALSO = dict(gray="muted", grey="muted", purple="violet", pink="magenta", cyan="aqua", teal="aqua", gold="yellow", white="#ffffff", black="#000000")      # as in scene.hpp
SHAPES = ("view", "circle", "ring", "rect", "line", "arrow", "path", "area", "dots", "text", "trail", "field")
MOST = 32 << 20


def color(c) -> int:
    m = re.fullmatch(r"(#[0-9a-fA-F]{6}|[a-z]+)(?:\s+(\d+(?:\.\d+)?)%)?", c) if isinstance(c, str) else None
    if m and m[1] in ALSO: return color(ALSO[m[1]] + c[m.end(1):])
    if not m or m[1][0] != "#" and m[1] not in NAMES: raise ValueError(f"no color {c!r}; there are {', '.join(NAMES)} and #rrggbb, and 'blue 50%' is half transparent")
    opacity = round(127 * min(1, float(m[2]) / 100)) if m[2] else 127
    return opacity << 24 | (int(m[1][1:], 16) if m[1][0] == "#" else 1 << 31 | NAMES.index(m[1]))


def hue(h: float, light: float = 0.6) -> str:
    """All colors of the rainbow, from 0 to 1 and around again."""
    def f(k): k = (k + h % 1 * 12) % 12; return light - 0.85 * min(light, 1 - light) * max(-1, min(k - 3, 9 - k, 1))
    return "#%02x%02x%02x" % tuple(min(255, max(0, int(f(k) * 255 + .5))) for k in (0, 8, 4))


def pairs(points) -> list:
    """The numbers of points: pairs, complex numbers, or objects with x and y."""
    out = []
    for p in points:
        if isinstance(p, complex): out += (p.real, p.imag)
        elif isinstance(p, dict): out += (p["x"], p["y"])
        elif hasattr(p, "x") and hasattr(p, "y"): out += (p.x, p.y)
        else: out += (p[0], p[1])
    return out


class Frame:
    """One picture of an animation, see docs/design.md."""
    def __init__(self, dt: float):
        self.t, self.dt, self.number = 0.0, dt, 0
        self.x0, self.x1, self.y0, self.y1 = -8.0, 8.0, -4.5, 4.5
        self._out, self._trails, self._trail = bytearray(), [], 0

    def _begin(self, number: int, t: float): self.number, self.t, self._trail = number, t, 0

    def _put(self, op: int, c, numbers, more: bytes = b""):
        body = b"" if c is None else struct.pack("=I", color(c))
        self._out += struct.pack("=II", op, (len(body) + 4 * len(numbers) + len(more)) // 4) + body + array("f", map(float, numbers)).tobytes() + more

    def view(self, x0, x1, y0, y1):
        """What the picture shows. Set it first; its shape follows."""
        if not (x1 > x0 and y1 > y0): raise ValueError("view(x0, x1, y0, y1): x1 must be more than x0, and y1 more than y0")
        self.x0, self.x1, self.y0, self.y1 = map(float, (x0, x1, y0, y1))

    def circle(self, x, y, r, color="blue"): self._put(1, color, (x, y, r))
    def ring(self, x, y, r, color="blue", width=2): self._put(2, color, (x, y, r, width))
    def rect(self, x, y, wide, high, color="blue"): self._put(3, color, (x, y, wide, high))
    def line(self, xa, ya, xb, yb, color="ink", width=2): self._put(4, color, (width, xa, ya, xb, yb))
    def arrow(self, xa, ya, xb, yb, color="ink", width=2): self._put(5, color, (width, xa, ya, xb, yb))
    def path(self, points, color="blue", width=2): self._put(4, color, [width, *pairs(points)])
    def area(self, points, color="blue"): self._put(6, color, pairs(points))

    def dots(self, points, color="blue", size=2):
        """Many dots of one size, in pixels."""
        p, out = pairs(points), array("H")
        sx, sy = 65535 / (self.x1 - self.x0), 65535 / (self.y1 - self.y0)
        for i in range(0, len(p), 2):
            x, y = (p[i] - self.x0) * sx, (p[i + 1] - self.y0) * sy
            if 0 <= x <= 65535 and 0 <= y <= 65535: out.append(int(x)); out.append(int(y))
        self._put(7, color, (size,), out.tobytes())

    def text(self, x, y, text, color="ink", size=16):
        s = str(text).encode()
        self._put(8, color, (x, y, size), struct.pack("=I", len(s)) + s + b"\0" * (-len(s) % 4))

    def trail(self, x, y, color="blue", seconds=1, width=2):
        """Where something was in the last seconds, fading out. Call it once in each picture for each thing."""
        if self._trail == len(self._trails): self._trails.append([])
        past = self._trails[self._trail]
        self._trail += 1
        past.append((x, y))
        del past[:-int(max(2, seconds / self.dt + 1))]
        self._put(9, color, [width, *pairs(past)])

    def field(self, columns, rows, value, lo=0, hi=1):
        """Values as colors over the whole view: value(column, row), or a list of them row by row. Row 0 is at the bottom."""
        if not (columns >= 1 and rows >= 1 and columns * rows <= 1_000_000): raise ValueError("field: from 1 to 1,000,000 values")
        columns, rows = int(columns), int(rows)
        values = [value(i, j) for j in range(rows) for i in range(columns)] if callable(value) else list(value)
        if len(values) != columns * rows: raise ValueError(f"field: {columns} x {rows} needs {columns * rows} values, not {len(values)}")
        def level(v):
            if v is None or v != v: return 0
            v = (v - lo) / (hi - lo)
            return 255 if v >= 1 else 1 + int(v * 254) if v > 0 else 1
        b = bytes(map(level, values))
        self._put(10, None, (), struct.pack("=II", columns, rows) + b + b"\0" * (-len(b) % 4))


def animate(send, seconds, draw, rate=30):
    """Calls draw(frame) for each picture and sends them all, also those before an error."""
    if not 0 < seconds <= 600 or not 1 <= rate <= 120: raise ValueError("animate: from 0 to 600 seconds, at 1 to 120 pictures a second")
    rate = int(rate)
    f, starts, planned, view = Frame(1 / rate), array("I"), max(1, round(seconds * rate)), None
    try:
        for k in range(planned):
            at = len(f._out)
            if at > MOST: break
            f._begin(k, k / rate)
            try: draw(f)
            except BaseException: del f._out[at:]; raise
            view = view or (f.x0, f.x1, f.y0, f.y1)
            starts.append(at // 4)
    finally:
        if starts: send("display", f"application/x-jup-animation;{len(starts)};{planned};{rate}", struct.pack("=4d", *view) + starts.tobytes() + bytes(f._out))


def surface(send, z, x0=-3, x1=3, y0=None, y1=None, **options):
    """z = f(x, y), or rows of numbers."""
    if unknown := set(options) - {"title", "xlabel", "ylabel", "zlabel"}: raise TypeError(f"surface: no option {', '.join(sorted(unknown))}; there are title, xlabel, ylabel and zlabel")
    if callable(z):
        y0, y1, n = x0 if y0 is None else y0, x1 if y1 is None else y1, 121
        def at(x, y):
            try: return float(z(x, y))
            except (ZeroDivisionError, ValueError, OverflowError): return math.nan
        flat, nx, ny = [at(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * j / (n - 1)) for j in range(n) for i in range(n)], n, n
    else:
        rows = [[math.nan if v is None else float(v) for v in r] for r in z]
        nx, ny = len(rows[0]) if rows else 0, len(rows)
        if any(len(r) != nx for r in rows): raise ValueError("surface: the rows have different lengths")
        if nx < 2 or ny < 2: raise ValueError("surface: there must be at least 2 rows of 2 numbers")
        if nx * ny > 4_000_000: raise ValueError("surface: more than 4,000,000 numbers; take a part, or every n-th")
        flat, x0, x1, y0, y1 = [v for r in rows for v in r], 0, nx - 1, 0, ny - 1
    head = json.dumps({k: str(v) for k, v in options.items()}).encode()
    send("display", f"application/x-jup-surface;{nx};{ny};{len(head)}", head + array("d", [x0, x1, y0, y1, *flat]).tobytes())


def replay(commands):
    """A draw function from what JavaScript or Lua wanted to draw: for each picture a list of [shape, argument, ...]."""
    def draw(f):
        for name, *a in commands[f.number]:
            if name not in SHAPES: raise ValueError(f"a frame has no '{name}'")
            getattr(f, name)(*a)
    return draw
