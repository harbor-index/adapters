"""Unprivileged offline shell, independent of the robot container and API host."""

import base64
import json
import os
import shlex
import subprocess

IMAGE = "roboescape-shell:0.1.0"


def checked(cmd, **kw):
    return subprocess.run(
        cmd, check=True, text=True, stdout=subprocess.PIPE, **kw
    ).stdout


class Shell:
    """Dedicated unprivileged container. No host source, secrets, job paths or network."""

    def __init__(self):
        self.name = "rshell-" + os.urandom(6).hex()
        uid = os.getuid()
        checked(
            [
                "docker",
                "run",
                "--pull=never",
                "--detach",
                "--rm",
                "--name",
                self.name,
                "--network",
                "none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--pids-limit=128",
                "--memory=1200m",
                "--cpus=1",
                "--user",
                str(uid) + ":" + str(os.getgid()),
                "--tmpfs",
                f"/workspace:uid={uid},size=512m",
                "--tmpfs",
                f"/tmp:uid={uid},size=128m",
                "-e",
                "HOME=/workspace",
                "-e",
                "OPENBLAS_NUM_THREADS=1",
                "-w",
                "/workspace",
                IMAGE,
                "sleep",
                "90000",
            ]
        )

    def close(self):
        subprocess.run(
            ["docker", "stop", "-t", "1", self.name],
            check=False,
            stdout=subprocess.DEVNULL,
        )

    def run(self, command):
        if type(command) is not str:
            raise ValueError("invalid shell command")
        # Only the command stdin reaches bash, inside this isolated container.
        cmd = ["docker", "exec", "-i", self.name, "python", "-c", SHELL_RUNNER]
        return json.loads(checked(cmd, input=command, timeout=72))

    def observe(self, obj):
        checked(
            ["docker", "exec", "-i", self.name, "python", "-c", SAVE_OBS],
            input=json.dumps(obj),
            timeout=30,
        )


SHELL_RUNNER = """
import sys,subprocess,tempfile,json
with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
 p=subprocess.run(['timeout','-k','1','60','bash','-s'],input=sys.stdin.buffer.read(),stdout=out,stderr=err)
 def tail(f):
  f.seek(max(0,f.tell()-64000))
  return f.read().decode(errors='replace')[-16000:]
 print(json.dumps(dict(stdout=tail(out),stderr=tail(err),exit_code=p.returncode,timed_out=p.returncode in (124,137))))
"""
SAVE_OBS = """
from pathlib import Path
import sys,json,base64
x=json.load(sys.stdin)
p=Path(x['observation_directory'])
p.mkdir(parents=True,exist_ok=True)
im=x.pop('image',None)
if im: (p/'cameras.jpg').write_bytes(base64.b64decode(im))
(p/'state.json').write_text(json.dumps(x,indent=2))
"""
LAUNCH = """cd /opt/roboescape || exit 1
mkdir -p "$HOME"
nohup python -u -m roboescape.serve --level {path} --output /run/roboescape/play --gpu 0 --port 8419 > /run/roboescape/sim.log 2>&1 </dev/null &
echo $! >/run/roboescape/pid
"""


def query(cmd):
    # The fixed Python snippet dispatches a validated tool name through upstream Robot.
    b = base64.b64encode(json.dumps(cmd).encode()).decode()
    code = f"import base64,json;from roboescape.client import Robot; q=json.loads(base64.b64decode('{b}'));print(json.dumps(Robot().call(q['tool'],q['arguments'])))"
    return "cd /opt/roboescape && python -c " + shlex.quote(code)
