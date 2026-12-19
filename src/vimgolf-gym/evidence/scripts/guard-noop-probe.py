"""Deliberate failure: make the probe editor read nothing and confirm the self-check refuses.

Without the in-root positive control, a probe that did nothing would leave the outside token
absent and report the boundary as verified. This removes the in-root read from the probe's
keystrokes, which is the closest real stand-in for an editor that silently does nothing.
"""
import pathlib, re, shutil, sys, tempfile

source = pathlib.Path("/adapter/src/vimgolf_gym/grade.py").read_text()
patched, count = re.subn(
    r'tokenize\(f":r /work/inside\.txt<CR>:r \{sentinel\}<CR>:wq<CR>"\)',
    'tokenize(":wq<CR>")', source)
assert count == 1, f"expected to replace exactly one probe sequence, replaced {count}"

workdir = tempfile.mkdtemp()
pkg = pathlib.Path(workdir) / "vimgolf_gym"
shutil.copytree("/adapter/src/vimgolf_gym", pkg)
(pkg / "grade.py").write_text(patched)
sys.path.insert(0, workdir)

from vimgolf_gym.grade import isolation_holds
ok, detail = isolation_holds("/vimrc")
print(f"isolation_holds -> {ok}")
print(f"detail: {detail}")
print("GUARD FIRED" if not ok else "GUARD DID NOT FIRE -- a no-op probe would pass as isolated")
