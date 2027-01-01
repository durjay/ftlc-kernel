"""The Jupyter kernel: maps Session results to the Jupyter message protocol."""
from __future__ import annotations
import base64, json, signal, threading, time
from ipykernel.kernelbase import Kernel
from . import __version__
from .engine import Session
from .libraries import take
from . import explore, replay
from .plot import Family, Plot, Slider, Stat
from .scene import Animation, Surface

REPLY = "application/vnd.ftlc.reply+json"
RED, BOLD, DIM, OFF = "\x1b[31m", "\x1b[1m", "\x1b[2m", "\x1b[0m"


def render(code: str, cell: str, d: dict) -> str:
    """One diagnostic as text, with its source line."""
    head = f"{BOLD}{d.get('file') or 'ftlc'}:{d['line']}:{d['col']}: {RED if d['severity'] == 'error' else ''}{d['severity']}:{OFF} {d['message']}"
    lines = code.split("\n")
    if d.get("file") == cell and 0 < d["line"] <= len(lines):
        src = lines[d["line"] - 1]
        pad = len(src.encode()[:d["col"] - 1].decode(errors="replace"))
        head += f"\n  {src}\n  {' ' * pad}{RED}^{OFF} {d.get('label') or ''}"
    for n in d.get("notes", []): head += f"\n  {DIM}note: {n['message']}{OFF}"
    if d.get("help"): head += f"\n  help: {d['help']}"
    return head


class FtlcKernel(Kernel):
    implementation = "ftlc-kernel"
    implementation_version = __version__
    banner = "FTLC C++23"
    language_info = dict(name="c++", version="23", mimetype="text/x-c++src", file_extension=".cpp",
                         codemirror_mode="text/x-c++src", pygments_lexer="cpp")

    def __init__(self, **kw):
        super().__init__(**kw)
        self.session_cpp: Session | None = None
        self._start()
        self.slow = set()                                # cells that are slow without optimization

    def _start(self) -> str:
        """Starts the session if there is none. What is missing for it (FTLC, a C compiler) goes into the first cell, as Jupyter hides why a kernel dies."""
        try: self.session_cpp = self.session_cpp or Session()
        except RuntimeError as e: return str(e)
        return ""

    def _text(self, name, text):
        self.send_response(self.iopub_socket, "stream", dict(name=name, text=text))

    async def do_execute(self, code, silent, store_history=True, user_expressions=None, allow_stdin=False, *, cell_meta=None, cell_id=None):
        if missing := self._start():
            error = dict(ename="NotInstalled", evalue=missing, traceback=[f"{RED}{missing}{OFF}\nThen run the cell again."])
            if not silent: self.send_response(self.iopub_socket, "error", error)
            return dict(error, status="error", execution_count=self.execution_count)
        s = self.session_cpp
        ok = dict(status="ok", execution_count=self.execution_count, payload=[], user_expressions={})
        if code.startswith("%ftlc {"): return await self._from_extension(code, allow_stdin)
        if not code.strip(): return ok
        if code.lstrip().startswith("%") and not code.lstrip().startswith("%%") and not take(code)[1]: return self._magic(code.strip(), ok)

        def display(mime, data):
            if silent: return
            if mime == "text/plain;result":
                self.send_response(self.iopub_socket, "execute_result",
                                   dict(execution_count=self.execution_count, data={"text/plain": data.decode(errors="replace")}, metadata={}))
                return
            if mime == "application/json" or mime.endswith("+json"):
                try: value = json.loads(data)
                except ValueError: value = data.decode(errors="replace")
            elif mime.startswith("text/") or mime.endswith("+xml"): value = data.decode(errors="replace")
            else: value = base64.b64encode(data).decode()
            self.send_response(self.iopub_socket, "display_data", dict(data={mime: value}, metadata={}))

        def rich(x):
            if not silent: self.send_response(self.iopub_socket, "display_data", dict(data=x.bundle(), metadata=dict(ftlc_plot=True) if isinstance(x, (Animation, Family, Plot, Slider, Stat, Surface)) else {}))

        self._allow_stdin = allow_stdin
        s.count = self.execution_count - 1               # diagnostics name the cell as the notebook shows it
        # While a number is dragged (labextension/static/lab.js), a cell should compile fast, unless its own work takes longer than that saves.
        meta = cell_meta or {}
        trial, auto = bool(meta.get("ftlc_trial")), meta.get("ftlc_auto")
        stop = threading.Timer(float(meta.get("ftlc_limit") or 0), s.interrupt)
        if meta.get("ftlc_limit"): stop.start()
        s.quick = (trial or "ftlc_sweep" in meta or "ftlc_seek" in meta) and cell_id not in self.slow
        if "ftlc_replay" in meta:
            try: return dict(ok, ftlc=replay.record(s, code, cell_id or "", meta.get("ftlc_inputs")).as_dict())
            except ValueError as e: return dict(status="error", ename="NoReplay", evalue=str(e), traceback=[str(e)], execution_count=self.execution_count)
            finally: stop.cancel()
        if want := meta.get("ftlc_sweep") or meta.get("ftlc_seek"):
            try: return dict(ok, ftlc=self._explore(code, want, "ftlc_seek" in meta, cell_id or "", rich))
            except ValueError as e: return dict(status="error", ename="NotFound", evalue=str(e), traceback=[str(e)], execution_count=self.execution_count)
            finally:
                s.quick = False
                stop.cancel()
        try: r = s.execute(code, (lambda n, t: None) if silent else self._text, display, cell_id or "", on_rich=rich, trial=trial,
                          inputs=meta.get("ftlc_inputs"), auto=bool(auto), ask=self._ask if allow_stdin else None)
        finally:
            s.quick = False
            stop.cancel()
        if trial and r.timing_ms.get("run", 0) > 10: self.slow.add(cell_id)
        cell = f"In[{self.execution_count}]"
        shown = [render(code, cell, d) for d in r.diagnostics]
        info = dict(r.as_dict(), cell_id=cell_id)
        if r.status == "ok":
            shown += [f"warning: {w}" for w in r.warnings]
            if shown and not silent: self._text("stderr", "\n".join(shown) + "\n")
            if r.not_kept and not silent:
                self._text("stderr", "\n".join(s.forgotten[n] for n in r.not_kept if n in s.forgotten) + "\n")
            return dict(ok, ftlc=info)
        e = r.error
        tb = shown if r.status == "compile_error" and shown else shown + [f"{RED}{e['name']}{OFF}: {e['message']}"]
        if r.fixed_code: tb.append(f"{BOLD}suggested fix:{OFF}\n{r.fixed_code}")
        err = dict(ename=e["name"], evalue=e["message"], traceback=tb)
        # The whole result travels with the error, so an agent on the Jupyter protocol needs no text parsing.
        if not silent: self.send_response(self.iopub_socket, "error", dict(err, ftlc=info))
        return dict(err, status="error", execution_count=self.execution_count, ftlc=info)

    async def _from_extension(self, code, allow_stdin):
        """VS Code lets an extension run code, but not add metadata or see the reply. So the first line has the metadata, and the reply comes as an output."""
        first, _, code = code.partition("\n")
        want = json.loads(first.removeprefix("%ftlc "))
        self.execution_count -= 1                         # the cells of the notebook count, not the tries while something is dragged
        if "complete" in want: reply = self.do_complete(code, want["complete"])
        elif "inputs" in want:                            # where the sliders of a cell stand, for its next run
            at = self.session_cpp.inputs.setdefault(str(want["cell_id"]), {})
            at.update((str(k), float(v)) for k, v in want["inputs"].items())
            reply = dict(status="ok")
        else: reply = await self.do_execute(code, False, False, None, False, cell_meta=want, cell_id=want.get("cell_id"))
        self.send_response(self.iopub_socket, "display_data", dict(data={REPLY: reply}, metadata={}))
        return dict(status="ok", execution_count=self.execution_count, payload=[], user_expressions={})

    def _ask(self) -> str | None:
        """A line for std::cin, typed below the cell. None if the cell was stopped meanwhile."""
        def stop(*_):
            self.session_cpp.interrupt()
            raise KeyboardInterrupt
        before = signal.signal(signal.SIGINT, stop)
        try: return self.raw_input("")
        except KeyboardInterrupt: return None
        finally: signal.signal(signal.SIGINT, before)

    def _explore(self, code, want, seek, cell_id, show):
        """Many trials for one request: see explore.py. The extension asks for them with a number of the cell (from, to) or a slider (input)."""
        s, where = self.session_cpp, None
        if "from" in want: where = explore.Literal(explore.name_at(code, want["from"]), want["from"], want["to"], code[want["from"]:want["to"]])
        if seek:
            f = explore.seek(s, code, float(want["target"]), int(want.get("which", 0)), where, cell_id)
            at = dict(input=f.where.name) if isinstance(f.where, explore.Knob) else {"from": f.where.at, "to": f.where.end, "name": f.where.name}
            return dict(at, text=f.text, got=f.got, reached=f.reached, runs=f.runs)
        shown = time.monotonic()

        def step(sw):
            nonlocal shown
            if time.monotonic() - shown < 0.15 or not sw.good: return
            shown = time.monotonic()
            self.send_response(self.iopub_socket, "clear_output", dict(wait=True))
            for p in sw.pictures(): show(p)
        sw = explore.sweep(s, code, where, want.get("lo"), want.get("hi"), cell_id=cell_id, on_step=step)
        if not sw.good: raise ValueError(sw.tried[0][2].error if sw.tried else "stopped")
        pictures = sw.pictures()
        if not pictures: raise ValueError("the cell shows no plot and no number that could be compared")
        self.send_response(self.iopub_socket, "clear_output", dict(wait=True))
        for p in pictures: show(p)
        return dict(name=sw.name, lo=sw.lo, hi=sw.hi, runs=len(sw.tried), planned=sw.planned, failed=len(sw.tried) - len(sw.good), ms=round(sw.ms))

    def _magic(self, code, ok):
        s, words = self.session_cpp, code.split()
        if words[0] == "%reset":
            s.reset()
            self._text("stdout", "session cleared\n")
        elif words[0] == "%flags":
            if words[1:]: s.flags = words[1:]
            self._text("stdout", "ftlc flags: " + " ".join(s.flags) + "\n")
        elif words[0] == "%vars":
            self._text("stdout", "".join(f"{k} = {v}\n" for k, v in s.inspect_state().items()))
        else:
            msg = f"unknown magic {words[0]}; there are %use, %vars, %flags [options], %reset, and %%c, %%sql, %%js, %%lua, %%py, %%rust, %%swift, %%go, %%objc, ... at the start of a cell"
            err = dict(ename="UnknownMagic", evalue=msg, traceback=[msg])
            self.send_response(self.iopub_socket, "error", err)
            return dict(err, status="error", execution_count=self.execution_count)
        return ok

    def do_complete(self, code, cursor_pos):
        """Members after `.` and `->`, otherwise the names of the session."""
        if self._start(): return dict(matches=[], cursor_start=cursor_pos, cursor_end=cursor_pos, metadata={}, status="ok")
        a = cursor_pos
        while a and (code[a - 1].isalnum() or code[a - 1] == "_"): a -= 1
        if (found := self.session_cpp.members(code, cursor_pos)) is not None: a, hits = found
        elif code[:a].rstrip().endswith("::"): hits = []         # a scope's names are not the session's
        else: hits = [n for n in self.session_cpp.names() if n.startswith(code[a:cursor_pos])]
        return dict(matches=hits, cursor_start=a, cursor_end=cursor_pos, metadata={}, status="ok")

    def do_inspect(self, code, cursor_pos, detail_level=0, omit_sections=()):
        if self._start(): return dict(status="ok", found=False, data={}, metadata={})
        a = b = cursor_pos
        while a and (code[a - 1].isalnum() or code[a - 1] == "_"): a -= 1
        while b < len(code) and (code[b].isalnum() or code[b] == "_"): b += 1
        found = [f"// {e.cell}\n" + (f"{e.item.var['type']} {e.item.text};" if e.item.kind == "var" else e.item.text)
                 for e in self.session_cpp.entries if code[a:b] and code[a:b] in e.item.var.get("names", [e.item.name])]
        return dict(status="ok", found=bool(found), data={"text/plain": "\n\n".join(found)} if found else {}, metadata={})

    def do_is_complete(self, code):
        if self._start(): return dict(status="unknown")
        s = self.session_cpp.is_complete(code)
        return dict(status=s, indent="    ") if s == "incomplete" else dict(status=s)

    def do_shutdown(self, restart):
        if self.session_cpp: self.session_cpp.close()
        return dict(status="ok", restart=restart)
