"""JSON の仕様から PFD / P&ID を描く (PowerShell の関数 pfd から使う)

使い方:
    pfd spec.json -o out.svg             # SVG (既定は pfd.svg)
    pfd spec.json -o out.png             # PNG
    pfd spec.json -o out.pdf             # PDF
    pfd spec.json -o out.xlsx            # Excel の図形
    pfd spec.json --slide full -o slides/assets/flow.svg
    pfd --list-elements
    pfd --describe valve

中身はキットの skills/pfd/run.py (pfd.zip に同梱した Rust 版の pfd を使う)。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

KIT = Path(__file__).resolve().parent.parent
RUN = KIT / "skills" / "pfd" / "run.py"


def load_run() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pfd_skill_run", RUN)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str]) -> int:
    return int(load_run().main(argv))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
