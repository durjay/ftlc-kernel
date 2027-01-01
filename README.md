# ftlc-kernel

**C++ notebooks that answer in milliseconds.** Each cell is compiled to native code by [FTLC](https://rysana.com/ftlc), runs in a session that
stays alive, and shows its result before you have let go of the key. For people in Jupyter, and for agents over MCP.

[![Tests](https://github.com/durjay/ftlc-kernel/actions/workflows/tests.yml/badge.svg)](https://github.com/durjay/ftlc-kernel/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[![A number in a C++ cell is dragged and the plot follows; then a library in one line, surfaces, an animation, SQL, a crash and a replay](docs/media/demo.gif)](docs/media/demo.mp4?raw=true)

<p align="center"><sub>Recorded in JupyterLab in real time, nothing sped up. <a href="docs/media/demo.mp4?raw=true">Download it in full quality, with sound</a> (49 s, 7 MB).</sub></p>

## Why

- **Fast enough to play with.** A cell takes about 25 ms (Apple M5 Pro), the first as well as the fortieth. So you can drag a number and watch the plot follow.
- **Real C++23.** Optimized native code, not an interpreter. Classes, templates, lambdas and the standard library work as in any program.
- **Hard to break.** After a crash or an endless loop, the session is back to where it was before the cell. Your variables are still there.
- **C++ and 14 more languages.** SQL runs over your C++ containers without copying them, Python and JavaScript read your variables, and Rust can give
  functions to C++. [All of them](#languages)
- **Made for agents too.** The same live session, as an MCP server with time limits, rollback and suggested fixes.

## Install

You need an Apple silicon Mac or Linux (x86-64 or Arm), Python 3.12 or later, and a C compiler (`cc`).

```sh
curl -fsSL https://ftlc.sh | bash                      # the FTLC compiler
python3 -m venv ftlc && source ftlc/bin/activate       # or an environment you have
pip install jupyterlab "ftlc-kernel[languages]"
jupyter lab
```

It also works in [VS Code](docs/guide.md#vs-code), without dragging and Replay. In JupyterLab, choose **C++23 (FTLC)** (is it missing? [Here is why](docs/guide.md#problems)) and run your first cell:

```cpp
double omega = 3.0;
plot([&](double x) { return sin(omega * x) * exp(-x / 4); }, 0, 10)
```

Now drag the `3.0` sideways. [The tour](examples/tour.ipynb) shows every other feature in a cell or two.

## What you can do

| | |
|---|---|
| **Drag a number** | The plot follows while you drag. Right-click a number to see a whole range of values at once |
| **Drag a result** | Pull a `stat` to the value you want, and the kernel finds the input that gives it |
| **Plot and animate** | `plot`, `bars`, `surface` and `animate`, in C++, Python, JavaScript and Lua |
| **Replay** | Step through a cell forwards and backwards, or jump to where `n > 1000`. After a crash, see the last step before it |
| **Live** | Cells run while you type, and so do the cells that depend on them |
| **Use libraries** | `%use json`, `%use eigen`, `%use ./mylib` or any on GitHub that FTLC can compile, and it is there in the same cell |
| **Leave out the boilerplate** | `vector<int> v; sort(v.begin(), v.end());` works without `std::` and without an `#include` |

The [guide](docs/guide.md) explains each of them.

## Languages

A cell without a first `%%` line is C++. The others start with their name:

| | Languages |
|---|---|
| **Share data with C++**: read its variables by name, and store results in new ones | SQL `%%sql`, Python `%%py`, JavaScript `%%js`, Lua `%%lua` |
| **Give functions to C++** on macOS, and run as programs elsewhere | Rust `%%rust`, Swift `%%swift`, Objective-C `%%objc`, Objective-C++ `%%objc++`, C `%%clang` `%%gcc`, C++ of other compilers `%%clang++` `%%g++`, assembly `%%asm` |
| **Run as programs** | Go `%%go`, Fortran `%%fortran`, D `%%d`, COBOL `%%cobol`, C with FTLC `%%c` |

```
%%sql longest
select city, max(km) as km from rides group by city
```
```cpp
longest[0].km      // longest is a std::vector of structs
```

The compiled ones use the compiler on your machine. [What each of them needs](docs/guide.md#other-languages)

## Agents

Give an agent a C++ session it can keep, with a time limit for each cell and a rollback after a crash:

```sh
pip install "ftlc-kernel[mcp]"
claude mcp add ftlc -- "$(which ftlc-kernel)" mcp      # or this command in any other MCP client
```

It can run code, try many values of a number at once, search for the input that gives a wanted result, and replay a run: when did `total` last change
before the crash, and what was everything else then?
Cells run with your full rights, so use a [sandbox](docs/design.md#sandbox) for an agent you do not watch.

## Good to know

- With FTLC releases up to 0.5.9, a variable that holds a `std::function`, a `shared_ptr` or an object with virtual functions lasts for one cell. The
  kernel says so when it happens. [Why](docs/design.md#values-that-hold-code)
- A rollback covers memory, not files or the network.
- It runs on Apple silicon Macs and on Linux, x86-64 and Arm. Windows is open, and [help is welcome](CONTRIBUTING.md#another-platform). Intel Macs
  need a version of FTLC first. [All limits](docs/design.md#limits)

## Documentation

- [Guide](docs/guide.md): how to use everything
- [Design](docs/design.md): how it works, what it costs, and where it ends
- [Changelog](CHANGELOG.md)

## Contributing

Bug reports, ideas and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems [in private](SECURITY.md).

## License

[MIT](LICENSE). Copyright (c) 2026 Durjay Mishra
