"""Exercise VM startup without a guest image, Docker daemon or KVM."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from os_omni.adapter import TEMPLATE

ENVIRONMENT = TEMPLATE / "environment"
REFERENCE_SHA = "9a76998d058e12e1a6019882cd5c8c74e9a103f634310b7b5ec4e67d5409020f"
DISK = b"test disk"
SHA = hashlib.sha256(DISK).hexdigest()


class EntrypointTests(unittest.TestCase):
    def launch(self, *, accel=None, kvm=False, digest=SHA, info=None):
        # Run through the QEMU launch, never the container bootstrap or firewall.
        source = (ENVIRONMENT / "entrypoint.sh").read_text()
        script, marker, _ = source.partition("vm_pid=$!")
        self.assertTrue(marker)
        script = script.replace("/dev/kvm", "/dev/null" if kvm else "./missing-kvm")
        for path in ("/vm", "/var/log/os-omni", "/run"):
            script = script.replace(path, "." + path)
        stubs = """
        qemu-img() {
            echo "$@" >> image-commands
            if [[ $1 == info ]]; then echo "$INFO"; fi
        }
        qemu-system-x86_64() { printf '%s\\n' "$@" > args; }
        """
        env = {
            "PATH": os.environ["PATH"],
            "INFO": json.dumps(info or {"format": "qcow2"}),
        }
        if accel is not None:
            env["OS_OMNI_ACCEL"] = accel
        if digest is not None:
            env["OS_OMNI_VM_SHA256"] = digest
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            disk = root / "run/os-omni-private/base-image/linux.qcow2"
            disk.parent.mkdir(parents=True)
            disk.write_bytes(DISK)
            result = subprocess.run(
                ["bash", "-c", stubs + script + "\nwait $!"],
                cwd=root,
                env=env,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode:
                self.assertFalse((root / "args").exists())
                if (root / "image-commands").exists():
                    self.assertNotIn("create", (root / "image-commands").read_text())
                return result.stderr
            self.assertIn(
                "create -f qcow2 -F qcow2 -b ./run/os-omni-private/base-image/linux.qcow2 ./vm/working.qcow2",
                (root / "image-commands").read_text(),
            )
            return (root / "args").read_text().splitlines()

    def test_kvm_by_default_no_fallback(self):
        self.assertIn("KVM requires access", self.launch())
        self.assertEqual(self.launch(kvm=True)[2:6], ["-accel", "kvm", "-cpu", "host"])

    def test_explicit_tcg_without_device(self):
        self.assertEqual(
            self.launch(accel="tcg")[2:6],
            ["-accel", "tcg,thread=multi", "-cpu", "Nehalem"],
        )
        self.assertIn("must be kvm or tcg", self.launch(accel="auto"))

    def test_checksum_is_required_even_for_tcg(self):
        for digest in (None, "", "invalid"):
            with self.subTest(digest=digest):
                self.assertIn(
                    "OS_OMNI_VM_SHA256", self.launch(accel="tcg", digest=digest)
                )
        self.assertIn("checksum mismatch", self.launch(accel="tcg", digest="0" * 64))

    def test_only_standalone_qcow2(self):
        for info in (
            {"format": "raw"},
            {"format": "qcow2", "backing-filename": "base"},
            {"format": "qcow2", "format-specific": {"data": {"data-file": "external"}}},
        ):
            with self.subTest(info=info):
                self.assertIn("standalone qcow2", self.launch(accel="tcg", info=info))


class ComposeTests(unittest.TestCase):
    def test_device_and_acceleration_are_selected_together(self):
        if shutil.which("docker-compose"):
            compose = ["docker-compose"]
        elif shutil.which("docker"):
            compose = ["docker", "compose"]
        else:
            self.skipTest("Requires Docker Compose (no daemon needed)")
        for accel in (None, "tcg"):
            with self.subTest(accel=accel):
                env = {**os.environ, "OS_OMNI_VM_DIR": str(ENVIRONMENT)}
                env.pop("OS_OMNI_ACCEL", None)
                env.pop("OS_OMNI_VM_SHA256", None)
                if accel:
                    env.update(OS_OMNI_ACCEL=accel, OS_OMNI_VM_SHA256=SHA)
                result = subprocess.run(
                    [
                        *compose,
                        "-f",
                        "-",
                        "-f",
                        "docker-compose.yaml",
                        "config",
                        "--format",
                        "json",
                    ],
                    input="services: {main: {build: .}}",
                    cwd=ENVIRONMENT,
                    env=env,
                    check=True,
                    text=True,
                    stdout=subprocess.PIPE,
                )
                services = json.loads(result.stdout)["services"]
                self.assertEqual(list(services), ["main"])
                main = services["main"]
                self.assertEqual(main["environment"]["OS_OMNI_ACCEL"], accel or "kvm")
                self.assertEqual(
                    main["environment"]["OS_OMNI_VM_SHA256"],
                    SHA if accel else REFERENCE_SHA,
                )
                self.assertTrue(main["volumes"][0]["read_only"])
                if accel:
                    self.assertFalse(main.get("devices"))
                else:
                    self.assertIn("/dev/kvm", str(main["devices"]))
