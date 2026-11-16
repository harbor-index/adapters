"""Exercise a real pinned BattleSnake engine with a Python and a Ruby run.sh server.

Run with the pinned native CodeClash environment on PYTHONPATH and a local
codeclash-adapter/battlesnake:f0694c64ecf6 image. No model credentials are used.
"""

from contextlib import ExitStack
import importlib.util
import json
import logging
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from codeclash.arenas.battlesnake.battlesnake import BattleSnakeArena


RUNTIME = Path(__file__).resolve().parents[2] / "src/codeclash/runtime/native_runner.py"
SPEC = importlib.util.spec_from_file_location("snake_test_runtime", RUNTIME)
RUNNER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNNER)
ISOLATION = RUNNER.adapter_module("runtime.battlesnake_isolation")
IMAGE = "codeclash-adapter/battlesnake:f0694c64ecf6"

RUBY_SERVER = r"""
require 'socket'
require 'json'
server = TCPServer.new('127.0.0.1', Integer(ENV.fetch('PORT')))
loop do
  socket = server.accept
  path = socket.gets.split[1]
  headers = {}
  while (line = socket.gets) && line != "\r\n"
    key, value = line.split(':', 2)
    headers[key.downcase] = value.strip if value
  end
  socket.read(headers.fetch('content-length', '0').to_i)
  value = path == '/move' ? {move: 'up'} : {apiversion: '1', author: 'ruby'}
  body = JSON.generate(value)
  socket.write("HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: #{body.bytesize}\r\n\r\n#{body}")
  socket.close
end
"""


def docker(*args, **kwargs):
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, **kwargs
    ).stdout


class Environment:
    def __init__(self, stack):
        self.container_id = (
            docker(
                "run",
                "-d",
                "--rm",
                "--network",
                "none",
                "--entrypoint",
                "sleep",
                IMAGE,
                "infinity",
            )
            .decode()
            .strip()
        )
        stack.callback(docker, "rm", "-f", self.container_id)
        self.config = SimpleNamespace(cwd="/workspace")

    def execute(self, action, cwd="/workspace", timeout=None):
        result = subprocess.run(
            ["docker", "exec", "-w", cwd, self.container_id, "/bin/sh", "-c", action],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "output": result.stdout + result.stderr,
            "returncode": result.returncode,
        }


class IsolatedBattleSnake(unittest.TestCase):
    def test_python_and_ruby_play_in_separate_sandboxes(self):
        with ExitStack() as stack:
            arena = BattleSnakeArena.__new__(BattleSnakeArena)
            arena.environment = Environment(stack)
            arena.config = {"game": {"sims_per_round": 2, "sim_concurrency": 2}}
            arena.logger = logging.getLogger("snake-integration")
            arena.log_env = Path("/logs")
            arena.log_local = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            arena.run_cmd_round = "./battlesnake play --width 7 --height 7"
            players = [
                SimpleNamespace(name=n, environment=Environment(stack))
                for n in ("rubybot", "pythonbot")
            ]
            ruby = players[0].environment.container_id
            # Includes an auxiliary source file and a normal non-Python launch script.
            for filename, data in (
                ("run.sh", "exec ruby fixture.rb"),
                ("fixture.rb", RUBY_SERVER),
            ):
                docker(
                    "exec",
                    "-i",
                    ruby,
                    "sh",
                    "-c",
                    f"cat > {filename}",
                    input=data.encode(),
                )
            image = json.loads(docker("inspect", arena.environment.container_id))[0][
                "Image"
            ]
            records = []
            run_id = str(uuid.uuid4())
            ISOLATION.install_battlesnake_isolation(arena, image, run_id, records)
            stats = arena.run_round(players, 0)
            self.assertEqual(sum(stats.scores.values()), 2)
            self.assertTrue(all(s.valid_submit for s in stats.player_stats.values()))
            self.assertEqual(len(list(arena.log_local.glob("rounds/0/sim_*.jsonl"))), 2)
            self.assertEqual(
                arena.environment.execute("test ! -e /rubybot && test ! -e /pythonbot")[
                    "returncode"
                ],
                0,
            )
            self.assertTrue(records[0]["workers_removed"])
            self.assertEqual(
                len({p["sandbox_id"] for p in records[0]["players"].values()}), 2
            )
            for p in records[0]["players"].values():
                self.assertEqual(p["network"], "none")
                self.assertTrue(p["read_only_root"])
                self.assertEqual(p["cap_drop"], ["ALL"])
                self.assertTrue(p["no_new_privileges"])
                self.assertFalse(p["host_mounts"])
            # Invalid Python still follows the pinned validator's ordinary
            # forfeit path. No competition starts or reads the editor's log.
            python = next(p for p in players if p.name == "pythonbot")
            docker(
                "exec",
                "-i",
                python.environment.container_id,
                "sh",
                "-c",
                "cat > main.py",
                input=b"# unfinished\n",
            )
            invalid = arena.run_round(players, 1)
            self.assertFalse(invalid.player_stats["pythonbot"].valid_submit)
            self.assertEqual(invalid.winner, "rubybot")
            self.assertTrue(records[1]["workers_removed"])
            docker(
                "exec",
                python.environment.container_id,
                "sh",
                "-c",
                "git show HEAD:main.py > main.py",
            )
            start_relay = ISOLATION.start_relay

            def interrupted_start(grader, worker, port, stack):
                if port == 8002:
                    raise OSError("test transport setup interrupted")
                start_relay(grader, worker, port, stack)

            with patch.object(ISOLATION, "start_relay", interrupted_start):
                with self.assertRaisesRegex(OSError, "setup interrupted"):
                    arena.run_round(players, 2)
            self.assertEqual(
                docker(
                    "ps",
                    "-aq",
                    "--filter",
                    f"label=org.harbor.codeclash.run-id={run_id}",
                ).strip(),
                b"",
            )
            # A clean retry reuses the native listening ports on the same grader.
            retry = arena.run_round(players, 2)
            self.assertEqual(sum(retry.scores.values()), 2)


if __name__ == "__main__":
    unittest.main()
