"""How an agent gets into an open notebook (`ftlc-kernel mcp --notebook`).

Each kernel leaves a note in Jupyter's runtime folder with its connection file and its notebook, and takes it away when it ends. The MCP server
talks to the kernel through that connection file, as Jupyter does: no port is opened for it, and whoever can read the file could do so before.
All it asks for runs as a trial. To change a notebook, it can only suggest a cell, which the page then shows without running it."""
from __future__ import annotations
import json, os, platform, time
from pathlib import Path
from urllib.parse import unquote, urlsplit
from . import tools
from .engine import Session

LONGEST = 15                             # seconds one request may keep the notebook from its own cells
TOOLS = {"try_values": tools.try_values, "find_value": tools.find_value, "replay": tools.replay, "variables": tools.variables, "cells": tools.cells}


def folder() -> Path:
    from jupyter_core.paths import jupyter_runtime_dir
    return Path(jupyter_runtime_dir())


# ---- in the kernel
class Desk:
    """The side of the kernel: its note, the answers, and the cells that were suggested but no page has taken yet."""
    def __init__(self, connection_file: str):
        self.file, self.note = None, dict(pid=os.getpid(), host=platform.node(), connection=connection_file, notebook=os.environ.get("JPY_SESSION_NAME", ""), folder=os.getcwd(), used=time.time())
        self.waiting: dict[int, str] = {}
        self.count = 0
        if connection_file: self._write()

    def _write(self):
        try:
            self.file = self.file or folder() / f"ftlc-{os.getpid()}.json"
            with open(os.open(self.file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: json.dump(self.note, f)
        except OSError: self.file = None                 # a notebook works without an agent

    def ran(self, cell_id: str):
        """VS Code says in the id of a cell which notebook it is in."""
        if not self.file: return
        u = urlsplit(cell_id or "")
        if u.scheme == "vscode-notebook-cell": self.note["notebook"] = unquote(u.path)
        elif time.time() - self.note["used"] < 5: return
        self.note["used"] = time.time()
        self._write()

    def close(self):
        if self.file: self.file.unlink(missing_ok=True)

    def answer(self, s: Session, want: dict) -> dict:
        tool, args = want["tool"], want.get("args", {})
        if time.time() > want.get("before", float("inf")): return dict(text="too late", error=True)       # nobody waits for it any more
        if tool == "add_cell":
            self.count += 1
            self.waiting[self.count] = str(args["code"])
            return dict(text=str(self.count))
        if tool == "taken": return dict(text="yes" if self.waiting.pop(int(args["id"]), None) is None else "no")
        seconds = max(0.1, min(float(want.get("seconds", LONGEST)), LONGEST))
        try:
            if tool == "run":
                run = tools.Run(args["code"], trial=True)
                late = tools.limited(s, seconds, lambda: run.go(s, "agent"))
                return run.answer(late, seconds)
            if tool in ("try_values", "find_value"): args = dict(args, seconds=seconds * 0.8, each=seconds / 4)
            got = []
            if tools.limited(s, seconds, lambda: got.append(TOOLS[tool](s, **args))) and not got: raise ValueError("stopped")
            return dict(text=tools.capped(got[0]))
        except ValueError as e: return dict(text=str(e) if str(e) != "stopped" else f"stopped after {seconds:g} s, so that the notebook is free again", error=True)

    def take(self) -> list[str]:
        codes = list(self.waiting.values())
        self.waiting.clear()
        return codes


# ---- in the MCP server
def alive(pid: int) -> bool:
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except PermissionError: pass
    return True


def notebooks() -> list[dict]:
    """The open ones, the last used first."""
    out = []
    for f in folder().glob("ftlc-*.json"):
        try: note = json.loads(f.read_text())
        except (OSError, ValueError): continue           # just being written, or gone
        if note["host"] != platform.node(): continue     # a home folder can be shared between machines
        if alive(note["pid"]) and Path(note["connection"]).exists(): out.append(dict(note, name=note["notebook"] or f"a notebook without a name in {note['folder']}"))
        else: f.unlink(missing_ok=True)
    return sorted(out, key=lambda n: -n["used"])


class Link:
    """A connection to the kernel of one notebook."""
    def __init__(self, wanted: str = ""):
        self.wanted, self.client, self.note = wanted, None, None

    def choose(self) -> dict:
        found = notebooks()
        if self.note and any(n["pid"] == self.note["pid"] for n in found): return self.note
        fit = [n for n in found if self.wanted.lower() in n["name"].lower()]
        if not fit: raise ValueError(f"no open notebook '{self.wanted}'; open are: {', '.join(n['name'] for n in found)}" if found else "no notebook with the kernel C++23 (FTLC) is open, or none has run a cell with this version of ftlc-kernel yet. Ask the person to open one")
        if len(fit) > 1: raise ValueError("more than one notebook is open; choose one with the tool notebooks: " + ", ".join(n["name"] for n in fit))
        return fit[0]

    def ask(self, tool: str, args: dict | None = None, seconds: float = LONGEST) -> dict:
        from jupyter_client import BlockingKernelClient
        from queue import Empty
        note = self.choose()
        if not self.client or self.note is not note:
            self.close()
            self.note, self.client = note, BlockingKernelClient(connection_file=note["connection"])
            self.client.load_connection_file()
            self.client.start_channels(shell=True, iopub=False, stdin=False, hb=False, control=False)
        end = time.time() + seconds + 10
        want = dict(tool=tool, args=args or {}, seconds=seconds, before=end - seconds)
        id = self.client.execute("%ftlc " + json.dumps(want), store_history=False, allow_stdin=False, stop_on_error=False)
        while (left := end - time.time()) > 0:
            try: m = self.client.get_shell_msg(timeout=min(left, 1))
            except Empty:
                if alive(note["pid"]): continue
                self.close()
                raise ValueError(f"the kernel of {note['name']} has ended") from None
            if m["parent_header"].get("msg_id") == id:
                if "ftlc" not in m["content"]: raise ValueError(f"{note['name']} did not answer: {m['content'].get('evalue', 'its kernel is too old')}")
                return m["content"]["ftlc"]
        raise ValueError(f"{note['name']} is busy with a cell of its own; try again later")

    def close(self):
        if self.client: self.client.stop_channels()
        self.client = self.note = None
