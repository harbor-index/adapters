"""Check the file and process boundary around the pinned native validator."""

import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from codeclash.runtime.robot_validation import validate_frozen_robot


def native_commands(player):
    """Exercise the native validator's environment calls using benign decisions."""
    execute = player.environment.execute
    for name in ("robot.js", "robot.py"):
        if execute(f"test -f {name} && echo 'exists'")["returncode"] == 0:
            break
    else:
        return False, "missing"
    execute(f'echo "{name}" > .codeclash_exec')
    if "robot(state, unit)" not in execute(f"cat {name}")["output"]:
        return False, "missing signature"
    command = f"./rumblebot run term --raw {name} {name} -t 1"
    try:
        result = execute(command, timeout=10)
    except subprocess.TimeoutExpired:
        return False, "match timed out"
    if "Some errors occurred:" in result["output"]:
        return False, "native program error"
    return True, None


class FrozenRobotTests(unittest.TestCase):
    environment = SimpleNamespace(container_id="b" * 64)
    js = b"function robot(state, unit) { return null; }\n"
    py = b"def robot(state, unit):\n    return None\n"

    def validate(self, sources):
        return validate_frozen_robot(self.environment, native_commands, sources.get)

    @patch("codeclash.runtime.robot_validation.subprocess.run")
    def test_runs_selected_regular_source_in_referee(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout=b"{}")
        for sources, name in (
            ({"robot.py": self.py}, "robot.py"),
            ({"robot.js": self.js, "robot.py": self.py}, "robot.js"),
        ):
            with self.subTest(name=name):
                verdict, frozen = self.validate(sources)
                self.assertEqual(verdict, (True, None))
                self.assertEqual(frozen, (name, sources[name]))
                args = run.call_args.args[0]
                self.assertEqual(
                    args[:4], ["docker", "exec", "-i", self.environment.container_id]
                )
                self.assertEqual(args[-4:], [name, name, "-t", "1"])
                self.assertEqual(run.call_args.kwargs["input"], sources[name])

    @patch("codeclash.runtime.robot_validation.subprocess.run")
    def test_missing_and_invalid_js_do_not_execute_or_fall_back(self, run):
        self.assertEqual(self.validate({}), ((False, "missing"), None))
        self.assertEqual(
            self.validate({"robot.js": b"", "robot.py": self.py}),
            ((False, "missing signature"), None),
        )
        run.assert_not_called()

    @patch("codeclash.runtime.robot_validation.subprocess.run")
    def test_native_timeout_and_program_errors_preserve_invalid_verdict(self, run):
        for code, output, reason in (
            (124, b"", "match timed out"),
            (1, b"Some errors occurred:", "native program error"),
        ):
            with self.subTest(code=code):
                run.return_value = SimpleNamespace(returncode=code, stdout=output)
                self.assertEqual(
                    self.validate({"robot.js": self.js}), ((False, reason), None)
                )

    @patch("codeclash.runtime.robot_validation.subprocess.run")
    def test_infrastructure_failures_propagate(self, run):
        run.return_value = SimpleNamespace(returncode=125, stdout=b"")
        with self.assertRaisesRegex(RuntimeError, "exit 125"):
            self.validate({"robot.js": self.js})
        run.side_effect = subprocess.TimeoutExpired(["docker"], 30)
        with self.assertRaisesRegex(RuntimeError, "transport timed out"):
            self.validate({"robot.js": self.js})

    def test_read_error_cannot_select_a_different_file(self):
        reader = Mock(side_effect=ValueError("not a regular file"))
        with self.assertRaisesRegex(ValueError, "not a regular file"):
            validate_frozen_robot(self.environment, native_commands, reader)
        reader.assert_called_once_with("robot.js")

    def test_marker_is_published_at_native_selection_even_if_signature_fails(self):
        publish = Mock()
        for sources in ({}, {"robot.js": b"", "robot.py": self.py}):
            validate_frozen_robot(
                self.environment, native_commands, sources.get, publish
            )
        publish.assert_called_once_with("robot.js")

    def test_positive_verdict_requires_a_real_self_match(self):
        with self.assertRaisesRegex(RuntimeError, "without a trusted self-match"):
            validate_frozen_robot(self.environment, lambda player: (True, None), Mock())
