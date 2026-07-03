#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path = [str(SRC), *[path for path in sys.path if Path(path or ".").resolve() != SCRIPT_DIR]]

shadow = sys.modules.get("monicard")
if getattr(shadow, "__file__", None) == str(Path(__file__).resolve()):
    del sys.modules["monicard"]

from monicard.cli import main


if __name__ == "__main__":
    main()
