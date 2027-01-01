"""The MCP server through a real client: in memory, and as a process."""
import base64, os, signal, subprocess, sys, time
import pytest
pytest.importorskip("mcp")
import anyio
from mcp import Client, StdioServerParameters
from ftlc_kernel.mcp_server import LIMIT, build


def with_client(test, target=None, **kw):
    async def go():
        async with Client(target or build(), **kw) as c: return await test(c)
    return anyio.run(go)


async def run(c, code, error=False, **kw):
    r = await c.call_tool("run", dict(code=code, **kw))
    text = r.content[0].text
    assert bool(r.is_error) == error, text
    return text


def children(pid):
    return subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()


def test_tools_and_state():
    async def t(c):
        tools = {x.name: x for x in (await c.list_tools()).tools}
        assert set(tools) == {"run", "variables", "reset", "try_values", "find_value", "replay"} and tools["variables"].annotations.read_only_hint
        assert tools["run"].input_schema["required"] == ["code"] and "self" not in tools["run"].input_schema["properties"]
        assert "defined: v" in await run(c, "std::vector<int> v{1, 2};")
        text = await run(c, 'v.push_back(3); std::cout << "hi"; v')
        assert text.startswith("status: ok (") and "value:\n[1, 2, 3]" in text and "stdout:\nhi" in text
        assert (await c.call_tool("variables", {})).content[0].text == "v = [1, 2, 3]"
        await c.call_tool("reset", {})
        assert (await c.call_tool("variables", {})).content[0].text == "no variables"
    with_client(t)


def test_input_and_libraries(tmp_path):
    (tmp_path / "t.hpp").write_text("inline int t(int x) { return 3 * x; }\n")
    async def go(c):
        assert "value:\n7" in await run(c, "int a, b; cin >> a >> b; a + b", input="3 4")
        assert "value:\n12" in await run(c, f'%use {tmp_path}/t.hpp\n#include "t.hpp"\nt(4)')
    with_client(go)


def test_many_values():
    async def t(c):
        await run(c, "double k = 2;")
        async def call(tool, **kw):
            r = await c.call_tool(tool, kw)
            return r.is_error, r.content[0].text
        bad, text = await call("try_values", code="double x = 3; k * x", name="x", low=0, high=4, count=3)
        assert not bad and text.split("\n") == ["x | value", "0 | 0", "2 | 4", "4 | 8"]
        assert "x = 3.5 gives 7" in (await call("find_value", code="double x = 3.0; k * x", target=7))[1]
        assert "no value that was tried" in (await call("find_value", code="double x = 3.0; x * x", target=-7, name="x"))[1]
        bad, text = await call("replay", code="int n = 3; while (n > 0) n--;")
        assert not bad and text.startswith("4 steps") and "2. line 1: n = 2" in text
        code = "int r = int(chrono::steady_clock::now().time_since_epoch().count() % 1000000007); r += k;"
        _, one = await call("replay", code=code, first=-1)
        assert one == (await call("replay", code=code, first=-1))[1] and "after step 2: r = " in one           # the same run
        await run(c, "k = 2;")
        assert one != (await call("replay", code=code, first=-1))[1]
        bad, text = await call("replay", code=code, find="q")
        assert bad and "These change: r" in text
        bad, text = await call("try_values", code="double x = 3; k * x", name="y", low=0, high=4)
        assert bad and "it does for: x" in text
        assert "k = 2" == (await c.call_tool("variables", {})).content[0].text
    with_client(t)


def test_errors():
    async def t(c):
        await run(c, "std::vector<int> v{1};")
        text = await run(c, "int a = 1;\nv.push_bak(a);", error=True)
        assert "status: compile_error" in text and "line 2:3: error" in text and "suggested fix (not applied):\nint a = 1;\nv.push_back(a);" in text
        assert "std::runtime_error: no" in await run(c, 'v.push_back(2); throw std::runtime_error("no");', error=True)
        assert "SIGSEGV" in await run(c, "v.clear(); *(volatile int*)8 = 1;", error=True)
        assert "[1, 2]" in await run(c, "v")
    with_client(t)


def test_images_and_long_output():
    async def t(c):
        r = await c.call_tool("run", dict(code='jup::display("image/png", "\\x89PNG"); jup::svg("<svg/>");'))
        assert [x.type for x in r.content] == ["text", "image"] and base64.b64decode(r.content[1].data) == b"\x89PNG" and "<svg/>" in r.content[0].text
        text = await run(c, 'std::cout << "first"; for (int i = 0; i < 300000; ++i) std::cout << "0123456789"; std::cout << "last";')
        assert "first" in text and text.endswith("last") and "characters left out" in text and len(text) < LIMIT + 500
    with_client(t)


def test_plot_in_words():
    async def t(c):
        text = await run(c, "plot([](double x) { return x * x; }, 0, 3)")
        assert "highest y 9 at x = 3" in text and "<svg" not in text and len(text) < 600
    with_client(t)


def test_other_languages():
    pytest.importorskip("quickjs")

    async def t(c):
        await run(c, "struct P { std::string s; double x; }; std::vector<P> ps{{\"a\", 1.5}, {\"b\", 2}};")
        text = await run(c, "%%sql best\nselect s, x * 2 as y from ps order by x desc")
        assert "b  4.0" in text and "(2 rows)" in text and "defined: best_row, best" in text
        assert "value:\n7" in await run(c, "%%js\nbest[0].y + best[1].y")
        await run(c, "%%js\nvar n = 1")
        assert "Timeout" in await run(c, "%%js\nn = 2; for (;;);", error=True, timeout_seconds=0.5)
        assert "value:\n1" in await run(c, "%%js\nn")
    with_client(t)


def test_timeout_rolls_back():
    async def t(c):
        await run(c, "int n = 1;")
        a = time.monotonic()
        text = await run(c, "n = 2; for (volatile int i = 0;;) i = i + 1;", error=True, timeout_seconds=0.5)
        assert "Timeout: stopped after 0.5 s" in text and time.monotonic() - a < 5
        assert "value:\n1" in await run(c, "n")
    with_client(t)


def test_cancel_stops_the_cell():
    async def t(c):
        await run(c, "int n = 1;")
        with anyio.move_on_after(0.5): await run(c, "n = 2; for (volatile int i = 0;;) i = i + 1;")
        with anyio.fail_after(5): assert "value:\n1" in await run(c, "n")
    with_client(t)


def test_calls_at_once_take_turns():
    async def t(c):
        await run(c, "int n = 0;")
        async with anyio.create_task_group() as tg:
            for _ in range(5): tg.start_soon(run, c, "++n;")
        assert "value:\n5" in await run(c, "n")
    with_client(t)


def test_without_a_compiler(monkeypatch):
    monkeypatch.setenv("FTLC", "/nowhere/ftlc")

    async def t(c):
        text = await run(c, "1", error=True)
        assert "/nowhere/ftlc" in text and "needs FTLC" in text and "TaskGroup" not in text
    with_client(t)


ARGS = ["-m", "ftlc_kernel", "mcp"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_as_a_process(mode):
    async def t(c):
        assert "stdout:\nout" in await run(c, 'std::cout << "out\\n"; std::fflush(stdout);')
        assert "value:\n7" in await run(c, "3 + 4")
    with_client(t, StdioServerParameters(command=sys.executable, args=ARGS, env=dict(os.environ)), mode=mode)


@pytest.mark.parametrize("how", ["close", "term", "kill"])
def test_nothing_is_left_running(how, tmp_path):
    """The client goes away in the middle of an endless cell."""
    import json
    p = subprocess.Popen([sys.executable, *ARGS], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def send(**m): p.stdin.write(json.dumps(dict(jsonrpc="2.0", **m)) + "\n"); p.stdin.flush()
    send(id=1, method="initialize", params=dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="t", version="1")))
    assert json.loads(p.stdout.readline())["id"] == 1
    send(method="notifications/initialized")
    pids = tmp_path / "pid"
    send(id=2, method="tools/call", params=dict(name="run", arguments=dict(code=f'#include <fstream>\n#include <unistd.h>\nstd::ofstream("{pids}") << getpid() << std::endl; for (volatile int i = 0;;) i = i + 1;')))
    end = time.monotonic() + 60
    while not (pids.exists() and pids.read_text().endswith("\n")): assert time.monotonic() < end; time.sleep(.05)
    cell = int(pids.read_text())
    os.kill(cell, 0)
    p.stdin.close() if how == "close" else p.send_signal(signal.SIGTERM if how == "term" else signal.SIGKILL)
    p.wait(timeout=30)
    end = time.monotonic() + 5           # after a hard kill, the runner looks once a second
    with pytest.raises(ProcessLookupError):
        while time.monotonic() < end: os.kill(cell, 0); time.sleep(.05)


@pytest.mark.skipif(sys.platform != "darwin", reason="the profile is for macOS")
def test_sandbox_profile(tmp_path):
    from pathlib import Path
    from ftlc_kernel.engine import build_runner
    root, home = Path(__file__).parent.parent, Path.home()
    build_runner()
    ftlc = Path(os.environ.get("FTLC") or home / ".ftlc/bin/ftlc")
    if home / ".ftlc" not in ftlc.parents: pytest.skip("the profile lets ftlc be read in ~/.ftlc only")
    where = dict(HOME=home, VENV=sys.prefix, SRC=root, PYTHON=sys.base_prefix)
    args = [x for k, v in where.items() for x in ("-D", f"{k}={v}")] + ["-f", str(root / "docs/sandbox.sb"), sys.executable, *ARGS]

    async def t(c):
        assert "value:\n[1, 2]" in await run(c, "#include <fstream>\n#include <cstdlib>\nstd::vector<int> v{1, 2}; v")
        for place in (home, home / ".cache/ftlc-kernel", root):
            assert "value:\nfalse" in await run(c, f'bool(std::ofstream("{place}/ftlc-sandbox-test") << 1 << std::flush)')
        assert "value:\n0" not in await run(c, f'std::system("ls {home} > /dev/null 2>&1")')
        assert "value:\n0" not in await run(c, 'std::system("curl -s -m 5 http://1.1.1.1 > /dev/null 2>&1")')
        assert "SIGSEGV" in await run(c, "v.clear(); *(volatile int*)8 = 1;", error=True)
        assert "[1, 2]" in await run(c, "v")
    with_client(t, StdioServerParameters(command="sandbox-exec", args=args, env=dict(os.environ)))
