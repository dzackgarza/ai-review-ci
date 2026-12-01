#!/usr/bin/env python3
"""Run the central focused test command without installing the QC package."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_review_ci.focused_test import main

sys.exit(main())

