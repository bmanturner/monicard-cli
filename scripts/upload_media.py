#!/usr/bin/env python3
from __future__ import annotations

import sys

import _bootstrap  # noqa: F401
from files import main


if __name__ == "__main__":
    sys.argv.insert(1, "upload")
    main()
