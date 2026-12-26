"""Set WHATWORKEDBENCH_ARCHIVE to the pinned tar.gz for integration tests."""

import io
import json
import os
import runpy
import sys
import tempfile
import tomllib
import unittest
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import Mock, patch

from whatworkedbench.adapter import WhatWorkedBenchAdapter, budget_for, download_archive
from whatworkedbench.main import main

ARCHIVE = os.environ.get("WHATWORKEDBENCH_ARCHIVE")


class GenerationTests(unittest.TestCase):
    def test_cli_output_directories(self):
        for args, expected in [
            ([], "datasets/whatworkedbench"),
            (["--split", "sanity"], "datasets/whatworkedbench-sanity"),
            (["--split", "parity"], "datasets/whatworkedbench-parity"),
            (["--split", "parity", "--output-dir", "custom"], "custom"),
        ]:
            with (
                self.subTest(args=args),
                patch.object(sys, "argv", ["whatworkedbench", *args]),
                patch("whatworkedbench.main.WhatWorkedBenchAdapter") as adapter,
            ):
                main()
                self.assertEqual(adapter.call_args.kwargs["output_dir"], Path(expected))
                adapter.return_value.run.assert_called_once_with()

    def test_budget(self):
        for dim, family, expected in [
            (4, "classification", 8),
            (6, "classification", 20),
            (6, "beat_detection", 32),
            (6, "graph_link_prediction", 32),
        ]:
            self.assertEqual(
                budget_for({"dimensions": dim, "family": family}), expected
            )

    def test_retry_interrupted_download(self):
        responses = [IncompleteRead(b"truncated"), io.BytesIO(b"complete")]
        with (
            patch("whatworkedbench.adapter.urlopen", side_effect=responses),
            patch("time.sleep"),
        ):
            self.assertEqual(download_archive(), b"complete")

    def test_rejects_unpinned_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "untrusted.tar.gz"
            archive.write_bytes(b"test")
            with self.assertRaisesRegex(ValueError, "checksum"):
                WhatWorkedBenchAdapter(Path(tmp), archive=archive).run()


@unittest.skipUnless(ARCHIVE, "requires WHATWORKEDBENCH_ARCHIVE")
class EpisodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        WhatWorkedBenchAdapter(cls.root, archive=Path(ARCHIVE), split="parity").run()
        cls.broker = cls.root / "spambase/environment/broker"
        with (
            patch.object(sys, "path", [str(cls.broker), *sys.path]),
            patch.dict(sys.modules),
        ):
            cls.Session = runpy.run_path(str(cls.broker / "server.py"))["Session"]

    def setUp(self):
        self.session = self.Session(
            self.root / self._testMethodName, self.broker / "reference.json", 8
        )
        self.action = self.session.dispatch
        self.action("status")  # Harbor readiness probe

    def test_split_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            full = Path(tmp) / "full"
            archive = Path(ARCHIVE)
            WhatWorkedBenchAdapter(full, archive=archive).run()
            marker = full / "spambase" / "keep"
            marker.touch()
            for selection in (
                {"split": "parity"},
                {"split": "sanity"},
                {"limit": 1},
                {"task_ids": ["spambase"]},
            ):
                with (
                    self.subTest(selection=selection),
                    self.assertRaisesRegex(ValueError, "separate --output-dir"),
                ):
                    WhatWorkedBenchAdapter(
                        full, archive=archive, overwrite=True, **selection
                    ).run()
                self.assertTrue(marker.exists())
                self.assertEqual(len(list(full.glob("*/task.toml"))), 36)
            sanity = Path(tmp) / "sanity"
            WhatWorkedBenchAdapter(sanity, archive=archive, split="sanity").run()
            sanity_names = {p.parent.name for p in sanity.glob("*/task.toml")}
            parity_names = {p.parent.name for p in self.root.glob("*/task.toml")}
            self.assertEqual(len(sanity_names), 5)
            self.assertEqual(len(parity_names), 3)
            self.assertTrue(sanity_names.isdisjoint(parity_names))
            WhatWorkedBenchAdapter(
                sanity, archive=archive, split="sanity", overwrite=True
            ).run()
            self.assertEqual(
                sanity_names, {p.parent.name for p in sanity.glob("*/task.toml")}
            )

    def test_role_messages_and_clock_probe(self):
        for path in self.root.glob("*/task.toml"):
            task = path.parent
            probe = tomllib.loads(path.read_text())["environment"]["healthcheck"][
                "command"
            ]
            self.assertIn("wwb status", probe)
            messages = json.loads((task / "environment/messages.json").read_text())
            self.assertEqual([m["role"] for m in messages], ["system", "user"])
            canonical = "\n\n".join(m["content"] for m in messages)
            self.assertNotIn("## Terminal interface", canonical)
            self.assertTrue((task / "instruction.md").read_text().startswith(canonical))

    def test_first_deliberation_counts_and_probes_do_not_reset(self):
        start = self.session.started
        with patch("time.monotonic", return_value=start + 45):
            self.assertEqual(self.action("status")["remaining"], 1755)
        with patch("time.monotonic", return_value=start + 1800):
            for action in ("status", "observe", "calculate", "submit"):
                with self.assertRaisesRegex(ValueError, "Time budget"):
                    self.action(action)
            self.assertEqual(self.action("score"), {"submitted": False})

    def test_estimator_is_fitted_by_broker_and_recorded_once(self):
        self.action("observe", ["0011"])
        for invalid in (
            {"estimator": "unknown"},
            {"estimator": "ridge_pair", "predictions_json": {}},
        ):
            with self.assertRaises(ValueError):
                self.action("submit", invalid)
        helper = Mock()
        helper.fit_surface.return_value = {
            "predictions": {f"{i:04b}": 0.5 for i in range(16)}
        }
        with patch.dict(sys.modules, {"wwb_helpers": helper}):
            receipt = self.action("submit", {"estimator": "ridge_pair"})
        self.assertEqual(receipt["estimator"], "ridge_pair")
        inputs = helper.fit_surface.call_args.args[0]
        self.assertEqual({item["mask"] for item in inputs}, {"0000", "1111", "0011"})
        self.assertEqual(helper.fit_surface.call_args.kwargs["degree"], 2)
        with self.assertRaises(ValueError):
            self.action("submit", {"estimator": "ridge_main"})
        self.assertEqual(self.action("score")["estimator"], "ridge_pair")

    def test_parity_set(self):
        for name, budget in [
            ("spambase", 8),
            ("scifact-d6", 20),
            ("graph-lesmis-d6", 32),
        ]:
            env = self.root / name / "environment"
            self.assertEqual(int((env / "broker/budget").read_text()), budget)
            self.assertIn("broker/", (env / ".dockerignore").read_text().splitlines())
            self.assertNotIn("truth", json.loads((env / "public.json").read_text()))

    def test_atomic_measurement_budget(self):
        start = self.action("status")
        self.assertEqual(set(start["observations"]), {"0000", "1111"})
        self.assertEqual(
            self.action("observe", ["0000", "0001", "0001"])["credits_remaining"], 7
        )
        with self.assertRaises(ValueError):
            self.action("observe", [f"{i:04b}" for i in range(2, 10)])
        self.assertEqual(self.action("status")["credits_remaining"], 7)
        self.assertEqual(self.action("score"), {"submitted": False})

    def test_calculation_limit(self):
        for _ in range(20):
            self.action("calculate")
        with self.assertRaises(ValueError):
            self.action("calculate")

    def test_sealed_submission(self):
        with self.assertRaises(ValueError):
            self.action("submit", {"predictions_json": {"0000": 0}})
        self.action("submit", {"predictions_json": {f"{i:04b}": 0 for i in range(16)}})
        self.assertIsNone(self.action("score")["estimator"])
        result = self.action("score")["metrics"]
        self.assertNotIn("prediction_table", result)
        self.assertLess(result["effect_recovery"], 1)
        for action in ["submit", "observe", "calculate"]:
            with self.assertRaises(ValueError):
                self.action(action)
