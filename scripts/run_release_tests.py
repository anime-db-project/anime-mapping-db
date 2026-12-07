"""Run fixture-based tests without deployment-specific source settings."""

from __future__ import annotations

import os
import subprocess
import sys


def main():
    # Source specifications are evaluated at import time. Strip deployment
    # settings before starting the test interpreter, not after discovery.
    # Do not expose production permission flags or API tokens to fixtures.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("MAPPINGS_", "MAPPING_"))
    }
    return subprocess.call(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", *sys.argv[1:]],
        env=env,
    )


if __name__ == "__main__":
    raise SystemExit(main())
