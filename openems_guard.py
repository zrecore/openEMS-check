#!/usr/bin/env python3
"""Single-file shim: copy this file together with the openems_check folder, or just run it in place."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openems_check.guard import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
