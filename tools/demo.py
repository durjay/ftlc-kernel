"""Records the demo of the README from a real JupyterLab: python tools/demo.py <folder>

Nothing is sped up or staged: a headless Chrome is driven with real mouse and key events, and each frame keeps its time. Captions,
title cards and the mouse pointer are drawn on top (a headless browser shows none), and menus, side bars and cell numbers are hidden. Needs what tests/test_lab.py needs.
Leaves frames and their times in <folder>; tools/music.py makes the sound, tools/encode.swift demo.mp4, tools/gif.py the picture of the README.
"""
import base64, contextlib, json, math, os, sys, tempfile, threading, time
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent.parent / "tests")]
import websocket
from test_lab import jupyterlab, key, run, wait

W, H, SCALE = 1120, 630, 12 / 7          # 1920 x 1080
CELLS = [
    "double omega = 3.0;\nplot([&](double x) { return sin(omega * x) * exp(-x / 4); }, 0, 10)",
    "double ripple = 7;\nsurface([&](double x, double y) {\n  double a = hypot(x - 1, y), b = hypot(x + 1, y);\n  return cos(ripple * a) / (1 + a) + cos(ripple * b) / (1 + b);\n})",
    "double x = 3, y = 0, vx = 0, vy = 1.2;\nanimate(6, [&](Frame& f) {\n  f.view(-7, 7, -3.1, 3.1);\n  double r = hypot(x, y), pull = -8 / (r * r * r) * f.dt;\n  vx += pull * x, vy += pull * y, x += vx * f.dt, y += vy * f.dt;\n"
    "  f.trail(x, y, \"blue\", 2);\n  f.circle(0, 0, .5, \"yellow\"), f.circle(x, y, .2);\n});",
    "struct Ride { string city; double km; };\nvector<Ride> rides;\nfor (int i = 0; i < 1'000'000; ++i)\n  rides.push_back({i % 3 ? \"Oslo\" : \"Rome\", i % 100 / 10.0});",
    "%%sql\nselect city, count(*) as rides, avg(km) as mean\nfrom rides group by city",
    "int* p = nullptr;\n*p = 42;",
    "rides.size()      // still there",
    "int n = 27, steps = 0;\nwhile (n != 1) {\n  n = n % 2 ? 3 * n + 1 : n / 2;\n  ++steps;\n}\nsteps",
    "\n#include <nlohmann/json.hpp>\nauto week = nlohmann::json::parse(R\"({\n  \"day\": [\"Mon\", \"Tue\", \"Wed\", \"Thu\", \"Fri\"],\n  \"km\": [3, 4.5, 2, 6.5, 8]\n})\");\n"
    "bars(week[\"day\"].get<vector<string>>(), week[\"km\"].get<vector<double>>())",
]
STYLE = """
#jp-top-panel, #jp-menu-panel, .jp-SideBar, #jp-left-stack, #jp-right-stack, #jp-bottom-panel, #jp-main-statusbar, .lm-DockPanel-tabBar, .jp-Notebook-footer,
.jp-cell-toolbar, .jp-Toolbar-kernelName, .jp-DebuggerBugButton, .lm-SplitPanel-handle, .Toastify { display: none !important }
.jp-InputPrompt, .jp-OutputPrompt { visibility: hidden }
#main, #jp-main-content-panel, #jp-main-vsplit-panel, #jp-main-split-panel, #jp-main-dock-panel, .jp-NotebookPanel { left: 0 !important; top: 0 !important; width: 100% !important; height: 100% !important; border: 0 !important }
.jp-Notebook .jp-Cell.demo-off { display: none !important }
#demo-caption { position: fixed; left: 0; right: 0; bottom: 0; height: 74px; z-index: 99998; background: #10151f; color: #fff; display: flex; align-items: center; gap: 18px; padding: 0 40px;
  font: 600 25px -apple-system, "Segoe UI", sans-serif; letter-spacing: -.2px }
#demo-caption small { font-size: 17px; font-weight: 400; color: #a9b6cc; margin-left: auto; letter-spacing: 0 }
#demo-card { position: fixed; inset: 0; z-index: 99999; background: #10151f; color: #fff; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 22px;
  font: 400 27px -apple-system, "Segoe UI", sans-serif; text-align: center; transition: opacity .35s }
#demo-card h1 { font-size: 66px; font-weight: 700; letter-spacing: -2px; margin: 0 } #demo-card p { margin: 0; color: #c3cee0 } #demo-card code { font: 24px ui-monospace, Menlo, monospace; color: #ffc46b }
#demo-mouse { position: fixed; z-index: 99997; left: 0; top: 0; width: 26px; height: 26px; pointer-events: none; transform: translate(600px, 420px) }
"""
MOUSE = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M4 2v17l4.6-4.2 3 6.7 3-1.3-3-6.6H18z" fill="#111" stroke="#fff" stroke-width="1.5"/></svg>'


class Recorder(threading.Thread):
    """Takes frames through a connection of its own, so that the script can wait for answers on the other."""
    def __init__(self, url, folder):
        super().__init__(daemon=True)
        self.ws, self.folder, self.times, self.on = websocket.create_connection(url, suppress_origin=True, timeout=1), folder, [], True

    def run(self):
        self.ws.send(json.dumps(dict(id=1, method="Page.startScreencast", params=dict(format="jpeg", quality=95, maxWidth=1920, maxHeight=1080))))
        while self.on:
            try: m = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException: continue
            if m.get("method") != "Page.screencastFrame": continue
            p = m["params"]
            self.ws.send(json.dumps(dict(id=2, method="Page.screencastFrameAck", params=dict(sessionId=p["sessionId"]))))
            (self.folder / f"{len(self.times):05}.jpg").write_bytes(base64.b64decode(p["data"]))
            self.times.append(p["metadata"]["timestamp"])


class Demo:
    def __init__(self, page):
        self.page, self.at, self.scenes = page, (600, 420), []
        move = page.mouse

        def mouse(kind, x, y, held=True, keys=0):             # the drawn pointer goes where the real events are
            page.js(f"document.getElementById('demo-mouse').style.transform = 'translate({x - 4}px, {y - 2}px)'")
            self.at = x, y
            move(kind, x, y, held, keys)
        page.mouse = mouse

    def go(self, x, y, seconds=.6):
        a, b = self.at
        n = max(1, int(seconds * 40))
        for k in range(1, n + 1):
            s = .5 - math.cos(math.pi * k / n) / 2
            self.page.mouse("mouseMoved", a + (x - a) * s, b + (y - b) * s, held=False)
            time.sleep(seconds / n / 2)

    def pull(self, steps, pause=.025):
        """With the button held, along (dx, dy) steps."""
        for dx, dy in steps:
            self.page.mouse("mouseMoved", self.at[0] + dx, self.at[1] + dy)
            time.sleep(pause)

    def press(self): self.page.mouse("mousePressed", *self.at)
    def release(self): self.page.mouse("mouseReleased", *self.at)
    def middle(self, js): return self.page.js(f"(b => [b.x + b.width / 2, b.y + b.height / 2])(({js}).getBoundingClientRect())")

    def click(self, js):
        self.go(*self.middle(js))
        self.press(), self.release()

    def scene(self, cells, caption, note=""):
        self.page.js(f"""(() => {{
            document.querySelectorAll('.jp-Notebook .jp-Cell').forEach((c, i) => c.classList.toggle('demo-off', !{json.dumps(list(cells))}.includes(i)));
            document.getElementById('demo-caption').innerHTML = {json.dumps(caption + (f'<small>{note}</small>' if note else ''))}; }})()""")
        self.scenes.append(time.time())
        time.sleep(.5)

    def card(self, html, seconds):
        self.scenes.append(time.time())
        self.page.js(f"(c => {{ c.innerHTML = {json.dumps(html)}; c.style.display = 'flex'; c.style.opacity = 1; }})(document.getElementById('demo-card'))")
        time.sleep(seconds)

    def uncover(self):
        self.page.js("document.getElementById('demo-card').style.opacity = 0")
        time.sleep(.4)
        self.page.js("document.getElementById('demo-card').style.display = 'none'")


def play(d: Demo):
    page = d.page
    d.card("<h1>ftlc-kernel</h1><p>C++ notebooks that answer in milliseconds.</p>", 2.6)
    d.scene([0], "Drag a number. The curve follows.", "each step is a freshly compiled C++ program")
    d.uncover()
    run(page, 0)
    time.sleep(.5)
    d.go(*page.find(0, "3.0"))
    d.press()
    d.pull([(3, 0)] * 55 + [(0, 0)] * 12 + [(-3, 0)] * 65, .03)
    time.sleep(.5)
    d.release()
    time.sleep(.7)

    d.scene([8], "A library in one line", "json, Eigen, fmt and 12 more are known to work")
    x, y = page.js("(b => [b.x + 12, b.y + 12])(document.querySelectorAll('.jp-CodeCell')[8].querySelector('.cm-line').getBoundingClientRect())")
    d.go(x, y, .4)
    d.press(), d.release()
    d.go(x + 560, y + 40, .4)                                 # out of the way of what is typed
    for c in "%use json":
        page.call("Input.insertText", text=c)
        time.sleep(.09)
    time.sleep(.4)
    for kind in ("keyDown", "keyUp"): page.call("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, modifiers=2)
    wait(lambda: page.picture(8))                             # it was really downloaded: the cache is empty
    time.sleep(2.2)

    d.scene([1], "Surfaces you can turn", "from a lambda, or from your data")
    run(page, 1)
    solid = "document.querySelectorAll('.jp-CodeCell')[1].querySelectorAll('.ftlc-scene canvas')[1]"
    wait(lambda: page.js(solid + "?.offsetWidth > 0"))
    d.go(*d.middle(solid))
    d.press()
    d.pull([(3, .5 * math.sin(k / 8)) for k in range(45)])
    d.release()
    time.sleep(.5)

    d.scene([2], "Animations in a few lines", "pause, go back, change a number")
    run(page, 2)
    wait(lambda: page.js("document.querySelectorAll('.jp-CodeCell')[2].querySelector('.ftlc-scene canvas')?.offsetWidth > 0"))
    time.sleep(1.8)
    d.go(*page.find(2, "1.2"))
    d.press()
    d.pull([(2, 0)] * 6, .15)
    d.release()
    time.sleep(2.2)

    d.scene([3, 4], "SQL over a million C++ structs", "the vector is not copied into a database")
    run(page, 3)
    time.sleep(.6)
    run(page, 4)
    d.go(d.at[0] + 560, d.at[1] + 20, .3)
    wait(lambda: "Rome" in page.output(4))
    time.sleep(2.6)

    d.scene([5, 6], "A crash does not end the session", "memory is back to before the cell")
    run(page, 5)
    time.sleep(1.8)
    run(page, 6)
    wait(lambda: "1000000" in page.output(6).replace(",", "").replace("'", ""))
    time.sleep(1.8)

    d.scene([7], "Replay a run, step by step", "forwards, backwards, or to where n &gt; 9000")
    x, y = page.js("(b => [b.x + b.width - 60, b.y + 12])(document.querySelectorAll('.jp-CodeCell')[7].querySelector('.cm-content').getBoundingClientRect())")
    d.go(x, y, .4)
    d.press(), d.release()
    d.click("[...document.querySelectorAll('.ftlc-live')].find(b => b.textContent === 'Replay')")
    where = lambda: page.js("document.querySelector('.ftlc-replay output')?.textContent ?? ''")
    wait(lambda: where().startswith("step 1 of"))
    time.sleep(.5)
    for _ in range(14):
        key(page, "ArrowRight", 39)
        time.sleep(.11)
    d.click("document.querySelector('.ftlc-bar input[type=text]')")
    for c in "n > 9000":
        page.call("Input.insertText", text=c)
        time.sleep(.06)
    key(page, "Enter", 13)
    time.sleep(2)

    d.card("<h1>ftlc-kernel</h1><p>C++ &nbsp;·&nbsp; SQL &nbsp;·&nbsp; Python &nbsp;·&nbsp; JavaScript &nbsp;·&nbsp; Lua &nbsp;·&nbsp; Rust &nbsp;·&nbsp; Swift &nbsp;·&nbsp; Go &nbsp;·&nbsp; and more</p>"
           "<p>For people in Jupyter. For agents over MCP.</p><code>github.com/durjay/ftlc-kernel</code>", 3.5)


@contextlib.contextmanager
def empty_cache(home: Path):
    from ftlc_kernel.engine import build_runner
    os.environ["XDG_CACHE_HOME"] = str(home / "cache")
    build_runner()
    yield


def dark(home: Path) -> Path:
    settings = home / "s/@jupyterlab/apputils-extension/themes.jupyterlab-settings"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"theme": "JupyterLab Dark"}')
    return home


def main(folder: Path):
    frames = folder / "frames"
    frames.mkdir(parents=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t, empty_cache(Path(t)), jupyterlab(dark(Path(t)), CELLS, window=(f"--window-size={W},{H}", f"--force-device-scale-factor={SCALE}", "--hide-scrollbars")) as page:
        page.call("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=0, mobile=False)
        files = page.js("(b => b && [b.x + b.width / 2, b.y + b.height / 2])(document.querySelector('.jp-SideBar.jp-mod-left .lm-mod-current')?.getBoundingClientRect())")
        if files: page.mouse("mousePressed", *files), page.mouse("mouseReleased", *files)         # closes the file browser
        page.js(f"""(() => {{ const s = document.createElement('style'); s.textContent = {json.dumps(STYLE)}; document.head.append(s);
            for (const id of ['mouse', 'caption', 'card']) {{ const e = document.createElement('div'); e.id = 'demo-' + id; document.body.append(e); }}
            document.getElementById('demo-mouse').innerHTML = {json.dumps(MOUSE)}; document.documentElement.style.setProperty('--jp-code-font-size', '15px');
            document.documentElement.style.setProperty('--jp-content-font-size1', '15px'); dispatchEvent(new Event('resize')); }})()""")
        demo = Demo(page)
        time.sleep(1)
        rec = Recorder(page.address, frames)
        rec.start()
        time.sleep(.3)
        try: play(demo)
        finally:
            page.shot(folder / "last.png")
            rec.on, ended = False, time.time()
            rec.join(5)
    (folder / "times.json").write_text(json.dumps([t - rec.times[0] for t in rec.times] + [ended - rec.times[0]]))
    (folder / "scenes.json").write_text(json.dumps([t - rec.times[0] for t in demo.scenes]))          # the music changes with them
    print(len(rec.times), "frames,", round(rec.times[-1] - rec.times[0], 1), "s")


if __name__ == "__main__": main(Path(sys.argv[1]))
