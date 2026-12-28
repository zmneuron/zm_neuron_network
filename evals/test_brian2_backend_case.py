"""Verify the minimal Brian2 backend case against the installed simulator."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]


class Brian2BackendCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if shutil.which(sys.executable) is None:
            raise unittest.SkipTest("Python executable is unavailable")
        try:
            import brian2  # noqa: F401
        except Exception as exc:
            raise unittest.SkipTest(f"Brian2 is unavailable: {exc}")

    def test_actual_brian2_run_and_readback(self):
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary) / "brian2_case"
            command = [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(SKILL / "evals/brian2_backend_case.py"),
                "--workspace",
                str(workspace),
            ]
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf8",
                cwd=SKILL,
                timeout=45,
            )
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            result = json.loads(completed.stdout)
            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["backend"], "Brian2")
            self.assertEqual(result["network"]["cell_count"], 4)
            self.assertGreaterEqual(result["recording"]["sample_count"], 900)
            self.assertGreater(result["recording"]["spike_count"], 0)
            self.assertEqual(result["recording"]["spike_cells"], [1, 2, 3])
            self.assertTrue((workspace / "result.json").is_file())


if __name__ == "__main__":
    unittest.main()
