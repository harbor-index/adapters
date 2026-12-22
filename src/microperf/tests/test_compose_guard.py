"""Check the effective Compose configuration without starting any services."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "src/microperf/task-template/tests/compose_guard.py"


class ComposeImagesTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pristine = self.root / "pristine"
        self.pristine.mkdir()
        self.compose = "docker-compose.yml"
        self.original = {"api": {"build": ".", "image": "example-api:latest"}, "cache": {"image": "memcached"}}
        (self.pristine / self.compose).write_text(json.dumps({"services": self.original}))

    def guard(self, services: dict[str, dict[str, str]]) -> subprocess.CompletedProcess[str]:
        (self.root / self.compose).write_text(json.dumps({"services": services}))
        return subprocess.run(
            [sys.executable, GUARD, self.root, self.compose, self.pristine, "hotel"],
            text=True, capture_output=True,
        )

    def test_image_only_service_cannot_use_pristine_build(self) -> None:
        for image in ("example-api:latest", "docker.io/library/example-api"):
            with self.subTest(image=image):
                result = self.guard({"renamed": {"image": image}})
                self.assertEqual(result.returncode, 1, result.stderr)

    def test_local_builds_are_project_scoped(self) -> None:
        # Adding a service or dropping a whole service is a valid optimization.
        for services in (self.original, {"other": {"build": ".", "image": "other"}, "cache": {"image": "memcached"}}):
            result = self.guard(services)
            self.assertEqual(result.returncode, 0, result.stderr)
            override = self.root / "override.yaml"
            override.write_text(result.stdout)
            for project in ("reference", "agent"):
                images = subprocess.check_output(
                    ["docker", "compose", "-p", project, "-f", self.compose, "-f", override, "config", "--images"],
                    cwd=self.root, text=True,
                )
                service = "api" if "api" in services else "other"
                self.assertCountEqual(images.splitlines(), [f"{project}-{service}", "memcached"])


if __name__ == "__main__":
    unittest.main()
