"""Offline, synthetic trials only. No model calls or persisted evidence."""
import contextlib
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from gamelogicbench import paired


class CohortTest(unittest.TestCase):
    def test_checked_external_pilot(self):
        self.exercise_cohort(True)

    def test_three_paired_rounds_and_pilot(self):
        self.exercise_cohort(False)

    def exercise_cohort(self, separate):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = dict(model="gpt-5-mini", codex="0.144.1", endpoint_host="app.ppapi.ai",
                       harbor_commit="1"*40, adapter_commit="2"*40,
                       driver_sha256="3"*64, image_digest="sha256:"+"4"*64)
            paired.save(root/"config.json", cfg)
            dataset = root/"tasks"
            for i, task in enumerate(paired.TASKS):
                folder = dataset/task
                (folder/"tests/private").mkdir(parents=True)
                (folder/"instruction.md").write_text(task)
                (folder/"task.toml").write_text(
                    f'[metadata]\nupstream_task_id="{task}"\n'
                    f'upstream_harness_revision="{paired.HARNESS_REVISION}"\n'
                    f'upstream_tasks_revision="{paired.TASKS_REVISION}"\n'
                    '[agent]\ntimeout_sec=3600\nnetwork_mode="allowlist"\n'
                    'allowed_hosts=["app.ppapi.ai"]\n')
                cells = [dict(scenario="fixture", seed=j) for j in range(21 + (i < 3))]
                paired.save(folder/"tests/private/evaluation.json", {"cells": cells})

            def cli(action, name):
                args = ["paired", action, str(dataset), "--run", str(root), "--stage", name]
                if separate and name != "pilot":
                    args.extend(["--checked-pilot", str(root/"calibration")])
                with patch("sys.argv", args), contextlib.redirect_stdout(StringIO()) as output:
                    paired.main()
                return output.getvalue()

            with self.assertRaises((ValueError, FileNotFoundError)):
                cli("begin", "round-1")
            for index, (name, ids) in enumerate(paired.STAGES.items()):
                cli("begin", name)
                stage = root/name
                with self.assertRaises(FileExistsError):
                    cli("begin", name)
                for i, task in enumerate(ids):
                    native = stage/"original"/"fixture"/task/"sample_0"
                    harbor = stage/"harbor"/task/(task+"__fixture")
                    (native/"solve").mkdir(parents=True)
                    (harbor/"verifier").mkdir(parents=True)
                    (native/"solve/prompt.txt").write_text(task)
                    finished = datetime.now(timezone.utc).isoformat()
                    status = dict(task=task, model=cfg["model"], scaffold="codex", effort="high",
                                  tasks_commit=paired.TASKS_REVISION[:7], session={}, usable=True,
                                  finished_at=finished)
                    paired.save(native/"solve/status.json", status)
                    success = i < index or name == "pilot"
                    result = dict(task_name="nju-link/"+task.replace("_", "-"),
                                  agent_info=dict(name="codex", version=cfg["codex"],
                                                  model_info=dict(name=cfg["model"])),
                                  config=dict(agent=dict(kwargs=dict(reasoning_effort="high"))),
                                  verifier_result=dict(rewards=dict(reward=int(success))),
                                  agent_result={}, finished_at=finished)
                    paired.save(harbor/"result.json", result)
                    cells = paired.read(dataset/task/"tests/private/evaluation.json")["cells"]
                    with (harbor/"verifier/cells.jsonl").open("x") as log:
                        for c in cells:
                            row = dict(c, task=task, passed=success, usable=True,
                                       outcome="pass" if success else "controller_invalid")
                            cell = native/"test"/str(c["seed"])
                            cell.mkdir(parents=True)
                            paired.save(cell/"result.json", row)
                            print(json.dumps(row), file=log)
                cli("check", name)
                if separate and name == "pilot":
                    stage.rename(root/"calibration")
                    cfg["driver_sha256"] = "5"*64
                    (root/"config.json").write_text(json.dumps(cfg))
            data = json.loads(cli("report", name))
            self.assertEqual(data["metrics"][0]["original_runs"], [100/24, 200/24, 300/24])
            self.assertTrue(all(data["range_overlap"].values()))
            (native/"solve/prompt.txt").write_text("unexpected")
            with self.assertRaisesRegex(ValueError, "Prompt drift"):
                cli("report", name)
            (native/"solve/prompt.txt").write_text(task)
            (dataset/task/"instruction.md").write_text("changed")
            with self.assertRaisesRegex(ValueError, "Lock drift"):
                cli("report", name)
