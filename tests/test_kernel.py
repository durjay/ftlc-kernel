"""The kernel through a real Jupyter client."""
import json, os, shutil, time
from pathlib import Path
import pytest
import ftlc_kernel
from jupyter_client.manager import KernelManager
from jupyter_client.kernelspec import KernelSpec
import sys


@pytest.fixture(scope="module")
def kc():
    km = KernelManager()
    km._kernel_spec = KernelSpec(argv=[sys.executable, "-m", "ftlc_kernel", "kernel", "-f", "{connection_file}"], language="c++", interrupt_mode="signal")
    km.start_kernel()
    c = km.client(); c.start_channels(); c.wait_for_ready(timeout=30); c.km = km
    yield c
    c.stop_channels(); km.shutdown_kernel(now=True)


def run(kc, code):
    msgs = []
    reply = kc.execute_interactive(code, allow_stdin=False, timeout=20, output_hook=msgs.append)["content"]
    return reply, [(m["msg_type"], m["content"]) for m in msgs]


def test_execute(kc):
    r, m = run(kc, 'std::vector<int> v{1, 2}; std::cout << "hi\\n"; jup::svg("<svg/>"); v')
    kinds = {k: c for k, c in m}
    assert r["status"] == "ok" and r["ftlc"]["defined"] == ["v"]
    got = kc.complete("int n = v.pus", reply=True, timeout=10)["content"]
    assert got["matches"] == ["push_back"] and (got["cursor_start"], got["cursor_end"]) == (10, 13)
    assert kc.complete("std::v", reply=True, timeout=10)["content"]["matches"] == []
    assert kinds["stream"]["text"] == "hi\n" and kinds["display_data"]["data"] == {"image/svg+xml": "<svg/>"}
    assert kinds["execute_result"]["data"]["text/plain"] == "[1, 2]"


def test_language_keeps_its_name(kc):
    """VS Code runs a cell only if the kernel has the language the notebook was saved with. So with another name, such as cpp, no older notebook would run there."""
    spec = json.loads((Path(ftlc_kernel.__file__).parent / "kernelspec/kernel.json").read_text())
    assert spec["language"] == kc.kernel_info(reply=True, timeout=10)["content"]["language_info"]["name"] == "c++"


def test_plot(kc):
    data = dict(run(kc, "plot([](double x) { return x * x; }, 0, 3)")[1])["display_data"]["data"]
    assert data["image/svg+xml"].startswith("<svg") and "highest y 9 at x = 3" in data["text/plain"]


def test_sql(kc):
    r, m = run(kc, "%%sql\nselect value * 2 as twice from v where value > 1")
    data = dict(m)["display_data"]["data"]
    assert r["status"] == "ok" and ">twice</th>" in data["text/html"] and "(1 row)" in data["text/plain"]
    r, m = run(kc, "%%sql\nselect nope")
    assert r["ename"] == "SQLError" and "nope" in "".join(r["traceback"])
    assert kc._recv_reply(kc.is_complete("%%lua\nif x then"), timeout=10)["content"]["status"] == "complete"


def test_error_is_structured(kc):
    r, m = run(kc, "v.push_bak(3);")
    assert r["status"] == "error" and r["ename"] == "CompileError"
    assert r["ftlc"]["fixed_code"] == "v.push_back(3);" and r["ftlc"]["diagnostics"][0]["line"] == 1


def test_interrupt(kc):
    kc.execute("v.push_back(9); for (volatile int i = 0;;) i = i + 1;")
    time.sleep(2); kc.km.interrupt_kernel()
    while (m := kc.get_shell_msg(timeout=20))["content"].get("status") != "error": pass
    assert m["content"]["ename"] == "Interrupted"
    while (got := run(kc, "v"))[0]["status"] == "aborted": pass          # Jupyter cancels what comes in the moment after an error
    assert dict(got[1])["execute_result"]["data"]["text/plain"] == "[1, 2]"


def test_input(kc):
    def go(code, answer):
        return kc.execute_interactive(code, allow_stdin=True, timeout=20, output_hook=got.append, stdin_hook=answer)["content"]
    got, left = [], ["3", "4"]
    assert go("int p, q; cin >> p >> q; p + q", lambda m: kc.input(left.pop(0)))["status"] == "ok" and not left
    assert [m["content"]["data"]["text/plain"] for m in got if m["msg_type"] == "execute_result"] == ["7"]
    r = go("cin >> p;", lambda m: kc.km.interrupt_kernel())  # stopped while it waits
    assert r["ename"] == "Interrupted"
    while (got2 := run(kc, "p"))[0]["status"] == "aborted": pass
    assert dict(got2[1])["execute_result"]["data"]["text/plain"] == "3"
    r, m = run(kc, "int none = 1; cin >> none;")             # a front end that cannot ask, such as nbconvert
    assert r["status"] == "ok" and "no more input" in "".join(c["text"] for k, c in m if k == "stream")


def test_requests_of_an_extension(kc):
    """VS Code lets an extension run code, but not add metadata, so a first line has it."""
    def ask(want, code=""):
        r, m = run(kc, f"%ftlc {json.dumps(want)}\n{code}")
        assert r["status"] == "ok"
        replies = [c["data"]["application/vnd.ftlc.reply+json"] for k, c in m if k == "display_data" and "application/vnd.ftlc.reply+json" in c["data"]]
        return replies[0], dict(m), r["execution_count"]
    run(kc, "std::vector<int> ext{1}; int far = 1;")
    before = run(kc, "far")[0]["execution_count"]
    got = ask({"complete": 9}, "/*é*/ext.pus")[0]
    assert ask({"complete": 12}, "/*é*/ext.pus")[0]["matches"] == ["push_back"] and got["status"] == "ok"
    reply, m, _ = ask({"ftlc_trial": True, "cell_id": "x"}, "far = 5; far")
    assert m["execute_result"]["data"]["text/plain"] == "5" and reply["ftlc"]["timing_ms"]["total"] > 0
    assert ask({"ftlc_trial": True}, "nope")[0]["status"] == "error"
    cell = 'auto n = slider("N", 0, 10); n * 2'
    assert ask({"ftlc_trial": True, "cell_id": "y", "ftlc_inputs": {"N": 4}}, cell)[1]["execute_result"]["data"]["text/plain"] == "8"
    ask({"inputs": {"N": 3}, "cell_id": "y"})
    assert ask({"ftlc_trial": True, "cell_id": "y"}, cell)[1]["execute_result"]["data"]["text/plain"] == "6"
    last = run(kc, "far")
    assert dict(last[1])["execute_result"]["data"]["text/plain"] == "1" and last[0]["execution_count"] == before + 1       # tries do not count


def test_use(kc, tmp_path):
    (tmp_path / "a.cpp").write_text("int from_file() { return 9; }\n")
    r, m = run(kc, f"%use {tmp_path}/a.cpp\nint from_file(); from_file()")
    assert dict(m)["execute_result"]["data"]["text/plain"] == "9" and "a.cpp" in dict(m)["stream"]["text"]
    assert "a.cpp" in "".join(c["text"] for k, c in run(kc, "%use")[1] if k == "stream")


def test_magics_and_help(kc):
    assert "v = [1, 2]" in dict(run(kc, "%vars")[1])["stream"]["text"]
    assert kc.complete("v", reply=True, timeout=10)["content"]["matches"] == ["v"]
    assert kc._recv_reply(kc.is_complete("int f() {"), timeout=10)["content"]["status"] == "incomplete"
    assert kc.inspect("v", reply=True, timeout=10)["content"]["found"]


def test_without_ftlc(tmp_path):
    """The first cell says what is missing, and works once it is there."""
    link = tmp_path / "ftlc"
    km = KernelManager()
    km._kernel_spec = KernelSpec(argv=[sys.executable, "-m", "ftlc_kernel", "kernel", "-f", "{connection_file}"], language="c++", interrupt_mode="signal")
    km.start_kernel(env=dict(os.environ, FTLC=str(link)))
    c = km.client(); c.start_channels()
    try:
        c.wait_for_ready(timeout=30)
        r, m = run(c, "1 + 1")
        assert r["status"] == "error" and "https://ftlc.sh" in r["evalue"] and m[-2][0] == "error"
        assert c.complete("std", reply=True, timeout=10)["content"]["matches"] == []
        link.symlink_to(os.environ.get("FTLC") or shutil.which("ftlc") or os.path.expanduser("~/.ftlc/bin/ftlc"))
        assert dict(run(c, "1 + 1")[1])["execute_result"]["data"]["text/plain"] == "2"
    finally: c.stop_channels(); km.shutdown_kernel(now=True)
