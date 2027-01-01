"""An agent in an open notebook: a real kernel, and the MCP server beside it."""
import contextvars, json, os, platform, subprocess, sys, time
import pytest
pytest.importorskip("mcp")
import anyio
from jupyter_client import KernelManager
from jupyter_client.kernelspec import KernelSpec
from mcp import Client
from ftlc_kernel import attach
from ftlc_kernel.mcp_server import build_guest


@pytest.fixture(scope="module")
def place(tmp_path_factory):
    """Jupyter's runtime folder, so that notebooks open on this machine are not touched."""
    d = tmp_path_factory.mktemp("runtime")
    before = os.environ.get("JUPYTER_RUNTIME_DIR")
    os.environ["JUPYTER_RUNTIME_DIR"] = str(d)
    yield d
    os.environ.pop("JUPYTER_RUNTIME_DIR") if before is None else os.environ.update(JUPYTER_RUNTIME_DIR=before)


def kernel(name):
    km = KernelManager()
    km._kernel_spec = KernelSpec(argv=[sys.executable, "-m", "ftlc_kernel", "kernel", "-f", "{connection_file}"], language="c++", interrupt_mode="signal")
    km.start_kernel(env=dict(os.environ, JPY_SESSION_NAME=name))
    c = km.client()
    c.start_channels(), c.wait_for_ready(timeout=60)
    c.km = km
    return c


@pytest.fixture(scope="module")
def page(place):
    c = kernel("/home/me/Ball.ipynb")
    yield c
    c.stop_channels(), c.km.shutdown_kernel()
    assert not list(place.glob("ftlc-*.json"))                        # its note is gone


def value(page, code):
    out = []
    r = page.execute_interactive(code, timeout=60, output_hook=lambda m: out.append(m["content"].get("data", {}).get("text/plain")))["content"]
    assert r["status"] == "ok", r
    return [x for x in out if x]


def agent(test, wanted=""):
    async def go():
        async with Client(build_guest(wanted)) as c:
            async def call(tool, **args):
                r = await c.call_tool(tool, args)
                return bool(r.is_error), r.content[0].text
            return await test(call)
    return anyio.run(go)


def test_sees_and_tries_but_changes_nothing(page, place):
    value(page, "struct P { int a; };\nvector<int> v{1, 2}; double k = 2;")
    note = next(place.glob("ftlc-*.json"))
    assert note.stat().st_mode & 0o777 == 0o600 and "key" not in json.loads(note.read_text())
    before = page.execute_interactive("k", timeout=60, output_hook=lambda m: None)["content"]["execution_count"]

    async def t(call):
        assert await call("notebooks") == (False, "/home/me/Ball.ipynb")
        assert "v = [1, 2]" in (await call("variables"))[1]
        assert "struct P { int a; };" in (await call("cells"))[1]
        bad, text = await call("run", code="v.push_back(3); k = 9; int mine = 1; cout << \"hi\"; v")
        assert not bad and "value:\n[1, 2, 3]" in text and "stdout:\nhi" in text
        bad, text = await call("run", code="v.push_bak(1);")
        assert bad and "compile_error" in text and "v.push_back(1);" in text
        assert (await call("run", code="v.clear(); *(volatile int*)8 = 1;"))[0]
        assert (await call("try_values", code="double x = 3; k * x", name="x", low=0, high=4, count=3))[1].split("\n") == ["x | value", "0 | 0", "2 | 4", "4 | 8"]
        assert "x = 3.5 gives 7" in (await call("find_value", code="double x = 3.0; k * x", target=7))[1]
        assert "after step 2: " in (await call("replay", code="v[0] = 5; k += 1;", first=-1))[1]
        bad, text = await call("try_values", code="double x = 3; k * x", name="y", low=0, high=4)
        assert bad and "it does for: x" in text
    agent(t)
    assert value(page, "v") == ["[1, 2]"] and value(page, "k") == ["2"]
    assert "mine" not in page.execute_interactive("%vars", timeout=60, output_hook=lambda m: None)["content"]
    assert page.execute_interactive("k", timeout=60, output_hook=lambda m: None)["content"]["execution_count"] == before + 4


def test_an_endless_try_frees_the_notebook(page):
    async def t(call):
        bad, text = await call("run", code="k = 3; for (volatile int i = 0;;) i = i + 1;", timeout_seconds=1)
        assert bad and "Timeout: stopped after 1 s" in text
    agent(t)
    assert value(page, "k") == ["2"]


def test_a_suggested_cell(page):
    """The page hears that there is one and takes it, once. Without a page, the agent is told."""
    async def t(call):
        def reads():                                     # as a page does; in a context of its own, as jupyter_client keeps one event loop for each
            while "application/vnd.ftlc.cell+json" not in page.get_iopub_msg(timeout=30)["content"].get("data", {}): pass
            page.execute_interactive('%ftlc {"take": true}\n', timeout=60, output_hook=got.append)
        got = []
        async with anyio.create_task_group() as tg:
            tg.start_soon(anyio.to_thread.run_sync, lambda: contextvars.Context().run(reads))
            bad, text = await call("add_cell", code="%%sql\nselect 1", note="One row\nonly")
            assert not bad and "has not run" in text, text
        cells = [m["content"]["data"]["application/vnd.ftlc.reply+json"]["cells"] for m in got if "application/vnd.ftlc.reply+json" in m["content"].get("data", {})]
        assert cells == [["%%sql\n-- One row\n-- only\nselect 1"]]
        bad, text = await call("add_cell", code="1 + 1")
        assert bad and "no open page took the cell" in text
    agent(t)
    assert "1 + 1" not in str(page.execute_interactive('%ftlc {"take": true}\n', timeout=60, output_hook=lambda m: None))


def test_which_notebook(page, place):
    old = dict(pid=999999, host=platform.node(), connection="/gone", notebook="old", folder="/", used=0)
    (place / "ftlc-999999.json").write_text(json.dumps(old))
    (place / "ftlc-999998.json").write_text(json.dumps(dict(old, host="another-machine", notebook="elsewhere")))
    other = kernel("/home/me/Other.ipynb")
    try:
        value(other, "int here = 7;")

        async def t(call):
            bad, text = await call("variables")
            assert bad and "more than one notebook is open" in text and "Other.ipynb" in text and "old" not in text and "elsewhere" not in text
            assert await call("notebooks", use="other") == (False, "working in /home/me/Other.ipynb")
            assert (await call("variables"))[1] == "here = 7"
            other.km.shutdown_kernel(now=True)
            bad, text = await call("variables")
            assert bad and "no open notebook 'other'" in text and "Ball.ipynb" in text
        agent(t)
        agent(lambda call: call("variables"), "ball")
    finally: other.stop_channels()
    assert not (place / "ftlc-999999.json").exists() and (place / "ftlc-999998.json").exists()
    (place / "ftlc-999998.json").unlink()


@pytest.mark.parametrize("how", ["close", "term"])
def test_the_process_ends(page, how):
    """After it has talked to a notebook. The notebook goes on."""
    p = subprocess.Popen([sys.executable, "-m", "ftlc_kernel", "mcp", "--notebook", "ball"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def send(**m): p.stdin.write(json.dumps(dict(jsonrpc="2.0", **m)) + "\n"); p.stdin.flush()
    send(id=1, method="initialize", params=dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="t", version="1")))
    assert json.loads(p.stdout.readline())["id"] == 1
    send(method="notifications/initialized")
    send(id=2, method="tools/call", params=dict(name="variables", arguments={}))
    assert "k = 2" in p.stdout.readline()
    p.stdin.close() if how == "close" else p.terminate()
    p.wait(timeout=10)
    assert value(page, "k") == ["2"]


def test_busy(page):
    """While a cell of the person runs, the agent waits, and a question nobody waits for any more is not answered late."""
    id = page.execute("this_thread::sleep_for(chrono::seconds(2)); k", store_history=True)
    async def t(call): return await call("variables")
    bad, text = agent(t)
    assert not bad and "k = 2" in text
    assert attach.Desk("").answer(None, dict(tool="variables", before=time.time() - 1)) == dict(text="too late", error=True)
