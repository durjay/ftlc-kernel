# ftlc-kernel

Interactive C++23 on the [FTLC](https://rysana.com/ftlc) compiler: a Jupyter kernel and a JSON interface for agents.
Cells take about 25 ms (Apple M5 Pro), variables stay alive between them, and a crash or interrupt restores the state from before the cell.

Runs on Apple silicon macOS and x86-64 Linux, with FTLC 0.5.5 and a C compiler (`cc`). Design and limits: [docs/design.md](docs/design.md).

```sh
uv venv -p 3.12 && uv pip install -e '.[test]' jupyterlab
.venv/bin/ftlc-kernel install          # adds the "C++23 (FTLC)" kernel for your user
.venv/bin/jupyter lab
```

With an ftlc that has `-fnumber-file`, every kind of value lives on between cells. Without it, `std::function`, `shared_ptr` and
classes with virtual functions last one cell. Choose the compiler with `ftlc-kernel install --ftlc <path>` or the `FTLC` variable.

- End a cell with an expression without `;` to see its value. `jup::html`, `jup::svg`, `jup::markdown`, `jup::json` and `jup::display(mime, data)` show rich output.
- Tab after `.` or `->` lists members, also of local variables in the cell you are typing.
- `%vars` lists live variables, `%flags -O3` sets compiler options, `%reset` starts over.
- `<ftl/debug.h>`, `<string>`, `<vector>`, `<memory>` and `<iostream>` need no include.

Agents: `ftlc-kernel agent` reads `{"code": "..."}`, `{"op": "vars"}` or `{"op": "reset"}`, one per line, and answers in JSON.
Cells run with your full rights: put a sandbox around it before giving it to an agent you do not watch.

```sh
.venv/bin/python -m pytest tests     # about 8 s
.venv/bin/python bench/latency.py    # about 30 s
```

## License

MIT ([LICENSE](LICENSE)), like FTLC itself.
