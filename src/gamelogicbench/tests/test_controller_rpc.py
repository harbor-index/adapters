"""Direct Godot vs. the generated controller proxy, using the real TCP worker."""

import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_verifier import verifier

TEMPLATES = Path(verifier.__file__).parent
GODOT = ["godot", "--headless", "--path", ".", "--script"]


@unittest.skipUnless(shutil.which("godot"), "requires the Godot 4.4 runtime")
class ControllerRPCTests(unittest.TestCase):
    def check_calls(self, source, calls, expected, base=None):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "project.godot").write_text("config_version=5\n")
            if base:
                (root / "base.gd").write_text(base)
            (root / "controller.gd").write_text(source)
            (root / "run.gd").write_text(
                "extends SceneTree\nfunc _initialize():\n"
                "\tvar ctrl = load(OS.get_cmdline_user_args()[0]).new()\n"
                f'\tprint("RESULT ", JSON.stringify([{calls}]))\n\tquit()\n'
            )

            def run(script, **env):
                result = subprocess.run(
                    [*GODOT, "run.gd", "--", "res://" + script],
                    cwd=root,
                    env={**os.environ, **env},
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("SCRIPT ERROR", result.stderr)
                return [
                    line
                    for line in result.stdout.splitlines()
                    if line.startswith("RESULT ")
                ]

            direct = run("controller.gd")
            self.assertEqual(direct, ["RESULT " + expected])
            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = str(reservation.getsockname()[1])
            metadata = root / "interface.json"
            shutil.copy(TEMPLATES / "controller_worker.gd", root / "worker.gd")
            shutil.copy(TEMPLATES / "controller_proxy.gd", root / ".harbor_rpc.gd")
            with subprocess.Popen(
                [*GODOT, "worker.gd", "--", "res://controller.gd", port, str(metadata)],
                cwd=root,
            ) as worker:
                try:
                    deadline = time.monotonic() + 10
                    while not metadata.exists():
                        self.assertIsNone(worker.poll(), "worker exited before startup")
                        self.assertLess(
                            time.monotonic(), deadline, "worker startup timed out"
                        )
                        time.sleep(0.02)
                    proxy = verifier.controller_proxy(metadata, os.getuid())
                    (root / "proxy.gd").write_text(proxy)
                    self.assertEqual(
                        run(
                            "proxy.gd",
                            GLB_CONTROLLER_PORT=port,
                            GLB_CONTROLLER_ERROR=str(root / "error.json"),
                        ),
                        direct,
                    )
                finally:
                    if worker.poll() is None:
                        worker.terminate()

    def test_optional_arguments(self):
        self.check_calls(
            "extends RefCounted\nfunc on_tick(state, debug = false, value = 7):\n"
            "\treturn [state, debug, value]\n",
            "ctrl.on_tick(1), ctrl.on_tick(2, true), ctrl.on_tick(3, false, null)",
            "[[1,false,7],[2,true,7],[3,false,null]]",
        )

    def test_inherited_callback_calls_override(self):
        self.check_calls(
            'extends "res://base.gd"\nfunc choose(state):\n\treturn {"attack": state}\n',
            "ctrl.on_tick(true), ctrl.choose(false)",
            '[{"attack":true},{"attack":false}]',
            base="extends RefCounted\nfunc on_tick(state):\n\treturn choose(state)\n"
            'func choose(state):\n\treturn {"attack": false}\n',
        )
