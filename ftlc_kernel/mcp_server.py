"""The MCP server: one C++ session as tools for an agent, over stdin and stdout (`ftlc-kernel mcp`)."""
from __future__ import annotations
import base64, os, signal, threading
from contextlib import asynccontextmanager
import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from . import __version__, explore, replay
from .engine import Result, Session, once

IMAGES = ("image/png", "image/jpeg", "image/gif", "image/webp")      # what models can look at; SVG goes as text
LIMIT = 20_000                                                       # characters of one kind of output
IMAGE_LIMIT = 4_000_000                                              # bytes of one image
GUIDE = """A live C++23 session. Variables, functions, types and includes stay between calls, so build up in small steps and do not
repeat earlier code. No main() is needed: statements run directly, and a last expression without ';' shows its value.
Defining something again replaces it, also for functions that use it. If a call fails to compile, crashes or runs too long, the
session is as it was before the call, so just try again.
Names of the standard library work without std:: and without includes.
Code that starts with a line %%sql, %%js, %%lua or %%py is in that language, with a session of its own that lasts too. It can read the C++
variables it names: SQL sees a vector of structs as a table and :name as a value. '%%sql best' (or js, lua, py) stores the result in a new
C++ variable 'best', a vector of structs 'best_row' for rows. JavaScript, Lua and
Python also see SQL tables by name; Python can import what is installed beside this server. %%c runs a C program or just
statements, sharing nothing. Other compilers of this machine: %%rust, %%swift, %%go, %%objc, %%objc++, %%clang, %%clang++, %%asm, %%fortran, ... with
compiler options after the name. Such a cell runs as a program; on macOS one that exports C functions of numbers and pointers, as with
#[no_mangle] pub extern "C" fn or @_cdecl, instead makes them callable from C++ cells (not Go). Tables, plots and console output work in all of them."""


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


class Server:
    def __init__(self):
        self.session: Session | None = None
        self.lock = anyio.Lock()         # one cell at a time
        self.replayed = None             # the last run of replay: its code and steps, until the session changes

    def close(self):
        if self.session: self.session.close()
        self.session = None

    async def use(self, work, seconds: float) -> bool:
        """Call work(session) in a thread. Stops the cell after `seconds`, or if the client cancels. True if time ran out."""
        done, late, failed = threading.Event(), False, None

        def job():
            nonlocal failed
            try:
                if self.session is None: self.session = Session()
                work(self.session)
            except Exception as e: failed = e
            finally: done.set()

        async def stop():
            # Again and again: an interrupt that comes before the cell has begun is lost.
            while not done.is_set():
                if self.session: self.session.interrupt()
                await anyio.sleep(0.05)

        async def watch():
            nonlocal late
            try:
                await anyio.sleep(seconds)
                late = not done.is_set()
                await stop()
            finally:
                with anyio.CancelScope(shield=True): await stop()

        async with self.lock, anyio.create_task_group() as tg:
            tg.start_soon(watch)
            await anyio.to_thread.run_sync(job)
            tg.cancel_scope.cancel()
        if failed and self.session: raise ToolError(f"error in ftlc-kernel itself, not in the code: {failed!r}")
        if failed: raise ToolError(f"the C++ session does not work: {failed}. It needs FTLC (https://rysana.com/ftlc; the FTLC variable can name the program) and a C compiler, cc")
        return late

    async def run(self, code: str, timeout_seconds: float = 30, input: str = "") -> CallToolResult:
        """Run C++23 code in the live session and get its output, the value of a last expression, and any errors.

        Errors name the line in `code` and may come with a corrected version. If the code does not compile, crashes or exceeds
        timeout_seconds, nothing it did to the session's variables remains (files and network are not undone). After an uncaught
        exception, what ran before it is kept. jup::display(mime, data) returns an image/png or other data; plot(f, from, to),
        plot(ys), plot(xs, ys), bars(ys) or bars(names, ys) returns the range, the extremes and some points in words.
        surface(f) does so for z = f(x, y), and animate(seconds, [&](Frame& f) { f.circle(x, y, r); }) tells what is where at five moments.

        `input` is what std::cin reads. Lines like these at the top of the code bring in files and libraries, for all later cells too:
        %use ./folder (headers and sources), %use fmt or json, eigen, yaml-cpp, ... (%use alone lists them), %use owner/repository@version src/*.cpp."""
        text, shown, r = {"stdout": Capped(), "stderr": Capped()}, [], None

        def display(mime, data):
            if len(shown) < 20: shown.append((mime, data if len(data) <= IMAGE_LIMIT else None))

        def work(s):
            nonlocal r
            self.replayed = None
            r = s.execute(code, lambda name, t: text[name].add(t), display, on_rich=lambda x: display(f"text/plain;{type(x).__name__.lower()}", x.text().encode()),
                          ask=once(input))
        late = await self.use(work, max(0.1, min(timeout_seconds, 3600)))
        if late and r.status == "interrupted": r.error = dict(name="Timeout", message=f"stopped after {timeout_seconds:g} s; {r.error['message']}")
        parts, images = [report(code, r)], []
        for mime, data in shown:
            if data is None: parts.append(f"[{mime}: too large to return]")
            elif mime in IMAGES: images.append(ImageContent(type="image", data=base64.b64encode(data).decode(), mime_type=mime))
            elif mime.startswith(("text/", "image/svg")) or mime.endswith("json"):
                parts.append(f"{dict([("text/plain;result", "value"), ("text/plain;plot", "plot"), ("text/plain;table", "table"), ("text/plain;stat", "stat"), ("text/plain;surface", "surface"), ("text/plain;animation", "animation"), ("text/plain;slider", "slider"), ("text/plain;bundle", "value")]).get(mime, mime)}:\n{capped(data.decode(errors='replace'))}")
            else: parts.append(f"[{mime}: {len(data)} bytes]")
        parts += [f"{name}:\n{t}" for name, t in text.items() if t.size]
        return CallToolResult(content=[TextContent(type="text", text="\n".join(parts)), *images], is_error=r.status != "ok")

    async def explore(self, work) -> str:
        """Runs work(session), which returns text, for at most a minute."""
        got = []

        def job(s):
            try: got.append(work(s))
            except ValueError as e: got.append(e)
        await self.use(job, 60)
        if isinstance(got[0], ValueError): raise ToolError(str(got[0]))
        return capped(got[0])

    async def try_values(self, code: str, name: str, low: float, high: float, count: int = 11) -> str:
        """Run code once for each of `count` values from low to high of one number in it, and compare the results in a table.

        `name` is a variable that the code starts with a number, as in `double angle = 45;`, or a slider(). The table has the value of
        a last expression if that is a number, each stat(label, number), and the lowest, highest and last point of each plot.
        The session stays as it was. Each value takes about 20 ms on top of what the code itself needs."""
        def work(s):
            where = explore.find(code, name, explore.attempt(s, code, {}, "", 10))
            return explore.sweep(s, code, where, low, high, max(2, min(count, 200)), seconds=50, each=10).text()
        return await self.explore(work)

    async def find_value(self, code: str, target: float, name: str | None = None) -> str:
        """Find the number to write in the code so that its result comes closest to `target`.

        The result is the first stat(label, number) of the code, or else the value of its last expression. `name` is the variable to
        change, as for try_values; without it, the first number that changes the result is taken. The session stays as it was."""
        def work(s):
            where = explore.find(code, name, explore.attempt(s, code, {}, "", 10)) if name else None
            f = explore.seek(s, code, target, where=where, seconds=30, each=10)
            return f"{f.where.name} = {f.text} gives {f.got:.10g}" + ("" if f.reached else f"; no value that was tried gets to {target:g}") + f" ({f.runs} runs)"
        return await self.explore(work)

    async def replay(self, code: str, show: int = 40, find: str = "", first: int | None = None, last: int | None = None) -> str:
        """Run C++ or %%py code and get every step: each statement that changed a variable, its line and the new value.

        For finding out where a loop or a function goes wrong, without adding prints. First comes a summary for each line (how often, from
        where to where, the last value), then `show` steps from the start and the end. A crash or endless loop shows the steps up to it.
        The session stays as it was. At most 50,000 steps are recorded.

        To look closer, call again with the same code and `find`, a variable ("total": each step that changed it) or a condition
        ("total > 1000", "a[2] == 0": the changes after which it holds), and/or the steps from `first` to `last`, by their numbers or from the
        end (first=-20: the last 20). Then the answer ends with the value of every variable after the last step shown, so last=120 with
        first=120 tells the state at step 120. This looks at the same run, without running the code again, until run or reset is called."""
        def work(s):
            if not self.replayed or self.replayed[0] != code: self.replayed = (code, replay.record(s, code))
            return self.replayed[1].text(code, max(2, min(show, 400)), find, first, last)
        return await self.explore(work)

    async def variables(self) -> str:
        """The name and current value of every live variable of the session."""
        out = {}
        late = await self.use(lambda s: out.update(s.inspect_state()), 10)
        if late: return "stopped after 10 s: printing the values takes too long; look at single variables with run"
        return capped("\n".join(f"{k} = {capped(v) if len(v) < 500 else v[:500] + ' ...'}" for k, v in out.items())) or "no variables"

    async def reset(self) -> str:
        """Start over: forget every variable, definition and include of the session."""
        self.replayed = None
        await self.use(lambda s: s.reset(), 10)
        return "the session is empty"


def build() -> MCPServer:
    server = Server()

    @asynccontextmanager
    async def lifespan(_):
        try: yield
        finally: server.close()
    m = MCPServer("ftlc", title="C++23 (FTLC)", version=__version__, instructions=GUIDE, lifespan=lifespan, log_level="WARNING")
    m.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True), structured_output=False)(server.run)
    for t in (server.try_values, server.find_value, server.replay): m.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True), structured_output=False)(t)
    m.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=False)(server.variables)
    m.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False), structured_output=False)(server.reset)
    m.stop = server.close
    return m


def serve():
    m = build()

    def quit(*_):                        # the runner is a process of its own: without this, a running cell would go on
        m.stop()
        os._exit(0)
    signal.signal(signal.SIGTERM, quit), signal.signal(signal.SIGINT, quit)
    m.run("stdio")
