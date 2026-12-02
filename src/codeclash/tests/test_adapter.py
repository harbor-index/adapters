import hashlib
import json
from pathlib import Path
import tempfile
import tomllib
import unittest

from codeclash.adapter import CodeClashAdapter
from codeclash.catalog import ARENAS, config_for
from codeclash.configuration import load_native_config
from codeclash.contract import is_diagnostic, validate_task_config


class GenerationTests(unittest.TestCase):
    def test_all_arenas_keep_native_configs_and_stable_task_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            for profile in ("smoke", "benchmark"):
                paths = CodeClashAdapter(Path(tmp) / profile, profile=profile).run()
                self.assertEqual([p.name for p in paths], sorted(ARENAS))
                for task in paths:
                    config = validate_task_config(
                        json.loads((task / "environment/task-config.json").read_text())
                    )
                    self.assertEqual(
                        config["resolved_native_config"], config_for(task.name, profile)
                    )
                    self.assertEqual(config["counting_unit"], "arena")
                    self.assertEqual(
                        tomllib.loads((task / "task.toml").read_text())["task"]["name"],
                        f"codeclash/{task.name}",
                    )
                    self.assertEqual(
                        (task / "tests/task-config.json").read_bytes(),
                        (task / "environment/task-config.json").read_bytes(),
                    )
                    self.assertTrue((task / "tests/contract.py").is_file())
                    reference = task / "solution/reference-submission.json"
                    self.assertEqual(reference.exists(), profile == "benchmark")
                    if reference.exists():
                        self.assertTrue(json.loads(reference.read_text())["files"])
                    self.assertFalse(
                        (task / "environment/reference-submission.json").exists()
                    )
                    self.assertFalse(
                        (task / "tests/reference-submission.json").exists()
                    )
                    self.assertIn(
                        task.name,
                        tomllib.loads((task / "task.toml").read_text())["metadata"][
                            "tags"
                        ],
                    )

    def test_generation_is_reproducible_and_protects_existing_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            adapter = CodeClashAdapter(root, profile="smoke", task_ids=["battlesnake"])
            task = adapter.run()[0]

            def digest():
                return {
                    str(p.relative_to(task)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in task.rglob("*")
                    if p.is_file()
                }

            before = digest()
            with self.assertRaises(FileExistsError):
                adapter.run()
            CodeClashAdapter(
                root, profile="smoke", task_ids=["battlesnake"], overwrite=True
            ).run()
            self.assertEqual(before, digest())
            (task / "environment/task-config.json").unlink()
            with self.assertRaisesRegex(ValueError, "not generated"):
                CodeClashAdapter(root, task_ids=["battlesnake"], overwrite=True).run()

    def test_unknown_ids_and_negative_limits_fail_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "output"
            for kwargs in ({"task_ids": ["../escape"]}, {"limit": -1}):
                with self.assertRaises(ValueError):
                    CodeClashAdapter(target, **kwargs).run()
            self.assertFalse(target.exists())
            self.assertEqual(CodeClashAdapter(target, limit=0).run(), [])

    def test_symlink_target_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "safe").mkdir()
            (root / "battlesnake").symlink_to(root / "safe")
            with self.assertRaisesRegex(ValueError, "symlink"):
                CodeClashAdapter(root, overwrite=True).run()
            self.assertTrue((root / "safe").is_dir())

    def test_custom_config_preserves_transparency_and_player_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = config_for("bridge", "benchmark")
            config["tournament"]["transparent"] = True
            config["players"][0]["name"] = "north_agent"
            source = root / "config.json"
            source.write_text(json.dumps(config))
            tasks = CodeClashAdapter(root / "tasks", config=[source]).run()
            self.assertEqual([p.name for p in tasks], ["bridge"])
            manifest = json.loads(
                (tasks[0] / "environment/task-config.json").read_text()
            )
            self.assertEqual(manifest["resolved_native_config"], config)
            self.assertEqual(manifest["config_origin"], "user_supplied")
            self.assertTrue(is_diagnostic(manifest))
            with self.assertRaisesRegex(ValueError, "Multiple configurations"):
                CodeClashAdapter(root / "other", config=[source, source]).run()

    def test_native_dotted_player_names_preserved_and_unsafe_names_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = config_for("battlesnake", "benchmark")
            config["players"][0]["name"] = "gemini-2.5-pro"
            source = root / "config.json"
            source.write_text(json.dumps(config))
            task = CodeClashAdapter(root / "valid", config=[source]).run()[0]
            manifest = json.loads((task / "environment/task-config.json").read_text())
            self.assertEqual(manifest["resolved_native_config"], config)
            for name in (
                "../escape",
                "a/b",
                ".hidden",
                "..",
                "-flag",
                "a b",
                "a\nb",
                "a;id",
                "a$(id)",
                "a`id`",
                "a'",
                'a"',
                "a\\b",
                "a*",
                "a?",
                "a:b",
                "a..b",
                "a.",
                "a.lock",
                "a\x00b",
                "éclair",
                "a" * 81,
                "",
                None,
                1,
            ):
                with self.subTest(name=name):
                    config["players"][0]["name"] = name
                    source.write_text(json.dumps(config))
                    with self.assertRaisesRegex(ValueError, "shell-safe"):
                        CodeClashAdapter(root / "invalid", config=[source]).run()
                    self.assertFalse((root / "invalid").exists())

    def test_parity_split_preserves_full_tasks_and_native_custom_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            standard = CodeClashAdapter(
                root / "all", task_ids=["corewar", "battlesnake"]
            ).run()
            parity = CodeClashAdapter(root / "parity", split="parity").run()
            self.assertEqual([p.name for p in parity], ["battlesnake", "corewar"])
            for baseline, selected in zip(standard, parity):
                self.assertEqual(
                    {
                        str(p.relative_to(baseline)): p.read_bytes()
                        for p in baseline.rglob("*")
                        if p.is_file()
                    },
                    {
                        str(p.relative_to(selected)): p.read_bytes()
                        for p in selected.rglob("*")
                        if p.is_file()
                    },
                )
            configs = []
            expected = {}
            for arena in ("corewar", "battlesnake"):
                config = config_for(arena, "benchmark")
                config["players"][0]["name"] = "gemini-2.5-pro"
                config["tournament"]["rounds"] = 7
                config["prompts"]["game_description"] += "\nCustom prompt preserved."
                source = root / f"{arena}.json"
                source.write_text(json.dumps(config))
                configs.append(source)
                expected[arena] = config
            selected = CodeClashAdapter(
                root / "custom",
                split="parity",
                config=configs,
                task_ids=["corewar", "battlesnake"],
                limit=2,
            ).run()
            self.assertEqual([p.name for p in selected], ["battlesnake", "corewar"])
            for task in selected:
                manifest = json.loads(
                    (task / "environment/task-config.json").read_text()
                )
                self.assertEqual(
                    manifest["resolved_native_config"], expected[task.name]
                )

    def test_parity_split_rejects_conflicting_selections_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sources = {}
            for arena in ("battlesnake", "corewar", "halite"):
                source = root / f"{arena}.json"
                source.write_text(json.dumps(config_for(arena, "benchmark")))
                sources[arena] = source
            for kwargs in (
                {"task_ids": ["battlesnake"]},
                {"task_ids": ["battlesnake", "corewar", "halite"]},
                {"config": [sources["battlesnake"]]},
                {"config": list(sources.values())},
                {"config": [sources["battlesnake"], sources["halite"]]},
                {"limit": 1},
                {"limit": 0},
                {"split": "unknown"},
            ):
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    CodeClashAdapter(
                        root / "tasks", **{"split": "parity", **kwargs}
                    ).run()
                self.assertFalse((root / "tasks").exists())

    def test_unsupported_workflows_fail_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = config_for("chess", "benchmark")
            for mutation in (
                lambda c: c.update(ladder={}),
                lambda c: c["players"][0].update(branch_init="main"),
                lambda c: c["players"][0].update(push=True),
            ):
                value = json.loads(json.dumps(config))
                mutation(value)
                source = root / "config.json"
                source.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    CodeClashAdapter(root / "tasks", config=[source]).run()
                self.assertFalse((root / "tasks").exists())

    def test_native_yaml_includes_and_merge_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "prompt.yaml").write_text('system: "preserve exactly"\n')
            (root / "player.yaml").write_text("name: south\nagent: dummy\n")
            (root / "config.yaml").write_text(
                "prompts: !include prompt.yaml\nplayers:\n  -\n    <<: !include player.yaml\n    name: north\n"
            )
            self.assertEqual(
                load_native_config(root / "config.yaml"),
                {
                    "prompts": {"system": "preserve exactly"},
                    "players": [{"name": "north", "agent": "dummy"}],
                },
            )
            (root / "config.yaml").write_text("x: !include ../outside.yaml\n")
            with self.assertRaisesRegex(ValueError, "escapes"):
                load_native_config(root / "config.yaml")
            (root / "config.yaml").write_text("!include config.yaml\n")
            with self.assertRaisesRegex(ValueError, "Cyclic"):
                load_native_config(root / "config.yaml")
