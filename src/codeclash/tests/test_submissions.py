"""Adversarial archive and native transport boundary tests; no model calls."""

import hashlib
import io
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from codeclash.runtime.submissions import (
    _FrozenEnvironment,
    install_safe_submission_export,
    regular_file_from_archive,
    robot_entrypoint,
    safe_player_name,
)


def archive(*entries):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for name, kind, data in entries:
            member = tarfile.TarInfo(name)
            member.type = kind
            if kind == tarfile.REGTYPE:
                member.size = len(data)
            else:
                member.linkname = "/etc/passwd"
            tar.addfile(member, io.BytesIO(data) if member.isreg() else None)
    return stream.getvalue()


def player(name):
    return SimpleNamespace(
        name=name,
        environment=SimpleNamespace(container_id="b" * 64, execute=Mock()),
    )


def arena():
    return SimpleNamespace(
        environment=SimpleNamespace(
            container_id="a" * 64,
            execute=Mock(return_value={"returncode": 0, "output": ""}),
        ),
        log_env="/logs",
        validate_code=Mock(return_value=(True, None)),
        execute_round=Mock(return_value="native-return"),
        _pre_round_setup=Mock(),
    )


class ArchiveTests(unittest.TestCase):
    def test_binary_bytes_preserved_without_extraction(self):
        data = b";redcode\n\x00\xff\n"
        self.assertEqual(
            regular_file_from_archive(
                archive(("warrior.red", tarfile.REGTYPE, data)), "warrior.red", 100
            ),
            data,
        )

    def test_links_directories_devices_and_path_traversal_rejected(self):
        cases = [
            ("warrior.red", kind, b"")
            for kind in (
                tarfile.SYMTYPE,
                tarfile.LNKTYPE,
                tarfile.DIRTYPE,
                tarfile.FIFOTYPE,
                tarfile.CHRTYPE,
                tarfile.BLKTYPE,
            )
        ] + [
            (name, tarfile.REGTYPE, b"payload")
            for name in ("../warrior.red", "/warrior.red", "p1/warrior.red")
        ]
        for entry in cases:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                regular_file_from_archive(archive(entry), "warrior.red", 100)

    def test_duplicate_and_unrelated_members_rejected(self):
        source = ("warrior.red", tarfile.REGTYPE, b"DAT 0,0")
        for other in (source, ("extra", tarfile.REGTYPE, b"extra")):
            with self.subTest(other=other), self.assertRaises(ValueError):
                regular_file_from_archive(archive(source, other), "warrior.red", 100)

    def test_source_size_limit_and_truncation_fail(self):
        data = archive(("robot.py", tarfile.REGTYPE, b"x" * 600))
        with self.assertRaisesRegex(ValueError, "size limit"):
            regular_file_from_archive(data, "robot.py", 500)
        with self.assertRaises((ValueError, tarfile.ReadError)):
            regular_file_from_archive(data[:700], "robot.py", 1000)

    def test_control_file_cannot_select_command_runner_or_escape(self):
        self.assertEqual(robot_entrypoint(b"robot.py\n"), "robot.py")
        for value in (
            b"../robot.py",
            b"robot.js --raw",
            b"cmd:/bin/sh",
            b"/workspace/robot.py",
            b"\xff",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                robot_entrypoint(value)

    def test_root_destination_cannot_overlap_trusted_paths(self):
        for value in ("workspace", "logs", "root", "tmp", "../p1", "p1/other", "-p1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                safe_player_name(value)
        self.assertEqual(safe_player_name("claude-sonnet-4-5"), "claude-sonnet-4-5")
        self.assertEqual(safe_player_name("gemini-2.5-pro"), "gemini-2.5-pro")


class NativeHookTests(unittest.TestCase):
    def test_other_arenas_have_no_behavior_changes(self):
        game = arena()
        before = dict(vars(game))
        self.assertFalse(install_safe_submission_export(game, "battlesnake", []))
        self.assertEqual(vars(game), before)

    def test_corewar_stages_only_source_preserves_order_and_return_value(self):
        game, records = arena(), []
        native = game.execute_round
        agents = [player("p2"), player("p1"), player("p3")]
        snapshots = []

        def copy(command, **kwargs):
            self.assertEqual(command[:3], ["docker", "cp", "-"])
            with tarfile.open(fileobj=io.BytesIO(kwargs["input"])) as tar:
                directory, source = tar.getmembers()
                self.assertEqual(
                    (directory.uid, directory.gid, directory.mode), (0, 0, 0o755)
                )
                self.assertEqual((source.uid, source.gid, source.mode), (0, 0, 0o644))
                snapshots.append(
                    (
                        directory.name,
                        {source.name.split("/")[1]: tar.extractfile(source).read()},
                    )
                )

        install_safe_submission_export(game, "corewar", records)
        with (
            patch(
                "codeclash.runtime.submissions.read_regular_file",
                return_value=b"DAT 0,0\n",
            ),
            patch("codeclash.runtime.submissions.subprocess.run", side_effect=copy),
        ):
            for agent in agents:
                self.assertEqual(game.validate_code(agent), (True, None))
            game._pre_round_setup(agents)
        self.assertEqual([name for name, _ in snapshots], ["p2", "p1", "p3"])
        self.assertTrue(
            all(files == {"warrior.red": b"DAT 0,0\n"} for _, files in snapshots)
        )
        self.assertEqual(game.execute_round(agents), "native-return")
        native.assert_called_once_with(agents)
        self.assertEqual(
            records[0]["players"][0]["sha256"], hashlib.sha256(b"DAT 0,0\n").hexdigest()
        )

    def test_robot_control_is_frozen_after_export_and_does_not_mutate_agents(self):
        game, records = arena(), []
        native = game.execute_round
        agents = [player("p2"), player("p1")]
        environments = [p.environment for p in agents]
        for environment in environments:
            environment.execute.return_value = {
                "returncode": 0,
                "output": "../../evil.py\n",
            }

        def trusted_robot(referee, native_validate, read_source, *, on_select):
            filename = "robot.py"
            content = read_source(filename)
            on_select(filename)
            return (True, None), (filename, content)

        install_safe_submission_export(game, "robotrumble", records)
        with (
            patch(
                "codeclash.runtime.robot_validation.validate_frozen_robot",
                side_effect=trusted_robot,
            ),
            patch(
                "codeclash.runtime.submissions.read_regular_file",
                return_value=b"def robot(state, unit): return None\n",
            ) as read,
            patch("codeclash.runtime.submissions.subprocess.run"),
        ):
            for agent in agents:
                self.assertEqual(game.validate_code(agent), (True, None))
            game._pre_round_setup(agents)
        self.assertEqual(read.call_count, len(agents))
        self.assertEqual(game.execute_round(agents), "native-return")
        views = native.call_args.args[0]
        self.assertEqual([p.name for p in views], ["p2", "p1"])
        self.assertEqual([p.environment for p in agents], environments)
        for view in views:
            self.assertEqual(
                view.environment.execute("cat .codeclash_exec")["output"], "robot.py\n"
            )
        for environment in environments:
            environment.execute.assert_called_once_with(
                'echo "robot.py" > .codeclash_exec'
            )

    def test_corewar_native_validator_uses_frozen_bytes_and_trusted_binary(self):
        game, records = arena(), []

        def validate(player):
            player.environment.execute("ls")
            player.environment.execute(
                "./src/pmars -b warrior.red /home/dwarf.red -r 3", timeout=60
            )
            return True, None

        game.validate_code = validate
        participant = player("alice")
        install_safe_submission_export(game, "corewar", records)
        with (
            patch(
                "codeclash.runtime.submissions.read_regular_file",
                side_effect=[b";redcode\nDAT 0, 0\n"],
            ) as read,
            patch("codeclash.runtime.submissions.subprocess.run") as copy,
        ):
            self.assertEqual(game.validate_code(participant), (True, None))
            game._pre_round_setup([participant])
        read.assert_called_once_with(participant.environment, "warrior.red")
        copy.assert_called_once()
        participant.environment.execute.assert_not_called()
        game.environment.execute.assert_any_call(
            "/workspace/src/pmars -b warrior.red /home/dwarf.red -r 3",
            cwd="/alice",
            timeout=60,
        )
        self.assertEqual(
            records[0]["players"][0]["sha256"],
            hashlib.sha256(b";redcode\nDAT 0, 0\n").hexdigest(),
        )

    def test_corewar_rejects_missing_or_unvalidated_sources(self):
        game = arena()
        participant = player("alice")
        install_safe_submission_export(game, "corewar", [])
        with patch(
            "codeclash.runtime.submissions.read_regular_file",
            side_effect=FileNotFoundError,
        ):
            self.assertFalse(game.validate_code(participant)[0])
        with self.assertRaisesRegex(RuntimeError, "referee-validated"):
            game._pre_round_setup([participant])

    def test_failed_export_does_not_start_native_execution_or_copy_partial_source(self):
        game = arena()
        install_safe_submission_export(game, "corewar", [])
        with (
            patch(
                "codeclash.runtime.submissions.read_regular_file",
                side_effect=ValueError("link"),
            ),
            patch("codeclash.runtime.submissions.subprocess.run") as copy,
        ):
            with self.assertRaisesRegex(ValueError, "link"):
                game.validate_code(player("p1"))
            copy.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "referee-validated"):
            game._pre_round_setup([player("p1"), player("p2")])

    def test_existing_destination_is_not_deleted(self):
        game = arena()
        game.environment.execute.return_value = {"returncode": 1, "output": ""}
        install_safe_submission_export(game, "corewar", [])
        with patch("codeclash.runtime.submissions.read_regular_file") as read:
            with self.assertRaisesRegex(RuntimeError, "staging failed"):
                game._pre_round_setup([player("custom_image_directory")])
            read.assert_not_called()
        self.assertNotIn("rm -rf", game.environment.execute.call_args.args[0])

    def test_missing_command_status_is_not_accepted(self):
        game = arena()
        game.environment.execute.return_value = {"output": "not verified"}
        install_safe_submission_export(game, "corewar", [])
        with patch("codeclash.runtime.submissions.read_regular_file") as read:
            with self.assertRaisesRegex(RuntimeError, "staging failed"):
                game._pre_round_setup([player("p1")])
            read.assert_not_called()

    def test_frozen_environment_forwards_other_native_operations(self):
        original = SimpleNamespace(execute=Mock(return_value={"returncode": 7}))
        proxy = _FrozenEnvironment(original, "robot.js")
        self.assertEqual(proxy.execute("other", timeout=9), {"returncode": 7})
        original.execute.assert_called_once_with("other", timeout=9)


if __name__ == "__main__":
    unittest.main()
