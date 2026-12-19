#!/usr/bin/env python3
"""Self-tests for the keystroke helpers and the replay step of the grader.

The replay tests need `vim` on PATH and the privileges `chroot` requires, because the grader
replays inside a chroot; they are skipped elsewhere rather than silently passing. Run the whole
suite the way grading runs, inside the task image, to exercise them. From this directory:

    python3 -m unittest test_grading -v
"""

import os
import pathlib
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "src"))

from vimgolf_gym.grade import isolation_holds, replay, sha256_checksum, unexpected_files
from vimgolf_gym.keystrokes import first_non_empty_line, normalize_text, tokenize

HAS_VIM = shutil.which("vim") is not None
CAN_ISOLATE = HAS_VIM and shutil.which("chroot") is not None and os.geteuid() == 0
GRADING_VIMRC = (
    pathlib.Path(__file__).resolve().parent
    / "src" / "vimgolf_gym" / "task-template" / "tests" / "grading.vimrc"
)


class TokenizeTest(unittest.TestCase):
    def test_plain_characters_are_one_keystroke_each(self):
        self.assertEqual(tokenize("abc"), ["a", "b", "c"])

    def test_special_keys_are_single_keystrokes(self):
        self.assertEqual(tokenize("i<Esc>:wq<CR>"), ["i", "<Esc>", ":", "w", "q", "<CR>"])

    def test_special_key_matching_is_case_insensitive(self):
        self.assertEqual(tokenize("<esc><ESC>"), ["<esc>", "<ESC>"])

    def test_unknown_angle_bracket_text_is_not_collapsed(self):
        self.assertEqual(tokenize("<zz>"), ["<", "z", "z", ">"])

    def test_shortest_match_wins(self):
        # "<c-a>" is a key; the trailing ">" is an ordinary character.
        self.assertEqual(tokenize("<C-a>>"), ["<C-a>", ">"])


class TextHelperTest(unittest.TestCase):
    def test_normalize_converts_line_endings_and_adds_trailing_newline(self):
        self.assertEqual(normalize_text("a\r\nb\rc"), "a\nb\nc\n")

    def test_normalize_leaves_normalized_text_alone(self):
        self.assertEqual(normalize_text("a\n"), "a\n")

    def test_first_non_empty_line_skips_blank_lines(self):
        self.assertEqual(first_non_empty_line("\n   \nikeys<Esc>\nignored\n"), "ikeys<Esc>")

    def test_first_non_empty_line_of_blank_text_is_empty(self):
        self.assertEqual(first_non_empty_line("\n  \n"), "")


@unittest.skipUnless(CAN_ISOLATE, "needs vim and the privileges chroot requires")
class ReplayTest(unittest.TestCase):
    starting_text = "alpha\nbravo\ncharlie\n"

    def test_correct_keystrokes_reproduce_the_target(self):
        target = "alpha\ncharlie\n"
        produced, status = replay(self.starting_text, tokenize("jdd:wq<CR>"), GRADING_VIMRC)
        self.assertEqual(status, "replayed")
        self.assertEqual(sha256_checksum(produced), sha256_checksum(target))

    def test_wrong_keystrokes_do_not_reproduce_the_target(self):
        """Negative control: without it, a replay that silently does nothing would look like a pass."""
        target = "alpha\ncharlie\n"
        produced, _ = replay(self.starting_text, tokenize("jdw:wq<CR>"), GRADING_VIMRC)
        self.assertNotEqual(sha256_checksum(produced), sha256_checksum(target))

    def test_keystrokes_that_never_save_leave_the_file_untouched(self):
        produced, _ = replay(self.starting_text, tokenize("jdd:q!<CR>"), GRADING_VIMRC)
        self.assertEqual(produced, self.starting_text)

    def test_replay_cannot_read_a_file_outside_it(self):
        """The exploit this isolation exists to stop: answer the task by reading a file in."""
        with tempfile.TemporaryDirectory() as outside:
            planted = pathlib.Path(outside) / "target.txt"
            planted.write_text("alpha\ncharlie\n")
            produced, status = replay(
                self.starting_text,
                tokenize(f":%d<CR>:r {planted}<CR>:1d<CR>:wq<CR>"),
                GRADING_VIMRC,
            )
        # A replay that timed out would also fail to match, and prove nothing.
        self.assertEqual(status, "replayed")
        self.assertNotEqual(sha256_checksum(produced), sha256_checksum("alpha\ncharlie\n"))

    def test_isolation_self_check_passes_where_chroot_works(self):
        isolated, detail = isolation_holds(GRADING_VIMRC)
        self.assertTrue(isolated, detail)

    def test_a_file_planted_in_the_runtime_is_not_copied_in(self):
        """The second bypass: adding a file to a copied directory, altering nothing existing."""
        planted = pathlib.Path("/usr/share/vim/planted-by-test.txt")
        planted.write_text("alpha\ncharlie\n")
        try:
            produced, status = replay(
                self.starting_text,
                tokenize(f":%d<CR>:r {planted}<CR>:1d<CR>:wq<CR>"),
                GRADING_VIMRC,
            )
        finally:
            planted.unlink(missing_ok=True)
        self.assertEqual(status, "replayed")
        self.assertNotEqual(sha256_checksum(produced), sha256_checksum("alpha\ncharlie\n"))

    def test_an_altered_runtime_file_refuses_to_grade(self):
        """A modified support file fails its recorded checksum rather than being trusted."""
        target = pathlib.Path("/usr/share/vim/vim90/filetype.vim")
        if not target.is_file():
            self.skipTest("this image does not ship the file the check is demonstrated on")
        original = target.read_bytes()
        target.write_bytes(b"alpha\ncharlie\n")
        try:
            isolated, detail = isolation_holds(GRADING_VIMRC)
        finally:
            target.write_bytes(original)
        self.assertFalse(isolated)
        self.assertIn("checksum", detail)


class UnexpectedFilesTest(unittest.TestCase):
    def test_a_file_not_deliberately_placed_is_reported(self):
        with tempfile.TemporaryDirectory() as workdir:
            root = pathlib.Path(workdir)
            (root / "work").mkdir()
            (root / "work" / "input.txt").write_text("")
            (root / "work" / "planted.txt").write_text("alpha\ncharlie\n")
            self.assertEqual(unexpected_files(root, {"/work/input.txt"}), ["/work/planted.txt"])

    def test_nothing_is_reported_when_only_placed_files_are_present(self):
        with tempfile.TemporaryDirectory() as workdir:
            root = pathlib.Path(workdir)
            (root / "work").mkdir()
            (root / "work" / "input.txt").write_text("")
            self.assertEqual(unexpected_files(root, {"/work/input.txt"}), [])


@unittest.skipIf(CAN_ISOLATE, "this asserts the behaviour where chroot is unavailable")
class IsolationUnavailableTest(unittest.TestCase):
    def test_self_check_reports_unavailable_rather_than_grading_unisolated(self):
        isolated, detail = isolation_holds(GRADING_VIMRC)
        self.assertFalse(isolated)
        self.assertTrue(detail)


if __name__ == "__main__":
    unittest.main()
