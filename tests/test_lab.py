"""Dragging numbers in a real JupyterLab, in a headless Chrome. Skipped where one of them is missing."""
import base64, itertools, json, os, re, shutil, socket, subprocess, sys, time, urllib.request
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
    def __init__(self, url): self.ws, self.ids = websocket.create_connection(url, suppress_origin=True, timeout=30), itertools.count(1)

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
        x, y = self.find(cell, text)
        self.mouse("mouseMoved", x, y, held=False, keys=keys)
        self.mouse("mousePressed", x, y, keys=keys)
        for k in range(step, abs(pixels) + 1, step):
            self.mouse("mouseMoved", x + (k if pixels > 0 else -k), y, keys=keys)
            time.sleep(pause)
        return x + pixels, y

    def shot(self, path): Path(path).write_bytes(base64.b64decode(self.call("Page.captureScreenshot")["data"]))


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    d = tmp_path_factory.mktemp("lab")
    install(["--prefix", str(d)])
    cells = [PLOT, "std::vector<int> v{1};", "v.push_back(7); v", "v", "plot([](double x) { return x-3; });\n// 5.5\nstd::string s = \"6.5\";",
             "%%sql\nselect value from v where value > 2"]
    (d / "work").mkdir()
    (d / "work/a.ipynb").write_text(json.dumps(dict(nbformat=4, nbformat_minor=5, metadata=dict(kernelspec=dict(name="ftlc", display_name="C++23 (FTLC)", language="c++")),
        cells=[dict(cell_type="code", id=f"c{k}", source=c, metadata={}, outputs=[], execution_count=None) for k, c in enumerate(cells)])))
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    env = dict(os.environ, JUPYTER_PATH=str(d / "share/jupyter"), JUPYTER_CONFIG_DIR=str(d / "config"), JUPYTER_DATA_DIR=str(d / "data"), JUPYTERLAB_SETTINGS_DIR=str(d / "s"), JUPYTERLAB_WORKSPACES_DIR=str(d / "w"))
    log = open(d / "log", "w")
    # A server on this machine only, with a throwaway token.
    server = subprocess.Popen([sys.executable, "-m", "jupyterlab", "--no-browser", "--ip=127.0.0.1", f"--port={port}", "--IdentityProvider.token=test", f"--ServerApp.root_dir={d / 'work'}"],
                              env=env, stdout=log, stderr=log)
    chrome = subprocess.Popen([CHROME, "--headless=new", "--no-first-run", "--remote-debugging-port=0", f"--user-data-dir={d / 'chrome'}", "--window-size=1100,1500", "about:blank"], stdout=log, stderr=log)
    try:
        at = wait(lambda: (d / "chrome/DevToolsActivePort").read_text().split()[0])
        page = Page(wait(lambda: next(p for p in json.load(urllib.request.urlopen(f"http://127.0.0.1:{at}/json")) if p["type"] == "page"))["webSocketDebuggerUrl"])
        wait(lambda: urllib.request.urlopen(f"http://127.0.0.1:{port}/api?token=test"))
        page.call("Page.navigate", url=f"http://127.0.0.1:{port}/lab/tree/a.ipynb?token=test")
        wait(lambda: page.js("document.querySelectorAll('.jp-CodeCell .cm-content').length") == 6, 60)
        wait(lambda: page.js("document.querySelector('.ftlc-status') !== null"))
        page.js("[...document.querySelectorAll('.jp-Dialog button')].forEach(b => b.click())")
        wait(lambda: any(k["connections"] and k["execution_state"] == "idle" for k in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/kernels?token=test"))))
        wait(lambda: page.js("document.querySelector('.jp-Notebook-ExecutionIndicator')?.dataset.status") == "idle")
        for k in range(6): run(page, k)
        wait(lambda: page.js("document.querySelectorAll('.jp-CodeCell img').length") == 2)
        wait(lambda: page.output(3) == "[4]:\n[1, 7]" or page.output(3).endswith("[1, 7]"))
        yield page
    except TimeoutError:
        if "SHOT" in os.environ: page.shot(os.environ["SHOT"])
        raise
    finally:
        chrome.terminate(), server.terminate()
        chrome.wait(20), server.wait(20)


def run(page, cell):
    x, y = page.js(f"(b => [b.left + 8, b.y + 12])(document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.cm-content').getBoundingClientRect())")
    page.mouse("mousePressed", x, y), page.mouse("mouseReleased", x, y)
    before = page.js(f"document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.jp-InputPrompt').textContent")
    for kind in ("keyDown", "keyUp"): page.call("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, modifiers=2)
    wait(lambda: (now := page.js(f"document.querySelectorAll('.jp-CodeCell')[{cell}].querySelector('.jp-InputPrompt').textContent")) != before and "*" not in now)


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
