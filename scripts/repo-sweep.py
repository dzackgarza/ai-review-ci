#!/usr/bin/env python3
"""Remove stale scratch, cache and build output that Git ignores in one repository."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_review_ci.repo_sweep import report, sweep_repository

report(sweep_repository(Path(sys.argv[1]).resolve()))
