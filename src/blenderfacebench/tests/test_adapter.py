"""Run with uv run python -m unittest discover -s tests (set BFB_ROOT for integration)."""

import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from blenderfacebench.adapter import (
    PARITY_IDS,
    RUNTIME_IMAGES,
    BlenderFaceBenchAdapter,
    check_initialization,
    select_ids,
    task_dockerfiles,
)


class CodexImageTests(unittest.TestCase):
    def test_only_parity_agent_gets_codex(self):
        for prebuilt in (False, True):
            with self.subTest(prebuilt=prebuilt):
                agent, verifier = task_dockerfiles("parity", prebuilt)
                regular, regular_verifier = task_dockerfiles("easy", prebuilt)
                empty, empty_verifier = task_dockerfiles("default", prebuilt)
                self.assertEqual(empty_verifier, verifier)
                self.assertNotIn("COPY submission/", empty)
                self.assertNotIn("codex", empty)
                for recipe in (regular, agent):
                    self.assertIn(
                        "COPY submission/solution.py /app/submission/solution.py",
                        recipe,
                    )
                for recipe in (regular, agent, empty):
                    self.assertIn("COPY task.json /app/task.json", recipe)
                    self.assertIn("COPY reference/ /app/reference/", recipe)
                    self.assertNotIn("COPY . /app/", recipe)
                self.assertEqual(verifier, regular_verifier)
                self.assertNotIn("codex", regular + verifier)
                self.assertIn("COPY runtime/", agent)
                if prebuilt:
                    self.assertTrue(
                        agent.startswith(f"FROM {RUNTIME_IMAGES['codex']}\n")
                    )
                    self.assertNotIn("npm install", agent)
                else:
                    self.assertLess(
                        agent.index("@openai/codex@0.162.1"),
                        agent.index("COPY runtime/"),
                    )


class GraderWrapperTests(unittest.TestCase):
    def test_only_valid_grades_leave_a_reward_file(self):
        wrapper = (
            Path(__file__).parents[1]
            / "src/blenderfacebench/task-template/tests/test.sh"
        )
        for status, f02, valid in (
            ("grader_error", 0, False),
            ("unknown", 0, False),
            ("scored", 1, False),
            ("scored", 0, True),
            ("replay_failed", 0, True),
            ("not_submitted", 0, True),
        ):
            with (
                self.subTest(status=status, f02=f02),
                tempfile.TemporaryDirectory() as tmp,
            ):
                logs = Path(tmp)
                (logs / "report.json").write_text(json.dumps({"status": status}))
                reward = logs / "reward.json"
                reward.write_text(json.dumps({"reward": 0, "f02": f02}))
                # Stub just the grader invocation; exercise the actual shell exit path.
                script = (
                    wrapper.read_text()
                    .replace("/logs/verifier", ".")
                    .replace("python3 /opt/bfb/grade.py", ":")
                )
                result = subprocess.run(
                    ["bash", "-c", script], cwd=logs, capture_output=True, check=False
                )
                self.assertEqual(result.returncode == 0, valid)
                self.assertEqual(reward.exists(), valid)
                self.assertTrue((logs / "report.json").exists())


class SelectionTests(unittest.TestCase):
    def test_parity_does_not_depend_on_manifest_order(self):
        ids = ["mpfb_000", *reversed(PARITY_IDS)]
        self.assertEqual(select_ids(ids, "parity", None, None), list(PARITY_IDS))
        self.assertEqual(len(set(PARITY_IDS)), 10)
        self.assertEqual(select_ids(ids, "parity", ["easy-ict-020"], 1), ["ict_020"])

    def test_limit_after_explicit_selection(self):
        ids = ["fs_pub_122", "ict_000", "ict_001"]
        self.assertEqual(
            select_ids(ids, "default", ["ict-001", "fs_pub_122"], 1), ["ict_001"]
        )

    def test_invalid_selection(self):
        for split, ids, limit in [
            ("default", None, 0),
            ("default", ["../ict_000"], 1),
            ("default", ["easy-ict-000"], 1),
            ("easy", ["ict-000", "ict_000"], None),
            ("parity", ["mpfb_000"], 1),
            ("parity", None, None),
        ]:
            with self.subTest(split=split, ids=ids), self.assertRaises(ValueError):
                select_ids(["ict_000", "mpfb_000"], split, ids, limit)


@unittest.skipUnless(os.getenv("BFB_ROOT"), "requires a local v1.2 checkout with data")
class IntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.repo = Path(os.environ["BFB_ROOT"])

    def test_isolation_and_original_semantics(self):
        for split in ("default", "easy"):
            with self.subTest(split=split):
                BlenderFaceBenchAdapter(
                    self.out, self.repo, split=split, task_ids=["ict_000"]
                ).run()
                easy = split == "easy"
                task = self.out / ("easy-ict-000" if easy else "ict-000")
                cfg = tomllib.loads((task / "task.toml").read_text())
                self.assertEqual(cfg["task"]["name"], f"blenderfacebench/{task.name}")
                self.assertEqual(len(cfg["task"]["authors"]), 12)
                self.assertEqual(cfg["artifacts"], ["/app/submission/solution.py"])
                self.assertEqual(cfg["agent"]["network_mode"], "no-network")
                self.assertEqual(
                    cfg["verifier"]["environment"]["network_mode"], "no-network"
                )
                self.assertNotIn("docker_image", cfg["environment"])
                agent = task / "environment"
                tests = task / "tests"
                self.assertFalse(any(agent.rglob("*.npz")))
                self.assertFalse(any(agent.rglob("*.blend")))
                self.assertFalse((agent / "grade.py").exists())
                self.assertEqual(
                    (agent / "task.json").read_bytes(),
                    (tests / "task.json").read_bytes(),
                )
                self.assertEqual((agent / "submission/solution.py").exists(), easy)
                if easy:
                    self.assertEqual(
                        (agent / "submission/solution.py").read_bytes(),
                        (tests / "gt/init_solution.py").read_bytes(),
                    )
                self.assertTrue((tests / "gt/evaluation_mesh.npz").is_file())
                self.assertEqual(
                    (tests / "grade.py").read_bytes(),
                    (self.repo / "images/verifier/grade.py").read_bytes(),
                )
                for script in ("tests/test.sh", "solution/solve.sh"):
                    self.assertTrue(os.access(task / script, os.X_OK))

    def test_offline_build_only_changes_dependency_layers(self):
        adapter = BlenderFaceBenchAdapter(self.out, self.repo, task_ids=["ict_000"])
        adapter.run()
        task = self.out / "ict-000"

        def payload():
            return {
                p.relative_to(task): p.read_bytes()
                for p in task.rglob("*")
                if p.is_file() and p.name != "Dockerfile"
            }

        portable = payload()
        self.assertIn("sha256sum -c", (task / "environment/Dockerfile").read_text())
        adapter.prebuilt_runtime = True
        adapter.overwrite = True
        adapter.run()
        self.assertEqual(portable, payload())
        for context, role in (("environment", "agent"), ("tests", "verifier")):
            file = (task / context / "Dockerfile").read_text()
            self.assertTrue(
                file.startswith(f"FROM localhost/blenderfacebench-runtime/{role}:")
            )
            self.assertNotIn("apt-get", file)
            self.assertNotIn("curl ", file)
            self.assertEqual("COPY grade.py" in file, role == "verifier")

    def test_parity_builds_keep_the_same_private_inputs(self):
        adapter = BlenderFaceBenchAdapter(self.out, self.repo, split="parity", limit=1)
        adapter.run()
        task = self.out / "easy-ict-000"
        agent = task / "environment"
        self.assertIn("@openai/codex@0.162.1", (agent / "Dockerfile").read_text())
        self.assertFalse(any(agent.rglob("*.npz")))
        self.assertNotIn("codex", (task / "tests/Dockerfile").read_text())
        files = (
            "instruction.md",
            "environment/reference/view_000.png",
            "environment/submission/solution.py",
            "solution/solution.py",
            "tests/gt/evaluation_mesh.npz",
            "tests/grade.py",
            "tests/test.sh",
        )
        portable = {f: (task / f).read_bytes() for f in files}
        adapter.prebuilt_runtime = adapter.overwrite = True
        adapter.run()
        self.assertIn(RUNTIME_IMAGES["codex"], (agent / "Dockerfile").read_text())
        self.assertEqual(portable, {f: (task / f).read_bytes() for f in files})

    def test_untrusted_initialization_rejected(self):
        init = self.repo / "init-mean-face"
        manifest = self.out / "manifest.json"
        manifest.write_text("{}")
        with self.assertRaisesRegex(ValueError, "manifest.json"):
            check_initialization(self.out, ["ict_000"])
        manifest.write_bytes((init / "manifest.json").read_bytes())
        for sample in json.loads(manifest.read_text())["samples"]:
            if sample != "ict_000":
                (self.out / sample).symlink_to(init / sample, target_is_directory=True)
        target = self.out / "ict_000"
        target.mkdir()
        mesh = target / "init_mesh.npz"
        mesh.write_bytes(b"bad mesh")
        with self.assertRaisesRegex(ValueError, "init_mesh.npz"):
            check_initialization(self.out, ["ict_000"])
        mesh.write_bytes((init / "ict_000/init_mesh.npz").read_bytes())
        (target / "init_solution.py").write_text("# modified")
        with self.assertRaisesRegex(ValueError, "initialization scripts"):
            check_initialization(self.out, ["ict_000"])

    def test_overwrite_is_scoped(self):
        adapter = BlenderFaceBenchAdapter(self.out, self.repo, task_ids=["ict_000"])
        adapter.run()
        keep = self.out / "unrelated"
        keep.write_text("keep")
        with self.assertRaises(FileExistsError):
            adapter.run()
        adapter.overwrite = True
        adapter.run()
        self.assertEqual(keep.read_text(), "keep")
        (self.out / "ict-000/task.toml").write_text('[task]\nname = "other/task"\n')
        with self.assertRaises(ValueError):
            adapter.run()

    def test_public_only_data_is_rejected(self):
        (self.out / "hub.json").write_text(json.dumps({"private": False}))
        with self.assertRaisesRegex(ValueError, "with-private"):
            BlenderFaceBenchAdapter(self.out, self.repo, data=self.out).run()
