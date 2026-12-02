from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from codeclash.runtime.round_logs import copy_round_logs


def archived(entries):
    output = BytesIO()
    with tarfile.open(fileobj=output, mode="w") as archive:
        for name, kind, content in entries:
            member = tarfile.TarInfo(name)
            member.type = kind
            member.size = len(content)
            archive.addfile(member, BytesIO(content))
    output.seek(0)
    return output


class RoundLogTests(unittest.TestCase):
    def test_nested_round_bytes_arrive_before_cleanup(self):
        data = b"line one\nline two\n"
        empty = archived(
            [(".", tarfile.DIRTYPE, b""), ("./sim/round.jsonl", tarfile.REGTYPE, data)]
        )
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "rounds/0"
            arena = SimpleNamespace(
                log_env="/logs",
                log_round=lambda _: output,
                environment=SimpleNamespace(
                    container_id="a" * 64, execute=Mock(return_value={"returncode": 0})
                ),
            )
            with patch(
                "codeclash.runtime.round_logs.copy_archive_to",
                side_effect=lambda cid, path, f, size, timeout: f.write(empty.read()),
            ):
                copy_round_logs(arena, 0)
            self.assertEqual((output / "sim/round.jsonl").read_bytes(), data)
            arena.environment.execute.assert_called_once_with("rm -rf -- /logs")

    def test_invalid_tree_has_no_partial_publication(self):
        for entry in [
            ("link", tarfile.SYMTYPE, b""),
            ("file", tarfile.REGTYPE, b"again"),
            ("../outside", tarfile.REGTYPE, b""),
        ]:
            with self.subTest(entry=entry), TemporaryDirectory() as tmp:
                data = archived([("file", tarfile.REGTYPE, b"some bytes"), entry])
                output = Path(tmp) / "rounds/0"
                env = SimpleNamespace(container_id="a" * 64, execute=Mock())
                arena = SimpleNamespace(
                    log_env="/logs", log_round=lambda _: output, environment=env
                )
                with (
                    patch(
                        "codeclash.runtime.round_logs.copy_archive_to",
                        side_effect=lambda cid, path, f, size, timeout: f.write(
                            data.read()
                        ),
                    ),
                    self.assertRaises(ValueError),
                ):
                    copy_round_logs(arena, 0)
                self.assertFalse(output.exists())
                env.execute.assert_not_called()
