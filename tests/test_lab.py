"""Dragging numbers in a real JupyterLab, in a headless Chrome. Skipped where one of them is missing."""
import base64, contextlib, itertools, json, os, re, shutil, socket, subprocess, sys, time, urllib.request
from pathlib import Path
import pytest
from ftlc_kernel.__main__ import install

pytest.importorskip("jupyterlab")
websocket = pytest.importorskip("websocket")
CHROME = next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome"), shutil.which("chromium")) if c and os.path.exists(c)), None)
if not CHROME: pytest.skip("no Chrome", allow_module_level=True)

PLOT = "plot([](double x) { return sin(x * 3.0) * exp(-x / 3); })"


def wait(what, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if got := what(): return got
        except (OSError, StopIteration): pass
        time.sleep(0.05)
    raise TimeoutError


class Page:
    def __init__(self, url): self.address, self.ws, self.ids = url, websocket.create_connection(url, suppress_origin=True, timeout=30), itertools.count(1)

    def call(self, method, **params):
        n = next(self.ids)
        self.ws.send(json.dumps(dict(id=n, method=method, params=params)))
        while (m := json.loads(self.ws.recv())).get("id") != n: pass
        assert "error" not in m, m
        return m["result"]

    def js(self, code):
        r = self.call("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        assert "exceptionDetails" not in r, r
        return r["result"].get("value")

    def mouse(self, kind, x, y, held=True, keys=0):
        self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left" if held or kind != "mouseMoved" else "none", buttons=int(held and kind != "mouseReleased"),
                  clickCount=int(kind != "mouseMoved"), modifiers=keys)

    def find(self, cell, text):
        """The middle of some text of a cell, on the screen."""
        return self.js(f"""(() => {{
            const root = document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.cm-content');
            for (const w = document.createTreeWalker(root, 4); w.nextNode();) {{
                const at = w.currentNode.data.indexOf({json.dumps(text)});
                if (at < 0) continue;
                const r = document.createRange(); r.setStart(w.currentNode, at); r.setEnd(w.currentNode, at + {len(text)});
                const b = r.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2];
            }} }})()""")

    def source(self, cell): return self.js(f"[...document.querySelectorAll('.jp-CodeCell')[{cell}].querySelectorAll('.cm-line')].map(l => l.textContent).join('\\n')")
    def output(self, cell): return self.js(f"document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.jp-OutputArea').innerText").strip()
    def status(self): return self.js("(l => l && l.style.display === 'block' ? l.textContent : '')(document.querySelector('.ftlc-status'))")
    def picture(self, cell): return self.js(f"(i => i ? fetch(i.src).then(r => r.text()).catch(() => '') : '')(document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('img'))")

    def drag(self, cell, text, pixels, keys=0, step=4, pause=0.0):
        seen = []
        wait(lambda: seen.append(self.find(cell, text)) or len(seen) > 1 and seen[-1] and seen[-1] == seen[-2])        # until outputs above have their height
        x, y = seen[-1]
        self.mouse("mouseMoved", x, y, held=False, keys=keys)
        self.mouse("mousePressed", x, y, keys=keys)
        for k in range(step, abs(pixels) + 1, step):
            self.mouse("mouseMoved", x + (k if pixels > 0 else -k), y, keys=keys)
            time.sleep(pause)
        return x + pixels, y

    def shot(self, path): Path(path).write_bytes(base64.b64decode(self.call("Page.captureScreenshot")["data"]))


@contextlib.contextmanager
def jupyterlab(d, cells, metadata={}, window=("--window-size=1100,1500",)):
    install(["--prefix", str(d)])
    (d / "work").mkdir()
    (d / "work/a.ipynb").write_text(json.dumps(dict(nbformat=4, nbformat_minor=5, metadata=dict(kernelspec=dict(name="ftlc", display_name="C++23 (FTLC)", language="c++"), **metadata),
        cells=[dict(cell_type="code", id=f"c{k}", source=c, metadata={}, outputs=[], execution_count=None) for k, c in enumerate(cells)])))
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    env = dict(os.environ, JUPYTER_PATH=str(d / "share/jupyter"), JUPYTER_CONFIG_DIR=str(d / "config"), JUPYTER_DATA_DIR=str(d / "data"), JUPYTERLAB_SETTINGS_DIR=str(d / "s"), JUPYTERLAB_WORKSPACES_DIR=str(d / "w"))
    log = open(d / "log", "w")
    # A server on this machine only, with a throwaway token.
    server = subprocess.Popen([sys.executable, "-m", "jupyterlab", "--no-browser", "--ip=127.0.0.1", f"--port={port}", "--IdentityProvider.token=test", f"--ServerApp.root_dir={d / 'work'}"],
                              env=env, stdout=log, stderr=log)
    chrome = subprocess.Popen([CHROME, "--headless=new", "--no-first-run", "--remote-debugging-port=0", f"--user-data-dir={d / 'chrome'}", *window, "about:blank"], stdout=log, stderr=log)
    try:
        at = wait(lambda: (d / "chrome/DevToolsActivePort").read_text().split()[0])
        page = Page(wait(lambda: next(p for p in json.load(urllib.request.urlopen(f"http://127.0.0.1:{at}/json")) if p["type"] == "page"))["webSocketDebuggerUrl"])
        wait(lambda: urllib.request.urlopen(f"http://127.0.0.1:{port}/api?token=test"))
        page.call("Emulation.setEmulatedMedia", features=[dict(name="prefers-reduced-motion", value="no-preference")])       # animations rest where a system asks for that, as those of GitHub do
        page.call("Page.navigate", url=f"http://127.0.0.1:{port}/lab/tree/a.ipynb?token=test")
        wait(lambda: page.js("document.querySelectorAll('.jp-CodeCell .cm-content').length") == len(cells), 60)
        wait(lambda: page.js("document.querySelector('.ftlc-status') !== null"))
        page.js("[...document.querySelectorAll('.jp-Dialog button')].forEach(b => b.click())")
        wait(lambda: any(k["connections"] and k["execution_state"] == "idle" for k in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/kernels?token=test"))))
        wait(lambda: page.js("document.querySelector('.jp-Notebook-ExecutionIndicator')?.dataset.status") == "idle")
        yield page
    except TimeoutError:
        if "SHOT" in os.environ: page.shot(os.environ["SHOT"])
        raise
    finally:
        chrome.terminate(), server.terminate()
        chrome.wait(20), server.wait(20)


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    cells = [PLOT, "std::vector<int> v{1};", "v.push_back(7); v", "v", "plot([](double x) { return x-3; });\n// 5.5\nstd::string s = \"6.5\";",
             "%%sql\nselect value from v where value > 2"]
    with jupyterlab(tmp_path_factory.mktemp("lab"), cells) as page:
        for k in range(6): run(page, k)
        wait(lambda: page.js("document.querySelectorAll('.jp-CodeCell img').length") == 2)
        wait(lambda: page.output(3).endswith("[1, 7]"))
        yield page


def run(page, cell, done=True):
    x, y = page.js(f"(b => [b.left + 8, b.y + 12])(document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.cm-content').getBoundingClientRect())")
    page.mouse("mousePressed", x, y), page.mouse("mouseReleased", x, y)
    before = page.js(f"document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.jp-InputPrompt').textContent")
    for kind in ("keyDown", "keyUp"): page.call("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, modifiers=2)
    if done: wait(lambda: (now := page.js(f"document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.jp-InputPrompt').textContent")) != before and "*" not in now)


def test_drag_a_plot(lab):
    first = lab.picture(0)
    x, y = lab.drag(0, "3.0", 116, pause=0.03)
    assert lab.source(0) == PLOT.replace("3.0", "5.9")
    wait(lambda: re.fullmatch(r"compiled \+ ran \d+ ms · \d+ runs", lab.status()))
    during = wait(lambda: (p := lab.picture(0)) != first and p)
    assert ">before<" in during                              # the grey curve is the one from before the drag
    if "SHOT" in os.environ: lab.shot(os.environ["SHOT"])
    lab.mouse("mouseReleased", x, y)
    wait(lambda: lab.status() == "")
    wait(lambda: ">before<" in lab.picture(0))


def test_dragging_changes_nothing_until_let_go(lab):
    lab.drag(2, "7", 40)                                     # no plot: an ordinary selection
    lab.mouse("mouseReleased", 5, 5)
    assert lab.source(2) == "v.push_back(7); v"
    x, y = lab.drag(2, "7", 40, keys=1, pause=0.05)          # with Alt
    wait(lambda: lab.output(2).endswith("[1, 7, 17]"))
    lab.mouse("mouseReleased", x, y, keys=1)
    wait(lambda: lab.status() == "")
    run(lab, 3)
    wait(lambda: lab.output(3).endswith("[1, 7, 17]"))


def test_a_picture_is_not_dropped_into_code(lab):
    """The browser gives a dragged picture as a file, and the editor would put its SVG into the cell."""
    source = lab.source(3)
    at = "(b => [b.x + b.width / 2, b.y + Math.min(60, b.height / 2)])(document.querySelectorAll('.jp-CodeCell')[%d].querySelector('%s').getBoundingClientRect())"
    (x, y), (u, v) = lab.js(at % (4, ".jp-OutputArea img")), lab.js(at % (3, ".cm-content"))
    lab.mouse("mouseMoved", x, y, held=False), lab.mouse("mousePressed", x, y)
    for k in range(1, 11): lab.mouse("mouseMoved", x + (u - x) * k / 10, y + (v - y) * k / 10), time.sleep(0.03)
    lab.mouse("mouseReleased", u, v)
    time.sleep(0.5)
    assert lab.source(3) == source


def test_escape_and_click(lab):
    source, picture = lab.source(4), lab.picture(4)
    x, y = lab.drag(4, "3", -20, pause=0.03)
    assert "return x- -2;" in lab.source(4)
    lab.call("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
    lab.mouse("mouseReleased", x, y)
    wait(lambda: lab.source(4) == source and lab.picture(4) == picture)
    x, y = lab.find(4, "3")
    lab.mouse("mousePressed", x, y), lab.mouse("mouseReleased", x, y)
    assert lab.source(4) == source
    for text in ("5.5", "6.5"):                              # in a comment, in a string
        lab.drag(4, text, 40), lab.mouse("mouseReleased", 5, 5)
        assert lab.source(4) == source


def test_other_language(lab):
    wait(lambda: lab.js("[...document.querySelectorAll('.jp-CodeCell')[5].querySelectorAll('.cm-line span')].some(s => s.textContent === 'select')"))       # colored as SQL
    run(lab, 5)
    wait(lambda: "value" in lab.output(5) and "7" in lab.output(5))
    x, y = lab.drag(5, "2", 24, keys=1, pause=0.05)
    wait(lambda: "> 8" in lab.source(5) and ("0 rows" in lab.output(5) or "1 row" in lab.output(5) and "17" in lab.output(5)))
    if "SHOT2" in os.environ: lab.shot(os.environ["SHOT2"])
    lab.mouse("mouseReleased", x, y, keys=1)
    wait(lambda: lab.status() == "")


def key(page, name, code, **k):
    for kind in ("keyDown", "keyUp"): page.call("Input.dispatchKeyEvent", type=kind, key=name, code=name, windowsVirtualKeyCode=code, **k)


def write(page, cell, old, new):
    """Selects some text of a cell and types over it."""
    x, y = page.find(cell, old)
    page.mouse("mousePressed", x, y), page.mouse("mouseReleased", x, y)
    w = page.js(f"""(() => {{ const v = document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.cm-content'); const s = getSelection();
        for (const w = document.createTreeWalker(v, 4); w.nextNode();) {{ const at = w.currentNode.data.indexOf({json.dumps(old)}); if (at < 0) continue; s.setBaseAndExtent(w.currentNode, at, w.currentNode, at + {len(old)}); return true; }} }})()""")
    assert w
    time.sleep(0.05)
    page.call("Input.insertText", text=new)


def note(page, cell): return page.js(f"document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.ftlc-note')?.textContent ?? ''")


def test_live_notebook(tmp_path_factory):
    cells = ["int base = 5;", "int twice = base * 2; twice", "twice + 1", "std::vector<int> v{1};", "v.push_back(base); v",
             'auto monthly = slider("Each month", 0, 2000);\nstat("Total", monthly * 12);\nplot(vector{1, monthly, 3})', "monthly", "for (;;) base + 0;"]
    with jupyterlab(tmp_path_factory.mktemp("live"), cells) as page:
        live = "document.querySelector('.ftlc-live')"
        wait(lambda: page.js(live + "?.offsetWidth > 0"))
        for k in range(7): run(page, k)
        wait(lambda: page.output(6).endswith("0") and page.output(4).endswith("[1, 5]"))

        write(page, 0, "5", "6")                             # not live: nothing runs
        time.sleep(0.5)
        assert page.output(1).endswith("10")
        page.js(live + ".click()")
        assert page.js(live + ".getAttribute('aria-pressed')") == "true"
        write(page, 0, "6", "7")                             # the cells after it follow, but no cell twice
        wait(lambda: page.output(1).endswith("14") and page.output(2).endswith("15"))
        wait(lambda: "not kept: it changes 'v'" in note(page, 4) and page.output(4).endswith("[1, 5, 7]"))
        write(page, 3, "1", "9")                             # v is new, so the change is made again
        wait(lambda: page.output(4).endswith("[9, 7]"))
        assert "ran" in note(page, 4)

        write(page, 1, "base", "bas")        # half written: the old result stays
        wait(lambda: "bas" in note(page, 1))
        assert page.output(1).endswith("14") and page.output(2).endswith("15")
        write(page, 1, "bas", "base"), write(page, 1, "2", "3")
        wait(lambda: page.output(1).endswith("21") and page.output(2).endswith("22"))
        wait(lambda: page.js("document.querySelectorAll('.jp-Notebook .jp-mod-dirty').length") == 0)
        assert page.js("(c => c.querySelector('.jp-InputPrompt').textContent.replace(/\\W/g, '') === c.querySelector('.jp-OutputPrompt').textContent.replace(/\\W/g, ''))(document.querySelectorAll('.jp-CodeCell')[1])")
        run(page, 0)                                         # Shift+Enter: the others follow too
        wait(lambda: page.output(2).endswith("22"))

        box = "document.querySelector('.ftlc-slider input').getBoundingClientRect()"
        x, y, w = page.js(f"(b => [b.x, b.y + b.height / 2, b.width])({box})")
        page.mouse("mouseMoved", x + 8, y, held=False), page.mouse("mousePressed", x + 8, y)
        for k in range(20):
            page.mouse("mouseMoved", x + 8 + k * 8, y)
            time.sleep(0.02)
        wait(lambda: re.search(r"Total\n1\d{4}", page.output(5)))
        assert page.output(6).endswith("0")                  # a trial until it is let go
        page.mouse("mouseReleased", x + 160, y)
        value = wait(lambda: (v := page.output(6).split("\n")[-1]).isdigit() and v != "0" and v)
        assert f"Total\n{int(value) * 12}" in page.output(5) and 900 < int(value) < 1100
        run(page, 5)
        time.sleep(0.5)
        assert f"Total\n{int(value) * 12}" in page.output(5)

        x, y = page.js("(b => [b.x + b.width / 2, b.y + b.height / 2])(document.querySelector('.ftlc-plot img').getBoundingClientRect())")
        page.mouse("mouseMoved", x, y, held=False)
        assert page.js("document.querySelector('.ftlc-value').textContent") == f"x 1   y {int(value):,}"
        if "SHOT3" in os.environ: page.shot(os.environ["SHOT3"])

        write(page, 7, "0", "1")                           # never ends: stopped after a while, and the session goes on
        wait(lambda: note(page, 7) == "stopped after 5 s", 15)
        write(page, 0, "7", "8")
        wait(lambda: page.output(2).endswith("25"))


def test_ranges_and_results(tmp_path_factory):
    ball = ("double angle = 45;\ndouble vx = 30 * cos(angle / 57.3), vy = 30 * sin(angle / 57.3);\nvector<double> xs{0}, ys{2};\n"
            "while (ys.back() > 0) {\n  vy -= .098;\n  xs.push_back(xs.back() + vx / 100);\n  ys.push_back(ys.back() + vy / 100);\n}\nplot(xs, ys)")
    cells = [ball, 'auto monthly = slider("Each month", 0, 2000);\nstat("Total", "$" + group(monthly * 100.0));', "monthly", 'double x = 2.0; // \U0001f600\nstat("Square", x * x);', "angle"]
    with jupyterlab(tmp_path_factory.mktemp("ranges"), cells) as page:
        for k in range(5): run(page, k)
        wait(lambda: page.output(4).endswith("45") and page.output(2).endswith("0"))
        first = page.picture(0)

        def open_range():
            x, y = page.find(0, "45")
            page.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="right", buttons=2, clickCount=1)
            page.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="right", clickCount=1)
            return wait(lambda: (t := page.js("document.querySelector('.ftlc-range')?.innerText ?? ''")) and "33 runs" in t and t)
        assert "angle" in open_range() and page.js("document.querySelector('.ftlc-range input[name=hi]').value") == "90"
        assert page.js("document.querySelector('.lm-Menu')") is None
        b = page.js("(b => [b.x, b.y, b.width])(document.querySelector('.ftlc-pick img').getBoundingClientRect())")
        page.mouse("mouseMoved", b[0] + 240, b[1] + 100, held=False)
        shown = page.js("document.querySelector('.ftlc-pick .ftlc-value').textContent")
        assert re.fullmatch(r"angle = \d+", shown)
        off = page.js("(() => { const n = document.querySelector('.ftlc-pick'), p = n.querySelector('path'), q = p.getPointAtLength(0), m = p.getScreenCTM(); return m.a * q.x + m.e - n.querySelector('img').getBoundingClientRect().x - q.x; })()")
        assert abs(off) < 1                                  # the marked curve lies on its line
        if "SHOT4" in os.environ: page.shot(os.environ["SHOT4"])
        key(page, "Escape", 27)
        wait(lambda: page.picture(0) == first and page.js("document.querySelector('.ftlc-range')") is None)
        assert page.source(0) == ball

        open_range()
        page.mouse("mouseMoved", b[0] + 240, b[1] + 100, held=False)
        page.mouse("mousePressed", b[0] + 240, b[1] + 100), page.mouse("mouseReleased", b[0] + 240, b[1] + 100)
        value = shown.split()[-1]
        wait(lambda: page.source(0) == ball.replace("45", value))
        wait(lambda: page.picture(0).count("<path") < 20 and page.js("document.querySelector('.ftlc-range')") is None)
        run(page, 4)
        wait(lambda: page.output(4).endswith("\n" + value))

        def pull(k, pixels):
            x, y = page.js(f"(b => [b.x + b.width / 2, b.y + b.height / 2])(document.querySelectorAll('.ftlc-number-text')[{k}].getBoundingClientRect())")
            page.mouse("mouseMoved", x, y, held=False), page.mouse("mousePressed", x, y)
            for i in range(8, pixels + 1, 8):
                page.mouse("mouseMoved", x + i, y)
                time.sleep(0.02)
            return x + pixels, y
        page.js("(i => { i.value = 500; i.dispatchEvent(new Event('change')); })(document.querySelector('.ftlc-slider input'))")
        wait(lambda: "$50,000" in page.output(1))
        x, y = pull(0, 80)                                   # 200 pixels double it, so 80 add 40%
        assert "$70,000" in page.output(1)                   # the number follows the hand
        wait(lambda: "Each month = 700" in note(page, 1) and page.js("document.querySelector('.ftlc-slider input').value") == "700")
        if "SHOT5" in os.environ: page.shot(os.environ["SHOT5"])
        page.mouse("mouseReleased", x, y)
        run(page, 2)
        wait(lambda: page.output(2).endswith("700"))

        x, y = pull(1, 48)                                   # no slider: the number in the text changes, but only at the end
        wait(lambda: "x = 2.2" in note(page, 3))
        assert "x = 2.0" in page.source(3)
        key(page, "Escape", 27)
        page.mouse("mouseReleased", x, y)
        wait(lambda: page.output(3) == "Square\n4" and note(page, 3) == "")
        x, y = pull(1, 48)
        wait(lambda: "x = 2.2" in note(page, 3))
        page.mouse("mouseReleased", x, y)
        wait(lambda: re.search(r"double x = 2\.2\d+; // \U0001f600", page.source(3)))
        wait(lambda: page.output(3).startswith("Square\n4.9"))


def test_replay(tmp_path_factory):
    cells = ["int n = 27, steps = 0;\nwhile (n != 1) {\n  if (n % 2 == 0) n = n / 2;\n  else n = 3 * n + 1;\n  steps++;\n}", "int q = 1; int* p = nullptr; q = 2; *p = 3;", "%%py\ntext = ''\nfor c in 'abc':\n    text += c", "1 + 1"]
    with jupyterlab(tmp_path_factory.mktemp("replay"), cells) as page:
        press = "[...document.querySelectorAll('.ftlc-live')].find(b => b.textContent === 'Replay')"
        wait(lambda: page.js(press + "?.offsetWidth > 0"))

        def click(js):
            x, y = page.js(f"(b => [b.x + b.width / 2, b.y + b.height / 2])(({js}).getBoundingClientRect())")
            page.mouse("mousePressed", x, y), page.mouse("mouseReleased", x, y)

        def replay(k):
            x, y = page.js(f"(b => [b.x + b.width - 30, b.y + 8])(document.querySelectorAll('.jp-CodeCell')[{k}].querySelector('.cm-content').getBoundingClientRect())")
            page.mouse("mousePressed", x, y), page.mouse("mouseReleased", x, y)
            click(press)
        where = lambda: page.js("document.querySelector('.ftlc-replay output')?.textContent ?? ''")
        value = lambda name: page.js(f"(b => b.nextSibling.lastChild.textContent)([...document.querySelectorAll('.ftlc-vars button')].find(b => b.textContent === '{name}'))")
        tags = lambda: page.js("[...document.querySelectorAll('.ftlc-steps button')].filter(b => b.style.visibility !== 'hidden').map(b => b.textContent)")
        replay(0)
        wait(lambda: where() == "step 1 of 223 · line 1")
        assert tags() == ["n = 27  steps = 0"] and value("n") == "27"
        key(page, "ArrowRight", 39)
        assert where() == "step 2 of 223 · line 4" and value("n") == "82" and value("steps") == "0"
        click("document.querySelector('.ftlc-bar input[type=text]')")
        page.call("Input.insertText", text="n > 9000")
        key(page, "Enter", 13)
        assert value("n") == "9,232" and where().startswith("match 1 of 1")
        if "SHOT6" in os.environ: page.shot(os.environ["SHOT6"])
        click("[...document.querySelectorAll('.ftlc-vars button')].find(b => b.textContent === 'steps')")          # only its changes
        page.js("document.querySelector('.ftlc-vars input[type=range]').focus()")
        n = int(value("steps"))
        for _ in range(3): key(page, "ArrowRight", 39)
        assert int(value("steps")) == n + 3 and where().endswith("line 5")
        b = page.js("(b => [b.x, b.y, b.width])(document.querySelector('.ftlc-history').getBoundingClientRect())")
        page.mouse("mousePressed", b[0] + b[2] - .3, b[1] + 9), page.mouse("mouseReleased", b[0] + b[2] - .3, b[1] + 9)
        wait(lambda: where().startswith("step 223") and value("steps") == "111")
        write(page, 0, "27", "7")                            # the steps follow the text
        wait(lambda: "of 33" in where() and value("steps") == "16")
        replay(1)                                            # a crash: the last step before it
        wait(lambda: "SIGSEGV" in where() and value("q") == "2")
        assert page.js("document.querySelectorAll('.ftlc-replay').length") == 1
        replay(2)
        wait(lambda: "of 7" in where())
        key(page, "Escape", 27)
        wait(lambda: page.js("document.querySelectorAll('.ftlc-replay, .ftlc-steps').length") == 0)
        replay(3)
        wait(lambda: "no statement" in note(page, 3))
        assert page.output(0) == ""


def test_scenes(tmp_path_factory):
    cells = ["double ripple = 7;\nsurface([&](double x, double y) { double a = hypot(x - 1, y), b = hypot(x + 1, y); return cos(ripple * a) / (1 + a) + cos(ripple * b) / (1 + b); })",
             "double x = 4, y = 0, vx = 0, vy = 1.1;\nanimate(4, [&](Frame& f) {\n  for (int i = 0; i < 20; ++i) { double r = hypot(x, y), a = -8 / (r * r * r); vx += a * x * f.dt / 20; vy += a * y * f.dt / 20; x += vx * f.dt / 20; y += vy * f.dt / 20; }\n"
             "  f.circle(0, 0, .5, \"yellow\");\n  f.trail(x, y, \"blue\", 2);\n  f.circle(x, y, .2);\n  f.arrow(x, y, x + vx / 2, y + vy / 2, \"orange\");\n  f.text(-7.6, 3.8, \"t = \" + to_string(f.t).substr(0, 4));\n});"]
    with jupyterlab(tmp_path_factory.mktemp("scenes"), cells) as page:
        for k in range(2): run(page, k)
        scene = "document.querySelectorAll('.ftlc-scene')"
        wait(lambda: page.js(scene + ".length") == 2)
        read = lambda k: page.js(f"{scene}[{k}].querySelector('.ftlc-read').textContent")
        wait(lambda: read(0).startswith("z from -0.9995 to 1.053"))
        map_, solid = (page.js(f"(b => [b.x, b.y, b.width, b.height])({scene}[0].querySelectorAll('canvas')[{k}].getBoundingClientRect())") for k in range(2))
        scale = map_[2] / 370
        page.mouse("mouseMoved", map_[0] + (46 + 135) * scale, map_[1] + (8 + 135) * scale, held=False)          # the middle of the map
        assert re.match(r"x 0   y 0   z 0\.75", read(0))
        if "SHOT7" in os.environ: time.sleep(1); page.shot(os.environ["SHOT7"])
        page.mouse("mouseMoved", solid[0] + solid[2] / 2, solid[1] + solid[3] / 2, held=False)
        assert re.match(r"x -?[\d.]+   y -?[\d.]+   z", read(0))
        ink = lambda n: page.js(f"(c => [...c.getContext('2d').getImageData(0, 0, c.width, c.height).data].reduce((h, v) => (h * 31 + v) | 0, 7))(document.querySelectorAll('.ftlc-scene canvas')[{n}])")
        page.mouse("mouseMoved", 5, 5, held=False)
        time.sleep(0.1)
        before = ink(1)
        page.mouse("mousePressed", solid[0] + 200, solid[1] + 150)
        for i in range(5): page.mouse("mouseMoved", solid[0] + 200 + 12 * i, solid[1] + 150)
        page.mouse("mouseReleased", solid[0] + 248, solid[1] + 150)
        wait(lambda: ink(1) != before)

        clock = lambda: float((page.js(f"{scene}[1]?.querySelector('output').textContent") or "-1").split()[0])      # -1: not drawn yet
        a = wait(clock)
        wait(lambda: clock() != a)                           # it plays by itself
        page.js(f"{scene}[1].querySelector('canvas').focus()")
        key(page, " ", 32)
        a = clock()
        time.sleep(0.2)
        assert clock() == a
        page.js(f"(i => {{ i.value = 60; i.dispatchEvent(new Event('input')); }})({scene}[1].querySelector('input'))")
        assert clock() == 2.0
        key(page, "ArrowRight", 39)
        assert clock() == 2.03
        picture = ink(2)
        x, y = page.drag(1, "1.1", 40, pause=0.03)           # another start: the same moment of another animation
        wait(lambda: clock() == 2.03 and ink(2) != picture)
        if "SHOT8" in os.environ: page.shot(os.environ["SHOT8"])
        page.mouse("mouseReleased", x, y)
        wait(lambda: page.status() == "" and page.js(scene + ".length") == 2 and clock() == 2.03)


def test_libraries_and_input(tmp_path_factory):
    cells = ['%use ./mine@2\n#include "half.h"\ndouble w = 3.0;\nplot([&](double x) { return half(x * w); }, 0, 1)', 'string who; cout << "name? "; cin >> who; "hi " + who']
    d = tmp_path_factory.mktemp("libraries")
    with jupyterlab(d, cells) as page:
        (d / "work/mine@2").mkdir()
        (d / "work/mine@2/half.h").write_text("double half(double);\n")
        (d / "work/mine@2/half.cpp").write_text("double half(double x) { return x / 2; }\n")
        run(page, 0)
        wait(lambda: page.picture(0))
        before = page.picture(0)
        at = page.drag(0, "3.0", 40)
        wait(lambda: page.picture(0) != before)
        page.mouse("mouseReleased", *at)
        wait(lambda: page.status() == "")
        page.mouse("mouseReleased", *page.drag(0, "2", 40))   # the version is no number to drag
        assert "%use ./mine@2" in page.source(0)
        run(page, 1, done=False)
        wait(lambda: page.js("document.activeElement.matches('.jp-Stdin-input')"))
        page.call("Input.insertText", text="Ada")
        for kind in ("keyDown", "keyUp"): page.call("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r" if kind == "keyDown" else "")
        wait(lambda: "hi Ada" in page.output(1))


def test_an_agent_suggests_a_cell(tmp_path_factory):
    pytest.importorskip("mcp")
    import anyio
    from mcp import Client, StdioServerParameters
    d = tmp_path_factory.mktemp("agent")
    with jupyterlab(d, ["int n = 4;", "n"]) as page:
        run(page, 0)

        async def go():
            async with Client(StdioServerParameters(command=sys.executable, args=["-m", "ftlc_kernel", "mcp", "--notebook"], env=dict(os.environ, JUPYTER_RUNTIME_DIR=str(d / "data/runtime")))) as c:
                async def call(tool, **args):
                    r = await c.call_tool(tool, args)
                    return r.content[0].text
                return [await call("notebooks"), await call("run", code="n = 5; n"), await call("add_cell", code="n * 2", note="Twice as many")]
        name, tried, added = anyio.run(go)
        assert name.endswith("a.ipynb") and "value:\n5" in tried and "has not run" in added, added
        wait(lambda: page.js("document.querySelectorAll('.jp-CodeCell').length") == 3)
        assert page.source(1) == "// Twice as many\nn * 2" and page.output(1) == "" and page.source(2) == "n"
        run(page, 1)
        wait(lambda: page.output(1).endswith("8"))           # not 10: the try is undone


def test_a_saved_page_is_alive(tmp_path):
    """Without a kernel or a server: what `ftlc-kernel html` writes, in the browser."""
    from ftlc_kernel.engine import Session
    s, out = Session(flags=["-O0"]), []
    for code in ("plot(vector{1, 4, 2})", "surface([](double x, double y) { return x * y; })", "animate(4, [](Frame& f) { f.circle(f.t, 0, .2); })", 'stat("</script><img src=x onerror=document.title=1>", slider("N", 0, 9, 3));'):
        assert s.execute(code, on_rich=out.append).status == "ok"
    s.close()
    cell = dict(cell_type="code", id="a", metadata={}, execution_count=1, source="", outputs=[dict(output_type="display_data", metadata={}, data=x.bundle()) for x in out])
    from ftlc_kernel.export import page as made
    (tmp_path / "a.html").write_text(made(json.dumps(dict(nbformat=4, nbformat_minor=5, metadata={}, cells=[cell])), title="Mine"))
    chrome = subprocess.Popen([CHROME, "--headless=new", "--no-first-run", "--remote-debugging-port=0", f"--user-data-dir={tmp_path / 'chrome'}", "--window-size=1100,1800", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        at = wait(lambda: (tmp_path / "chrome/DevToolsActivePort").read_text().split()[0])
        page = Page(wait(lambda: next(p for p in json.load(urllib.request.urlopen(f"http://127.0.0.1:{at}/json")) if p["type"] == "page"))["webSocketDebuggerUrl"])
        page.call("Emulation.setEmulatedMedia", features=[dict(name="prefers-reduced-motion", value="no-preference")])
        page.call("Page.navigate", url=f"file://{tmp_path}/a.html")
        wait(lambda: page.js("document.querySelectorAll('.ftlc-saved > :is(.ftlc-plot, .ftlc-scene, .ftlc-slider, .ftlc-stat)').length") == 5, 20)
        clock = lambda: page.js("document.querySelector('.ftlc-scene .ftlc-bar output').textContent")
        now = clock()
        wait(lambda: clock() != now)                         # it plays
        x, y, w, h = page.js("(b => [b.x, b.y, b.width, b.height])(document.querySelector('.ftlc-plot img').getBoundingClientRect())")
        page.mouse("mouseMoved", x + w / 2, y + h / 2, held=False)
        wait(lambda: "4" in page.js("document.querySelector('.ftlc-plot .ftlc-value').textContent"))
        assert page.js("document.querySelector('.ftlc-slider input').disabled") and page.js("document.title") == "Mine"
    finally:
        chrome.terminate()
        chrome.wait(20)
