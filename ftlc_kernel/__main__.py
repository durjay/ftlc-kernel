"""ftlc-kernel install [--ftlc <path>] [--prefix <dir>] | ftlc-kernel mcp [--notebook [part of its name]] | ftlc-kernel agent | ftlc-kernel html <notebook> [<page>] [--dark] | ftlc-kernel kernel -f <connection file>"""
from __future__ import annotations
import json, shutil, sys, tempfile
from pathlib import Path


def install(args):
    from jupyter_client.kernelspec import KernelSpecManager
    from jupyter_core.paths import jupyter_data_dir
    # pip puts the same files beside the Python of its environment. This is for a Jupyter elsewhere, or for another ftlc.
    spec = json.loads((Path(__file__).parent / "kernelspec/kernel.json").read_text())
    spec["argv"][0] = sys.executable
    if "--ftlc" in args:
        ftlc = Path(args[args.index("--ftlc") + 1]).expanduser().resolve()
        if not ftlc.is_file(): sys.exit(f"no such file: {ftlc}")
        spec["env"] = dict(FTLC=str(ftlc))
    with tempfile.TemporaryDirectory() as d:
        Path(d, "kernel.json").write_text(json.dumps(spec, indent=1))
        prefix = args[args.index("--prefix") + 1] if "--prefix" in args else None
        print("installed in", KernelSpecManager().install_kernel_spec(d, "ftlc", user=prefix is None, prefix=prefix))
    # JupyterLab finds the extension there from any Python environment, as it does the kernel.
    lab = (Path(prefix, "share/jupyter") if prefix else Path(jupyter_data_dir())) / "labextensions/ftlc-kernel"
    shutil.copytree(Path(__file__).parent / "labextension", lab, dirs_exist_ok=True)
    print("JupyterLab extension in", lab)
    from .engine import Session
    try: Session(spec.get("env", {}).get("FTLC")).close()
    except RuntimeError as e: print("\nOne thing is missing:", e)


def agent():
    """One JSON request per line on stdin, one JSON result per line on stdout.

    {"code": "...", "cell_id": "a", "input": "..."} runs a cell, where std::cin reads input; {"op": "vars"} reads the live variables; {"op": "reset"} starts over.
    """
    from .engine import Session, once
    s = Session()
    try:
        for line in sys.stdin:
            if not line.strip(): continue
            try:
                q = json.loads(line)
                op = q.get("op", "run")
                if op == "vars": out = dict(status="ok", vars=s.inspect_state())
                elif op == "reset": s.reset(); out = dict(status="ok")
                elif op == "run":
                    text, shown = {"stdout": "", "stderr": ""}, []
                    def add(n, t): text[n] += t
                    r = s.execute(q["code"], add, lambda m, d: shown.append(dict(mime=m, data=d.decode(errors="replace"))), str(q.get("cell_id", "")), ask=once(q.get("input", "")))
                    out = dict(r.as_dict(), **text, display=shown)
                else: out = dict(status="bad_request", error=dict(name="BadRequest", message=f"unknown op {op!r}"))
            except (ValueError, KeyError, AttributeError) as e:
                out = dict(status="bad_request", error=dict(name="BadRequest", message=repr(e)))
            print(json.dumps(out), flush=True)
    finally:
        s.close()


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "install": install(sys.argv[2:])
    elif cmd == "agent": agent()
    elif cmd == "html":
        from .export import main as html
        html(sys.argv[2:])
    elif cmd == "mcp":
        try: from .mcp_server import serve
        except ModuleNotFoundError as e: sys.exit(f"{e}. The MCP server needs one more package: pip install 'mcp>=2.4,<3'")
        if sys.argv[2:3] not in ([], ["--notebook"]): sys.exit(__doc__)
        serve(" ".join(sys.argv[3:]) if sys.argv[2:] else None)
    elif cmd == "kernel":
        from ipykernel.kernelapp import IPKernelApp
        from .kernel import FtlcKernel
        IPKernelApp.launch_instance(argv=sys.argv[2:], kernel_class=FtlcKernel)
    else: sys.exit(__doc__)


if __name__ == "__main__": main()
