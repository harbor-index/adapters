"""Check the agent and degraded trees produced by the MicroPerf CLI."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "src/microperf/main.py"


class TestPreparation(unittest.TestCase):
    def test_tracing_attribution_keeps_the_injected_implementation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rel = Path("hotelReservation/tracing/mux.go")
            original = root / "repo/strong-base/hotel/hotelreservation" / rel
            injected = root / "repo/instances/hotel/hotelreservation-c2" / rel
            original.parent.mkdir(parents=True)
            injected.parent.mkdir(parents=True)
            original.write_text("// upstream notice\nreference body\n")
            injected.write_text("// Copyright (c) microperf-benchmark contributors.\ninjected body\n")
            out = root / "tasks"
            subprocess.run(
                [sys.executable, CLI, "--microperf-root", root, "--output-dir", out, "--systems", "hotel"],
                check=True,
            )
            for folder in ("environment/system", "tests/degraded"):
                actual = out / "microperf-hotel-c2" / folder / rel
                self.assertEqual(actual.read_text(), "// upstream notice\ninjected body\n")


if __name__ == "__main__":
    unittest.main()
