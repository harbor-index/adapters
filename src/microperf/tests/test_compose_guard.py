"""Check the resolved Compose configuration without starting any services."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "src/microperf/task-template/tests/compose_guard.py"
COMPOSE = "docker-compose.yml"
PROJECT = "microperf-1234"


class ComposeGuardTest(unittest.TestCase):
    system = "hotel"

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # Hotel's compose directory is one level below the version's root.
        self.base = Path(temp.name).resolve()
        self.dir = self.base / "agent/app"
        self.pristine = self.base / "pristine/app"
        self.outside = self.base / "outside"
        for path in (self.dir, self.pristine, self.outside):
            path.mkdir(parents=True)
        self.original = {
            "api": {"build": ".", "image": "example-api:latest"},
            "locust": {"image": "load", "container_name": "locust"},
        }
        self.write(self.pristine / COMPOSE, {"services": self.original})

    @staticmethod
    def write(path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def guard(self, data: dict) -> subprocess.CompletedProcess[str]:
        self.write(self.dir / COMPOSE, data)
        return subprocess.run(
            [sys.executable, GUARD, self.dir, COMPOSE, self.pristine, self.system, PROJECT],
            text=True, capture_output=True,
        )

    def accept(self, data: dict) -> dict:
        result = self.guard(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def reject(self, data: dict, reason: str) -> None:
        result = self.guard(data)
        self.assertEqual(result.returncode, 1, result.stderr or result.stdout)
        self.assertIn(reason, result.stderr)
        self.assertEqual(result.stdout, "")

    def with_service(self, service: dict, **top: dict) -> dict:
        return {"services": {**self.original, "extra": {"image": "alpine", **service}}, **top}

    # One resolution: what is checked is what runs.

    def test_include_is_resolved_as_in_the_run(self) -> None:
        # A decoy sits where a different project name or PWD would look.
        mount = {"services": {"extra": {"image": "alpine", "volumes": [f"{self.outside}:/x:ro"]}}}
        decoy = {"services": {"extra": {"image": "alpine"}}}
        for variable, value, other in (
            ("COMPOSE_PROJECT_NAME", PROJECT, "app"),
            ("PWD", str(self.dir), os.getcwd()),
        ):
            with self.subTest(variable=variable):
                self.write(self.dir / f"p{value}/x.yaml", mount)
                self.write(self.dir / f"p{other}/x.yaml", decoy)
                self.reject(
                    {"include": [f"p${{{variable}}}/x.yaml"], "services": self.original},
                    f"extra: bind mount {self.outside}",
                )

    def test_result_does_not_depend_on_the_workspace_files(self) -> None:
        (self.dir / "app.env").write_text("FROM_FILE=before\n")
        (self.dir / ".env").write_text("TAG=3.19\n")
        self.write(self.dir / "more.yaml", {"services": {"more": {"image": "alpine:${TAG}"}}})
        data = self.with_service({"env_file": ["app.env"], "command": ["echo", "$$HOME"]}, include=["more.yaml"])
        resolved = self.base / "resolved.json"
        resolved.write_text(json.dumps(self.accept(data)))
        for path in (COMPOSE, "more.yaml", "app.env", ".env"):
            (self.dir / path).write_text("invalid: [")
        out = subprocess.check_output(
            ["docker", "compose", "-p", PROJECT, "--project-directory", self.dir, "--env-file", "/dev/null",
             "-f", resolved, "config", "--format", "json"], text=True,
        )
        services = json.loads(out)["services"]
        self.assertEqual(services["more"]["image"], "alpine:3.19")
        self.assertEqual(services["extra"]["environment"], {"FROM_FILE": "before"})
        self.assertEqual(services["extra"]["command"], ["echo", "$$HOME"])

    # Allow-list.

    def test_settings_outside_the_allow_list(self) -> None:
        for key, value in {
            "pid": "service:locust",
            "ipc": "service:locust",
            "network_mode": "service:locust",
            "uts": "host",
            "userns_mode": "host",
            "cgroup": "host",
            "privileged": True,
            "cap_add": ["SYS_ADMIN"],
            "devices": ["/dev/kmsg"],
            "security_opt": ["seccomp:unconfined"],
            "volumes_from": ["locust"],
            "runtime": "other",
            "external_links": ["locust"],
        }.items():
            with self.subTest(key=key):
                self.reject(self.with_service({key: value}), f"extra: {key} is not allowed")

    def test_newer_compose_settings(self) -> None:
        # Compose versions without these settings fail to parse the file. That
        # is not an acceptance either.
        for service in (
            {"provider": {"type": "bash"}},
            {"image": "alpine", "use_api_socket": True},
            {"image": "alpine", "post_start": [{"command": ["true"], "privileged": True}]},
        ):
            with self.subTest(service=service):
                result = self.guard({"services": {**self.original, "extra": service}})
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                if result.returncode == 1:
                    self.assertIn("is not allowed", result.stderr)

    def test_host_network(self) -> None:
        service = {"networks": ["net"]}
        self.reject(
            self.with_service(service, networks={"net": {"external": True, "name": "host"}}),
            "networks.net: external is not allowed",
        )
        self.reject(self.with_service(service, networks={"net": {"driver": "host"}}), "networks.net: driver host")
        # A plain custom name is harmless: the network becomes project-local.
        resolved = self.accept(self.with_service(service, networks={"net": {"name": "host"}}))
        self.assertNotIn("name", resolved["networks"]["net"])

    def test_paths_outside_the_version(self) -> None:
        (self.dir / "link").symlink_to(self.outside)
        out = str(self.outside)
        for service, reason in (
            ({"build": out}, "build context"),
            ({"build": "./link"}, "build context"),
            ({"build": "https://github.com/a/b.git"}, "build context"),
            ({"build": "github.com/a/b"}, "build context"),
            ({"build": {"context": ".", "dockerfile": f"{out}/Dockerfile"}}, "dockerfile"),
            ({"build": {"context": ".", "additional_contexts": {"x": out}}}, "additional context"),
            ({"build": {"context": ".", "tags": ["other"]}}, "tags is not allowed"),
            ({"build": {"context": ".", "network": "host"}}, "network is not allowed"),
            ({"volumes": [f"{out}:/x:ro"]}, "bind mount"),
            ({"volumes": ["./link:/x:ro"]}, "bind mount"),
            ({"volumes": ["/var/run/docker.sock:/x:ro"]}, "bind mount"),
            ({"volumes": [f"{out}:/x"]}, "bind mount"),
            ({"logging": {"driver": "syslog"}}, "logging driver"),
            ({"labels": {"com.docker.compose.service": "locust"}}, "com.docker.* labels"),
        ):
            with self.subTest(service=service):
                self.reject(self.with_service(service), reason)
        self.reject(self.with_service({"configs": ["c"]}, configs={"c": {"file": f"{out}/c"}}), "configs.c: file")
        self.reject(
            self.with_service({"volumes": ["vol:/x"]}, volumes={"vol": {"driver_opts": {"type": "none", "device": out}}}),
            "volumes.vol: driver_opts is not allowed",
        )

    def test_bind_mounts_become_read_only(self) -> None:
        (self.dir / "init.js").write_text("x")
        target = "/docker-entrypoint-initdb.d/init.js"
        for volume in (
            f"./init.js:{target}",
            f"./init.js:{target}:ro",
            {"type": "bind", "source": "./init.js", "target": target, "read_only": False},
        ):
            with self.subTest(volume=volume):
                mounts = self.accept(self.with_service({"volumes": [volume, "data:/data"]}, volumes={"data": {}}))
                bind, named = mounts["services"]["extra"]["volumes"]
                self.assertEqual((bind["source"], bind["read_only"]), (str(self.dir / "init.js"), True))
                self.assertFalse(named.get("read_only"))

    def test_ordinary_changes_are_accepted(self) -> None:
        (self.dir / "conf").write_text("x")
        data = self.with_service(
            {
                "healthcheck": {"test": ["CMD", "true"], "interval": "5s"},
                "volumes": ["./conf:/conf:ro", "data:/data"],
                "tmpfs": ["/tmp"], "ulimits": {"nofile": 65536}, "sysctls": {"net.core.somaxconn": 1024},
                "depends_on": {"api": {"condition": "service_started"}}, "expose": ["80"], "user": "1000",
                "logging": {"options": {"max-size": "50m"}}, "labels": {"team": "x"},
                "deploy": {"resources": {"limits": {"cpus": "1"}}},
            },
            volumes={"data": {}}, networks={"default": {"driver": "bridge"}},
        )
        self.assertIn("extra", self.accept(data)["services"])

    # Images.

    def test_image_only_service_cannot_use_pristine_build(self) -> None:
        for image in ("example-api:latest", "docker.io/library/example-api"):
            with self.subTest(image=image):
                self.reject({"services": {"renamed": {"image": image}}}, "a local image requires a build")

    def test_local_builds_are_project_scoped(self) -> None:
        # Adding a service or dropping a whole service is a valid optimization.
        for name in ("api", "other"):
            data = {"services": {name: {"build": ".", "image": "x"}, "cache": {"image": "memcached"}}}
            resolved = self.accept(data)
            self.assertNotIn("image", resolved["services"][name])
            self.assertEqual(resolved["services"]["cache"]["image"], "memcached")


class LocustTest(ComposeGuardTest):
    """Same rules for martian, plus an unchanged locust service."""

    system = "martian-bank-demo"

    def test_locust_is_unchanged(self) -> None:
        self.accept({"services": {"locust": self.original["locust"]}})
        changed = {**self.original["locust"], "command": "true"}
        self.reject({"services": {"locust": changed}}, "locust service differs")
        self.reject(self.with_service({"hostname": "locust"}), "claims the locust image")

    def test_image_only_service_cannot_use_pristine_build(self) -> None:
        self.reject(self.with_service({"image": "example-api"}), "a local image requires a build")

    def test_local_builds_are_project_scoped(self) -> None:
        self.assertNotIn("image", self.accept({"services": self.original})["services"]["api"])


if __name__ == "__main__":
    unittest.main()
