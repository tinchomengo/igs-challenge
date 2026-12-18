"""Stop hook: Claude can't end its turn while tests are red.

Exit 2 keeps Claude working and sends the pytest failure on stderr.
When `stop_hook_active` is true Claude is already continuing because of this
hook, so it exits 0 at once: a test that can't be fixed never causes a loop.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(
    os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2]
).resolve()
MAX_OUTPUT_LINES = 60


def main() -> int:
    payload: dict[str, Any] = json.load(sys.stdin)
    if payload.get("stop_hook_active"):
        return 0

    result = subprocess.run(
        ["uv", "run", "pytest", "-q", "-x"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return 0
    output = (result.stdout + result.stderr).splitlines()[-MAX_OUTPUT_LINES:]
    sys.stderr.write("Tests are failing; fix them before stopping.\n")
    sys.stderr.write("\n".join(output) + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
