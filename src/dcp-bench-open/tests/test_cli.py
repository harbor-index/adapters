from pathlib import Path
import unittest
from unittest.mock import patch

from dcp_bench_open.main import main


class TestOutputDirectory(unittest.TestCase):
    def output_path(self, *args):
        argv = ["dcp-bench-open", "--source-dir", "source", *args]
        with patch("sys.argv", argv), patch("dcp_bench_open.main.DCPBenchOpenAdapter") as adapter:
            main()
            adapter.return_value.run.assert_called_once_with()
            return adapter.call_args.kwargs["output_dir"]

    def test_splits_use_separate_directories(self):
        self.assertEqual(self.output_path(), Path("datasets/dcp-bench-open"))
        for split in ("parity", "pilot"):
            with self.subTest(split=split):
                self.assertEqual(self.output_path("--split", split), Path(f"datasets/dcp-bench-open-{split}"))

    def test_explicit_directory_takes_precedence(self):
        self.assertEqual(self.output_path("--split", "parity", "--output-dir", "custom"), Path("custom"))

    def test_controls_cannot_replace_the_ordinary_tasks_by_default(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as raised:
            self.output_path("--control", "incorrect", "--overwrite")
        self.assertEqual(raised.exception.code, 2)
