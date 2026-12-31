# Security

## Report a problem

Please do not open a public issue. Use [Report a vulnerability](https://github.com/durjay/ftlc-kernel/security/advisories/new), which only the maintainers can read.
Say what an attacker can do and how to repeat it. Fixes go into the newest version.

## What to expect of it

ftlc-kernel runs code, with all the rights of the user who started it. That is its purpose, and not a vulnerability by itself.

- The rollback after a crash covers memory. It is not a sandbox: files, the network and other programs are not undone.
- For an agent you do not watch, use the [sandbox](docs/design.md#sandbox), or better a container or a virtual machine without credentials in it.

These would be vulnerabilities:

- Opening a notebook runs code without anybody running a cell.
- Output of a cell runs scripts in JupyterLab beyond what Jupyter allows.
- Another user of the same machine can reach the session or its files.
