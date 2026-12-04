"""Run `python -m <tool> ...` with the project's own environment (used by pre-commit).

GitHub Desktop and other git GUIs start the pre-commit hooks with whatever `python` is on
their PATH, usually the system Python without ruff or mypy ("No module named ruff"). This
script, which only needs the standard library, looks for the project's interpreter and runs
the tool with it:

1. the active virtual environment (`VIRTUAL_ENV`), when the hook runs from an activated
   terminal;
2. `.venv` in the repository root (`Scripts/python.exe` on Windows, `bin/python` elsewhere);
3. the interpreter running this script, as before.

    python tools/venv_run.py ruff check src tests app
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def candidates() -> list[Path]:
    found = []
    if venv := os.environ.get("VIRTUAL_ENV"):
        found.append(Path(venv))
    found.append(ROOT / ".venv")
    pythons = []
    for env in found:
        pythons += [env / "Scripts" / "python.exe", env / "bin" / "python"]
    return pythons


def interpreter() -> str:
    for path in candidates():
        if path.is_file():
            return str(path)
    return sys.executable


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: python tools/venv_run.py <module> [args...]", file=sys.stderr)
        return 2
    return subprocess.call([interpreter(), "-m", *argv], cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
