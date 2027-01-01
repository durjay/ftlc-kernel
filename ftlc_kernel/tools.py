"""What an agent can ask of a session, with answers in text. The MCP server calls these for a session of its own (mcp_server.py), the kernel for
an agent that looks into an open notebook (attach.py)."""
from __future__ import annotations
import base64, threading
from . import explore
from . import replay as steps
from .engine import Result, Session, once

IMAGES = ("image/png", "image/jpeg", "image/gif", "image/webp")      # what models can look at; SVG goes as text
LIMIT = 20_000                                                       # characters of one kind of output
IMAGE_LIMIT = 4_000_000                                              # bytes of one image
WORDS = {f"text/plain;{k}": k for k in ("plot", "table", "stat", "surface", "animation", "slider")} | {"text/plain;result": "value", "text/plain;bundle": "value"}


class Capped:
    """Text output that keeps its start and its end. A cell can print without limit; an agent cannot read that."""
    def __init__(self): self.head, self.tail, self.size = "", "", 0

    def add(self, text: str):
        self.size += len(text)
        room = LIMIT // 2 - len(self.head)
        self.head, text = self.head + text[:room], text[room:]
        if text: self.tail = (self.tail + text)[-(LIMIT // 2):]

    def __str__(self):
        left_out = self.size - len(self.head) - len(self.tail)
        return self.head + (f"\n[... {left_out} characters left out ...]\n" if left_out else "") + self.tail


def capped(text: str) -> str:
    c = Capped()
    c.add(text)
    return str(c)


def report(code: str, r: Result) -> str:
    """What an agent needs to go on: how the cell ended, where the errors are, what changed."""
    ms = r.timing_ms.get("total")
    out = [f"status: {r.status}" + (f" ({ms:.0f} ms)" if ms else "")]
    if r.error and (r.status != "compile_error" or not r.diagnostics): out.append(f"{r.error['name']}: {r.error['message']}")
    lines = code.split("\n")
    for d in r.diagnostics[:20]:
        mine = d.get("file") == r.cell
        out.append(f"{'line ' if mine else str(d.get('file')) + ':'}{d['line']}:{d['col']}: {d['severity']}: {d['message']}" + (f" ({d['label']})" if d.get("label") else ""))
        if mine and 0 < d["line"] <= len(lines): out.append("    " + lines[d["line"] - 1].strip()[:200])
        out += [f"  note: {n['message']}" for n in d.get("notes", [])[:5]]
        if d.get("help"): out.append(f"  help: {d['help']}")
    if len(r.diagnostics) > 20: out.append(f"... and {len(r.diagnostics) - 20} more")
    if r.fixed_code: out.append(f"suggested fix (not applied):\n{r.fixed_code}")
    out += [f"warning: {w}" for w in r.warnings]
    if r.defined: out.append("defined: " + ", ".join(r.defined))
    if r.not_kept: out.append("not kept after this call: " + ", ".join(r.not_kept) + " (with this FTLC, values that hold objects with virtual "
                               "functions, function pointers, std::function, std::shared_ptr or std::any last for one call; make them in the call that uses them, or keep plain data)")
    return "\n".join(out)


class Run:
    """One run of code, and what to tell about it. With trial, nothing of it stays in the session."""
    def __init__(self, code: str, input: str = "", trial: bool = False):
        self.code, self.input, self.trial = code, input, trial
        self.text, self.shown, self.result = {"stdout": Capped(), "stderr": Capped()}, [], None

    def display(self, mime, data):
        if len(self.shown) < 20: self.shown.append((mime, data if len(data) <= IMAGE_LIMIT else None))

    def go(self, s: Session, cell_id: str = ""):
        self.result = s.execute(self.code, lambda name, t: self.text[name].add(t), self.display, cell_id, ask=once(self.input), trial=self.trial,
                                on_rich=lambda x: self.display(f"text/plain;{type(x).__name__.lower()}", x.text().encode()))

    def answer(self, late: bool, seconds: float) -> dict:
        r = self.result
        if late and r.status == "interrupted": r.error = dict(name="Timeout", message=f"stopped after {seconds:g} s; {r.error['message']}")
        parts, images = [report(self.code, r)], []
        for mime, data in self.shown:
            if data is None: parts.append(f"[{mime}: too large to return]")
            elif mime in IMAGES: images.append(dict(mime=mime, data=base64.b64encode(data).decode()))
            elif mime.startswith(("text/", "image/svg")) or mime.endswith("json"): parts.append(f"{WORDS.get(mime, mime)}:\n{capped(data.decode(errors='replace'))}")
            else: parts.append(f"[{mime}: {len(data)} bytes]")
        parts += [f"{name}:\n{t}" for name, t in self.text.items() if t.size]
        return dict(text="\n".join(parts), images=images, error=r.status != "ok")


# These raise ValueError with a reason for the agent. `seconds` and `each` limit them all together and a single run.
def try_values(s: Session, code: str, name: str, low: float, high: float, count: int = 11, seconds: float = 50, each: float = 10) -> str:
    where = explore.find(code, name, explore.attempt(s, code, {}, "", each))
    return explore.sweep(s, code, where, low, high, max(2, min(count, 200)), seconds=seconds, each=each).text()


def find_value(s: Session, code: str, target: float, name: str | None = None, seconds: float = 30, each: float = 10) -> str:
    where = explore.find(code, name, explore.attempt(s, code, {}, "", each)) if name else None
    f = explore.seek(s, code, target, where=where, seconds=seconds, each=each)
    return f"{f.where.name} = {f.text} gives {f.got:.10g}" + ("" if f.reached else f"; no value that was tried gets to {target:g}") + f" ({f.runs} runs)"


def replay(s: Session, code: str, show: int = 40, find: str = "", first: int | None = None, last: int | None = None) -> str:
    """Looks at the same run again until the session changes."""
    key = code, s.epoch
    if getattr(s, "replayed", (None,))[0] != key: s.replayed = key, steps.record(s, code)
    return s.replayed[1].text(code, max(2, min(show, 400)), find, first, last)


def variables(s: Session) -> str:
    return capped("\n".join(f"{k} = {capped(v) if len(v) < 500 else v[:500] + ' ...'}" for k, v in s.inspect_state().items())) or "no variables"


def limited(s: Session, seconds: float, work) -> bool:
    """Calls work() and stops what the session does after `seconds`. True if it came to that."""
    done, late = threading.Event(), False

    def watch():
        nonlocal late
        if done.wait(seconds): return
        late = True
        while not done.wait(0.05): s.interrupt()                     # again and again: between two runs, one is lost
    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try: work()
    finally: done.set(), t.join()
    return late


def cells(s: Session) -> str:
    """The code of a session as its cells have it, without what was replaced since."""
    seen = {}
    for e in s.entries:
        if e.src.strip(): seen.setdefault((e.owner, e.src), e.cell)
    return capped("\n\n".join(f"// {cell}\n{src.strip()}" for (_, src), cell in seen.items())) or "no cell has defined anything yet"
