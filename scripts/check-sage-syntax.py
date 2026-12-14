#!/usr/bin/env python3
"""Preparse and compile a JSON batch of (path, source) pairs under Sage.

Sage executes this file in its own global namespace rather than as __main__.
"""

import json
import sys

from sage.repl.preparse import preparse_file


def main() -> int:
    errors = 0
    for path, source in json.load(sys.stdin):
        try:
            compile(preparse_file(source), path, "exec")
        except (SyntaxError, ValueError) as error:
            print(f"{path}: {error}", file=sys.stderr)
            errors += 1
    print(f"AI_REVIEW_CI_SAGE_SYNTAX_ERRORS={errors}")
    return 0


sys.exit(main())
