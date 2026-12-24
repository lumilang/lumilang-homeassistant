"""Load the e2e fixtures only in an e2e run: a unit run has neither their dependencies nor the stack."""

import os

if os.environ.get("E2E") == "1":  # scripts/e2e.sh sets it
    from .fixtures import ha, panel, stack  # noqa: F401
else:
    collect_ignore_glob = ["*"]
