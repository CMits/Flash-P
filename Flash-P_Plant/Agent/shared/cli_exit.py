"""
Run a script's ``main`` and print its exit code as the last line of output.

The orchestrator acts on some scripts' exit codes (Step 1.6: 0 / 1 / 2; the structure
check; the schema check) but reads their output through ``… 2>&1 | tail``, which hides
the code, and a hands-off run denies ``$?`` / ``${PIPESTATUS}``. With ``exit code: N`` as
the final line, the tail keeps it.
"""

from __future__ import annotations

import sys
from typing import Callable, NoReturn


def run(main: Callable[[], object]) -> NoReturn:
    """Call ``main()``; print ``exit code: N`` last and exit with N. A ``sys.exit`` inside
    ``main`` (argparse errors included) is reported the same way."""
    try:
        code = main()
    except SystemExit as e:
        code = e.code
    if code is None:
        code = 0
    elif not isinstance(code, int):          # sys.exit("message"): Python prints it, exits 1
        print(code, file=sys.stderr)
        code = 1
    sys.stderr.flush()
    print(f"exit code: {code}", flush=True)
    sys.exit(code)
