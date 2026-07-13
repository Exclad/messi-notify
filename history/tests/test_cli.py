from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from messi_history.cli import main  # noqa: E402


class CliTests(unittest.TestCase):
    def test_dry_run_makes_no_http_requests_and_prints_bounded_plan(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["dry-run", "--from", "2020-01-01", "--to", "20201231", "--max-snapshots", "5"])
        self.assertEqual(code, 0)
        plan = json.loads(output.getvalue())
        self.assertFalse(plan["network_access"])
        self.assertEqual(plan["max_snapshots_per_url"], 5)
        self.assertIn("limit=5", plan["cdx_requests"][0])


if __name__ == "__main__":
    unittest.main()
