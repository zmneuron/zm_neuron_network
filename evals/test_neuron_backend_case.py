"""Verify the minimal NEURON backend case against the installed simulator."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]


class NeuronBackendCase(unittest.TestCase):
    def test_actual_neuron_run_or_explicit_block_state(self):
        try:
            import neuron  # noqa: F401
        except Exception as exc:
            message = str(exc)
            self.assertTrue("hoc" in message.lower() or "dll" in message.lower(), message)
            return
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary) / "neuron_case"
            command = [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(SKILL / "evals/neuron_backend_case.py"),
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
            self.assertEqual(result["backend"], "NEURON")
            self.assertEqual(result["section"]["nseg"], 1)
            self.assertGreaterEqual(result["recording"]["sample_count"], 700)
            self.assertAlmostEqual(result["recording"]["start_ms"], 0.0, places=9)
            self.assertAlmostEqual(result["recording"]["end_ms"], 20.0, places=9)
            self.assertGreater(result["recording"]["peak_mV"], result["recording"]["initial_mV"])
            self.assertTrue((workspace / "result.json").is_file())


if __name__ == "__main__":
    unittest.main()
