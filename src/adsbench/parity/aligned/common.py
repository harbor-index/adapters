"""Identical CLI process and effective configuration for gpt-5.4-2026-03-05."""
import hashlib, json, os, pwd, stat, subprocess, sys
from pathlib import Path
from urllib.parse import urlparse

MODEL = "gpt-5.4-2026-03-05"


def hashfile(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def meta(f):
    st = f.stat()
    return [st.st_uid, st.st_gid, oct(stat.S_IMODE(st.st_mode))]


os.umask(0o022)
solver = pwd.getpwnam("solver")
assert os.getuid() == os.geteuid() == solver.pw_uid and os.geteuid() != 0 and os.getgid() == solver.pw_gid
workspace = Path("/workspace")
home = Path("/installed-agent/codex-home")
assert Path.cwd() == workspace and os.access(workspace, os.W_OK)
args = [
    "codex",
    "exec",
    "--dangerously-bypass-approvals-and-sandbox",
    "--skip-git-repo-check",
    "--model",
    MODEL,
    "--json",
    "--enable",
    "unified_exec",
    "-c",
    "model_reasoning_effort=medium",
    "-c",
    "web_search=disabled",
    "--",
    "-",
]
env = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "HOME": "/home/solver",
    "USER": "solver",
    "LOGNAME": "solver",
    "SHELL": "/bin/bash",
    "LANG": "C.UTF-8",
    "TERM": "dumb",
    "NO_COLOR": "1",
    "CODEX_HOME": str(home),
    "CODEX_API_KEY": "",
    "NO_BROWSER": "1",
}
config = Path("/tmp/ads-common.toml").read_text()
if sys.argv[1:] == ["check"]:
    filemap = {
        str(p.relative_to("inputs")): [hashfile(p), *meta(p)]
        for p in sorted(Path("inputs").rglob("*"))
        if p.is_file()
    }
    assert filemap and set(os.listdir(workspace)) == {"inputs"}
    version = subprocess.check_output(["codex", "--version"], env=env, text=True).strip()
    assert version.endswith("0.166.0")
    print(
        json.dumps(
            dict(
                version=version,
                argv=args,
                env=env,
                uid=os.getuid(),
                gid=os.getgid(),
                groups=sorted(os.getgroups()),
                cwd=os.getcwd(),
                runtime=hashfile(__file__),
                config=hashlib.sha256(config.encode()).hexdigest(),
                binary=hashfile("/usr/local/bin/codex"),
                rg=hashfile("/usr/local/bin/rg"),
                files=filemap,
                workspace=meta(workspace),
                inputs=meta(Path("inputs")),
                home=meta(home),
                python=hashfile(sys.executable),
                identity="solver",
                timeout_sec=600,
            ),
            sort_keys=True,
        )
    )
    raise SystemExit
assert sys.argv[1:] == ["solve"]
route = os.environ["ADS_ENDPOINT"].rstrip("/")
u = urlparse(route)
assert u.scheme == "http" and u.hostname and not u.username and not u.password
token = os.environ["ADS_TOKEN"]
assert token and not token.startswith("sk-")
env.update(OPENAI_BASE_URL=route, OPENAI_API_KEY=token)
(home / "config.toml").write_text("openai_base_url = " + json.dumps(route) + "\n" + config)
(home / "config.toml").chmod(0o600)
auth = home / "auth.json"
if auth.is_symlink():
    auth.unlink()
auth.write_text(json.dumps({"OPENAI_API_KEY": token}))
auth.chmod(0o600)
os.execvpe(args[0], args, env)
