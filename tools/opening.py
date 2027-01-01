"""The opening of the demo and the picture of a link to GitHub: python tools/opening.py <folder of demo.py> <social.png>

Run it after demo.py and before music.py. A surface from a real JupyterLab turns beside the code that draws it, and fades into the first scene.
The first picture is what a post shows before anyone presses play, so the middle, where the play button is, holds no words. Needs Pillow, and what demo.py needs.
"""
import base64, json, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent.parent / "tests")]
from test_lab import CHROME, jupyterlab, run, wait

CODE = "surface([](double x, double y) {\n  return sin(2 * x) * cos(2 * y);\n})"
RATE, FADE, UNTIL = 30, 2.95, 3.43                            # pictures per second; from when to when it fades
COLORS = {"surface": "#8be0c8", "sin": "#8be0c8", "cos": "#8be0c8", "double": "#c792ea", "return": "#c792ea", "2": "#ffc46b"}


def turning(to: Path, count: int):
    """Turns the surface with the mouse and keeps a picture of each step, in full detail."""
    with tempfile.TemporaryDirectory() as d:
        settings = Path(d, "s/@jupyterlab/apputils-extension")
        settings.mkdir(parents=True)
        (settings / "themes.jupyterlab-settings").write_text('{"theme":"JupyterLab Dark"}')
        with jupyterlab(Path(d), [CODE], window=("--window-size=1300,900", "--force-device-scale-factor=3")) as page:
            run(page, 0)
            canvas = "document.querySelectorAll('.ftlc-pair canvas')[1]"
            wait(lambda: page.js(canvas + "?.offsetWidth > 0"))
            time.sleep(1)
            x, y = page.js(f"(b => [b.x + b.width / 2, b.y + b.height / 2])({canvas}.getBoundingClientRect())")
            page.mouse("mouseMoved", x, y, held=False)
            page.mouse("mousePressed", x, y)
            for k in range(count):
                page.mouse("mouseMoved", x - k * .55, y)
                time.sleep(.38)                               # full detail comes when nothing has moved for a moment
                (to / f"{k:03d}.png").write_bytes(base64.b64decode(page.js(canvas + ".toDataURL('image/png')").split(",")[1]))


def words(to: Path, w, h, left, top, title, tagline, mono, gap):
    """The background with the name, the tagline and the code."""
    import re
    code = re.sub(r"\w+", lambda m: f'<b style="color:{COLORS[m[0]]}">{m[0]}</b>' if m[0] in COLORS else m[0], CODE)
    page, shot = to / f"{w}.html", to / f"{w}.png"
    page.write_text(f"""<meta charset="utf-8"><style>b {{ font-weight: 500 }}</style>
<body style="margin:0;width:{w}px;height:{h}px;overflow:hidden;position:relative;background:radial-gradient({w * .7}px {h * .97}px at 74% 52%,#182541 0,#0d1017 72%);color:#fff;font-family:-apple-system,sans-serif">
<div style="position:absolute;left:{left}px;top:{top}px"><div style="font-size:{title}px;line-height:1;font-weight:700;letter-spacing:-.04em">ftlc-kernel</div>
<div style="font-size:{tagline}px;line-height:1.28;margin-top:{gap * .55}px;color:#c9d5ea">C++ notebooks that<br>answer in milliseconds</div>
<pre style="font:500 {mono}px/1.5 ui-monospace,Menlo,monospace;margin:{gap}px 0 0;color:#c9d5ea">{code}</pre></div></body>""")
    p = subprocess.Popen([CHROME, "--headless=new", "--hide-scrollbars", f"--user-data-dir={to}/profile{w}", f"--window-size={w},{h + 120}", f"--screenshot={shot}", page.as_uri()],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try: p.wait(15)
    except subprocess.TimeoutExpired: p.kill()                # some versions stay open after the picture
    return Image.open(shot).convert("RGBA").crop((0, 0, w, h))


def together(back, surface: Path, width, x, y):
    s, out = Image.open(surface).convert("RGBA"), back.copy()
    s = s.resize((width, round(width * s.height / s.width)), Image.LANCZOS)
    out.alpha_composite(s.crop((0, 0, min(width, back.width - x), s.height)), (x, y))
    return out.convert("RGB")


def main(folder: Path, social: Path):
    times, scenes = (json.loads((folder / f"{n}.json").read_text()) for n in ("times", "scenes"))
    pictures = [(folder / f"frames/{k:05d}.jpg").read_bytes() for k in range(len(times) - 1)]
    first = next(k for k, t in enumerate(times) if t >= scenes[1] + 1)      # the title card of demo.py is gone
    count, turns = int(times[first] * RATE) + 1, int(UNTIL * RATE) + 2
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        d = Path(d)
        turning(d, turns)
        together(words(d, 1280, 640, 60, 92, 96, 42, 28, 64), d / "010.png", 760, 548, 34).save(social, optimize=True)
        back = words(d, 1920, 1080, 104, 150, 138, 60, 35, 92)
        (d / "scene.jpg").write_bytes(pictures[first])
        scene = Image.open(d / "scene.jpg").convert("RGB").resize((1920, 1080), Image.LANCZOS)

        def one(k):
            picture, a = together(back, d / f"{min(k, turns - 1):03d}.png", 1160, 790, 104), min(1, max(0, (k / RATE - FADE) / (UNTIL - FADE)))
            Image.blend(picture, scene, a * a * (3 - 2 * a)).save(folder / f"frames/{k:05d}.jpg", quality=93)
        with ThreadPoolExecutor(6) as pool: list(pool.map(one, range(count)))
    for k, p in enumerate(pictures[first:]): (folder / f"frames/{count + k:05d}.jpg").write_bytes(p)
    (folder / "times.json").write_text(json.dumps([k / RATE for k in range(count)] + [max(count / RATE, t) if k == 0 else t for k, t in enumerate(times[first:])]))


if __name__ == "__main__": main(Path(sys.argv[1]), Path(sys.argv[2]))
