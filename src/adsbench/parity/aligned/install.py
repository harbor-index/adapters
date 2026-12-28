"""Container-side install, run identically on both sides as root during setup."""
import hashlib,os,tarfile,shutil,pwd
from pathlib import Path
archive=Path('/tmp/ads-pinned.tgz')
assert os.geteuid()==0
with archive.open('rb') as f:
    assert hashlib.file_digest(f,'sha256').hexdigest()=='9044e840397864fc6c539d13719b25fb26abb35d5353366cbabf7b4555406acd'
wanted={'bin/codex':'codex','codex-path/rg':'rg'}
found=set()
with tarfile.open(archive,'r|gz') as tar:
    for member in tar:
        rel=member.name.removeprefix('package/vendor/aarch64-unknown-linux-musl/')
        if rel in wanted:
            assert member.isfile() and rel not in found
            output=Path('/usr/local/bin')/wanted[rel]
            with tar.extractfile(member) as src, output.open('xb') as dest:
                shutil.copyfileobj(src,dest,1024*1024)
            output.chmod(0o755)
            found.add(rel)
assert found==set(wanted)
archive.unlink()
who=pwd.getpwnam('solver')
home=Path('/installed-agent/codex-home')
home.mkdir(mode=0o700,parents=True,exist_ok=True)
os.chown(home,who.pw_uid,who.pw_gid)
home.chmod(0o700)
for name in ('/tmp/ads-common.py','/tmp/ads-common.toml'):
    Path(name).chmod(0o644)
Path('/tmp/ads-install.py').unlink()
