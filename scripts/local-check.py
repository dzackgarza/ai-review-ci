#!/usr/bin/env python3
"""Run the shared candidate syntax checker from an existing checkout."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_review_ci.local_check import local_check

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("scope", choices=("staged", "push"))
local_check(scope=parser.parse_args().scope)
