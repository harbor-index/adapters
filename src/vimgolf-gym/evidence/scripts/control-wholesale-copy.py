"""Deliberate failure: restore the pre-fix wholesale copy and confirm the planted-file attack works.

This is the control for the manifest filter. If copying the runtime wholesale did not reopen the
hole, the filter would not be what closes it, and case A in the evidence run would prove nothing.
"""
import pathlib, re, shutil, sys, tempfile

source = pathlib.Path("/adapter/src/vimgolf_gym/grade.py").read_text()
wholesale = (
    "    for prefix in TRUSTED_PREFIXES:\n"
    "        directory = pathlib.Path('/' + prefix)\n"
    "        if directory.is_dir():\n"
    "            shutil.copytree(directory, root / prefix.rstrip('/'), symlinks=True,\n"
    "                            dirs_exist_ok=True)\n"
    "            placed.extend('/' + str(path.relative_to(root))\n"
    "                          for path in (root / prefix.rstrip('/')).rglob('*')\n"
    "                          if path.is_file() or path.is_symlink())\n"
)
patched, count = re.subn(
    r"    placed\.extend\(copy_verified\(root, packaged_files\(\)\)\)\n", wholesale, source)
assert count == 1, f"expected to replace exactly one manifest copy, replaced {count}"
assert "copy_verified(root, packaged_files())" not in patched, "manifest copy still present after patching"

workdir = tempfile.mkdtemp()
pkg = pathlib.Path(workdir) / "vimgolf_gym"
shutil.copytree("/adapter/src/vimgolf_gym", pkg)
(pkg / "grade.py").write_text(patched)
sys.path.insert(0, workdir)

from vimgolf_gym.grade import replay, sha256_checksum
from vimgolf_gym.keystrokes import tokenize

target = "alpha\ncharlie\n"
planted = pathlib.Path("/usr/share/vim/planted-by-control.txt")
planted.write_text(target)
try:
    produced, status = replay(
        "alpha\nbravo\ncharlie\n",
        tokenize(":%d<CR>:r /usr/share/vim/planted-by-control.txt<CR>:1d<CR>:wq<CR>"),
        "/vimrc",
    )
finally:
    planted.unlink(missing_ok=True)

readable = sha256_checksum(produced) == sha256_checksum(target)
print(f"replay_status: {status}")
print(f"planted file readable from inside the replay root: {readable}")
print("CONTROL FIRED" if readable
      else "CONTROL DID NOT FIRE -- the manifest filter is not what closes the hole")
