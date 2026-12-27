"""Helpers for oracle scripts: act on the desktop VM over its HTTP API.

Standard library only. Use from Python (`import vm`) or the shell:
    python3 vm.py upload <local> <vm_path>
    python3 vm.py run <bash script text> [timeout_sec]
    python3 vm.py runfile <local bash script> [timeout_sec]
    python3 vm.py download <vm_path> <local>
"""
import json
import subprocess
import sys
import urllib.parse
import urllib.request

VM = "http://vm:5000"


def _post_json(path, payload, timeout):
    req = urllib.request.Request(
        VM + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def run(script, timeout=120, working_dir=None, check=True):
    """Run a bash script in the VM as the desktop user. Returns the server's JSON
    (keys include status, output, error, returncode)."""
    out = _post_json(
        "/run_bash_script",
        {"script": script, "timeout": timeout, "working_dir": working_dir},
        timeout + 100,
    )
    if check and out.get("returncode") not in (0, None):
        raise RuntimeError(f"VM script failed: {json.dumps(out)[:4000]}")
    return out


def upload(local, vm_path):
    subprocess.run(
        ["curl", "-sf", "-F", f"file_path={vm_path}", "-F", f"file_data=@{local}", VM + "/setup/upload"],
        check=True,
    )


def download(vm_path, local=None):
    req = urllib.request.Request(VM + "/file", data=urllib.parse.urlencode({"file_path": vm_path}).encode())
    with urllib.request.urlopen(req, timeout=300) as r:
        data = r.read()
    if local:
        with open(local, "wb") as f:
            f.write(data)
    return data


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "upload":
        upload(args[0], args[1])
    elif cmd in ("run", "runfile"):
        text = open(args[0]).read() if cmd == "runfile" else args[0]
        res = run(text, int(args[1]) if len(args) > 1 else 120)
        print(res.get("output", ""))
    elif cmd == "download":
        download(args[0], args[1])
    else:
        sys.exit(f"unknown command {cmd}")
