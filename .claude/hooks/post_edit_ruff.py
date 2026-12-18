"""PostToolUse hook (Edit|Write): format and lint the Python file just edited.

Exit 2 sends the remaining ruff errors back to Claude on stderr.
F401 is reported but never auto-fixed, so an import added one edit before
its first use isn't deleted; CI's `ruff check` still catches unused ones.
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


def _run_uv(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", *args],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    payload: dict[str, Any] = json.load(sys.stdin)
    path = Path(payload.get("tool_input", {}).get("file_path", ""))
    if path.suffix != ".py" or not path.is_file():
        return 0
    if not path.resolve().is_relative_to(PROJECT_DIR):
        return 0

    results = [
        _run_uv(["ruff", "format", str(path)]),
        _run_uv(["ruff", "check", "--fix", "--unfixable", "F401", str(path)]),
    ]
    failed = [result for result in results if result.returncode != 0]
    if not failed:
        return 0
    for result in failed:
        sys.stderr.write(result.stdout + result.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
