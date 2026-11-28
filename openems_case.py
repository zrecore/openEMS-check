#!/usr/bin/env python3
"""Shim: runs openems_check/case.py with the same command line (copy it with the openems_check folder)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openems_check.case import main  # noqa: E402

if __name__ == "__main__":
    main()
