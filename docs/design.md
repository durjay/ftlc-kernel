# How ftlc-kernel works

For people who want to change it, or to know why something is the way it is. How to use it is in the [guide](guide.md).

FTLC is a batch compiler: it has no incremental mode, no shared libraries and no working `dlopen`. ftlc-kernel compiles each cell as
its own small program, then loads that program into a process that stays alive. Numbers are medians on an Apple M5 Pro with macOS 27.2 and FTLC 0.5.5.

| Step of a cell | ms |
|---|---|
| Split and generate | 0.2 |
| `ftlc -O1`, process start included | 15-22 |
| Fork, load, report | ~1 |
| **Total in the engine**, the same at cell 1 and cell 40 | **~24** |
| **Through Jupyter** | **~28** |

Starting a new binary instead of loading it would add about 100 ms per cell on macOS, which checks every new executable.

## Parts

| File | Job |
|---|---|
| `split.py` | Sorts a cell into includes, declarations, functions, variables, statements and a last expression to show. Reads tokens only; FTLC does all checking |
| `engine.py` | The session: finds what a cell needs, generates its program, compiles it, runs it, keeps the result |
| `prelude.hpp` | Included in each cell: variable slots, heap, display functions, type checks |
| `plot.hpp`, `plot.py` | `plot`: the cell samples and sends numbers, Python draws the SVG |
| `scene.hpp`, `scene.py`, `frame.py` | `surface` and `animate` for C++, their pictures, the same for Python, JavaScript and Lua; `views.js` draws them |
| `runner.c`, `runner_macos.h`, `runner_linux.h` | The live process and the loaders |
| `complete.py` | Member completion: finds the expression before the cursor and where to ask about it |
| `replay.py`, `replay.hpp` | Records each change of a variable |
| `fastsql.py`, `sql.hpp` | Scans of C++ containers for SQL cells |
| `languages.py`, `worker.py`, `share.hpp`, `prelude.js`, `prelude.lua` | SQL, JavaScript and Lua cells |
| `native.py`, `native.hpp` | Cells for other compilers |
| `kernel.py` | Jupyter kernel |
| `names.py`, `explore.py` | Names without `std::`; ranges and wanted results |
| `export.py` | A notebook as one page; draws with the `views.js` of `labextension/` |
| `labextension/` | JupyterLab extension for dragging numbers: one plain JavaScript file, no build |
| `mcp_server.py`, `tools.py`, `attach.py` | MCP server; what its tools do; the way into an open notebook |
| `__main__.py` | Commands; JSON-lines interface for agents |

## Cells

- **Declarations** are kept as text and compiled again with the cells that need them. Redefining a function also changes its callers.
- **Variables** are live objects in numbered slots. A cell binds only the ones it can reach by name.
- **Statements** run once, in order.
- If a cell does not compile, nothing changes. After an uncaught exception, what ran before the throw is kept, as in Python.
- A cell with a `main` runs as a program.
- `#line` moves the position of a diagnostic but not of its suggested fixes, so the engine maps those itself.

## Running a cell

| | macOS arm64 | Linux x86-64 and arm64 |
|---|---|---|
| Load | Copy segments, rebase, bind | Copy segments; a `-pie` program relocates itself |
| Enter | Call the entry point | Build arguments and auxiliary vector on a stack, then jump |
| Return | `_exit` is bound to a `longjmp` | A seccomp filter traps `exit_group` from cell addresses |
| Heap | libSystem's | The runner's own, without thread-local state |

- **One heap.** The prelude's `malloc` family calls the runner, so memory from one cell can be freed in another.
- **Old programs stay mapped**, so pointers to literals and running threads stay valid.
- **Rollback.** The runner forks before each cell. After a success the child is the session; after a crash or interrupt the parent
  goes on. `fork` copies only one thread, so a session with live threads runs without this protection.

## Plots

`plot` sends numbers, 1001 points for a function, and the kernel draws them. The cell stays small to compile: about 15 ms in all at `-O0`,
23 ms at `-O1`. Of long data, the lowest and highest value of each of 1000 stretches are sent, so spikes stay visible.

- `plot.hpp` is compiled only into programs that say `plot`. A `plot` of your own hides it; `jup::plot` always works.
- The kernel keeps the last plots of each cell, and shows the curve from before the last change in grey.
- A plot is drawn at the end of the statement that makes it, so labels can follow it. One kept in a variable is drawn when the variable is shown.
- JupyterLab gets the values along with the picture and shows the one under the mouse. The picture stays an image, so nothing in a notebook from
  somebody else can run through it.
- The MCP server gives the range, the extremes and a few points in words in place of the picture.

## Other languages

`%%sql`, `%%js` and `%%lua` cells run in one Python process beside the C++ session, with SQLite, QuickJS and Lua 5.4 inside. It forks before
each cell like the runner does, so a crash, an interrupt or a trial leaves it as it was. A cell takes about 1 ms, or 25 ms if it reads C++
variables, because reading them compiles a small program. 100,000 structs take about 100 ms.

C++ is the hub: the languages do not see each other's variables, but JavaScript, Lua and Python can read the tables of SQL. A `%%sql` cell that runs again
first drops the tables it made. `%%c` cells are programs of their own, compiled by FTLC as C.

- **Reading.** The engine looks for names of C++ variables in the cell and sends those as JSON. The names and types of struct fields come
  from FTLC. What arrives is a copy: changing it is an error in SQL and JavaScript, and is lost in Lua.
- **SQL** sees a container as a table: one column per field, `value` for plain elements, `key` first for a map. Nested values are JSON text.
  A query over one container is not given a copy of it. `fastsql.py` turns its `where`, `group by` and sums, or its first rows for `limit`, into a C++ loop
  (`sql.hpp`) that makes a small table, and SQLite runs the rest of the query over that. On a million rows this takes about 40 ms in place of more than a second,
  most of it compiling. Joins, subqueries, windows and whatever the C++ side cannot do exactly like SQLite (it does not compile, or throws) use a copy as before.
  `tests/test_fastsql.py` compares both ways, also on random queries (`SQL_SEED`, `SQL_RANDOM`).
  `:name` is the value of a C++ variable.
- **Storing.** After `%%js name`, the value of the last expression (in SQL the last rows) becomes the C++ variable `name`. Its type follows from
  the values: `long long`, `double`, `bool`, `std::string`, `std::vector`, a struct for objects, `std::optional` where some are missing.
  Values that mix numbers and text have no such type and are an error. An empty result has text columns.
- **Own names win.** If the language has a variable or table of the same name, it uses that one.
- JavaScript has no browser or Node functions: no `fetch`, timers or modules. `let`, `const` and `class` at the top of a cell act like `var`, so a
  cell can run again. Whole numbers above 2^53 from C++ are rounded there.
- C++ functions cannot be called from the other languages.

**Python** (`%%py`) runs in a process of its own that does not fork, because on macOS numpy's matrix functions and `urllib` crash in a fork. So it behaves
like any Python kernel: interrupting raises `KeyboardInterrupt` and keeps the variables, and a crash loses those of Python but not of C++. If the cell
does not stop within two seconds, the process is ended. Trials do fork; if a library cannot take that, the trial says so and nothing is lost.
Structs arrive as dicts that also allow `row.hour`. Lists, dicts, dataclasses, numpy arrays and data frames can become C++ variables.

## Names without std::

FTLC first compiles the cell as written. If it does not know a name, and the name is one of about 160 in `names.py`, the kernel adds the include and a
`using std::name;` and compiles again, about 8 ms once per name and session. A cell that compiles by itself never changes its meaning. If a later
cell defines the name itself, as in `int max = 3;`, older cells go on meaning the one of `std`.

## VS Code

The extension in `vscode/` shares `views.js` with JupyterLab: `renderer.js` draws the outputs with it, and `player.js` is Replay in the bottom panel.
`extension.js` and `replay.js` change the code, mark its lines and talk to the kernel. The two sides send each other messages.

- Microsoft's Jupyter extension lets another one run code in an open kernel, but not add metadata or see the reply. So the code starts with a line `%ftlc {...}`,
  and the reply comes as an output of the type `application/vnd.ftlc.reply+json`. Such runs do not count as executions of a cell.
- No extension hears the mouse in the code of a cell. So the numbers to drag stand below the plot.
- While something is dragged, only the picture on the screen changes. The notebook gets its output from the real run at the end.
- **Live.** No extension can put outputs into a cell. So the kernel runs the cell once and keeps its outputs, and VS Code's own run of the cell then
  shows them without running it again. After a run of the user it asks the kernel which cells fell behind, as it sees no replies.
- **Names of outputs.** When a cell runs again quickly, VS Code puts the new output in the place of the old one, which changes its id for extensions but not for what draws it.
  So the kernel names each output in `transient`, a field of Jupyter's protocol that is not meant to be saved.
- The kernel's language has to stay `c++`: VS Code runs the cells of a notebook only with a kernel of the language it was saved with.

## Libraries and input

FTLC links only what it compiles, so `%use` ([libraries.py](../ftlc_kernel/libraries.py)) adds folders to search and source files to each compile. That is
fast enough to need no cache of object files: a small cell compiles in 21 ms, and in 58 ms with the 30 sources of yaml-cpp (Apple M5 Pro).

- **Known libraries** are pinned to a commit, since a tag can be moved. The archives of GitHub and GitLab name their commit, and another one is refused.
- For a version you name, the kernel notes its commit at the first download and stays with it.
- Links in an archive are left out, and so is every path that leaves its folder. Nothing of a library runs at download, but its code runs with your rights once a cell uses it.
- A file named `VERSION` would be taken for `<version>` on a disk that ignores capitals. Such files are hidden from the search.
- A library is compiled once when it is added, so that a broken one fails there and not in every later cell.
- Trials and live runs download nothing.

**`std::cin`** reads a file that is the standard input of all cells. When it is at the end, the cell sends a frame as for an output and waits; the kernel
asks the front end, appends the line and answers. What a cell leaves unread is dropped.

C's functions read the same file through replacements of our own (`input.h`, for C++ and `%%c` cells), as FTLC's C library has no `funopen` or
`fopencookie` to make such a stream. `getline` and `read` are defined anew instead of renamed by a macro, so `cin.getline` and `file.read` stay what they
are. As it is a file, a `scanf` that reaches the end too early can go back and start over with one line more, so its values may come on several lines.
`read` asks only where a cell names `stdin` or reads from descriptor 0. Programs of other compilers, as in `%%rust`, get no input.

## Live notebooks

With Live on, a cell runs 150 ms after the last key. The reply names the cells that use what it defined, and those run next, in the order of the
notebook, each once per change. While a cell does not compile, its last good output stays.

- **Changes to other cells.** `v.push_back(3)` must not run once per key. Before an automatic run, the kernel compiles the cell with the variables of
  other cells `const`, about 8 ms, only for cells that reach such variables. If that fails, the run is a trial: its output shows, and its effect
  is dropped. When the cell that defines `v` has run since, the change is made, once.
- FTLC (last tried: 0.6.1) accepts `std::fill`, `std::copy` and some other algorithms on `const` data, so calls of those are looked for by name.
- **Not seen:** changes through a pointer, and in JavaScript, Lua and Python changes to variables of other cells.
- Files, the network and other programs are not undone. That is why Live is off until switched on; the notebook remembers it.
- A run nobody asked for is stopped after 5 seconds.
- Which cells use a name goes by the words in them, so a word in a comment can cause a run too many.

A slider runs its cell as a trial while it moves and for real when it is let go. The kernel keeps its position until it restarts.

## Dragging numbers

While a number is dragged, the extension sends the cell again each time the text has changed and the last run has ended, so runs never queue up.

- These runs are trials: the runner lets the cell finish, then ends its process, and the process from before the cell goes on. This adds about
  1 ms. `v.push_back(3)` therefore happens once, when the mouse button is released and the cell runs for real. Files and network are not undone.
- Trials compile at `-O0`, which is faster, except for cells that ran longer than 10 ms that way.
- Only cells that show a plot react to plain dragging, because every step runs the cell. Alt allows it in the others.
- With live threads there is no process to return to, so trials are refused.

## Other compilers

FTLC does not link objects of other compilers. So a cell of another language is one of two things, and `native.py` decides which by reading its tokens:

- **A program** runs in a process of its own and shares nothing. Rust, Go, D, Fortran, COBOL, C, C++ and Objective-C statements without a `main` are put in one; Go gets the
  imports of common packages it uses.
- **A library**, if the cell exports C functions: `#[no_mangle] pub extern "C" fn` in Rust, `@_cdecl` in Swift, functions in C and Objective-C, `extern "C"` in C++,
  and in assembly a comment with the type, `// int add(int, int);`. The runner loads it, and the session gets a C++ function for each. A call costs what a
  call through a pointer costs. Parameters and results are numbers and pointers to numbers. Variables of the library live on between cells until its code changes.

Limits:

- Libraries work on macOS only. The Linux loader keeps thread-local storage of the C library away from cells, which other languages need.
- Go is only for programs: its runtime starts threads, and with those a session has no snapshots.
- The first build takes 0.1 to 1 second, depending on the compiler. The same code is not built twice in a session, unless it includes other files.
- Ada and Modula-2 follow the documentation of their compilers; nobody has run them here. Fortran, D and COBOL cells are only programs.
- `%%gcc` and `%%g++` on macOS take the GCC of Homebrew if it is there. The `gcc` that comes with macOS is clang.

## Replay

`replay.py` puts a call after each statement of the cell that changes a variable, in the same line, and runs the result once as a trial. `n = n / 2;`
becomes `n = n / 2; jup_rec(1, 0, n);`. There is no debugger and no debug information, so this takes as long as any other run plus about 10 ns per step.

- What changes is read from the shape of the code, like in `split.py`: assignments, `++`, declarations, arguments, loop variables, `v.push_back(x)`.
  Changes through a function that takes a reference show up where that function assigns, if it is in the same cell.
- After a change of a part, such as `v[0] = 9`, all of `v` is written down too, if it is shown anywhere. Of a long container, that is the first 8 values.
- If FTLC does not take one of the calls, that one is left out and the cell compiled again.
- The steps go to a file in shared memory. So they are there up to the last one after a crash, an exception or a stop.
- A cell is ended after 50,000 steps. `constexpr` functions, `#if` parts and code of other cells are not recorded.
- Python cells use `sys.settrace`: after each line, the variables that differ.

## Surfaces and animations

```cpp
double x = 4, y = 0, vx = 0, vy = 1.1;
animate(6, [&](Frame& f) {                       // seconds; a third argument sets the pictures per second, 30 by default
  double r = hypot(x, y);
  vx -= 8 * x / (r * r * r) * f.dt, vy -= 8 * y / (r * r * r) * f.dt, x += vx * f.dt, y += vy * f.dt;
  f.circle(0, 0, .5, "yellow");
  f.trail(x, y, "blue", 2);                      // where it was in the last 2 seconds
});
```

- **Frame.** `t`, `dt`, `number`; `view(x0, x1, y0, y1)` sets what is visible, at first -8 to 8 and -4.5 to 4.5 with y upwards; `circle`, `ring`, `rect`, `line`,
  `arrow`, `path`, `area`, `dots`, `text`, `trail`, and `field(columns, rows, value, lo, hi)` for values as colors. Points are anything with `x` and `y`, pairs, or arrays.
- **Colors** go by name (`"ink"`, `"blue"`, `"orange"`, ...) and suit light and dark notebooks. `"#ff8800"`, `Color(r, g, b)` and `hue(0.3)` are fixed. `"blue 50%"` is half transparent.
  Usual names such as `"purple"`, `"grey"` or `"cyan"` mean the nearest of these.
- **Python, JavaScript and Lua** have the same `animate`, `surface` and `hue`, with the same drawing: `animate(6, f => { f.circle(0, 0, .5, "yellow"); });`. In Python also
  `@animate(6)` before a function. The options of a surface come last there: `surface(f, -3, 3, zlabel="height")`, `{zlabel: "height"}` in JavaScript, `{zlabel = "height"}` in Lua.
- **An animation is recorded, not live.** The cell computes all pictures at once, which takes milliseconds, and JupyterLab plays them. So one can go back
  in time, it plays without a kernel, and a crash at picture 40 leaves 40 pictures. The price: it cannot react to the mouse. Sliders and dragged numbers do that.
- Drawings of more than 12 MB lose every second picture, and the output says so. The cell stops drawing after 32 MB.
- A surface of a function has 121 x 121 values; of larger data, the notebook gets every n-th value.
- Elsewhere than in JupyterLab: a map for a surface, six moments for an animation. Agents get the extremes and a small table, or what is where at five moments.

## Ranges and wanted results

`explore.py` runs one cell many times as trials. Each value is a program of its own, so whatever the number means, also an array size, just works.

- **Range.** Right-clicking a number runs the cell for 33 values, by default from 0 to twice the number, in about half a second. Curves are drawn while
  more arrive. A number the cell shows is drawn against the values. Whole numbers stay whole.
- **Wanted result.** Dragging a `stat` searches for the input: first two values around the target, then regula falsi between them, about 6 programs for
  a slider and 2 more for each further step of the same drag. The input is a slider if one matters, or else the first `name = number` that does.
  The answer is one of the steps of the input, so it can miss the target a little; if no value reaches it within 3 seconds, the closest one found is taken and the cell says so.
  A result that jumps, or that rises and falls, can have answers that are not found.
- A single run may take 1 second and a range 5. Values that fail are counted and left out.
- Files and network are not undone, and here a cell runs dozens of times.
- For agents, the MCP tools `try_values` and `find_value` do the same and answer with a table or a sentence.

## Completion

FTLC has no completion mode, but it reports every unknown member of a program in one run. After `expr.` or `expr->`, the engine asks about
a few hundred names at once (`r.push_back(); r.zip(); ...`) with `-fsyntax-only`; those FTLC does not reject are the members. Nothing runs.
This takes about 10 ms.

- The names come from the session, the cell, included headers and a list for the standard library, which FTLC has built in.
- The question stands where the cursor is, so local variables, parameters and `this` work. Text after the cursor only adds names.
- A name that cannot exist is asked last. If FTLC does not reject it, it stopped early, and nothing is offered.
- Nothing is offered for a type that depends on a template parameter, or after `::`.
- Inside a lambda private members show too, because FTLC accepts them there.

## Values that hold code

FTLC stores vptrs and function pointers as small numbers, assigned per build. Without care, a value from an earlier cell could call
the wrong function.

**With an ftlc that has `-fnumber-file`** (no release has it yet, up to 0.6.2), the numbers stay the same for the session and every kind of value
is kept. The engine checks for the option at start.

- A lambda made in a statement is not part of later cells. The engine compiles such code again, switched off, word for word:
  FTLC names a closure after the text of the declaration around it. Cells that keep lambdas therefore get slower, from 26 ms to 46 ms after 60 of them.
- If a redefinition breaks that code, it goes with a warning, and calling it throws `std::bad_function_call`.
- If a class with virtual functions changes its layout, old objects behind a base pointer cannot be used or deleted. Trying to
  stops the cell, which is rolled back. Run the cell that defines the variable again.

**Without the option**, the prelude looks through each variable's type. One that holds a vptr, function pointer, `std::function`,
`shared_ptr` or `any` works within its cell and is then dropped, and a later use says why. A `void*`, or a virtual object owned only
by raw library storage, is not detected.

In both cases, using a variable whose class was redefined with another layout is a `StaleVariable` error.

## Limits

- A rollback covers memory, not files or the network.
- Without `-fnumber-file` in FTLC, a variable that holds a `std::function`, a `shared_ptr` or an object with virtual functions lasts for one cell. The kernel says so when it happens. [Why](#values-that-hold-code)
- Function-local `static`s, `rand()` and the format settings of `std::cout` start over in each cell, and so do variables inside libraries.
- Replaced variables are leaked, since something may still point at them. `%reset` frees everything.
- The loaders rely on details of the executables FTLC writes. The macOS one stops with an error on a layout it does not know.
- On Linux, the speed has only been measured in a virtual machine with Arm on an Apple silicon Mac: about 20 ms for a small cell at `-O1`. Inside a cell, `sudo` does not work there.
- On arm64 Linux, FTLC itself is still experimental, and only systems with 4 KB pages have been tested; the loader is written for 16 and 64 KB too.
- Windows and the browser are not supported yet: each needs [a loader of its own](../CONTRIBUTING.md#another-platform). FTLC has no version for Intel Macs.

## Agents

`ftlc-kernel mcp` is an MCP server on stdin and stdout, with one session per process.

| Tool | Does |
|---|---|
| `run(code, timeout_seconds = 30, input = "")` | Runs a cell, where `std::cin` reads `input`. Answers with the status, output, value, diagnostics and a suggested fix; PNG, JPEG, GIF and WebP come as images |
| `replay(code, show = 40, find, first, last)` | [Every step](#replay) of a run: a summary and the first and last steps, or those that `find` (`total`, `total > 1000`) or `first` and `last` name, with the state after them. Calls with the same code look at the same run until the session changes |
| `variables()` | Name and value of every live variable |
| `reset()` | Starts over |

- A cell that takes too long, or whose request is cancelled, is stopped and rolled back. When the client goes away, so does its cell.
- Of long output, the start and the end are returned, about 20,000 characters in all.
- Calls take turns.

**In an open notebook** (`ftlc-kernel mcp --notebook`), the server has no session. Each kernel leaves a note in Jupyter's runtime folder that names its connection
file and its notebook; the server connects with that file, as Jupyter itself does. No port is opened for it, and whoever can read the file could use the kernel before.

- The kernel runs `tools.py` itself, always as a trial. So an agent sees results in the time a cell takes, and its changes to variables are dropped.
- A suggested cell waits in the kernel. The page hears that there is one and takes it, so it appears once, or the agent is told that no page took it.
- VS Code tells extensions nothing about what others ask of a kernel. Ours looks for a cell when the kernel was busy though neither a cell nor the extension had asked it.
- A request names the time until which somebody waits for it. If the notebook was busy for longer, it is not run late.

`ftlc-kernel agent` is the same for programs: it answers each JSON line with one JSON line. The Jupyter reply carries the same object under `ftlc`.

- `status` is `ok`, `compile_error`, `runtime_error`, `crash`, `interrupted`, `incomplete` or `internal`.
- Other fields: `diagnostics`, `fixed_code`, `defined`, `not_kept`, `warnings`, `timing_ms`, `rolled_back`, and the output.
- Suggested fixes are returned, never applied.

### Sandbox

Cells run with the user's full rights, and rollback covers memory only, not files or the network. An MCP client that sandboxes its own shell
commands does not necessarily sandbox its MCP servers.

On macOS, [sandbox.sb](sandbox.sb) blocks the network, writes outside temporary folders, and reading the home folder. Its first lines show how to use it.
It limits mistakes; it is not a wall against hostile code. For that, and on Linux, use a container or a virtual machine without credentials in it.

## Prior art

- [evcxr](https://github.com/evcxr/evcxr/blob/main/evcxr/HOW_IT_WORKS.md) (Rust) also pairs a batch compiler with a live process, through shared libraries.
- [xeus-cpp](https://github.com/compiler-research/xeus-cpp) uses clang-repl, a truly incremental compiler.
