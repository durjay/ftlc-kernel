"""The MCP server: one C++ session as tools for an agent, over stdin and stdout (`ftlc-kernel mcp`)."""
from __future__ import annotations
import os, signal, threading
from contextlib import asynccontextmanager
import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from . import __version__, tools
from .attach import LONGEST, Link, notebooks
from .engine import Session
from .tools import LIMIT, capped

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


def result(answer: dict) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=answer["text"]), *(ImageContent(type="image", data=i["data"], mime_type=i["mime"]) for i in answer.get("images", ()))],
                          is_error=bool(answer.get("error")))


class Server:
    def __init__(self):
        self.session: Session | None = None
        self.lock = anyio.Lock()         # one cell at a time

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
        run, seconds = tools.Run(code, input), max(0.1, min(timeout_seconds, 3600))
        late = await self.use(run.go, seconds)
        return result(run.answer(late, timeout_seconds))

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
        return await self.explore(lambda s: tools.try_values(s, code, name, low, high, count))

    async def find_value(self, code: str, target: float, name: str | None = None) -> str:
        """Find the number to write in the code so that its result comes closest to `target`.

        The result is the first stat(label, number) of the code, or else the value of its last expression. `name` is the variable to
        change, as for try_values; without it, the first number that changes the result is taken. The session stays as it was."""
        return await self.explore(lambda s: tools.find_value(s, code, target, name))

    async def replay(self, code: str, show: int = 40, find: str = "", first: int | None = None, last: int | None = None) -> str:
        """Run C++ or %%py code and get every step: each statement that changed a variable, its line and the new value.

        For finding out where a loop or a function goes wrong, without adding prints. First comes a summary for each line (how often, from
        where to where, the last value), then `show` steps from the start and the end. A crash or endless loop shows the steps up to it.
        The session stays as it was. At most 50,000 steps are recorded.

        To look closer, call again with the same code and `find`, a variable ("total": each step that changed it) or a condition
        ("total > 1000", "a[2] == 0": the changes after which it holds), and/or the steps from `first` to `last`, by their numbers or from the
        end (first=-20: the last 20). Then the answer ends with the value of every variable after the last step shown, so last=120 with
        first=120 tells the state at step 120. This looks at the same run, without running the code again, until run or reset is called."""
        return await self.explore(lambda s: tools.replay(s, code, show, find, first, last))

    async def variables(self) -> str:
        """The name and current value of every live variable of the session."""
        got = []
        late = await self.use(lambda s: got.append(tools.variables(s)), 10)
        return "stopped after 10 s: printing the values takes too long; look at single variables with run" if late else got[0]

    async def reset(self) -> str:
        """Start over: forget every variable, definition and include of the session."""
        await self.use(lambda s: s.reset(), 10)
        return "the session is empty"


NOTEBOOK_GUIDE = """A person's open C++23 notebook. You see its live variables and may try anything, but each try is undone: run, try_values,
find_value and replay leave every variable of the notebook as it is (files and network are not undone). So one call does not see what the one before
defined; write all you need into one. To change something, suggest a cell with add_cell: the person sees it in the notebook and decides whether to run it.
Your calls and the person's cells take turns, so keep them short: a call is stopped after 15 seconds.
Look at cells and variables first. No main() is needed: statements run directly, and a last expression without ';' shows its value.
Names of the standard library work without std:: and without includes. Code that starts with a line %%sql, %%js, %%lua or %%py is in that language and
can read the C++ variables it names."""


class Guest:
    """The tools for an open notebook. Their docstrings are what the agent reads."""
    def __init__(self, wanted: str = ""):
        self.link, self.lock = Link(wanted), anyio.Lock()

    async def _ask(self, tool: str, seconds: float = LONGEST, **args) -> dict:
        async with self.lock:
            try: return await anyio.to_thread.run_sync(lambda: self.link.ask(tool, args, seconds))
            except ValueError as e: raise ToolError(str(e)) from None

    async def _text(self, tool: str, seconds: float = LONGEST, **args) -> str:
        got = await self._ask(tool, seconds, **args)
        if got.get("error"): raise ToolError(got["text"])
        return got["text"]

    async def run(self, code: str, timeout_seconds: float = 10) -> CallToolResult:
        """Try C++23 code in the notebook: its output, the value of a last expression, and any errors. All it does to variables is undone afterwards.

        Errors name the line in `code` and may come with a corrected version. plot, bars, surface and animate answer in words."""
        return result(await self._ask("run", timeout_seconds, code=code))

    async def try_values(self, code: str, name: str, low: float, high: float, count: int = 11) -> str:
        """Run code once for each of `count` values from low to high of one number in it, and compare the results in a table.

        `name` is a variable that the code starts with a number, as in `double angle = 45;`, or a slider()."""
        return await self._text("try_values", code=code, name=name, low=low, high=high, count=count)

    async def find_value(self, code: str, target: float, name: str | None = None) -> str:
        """Find the number to write in the code so that its first stat(label, number), or else its last expression, comes closest to `target`."""
        return await self._text("find_value", code=code, target=target, name=name)

    async def replay(self, code: str, show: int = 40, find: str = "", first: int | None = None, last: int | None = None) -> str:
        """Run C++ or %%py code and get every step: each statement that changed a variable, its line and the new value.

        `find` is a variable ("total") or a condition ("total > 1000"); `first` and `last` are steps by number, or from the end (first=-20).
        Then the answer ends with the value of every variable after the last step shown."""
        return await self._text("replay", code=code, show=show, find=find, first=first, last=last)

    async def variables(self) -> str:
        """The name and current value of every live variable of the notebook."""
        return await self._text("variables")

    async def cells(self) -> str:
        """The code that the notebook's variables, functions and types come from."""
        return await self._text("cells")

    async def add_cell(self, code: str, note: str = "") -> str:
        """Suggest a cell. It appears in the notebook below the current one, with `note` as a comment at the top, and does not run: that is up to the person.

        Try the code with run first."""
        first = code.split("\n", 1)[0]
        mark = {"%%sql": "--", "%%lua": "--", "%%py": "#", "%%python": "#"}.get(first.split(" ")[0], "//")
        words = "\n".join(f"{mark} {line}" for line in note.strip().splitlines())
        if words: code = f"{first}\n{words}\n{code[len(first) + 1:]}" if first.startswith("%%") else f"{words}\n{code}"
        id = await self._text("add_cell", code=code)
        for wait in (0.3, 0.7, 1, 2):
            await anyio.sleep(wait)
            if await self._text("taken", id=id) == "yes": return "the cell is in the notebook; it has not run"
            id = await self._text("add_cell", code=code)
        await self._text("taken", id=id)
        raise ToolError("no open page took the cell. It needs JupyterLab, or VS Code with the extension C++ notebooks (FTLC). Show the code to the person instead")

    async def notebooks(self, use: str = "") -> str:
        """The open C++ notebooks. With `use`, a part of a name, the other tools work in that one from now on."""
        if use:
            async with self.lock: self.link.close(), setattr(self.link, "wanted", use)
            try: return f"working in {self.link.choose()['name']}"
            except ValueError as e: raise ToolError(str(e)) from None
        return "\n".join(n["name"] for n in await anyio.to_thread.run_sync(notebooks)) or "none"


def build_guest(wanted: str = "") -> MCPServer:
    guest = Guest(wanted)

    @asynccontextmanager
    async def lifespan(_):
        try: yield
        finally: guest.link.close()                      # an open connection would keep the process from ending
    m = MCPServer("ftlc-notebook", title="C++23 notebook (FTLC)", version=__version__, instructions=NOTEBOOK_GUIDE, lifespan=lifespan, log_level="WARNING")
    for t in (guest.run, guest.try_values, guest.find_value, guest.replay): m.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True), structured_output=False)(t)
    for t in (guest.variables, guest.cells, guest.notebooks): m.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=False)(t)
    m.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False), structured_output=False)(guest.add_cell)
    m.stop = guest.link.close
    return m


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


def serve(notebook: str | None = None):
    m = build() if notebook is None else build_guest(notebook)

    def quit(*_):                        # the runner is a process of its own: without this, a running cell would go on
        m.stop()
        os._exit(0)
    signal.signal(signal.SIGTERM, quit), signal.signal(signal.SIGINT, quit)
    m.run("stdio")
