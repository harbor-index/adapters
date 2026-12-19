"""Deliberate failure: rebuild grade.py without the locale data and confirm the guard fires.

The locale files now arrive through TRUSTED_PREFIXES, so dropping that prefix is the way to
reproduce a replay root whose encoding silently differs from the one upstream grading uses.
"""
import pathlib, re, shutil, sys, tempfile

source = pathlib.Path("/adapter/src/vimgolf_gym/grade.py").read_text()
patched, count = re.subn(
    r'TRUSTED_PREFIXES = \("usr/share/vim/", "usr/lib/locale/"\)',
    'TRUSTED_PREFIXES = ("usr/share/vim/",)', source)
assert count == 1, f"expected to strip exactly one locale prefix, stripped {count}"
assert '"usr/lib/locale/"' not in patched, "locale prefix still present after patching"

workdir = tempfile.mkdtemp()
pkg = pathlib.Path(workdir) / "vimgolf_gym"
shutil.copytree("/adapter/src/vimgolf_gym", pkg)
(pkg / "grade.py").write_text(patched)
sys.path.insert(0, workdir)

from vimgolf_gym.grade import isolation_holds
ok, detail = isolation_holds("/vimrc")
print(f"isolation_holds -> {ok}")
print(f"detail: {detail}")
print("GUARD FIRED" if not ok else "GUARD DID NOT FIRE -- regression would pass silently")
