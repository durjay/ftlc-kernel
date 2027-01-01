"""surface() and animate() (see scene.hpp): what the JupyterLab extension draws, a still SVG for everything else, and words for agents."""
from __future__ import annotations
import base64, html, json, math, struct, zlib
from array import array
from .plot import FONT, INK, LINE, labels, ticks

RAMP = [(0x1d, 0x17, 0x52), (0x2b, 0x33, 0x90), (0x25, 0x63, 0xbd), (0x1f, 0x93, 0xc4), (0x3d, 0xbd, 0xb0), (0x93, 0xdb, 0xa0), (0xf1, 0xf3, 0xb0)]      # low to high, as in lab.js
# For a still picture, which cannot know the theme: readable on white and on black. lab.js has a set for each.
NAMED = ["#7a7a7a", "#9a9a9a", "#ffffff", "#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#8570e8", "#eb6263"]
SHAPES = {1: "circle", 2: "ring", 3: "rect", 4: "line", 5: "arrow", 6: "area", 7: "dots", 8: "text", 9: "trail", 10: "field"}

MOST = 12 << 20      # bytes of drawing in an animation


def shade(t: float) -> tuple:
    k = min(int(t * (len(RAMP) - 1)), len(RAMP) - 2)
    f = t * (len(RAMP) - 1) - k
    return tuple(round(a + (b - a) * f) for a, b in zip(RAMP[k], RAMP[k + 1]))


TABLE = [shade(i / 255) for i in range(256)]


def png(wide: int, high: int, rgba: bytes) -> str:
    def chunk(kind, data): return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + rgba[4 * wide * j:4 * wide * (j + 1)] for j in range(high))
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(data).decode()


class Surface:
    def __init__(self, mime: str, data: bytes):
        _, nx, ny, size = mime.split(";")
        self.nx, self.ny, size = int(nx), int(ny), int(size)
        self.options = json.loads(data[:size].decode(errors="replace"))
        flat = array("d", data[size:])
        self.at, self.z = list(flat[:4]), flat[4:]
        good = [v for v in self.z if math.isfinite(v)]
        self.lo, self.hi = (min(good), max(good)) if good else (0.0, 1.0)
        self.empty = not good

    def x(self, i): return self.at[0] + (self.at[1] - self.at[0]) * i / (self.nx - 1)
    def y(self, j): return self.at[2] + (self.at[3] - self.at[2]) * j / (self.ny - 1)

    def smaller(self, most: int = 121) -> tuple:
        """Every n-th value. A notebook file should stay small."""
        a, b = (n if n <= most else most for n in (self.nx, self.ny))
        if (a, b) == (self.nx, self.ny): return a, b, self.z
        return a, b, array("d", [self.z[(j * (self.ny - 1) // (b - 1)) * self.nx + i * (self.nx - 1) // (a - 1)] for j in range(b) for i in range(a)])

    def svg(self) -> str:
        nx, ny, z = self.smaller()
        left, top, size, scale = 52, 26, 300, 255 / ((self.hi - self.lo) or 1)
        pixels = b"".join(bytes((*TABLE[int((v - self.lo) * scale)], 255)) if math.isfinite(v) else b"\0\0\0\0" for j in reversed(range(ny)) for v in z[j * nx:(j + 1) * nx])
        esc, o = html.escape, self.options
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="460" height="360" viewBox="0 0 460 360" role="img" style="background:none" font-family="{FONT}" font-size="12" fill="{INK}"><title>{esc(self.text(0))}</title>',
               f'<image x="{left}" y="{top}" width="{size}" height="{size}" preserveAspectRatio="none" href="{png(nx, ny, pixels)}"/>']
        if o.get("title"): out.append(f'<text x="{left}" y="16" font-size="14" font-weight="600">{esc(o["title"])}</text>')
        for k, (a, b) in enumerate((self.at[:2], self.at[2:])):
            at = ticks(a, b, 5)
            for v, s in zip(at, labels(at)):
                p = (v - a) / (b - a) * size
                out.append(f'<text x="{left + p:.1f}" y="{top + size + 16}" text-anchor="middle">{s}</text>' if not k else f'<text x="{left - 6}" y="{top + size - p + 4:.1f}" text-anchor="end">{s}</text>')
        out += [f'<rect x="{left + size + 16}" y="{top + size - (i + 1) * size / 32:.1f}" width="12" height="{size / 32 + .6:.1f}" fill="rgb{TABLE[i * 255 // 31]}"/>' for i in range(32)]
        at = ticks(self.lo, self.hi, 5)
        out += [f'<text x="{left + size + 34}" y="{top + size - (v - self.lo) / ((self.hi - self.lo) or 1) * size + 4:.1f}">{s}</text>' for v, s in zip(at, labels(at))]
        return "".join(out) + "</svg>"

    def text(self, samples: int = 5) -> str:
        if self.empty: return "surface without a finite value"
        lo, hi = (self.z.index(v) for v in (self.lo, self.hi))
        s = (f"surface of {self.nx} x {self.ny} values: x from {self.at[0]:.4g} to {self.at[1]:.4g}, y from {self.at[2]:.4g} to {self.at[3]:.4g}, "
             f"lowest z {self.lo:.4g} at ({self.x(lo % self.nx):.4g}, {self.y(lo // self.nx):.4g}), highest z {self.hi:.4g} at ({self.x(hi % self.nx):.4g}, {self.y(hi // self.nx):.4g})")
        if samples:
            xs, ys = ([round(k * (n - 1) / (samples - 1)) for k in range(samples)] for n in (self.nx, self.ny))
            xs, ys = sorted(set(xs)), sorted(set(ys))
            s += "\nz by y (down) and x (across):\n" + "\n".join("  ".join(c.rjust(8) for c in row) for row in [["", *(f"{self.x(i):.3g}" for i in xs)], *([f"{self.y(j):.3g}", *(f"{self.z[j * self.nx + i]:.4g}" for i in xs)] for j in ys)])
        return s

    def bundle(self) -> dict:
        nx, ny, z = self.smaller()
        return {"image/svg+xml": self.svg(), "text/plain": self.text(),
                "application/vnd.ftlc.surface+json": dict(self.options, nx=nx, ny=ny, at=self.at, z=base64.b64encode(array("f", [v if abs(v) < 3e38 or v != v else math.inf for v in z]).tobytes()).decode())}


class Animation:
    def __init__(self, mime: str, data: bytes):
        _, n, planned, self.rate = [mime.split(";")[0], *map(int, mime.split(";")[1:])]
        self.view = struct.unpack_from("=4d", data)
        self.starts, self.words, self.planned = array("I", data[32:32 + 4 * n]), data[32 + 4 * n:], planned
        self.count, self.left_out = n, 1
        while len(self.words) > MOST and self.count > 2:                   # half of the pictures, so that the notebook file stays small
            ends = [*self.starts[1:], len(self.words) // 4]
            keep = [(a, b) for a, b in zip(self.starts, ends)][::2]
            self.words, at = b"".join(self.words[4 * a:4 * b] for a, b in keep), 0
            self.starts = array("I")
            for a, b in keep: self.starts.append(at); at += b - a
            self.count, self.planned, self.rate, self.left_out = len(keep), math.ceil(self.planned / 2), self.rate / 2, self.left_out * 2

    @property
    def high(self) -> int: return round(min(640, max(120, 640 * (self.view[3] - self.view[2]) / (self.view[1] - self.view[0]))))

    def shapes(self, k: int):
        """What picture k consists of: (name, words)."""
        end = self.starts[k + 1] * 4 if k + 1 < self.count else len(self.words)
        at = self.starts[k] * 4
        while at < end:
            op, n = struct.unpack_from("=II", self.words, at)
            yield op, self.words[at + 8:at + 8 + 4 * n]
            at += 8 + 4 * n

    @staticmethod
    def _color(w: bytes) -> tuple[str, float]:
        v = struct.unpack_from("=I", w)[0]
        return (NAMED[v & 0xffffff] if v >> 31 else f"#{v & 0xffffff:06x}"), (v >> 24 & 127) / 127

    def still(self, k: int) -> str:
        """Picture k as SVG, in units of 640 pixels across."""
        x0, x1, y0, y1 = self.view
        s, sy = 640 / (x1 - x0), self.high / (y1 - y0)
        X, Y = lambda x: round((x - x0) * s, 1), lambda y: round((y1 - y) * sy, 1)
        out = []
        for op, w in self.shapes(k):
            if op == 10:
                nx, ny = struct.unpack_from("=II", w)
                b, step = w[8:8 + nx * ny], max(1, math.ceil(max(nx, ny) / 100))
                xs, ys = range(0, nx, step), range(0, ny, step)
                pixels = b"".join(bytes((*TABLE[b[j * nx + i]], 255)) if b[j * nx + i] else b"\0\0\0\0" for j in reversed(ys) for i in xs)
                out.append(f'<image width="640" height="{self.high}" preserveAspectRatio="none" href="{png(len(xs), len(ys), pixels)}"/>')
                continue
            color, a = self._color(w)
            f = array("f", w[4:])
            see = f' opacity="{a:.2f}"' if a < 1 else ""
            if op == 1: out.append(f'<circle cx="{X(f[0])}" cy="{Y(f[1])}" r="{f[2] * s:.1f}" fill="{color}"{see}/>')
            elif op == 2: out.append(f'<circle cx="{X(f[0])}" cy="{Y(f[1])}" r="{f[2] * s:.1f}" fill="none" stroke="{color}" stroke-width="{f[3]:g}"{see}/>')
            elif op == 3: out.append(f'<rect x="{X(min(f[0], f[0] + f[2]))}" y="{Y(max(f[1], f[1] + f[3]))}" width="{abs(f[2]) * s:.1f}" height="{abs(f[3]) * sy:.1f}" fill="{color}"{see}/>')
            elif op in (4, 5, 6, 9):
                p = f[op != 6:]
                step = max(1, len(p) // 2 // 200) * 2
                d = " ".join(f"{X(p[i])},{Y(p[i + 1])}" for i in range(0, len(p) - 1, step))
                out.append(f'<polygon points="{d}" fill="{color}"{see}/>' if op == 6 else f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="{f[0]:g}" stroke-linecap="round" stroke-linejoin="round"{see}/>')
                if op == 5: out.append(f'<circle cx="{X(p[2])}" cy="{Y(p[3])}" r="{2 * f[0]:g}" fill="{color}"{see}/>')
            elif op == 7:
                q = array("H", w[8:])
                step = max(1, len(q) // 2 // 600) * 2
                out.append(f'<path d="{"".join(f"M{q[i] / 65535 * 640:.0f} {(1 - q[i + 1] / 65535) * self.high:.0f}h0" for i in range(0, len(q), step))}" stroke="{color}" stroke-width="{f[0]:g}" stroke-linecap="round"{see}/>')
            elif op == 8: out.append(f'<text x="{X(f[0])}" y="{Y(f[1])}" font-size="{f[2]:g}" fill="{color}"{see}>{html.escape(self._text(w))}</text>')
        return "".join(out)

    @staticmethod
    def _text(w: bytes) -> str: return w[20:20 + struct.unpack_from("=I", w, 16)[0]].decode(errors="replace")

    def some(self, n: int = 6) -> list[int]: return sorted({k * (self.count - 1) // (n - 1) for k in range(n)})

    def svg(self) -> str:
        """Six moments side by side."""
        wide, high, out = 210, round(210 * self.high / 640), []
        for i, k in enumerate(self.some()):
            x, y = i % 3 * (wide + 5), i // 3 * (high + 24)
            out.append(f'<svg x="{x}" y="{y}" width="{wide}" height="{high}" viewBox="0 0 640 {self.high}">{self.still(k)}</svg><rect x="{x + .5}" y="{y + .5}" width="{wide - 1}" height="{high - 1}" fill="none" stroke="{LINE}" stroke-opacity=".5"/>'
                       f'<text x="{x}" y="{y + high + 14}" font-size="11" fill="{INK}">{k / self.rate:.2f} s</text>')
        rows = (len(self.some()) + 2) // 3
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="{rows * (high + 24)}" viewBox="0 0 640 {rows * (high + 24)}" role="img" style="background:none" font-family="{FONT}">{"".join(out)}</svg>'

    def text(self) -> str:
        """What is where at a few moments."""
        def say(op, w):
            if op == 10: return "field {}x{}".format(*struct.unpack_from("=II", w))
            f = array("f", w[4:])
            at = lambda i: f"({f[i]:.3g}, {f[i + 1]:.3g})"
            if op == 8: return f'"{self._text(w)[:60]}" at {at(0)}'
            if op == 7: return f"{len(w) // 4 - 2} dots"
            if op in (1, 2): return f"{SHAPES[op]} at {at(0)} r {f[2]:.3g}"
            if op == 3: return f"rect at {at(0)} size {at(2)}"
            p = f[op != 6:]
            if len(p) < 2: return f"empty {SHAPES[op]}"
            return f"{SHAPES[op]} from ({p[0]:.3g}, {p[1]:.3g}) to ({p[-2]:.3g}, {p[-1]:.3g})" + (f", {len(p) // 2} points" if len(p) > 4 else "")
        out = [f"animation of {self.count / self.rate:.3g} s, {self.count} pictures, x from {self.view[0]:g} to {self.view[1]:g}, y from {self.view[2]:g} to {self.view[3]:g}"
               + (f"; one picture in {self.left_out} is kept, because all of them are too large" if self.left_out > 1 else "")
               + (f"; it stops there, {self.planned / self.rate:.3g} s were asked for" if self.count < self.planned else "")]
        for k in self.some(5):
            found = [say(*s) for s in self.shapes(k)] if len(self.words) < 1 << 26 else []
            out.append(f"  {k / self.rate:.2f} s: " + ("; ".join(found[:8]) + (f"; and {len(found) - 8} more" if len(found) > 8 else "") or "nothing"))
        return "\n".join(out)

    def bundle(self) -> dict:
        return {"image/svg+xml": self.svg(), "text/plain": self.text(),
                "application/vnd.ftlc.animation+json": dict(view=self.view, high=self.high, rate=self.rate, planned=self.planned, count=self.count, left_out=self.left_out, starts=base64.b64encode(self.starts.tobytes()).decode(),
                                                            data=base64.b64encode(zlib.compress(self.words, 1)).decode())}
