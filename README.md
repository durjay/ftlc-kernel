# ftlc-kernel

Interactive C++23 on the [FTLC](https://rysana.com/ftlc) compiler: a Jupyter kernel and an MCP server for agents.
Cells take about 25 ms (Apple M5 Pro), variables stay alive between them, and a crash or interrupt restores the state from before the cell.

Runs on Apple silicon macOS and x86-64 Linux, with FTLC 0.5.5 and a C compiler (`cc`). Design and limits: [docs/design.md](docs/design.md).

```sh
uv venv -p 3.12 && uv pip install -e '.[languages,test]' jupyterlab
.venv/bin/ftlc-kernel install          # adds the "C++23 (FTLC)" kernel and its JupyterLab extension for your user
.venv/bin/jupyter lab
```

[examples/tour.ipynb](examples/tour.ipynb) shows each feature in a cell or two.

With an ftlc that has `-fnumber-file`, every kind of value lives on between cells. Without it, `std::function`, `shared_ptr` and
classes with virtual functions last one cell. Choose the compiler with `ftlc-kernel install --ftlc <path>` or the `FTLC` variable.

- End a cell with an expression without `;` to see its value. `jup::html`, `jup::svg`, `jup::markdown`, `jup::json` and `jup::display(mime, data)` show rich output.
- `plot(f, from, to)` draws a function, `plot(ys)` and `plot(xs, ys)` draw data, `bars(ys)` and `bars(names, ys)` draw bars. Change the cell and
  run it again to see the curve before in grey. `.title("...")`, `.xlabel("...")`, `.ylabel("...")` and `.height(300)` may follow.
- `auto n = slider("Each month", 0, 2000);` gives a slider in JupyterLab, and `stat("Total", n * 12)` a number in large type.
- `surface(f)` or `surface(rows)` shows `z = f(x, y)` twice: as a map with contour lines and as a shape to turn. Pointing at one marks the place in both.
- `animate(seconds, [&](Frame& f) { ... })` draws a picture for each moment `f.t`, with `f.circle`, `line`, `arrow`, `path`, `dots`, `trail`, `field`, `text`
  and others. Stop it, drag through time or slow it down; change a number, and the same moment of the new animation shows. [All of it](docs/design.md#surfaces-and-animations)
- Right-click a number in a cell that shows something to run the cell for a whole range of values; click a curve to take its value.
- Drag the number of a `stat` to find the input that gives it: the slider of the cell moves, or else a number like `double angle = 45;`.
- **Replay**, next to Live in the toolbar, goes through the selected cell step by step: values beside each line, and the history of each variable below.
  The arrow keys step, a click on a history goes there, and `n > 1000` in the search field finds the step where that happens. If the cell crashed,
  it starts at the last step before. Works for C++ and Python.
- **Live**, a button in the toolbar of the notebook, runs cells while you type, and the cells that use what they define. There is no run button to
  press, so leave it off for cells that delete files or send something.
- In JupyterLab, drag a number in a cell that shows a plot, and the plot follows. With Alt, this works in every cell. Escape undoes it.
- Tab after `.` or `->` lists members, also of local variables in the cell you are typing.
- `%vars` lists live variables, `%flags -O3` sets compiler options, `%reset` starts over.
- Names of the standard library work without `std::` and without an include: `vector<int> v; sort(v.begin(), v.end());`

## Other languages

A cell that starts with `%%sql`, `%%js`, `%%lua` or `%%py` is in that language and reads the C++ variables it names. A name after it stores the
result in a C++ variable with a matching type:

```cpp
struct Point { std::string label; double x; };
std::vector<Point> points{{"a", 1.5}, {"b", 2.5}, {"a", 3.5}};
double low = 1;
```
```
%%sql means
select label, avg(x) as mean from points where x > :low group by label
```
```cpp
means[0].mean      // means is a std::vector<means_row>
```

SQL is SQLite and always there; JavaScript (QuickJS) and Lua 5.4 come with the `languages` extra. Each keeps its own tables and variables
between cells. `plot`, `bars`, `surface` and `animate` work in JavaScript, Lua and Python too, and all three see SQL tables by name.
Python is the one the kernel runs on, with the packages installed there; data frames and matplotlib figures show as usual.
`%%c` compiles a C program, or just statements, with FTLC; it shares nothing with other cells. [Details](docs/design.md#other-languages)

### Rust, Swift, Go, Objective-C and other compiled languages

With their compiler installed, `%%rust`, `%%swift`, `%%go`, `%%objc`, `%%objc++`, `%%clang`, `%%clang++`, `%%gcc`, `%%g++` and `%%asm` cells work too, with
compiler options after the name. Statements run as a program; no `main` is needed. On macOS, a cell that exports C functions gives them to C++:

```
%%rust -O
#[no_mangle] pub extern "C" fn total(p: *const f64, n: usize) -> f64 {
    unsafe { std::slice::from_raw_parts(p, n) }.iter().sum()
}
```
```cpp
std::vector<double> v{1, 2, 3.5};
total(v.data(), v.size())      // 6.5, the vector is not copied
```

`%%clang++ -framework Accelerate` reaches libraries that FTLC cannot link. `%%fortran`, `%%d` and `%%cobol` run programs. So do `%%ada` and
`%%modula2`, which are not tested yet. [Details](docs/design.md#other-compilers)

## Agents

An MCP server gives an agent a live C++ session, with a time limit per cell and rollback after a crash:

```sh
uv pip install -e '.[mcp]'
claude mcp add ftlc -- "$PWD/.venv/bin/ftlc-kernel" mcp     # or this command in any other MCP client
```

Besides running code, it can try many values of a number at once (`try_values`) and find the one that gives a wanted result (`find_value`),
and list every change of every variable, up to a crash (`replay`).

`ftlc-kernel agent` does the same for programs: `{"code": "..."}`, `{"op": "vars"}` or `{"op": "reset"}`, one per line, with answers in JSON.

Cells run with your full rights: use a [sandbox](docs/design.md#sandbox) for an agent you do not watch.

## Tests

```sh
.venv/bin/python -m pytest tests     # about a minute; one part needs Chrome and is skipped without it
.venv/bin/python bench/latency.py    # about 30 s
```

## License

MIT ([LICENSE](LICENSE)), like FTLC itself.
