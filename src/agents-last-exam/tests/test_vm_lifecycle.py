"""Cloud lifecycle tests using fake providers, clients and processes only."""

import asyncio
import json
import logging
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from agents_last_exam.runtime.cloud import build_provider
from agents_last_exam.runtime.cloud.base import Vm, VmSpec

HAS_HARBOR = find_spec("harbor") is not None
if HAS_HARBOR:
    from harbor.models.task.config import EnvironmentConfig
    from harbor.models.trial.paths import TrialPaths

    from agents_last_exam.runtime.environments import windows_vm
    from agents_last_exam.runtime.vm.cua import ExecResult


class CloudTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.spec = VmSpec("trial", "image-test", 409600, 4, 16384)
        self.location = {"region": "test", "zone": "test"}
        self.network = {"subnet_id": "subnet-test", "security_group_ids": ["sg"]}
        self.provider = self.cloud("volcengine", "nat")

    def cloud(self, vendor, kind, **extra):
        network = dict(self.network, type=kind, **extra)
        if vendor == "tencent":
            network["vpc_id"] = "vpc-test"
        return build_provider(vendor, {"location": self.location, "network": network})

    def test_outbound_public_ip_does_not_enable_public_cua(self):
        for vendor, kind in [("volcengine", "eip"), ("tencent", "public_ip")]:
            with self.subTest(vendor=vendor):
                self.assertEqual(self.cloud(vendor, kind).access, "private")
                with self.assertRaisesRegex(ValueError, "private"):
                    self.cloud(vendor, kind, access="public")
                with self.assertRaisesRegex(ValueError, "outbound_check"):
                    self.cloud(vendor, "nat", outbound_check="host:65536").validate(
                        self.spec
                    )

    async def test_ecs_waits_for_egress_but_only_returns_private_ip(self):
        cloud = self.cloud("volcengine", "eip")
        instance = {
            "Status": "Running",
            "NetworkInterfaces": [{"PrimaryIpAddress": "10.0.0.1"}],
        }
        eip = {"AllocationId": "eip-1", "IpAddress": "192.0.2.1"}
        replies = [
            {"Instances": [instance]},
            {"Instances": [dict(instance, EipAddress=eip)]},
            {},  # DeleteInstance accepted
            {"Instances": []},
            {"EipAddresses": [eip]},
            {"Instances": []},
            {"EipAddresses": []},
        ]
        with (
            patch.object(cloud, "_ve", side_effect=replies) as ve,
            patch("asyncio.sleep"),
        ):
            self.assertEqual(await cloud._wait_running("vm"), "10.0.0.1")
            await cloud.release("vm")
        self.assertEqual(ve.await_count, len(replies))
        self.assertEqual(ve.await_args.args[-1], "eip-1")

    async def test_cvm_waits_for_termination_even_if_already_terminating(self):
        class SdkError(Exception):
            def get_code(self):
                return "UnsupportedOperation.InstanceStateTerminating"

        cloud = self.cloud("tencent", "public_ip")
        client = Mock()
        cloud._sdk_cache = client, Mock(), SdkError
        client.TerminateInstances.side_effect = SdkError("sensitive")
        client.DescribeInstances.side_effect = [
            SimpleNamespace(InstanceSet=[SimpleNamespace(InstanceState=state)])
            for state in ("TERMINATING", "TERMINATED")
        ]
        with patch("asyncio.sleep"):
            await cloud.release("vm")
        self.assertEqual(client.DescribeInstances.call_count, 2)

    async def test_cli_transport_failure_does_not_log_signed_urls(self):
        error = b"send request failed: sensitive"
        process = Mock(returncode=1, communicate=AsyncMock(return_value=(b"", error)))
        with (
            patch("asyncio.create_subprocess_exec", return_value=process),
            patch("asyncio.sleep"),
            self.assertLogs(self.provider.logger) as messages,
            self.assertRaises(RuntimeError) as failure,
        ):
            await self.provider.state("vm")
        self.assertNotIn("sensitive", "".join(messages.output) + str(failure.exception))

    async def test_late_create_result_is_reclaimed_after_build_timeout(self):
        pending = asyncio.Event()
        ready = asyncio.Event()

        async def create(spec):
            pending.set()
            await ready.wait()
            return "late-vm"

        with (
            patch.object(self.provider, "create", side_effect=create),
            patch.object(self.provider, "_wait_running") as boot,
            patch.object(self.provider, "release") as release,
        ):
            task = asyncio.create_task(self.provider.acquire(self.spec))
            await pending.wait()
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            ready.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        boot.assert_not_awaited()
        release.assert_awaited_once_with("late-vm")

    async def test_boot_failure_rolls_back_with_instance_id(self):
        with (
            patch.object(self.provider, "create", return_value="created"),
            patch.object(
                self.provider, "_wait_running", side_effect=RuntimeError("boot failed")
            ),
            patch.object(self.provider, "release") as release,
            self.assertRaisesRegex(RuntimeError, "boot failed"),
        ):
            await self.provider.acquire(self.spec)
        release.assert_awaited_once_with("created")

    async def test_cloud_cli_timeout_reaps_process_without_repeating_create(self):
        process = Mock()
        process.communicate = AsyncMock(side_effect=asyncio.Event().wait)
        process.wait = AsyncMock()
        with (
            patch("agents_last_exam.runtime.cloud.volcengine._CLI_TIMEOUT", 0),
            patch("asyncio.create_subprocess_exec", return_value=process) as start,
            self.assertRaisesRegex(RuntimeError, "RunInstances.*timed out"),
        ):
            await self.provider.create(self.spec)
        start.assert_awaited_once()
        process.kill.assert_called_once()
        process.wait.assert_awaited_once()


@unittest.skipUnless(HAS_HARBOR, "install Harbor to exercise Harbor bindings")
class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.vm = Vm("trial-vm", "10.0.0.12")
        self.provider = SimpleNamespace(
            label="fake",
            outbound_check=None,
            validate=Mock(),
            acquire=AsyncMock(return_value=self.vm),
            release=AsyncMock(),
            manual_delete_hint=lambda vm_id: f"delete {vm_id}",
        )
        self.env = self.make_env()
        self.env.logger = self.provider.logger = Mock()

    def make_env(self, session_id="trial__env", **kwargs):
        with patch.object(windows_vm, "build_provider", return_value=self.provider):
            return windows_vm.WindowsVmEnvironment(
                environment_dir=self.root / "environment",
                environment_name="kicad",
                session_id=session_id,
                trial_paths=TrialPaths(self.root / "trial"),
                task_env_config=EnvironmentConfig(
                    os="windows", workdir="C:/ale/pcb", docker_image="image-test"
                ),
                **kwargs,
            )

    async def test_public_or_ambiguous_endpoint_rejected_before_probe(self):
        for address in (
            "192.0.2.1",
            "example.org",
            "169.254.169.254",
            "::ffff:192.0.2.1",
            "fd00::1%zone",
        ):
            with (
                self.subTest(address=address),
                patch.object(
                    self.env,
                    "_wait_for_cua",
                    side_effect=AssertionError("unexpected probe"),
                ) as probe,
            ):
                self.provider.acquire.return_value = Vm("external", address)
                self.provider.release.reset_mock()
                with self.assertRaisesRegex(ValueError, "private"):
                    await self.env.start(False)
                probe.assert_not_awaited()
                self.provider.release.assert_awaited_once_with("external")

    def test_literal_private_and_tunnel_endpoints(self):
        for ip, authority in (
            ("127.0.0.1", "127.0.0.1"),
            ("::1", "[::1]"),
            ("fd00::4", "[fd00::4]"),
        ):
            with self.subTest(ip=ip):
                self.assertEqual(
                    windows_vm._cua_endpoint(ip, 5000), f"http://{authority}:5000"
                )

    async def test_launch_transport_failure_cancels_before_removing_envelope(self):
        client = AsyncMock()
        client.powershell.side_effect = [
            RuntimeError("lost reply"),
            ExecResult(0),
            ExecResult(0),
        ]
        runner = windows_vm.JobRunner(client, AsyncMock(), Mock())
        with self.assertRaisesRegex(RuntimeError, "lost reply"):
            await runner.run("echo hello", cwd="C:/ale", env={})
        launch, cancel, remove = client.powershell.await_args_list
        self.assertEqual(launch.kwargs["JobDir"], cancel.kwargs["JobDir"])
        self.assertEqual(cancel.kwargs["JobDir"], remove.kwargs["Path"])

    async def test_guest_interpreter_is_reserved_and_supports_spaces(self):
        executable = r"C:\Program Files\Python\python.exe"
        env = self.make_env(guest_python=executable)
        env._files = Mock()
        env._jobs = AsyncMock()
        env._jobs.run.return_value = ExecResult(0)
        await env.exec("check", env={"harbor_guest_python": "wrong", "KEEP": "ok"})
        self.assertEqual(
            env._jobs.run.await_args.kwargs["env"],
            {"HARBOR_GUEST_PYTHON": executable, "KEEP": "ok"},
        )
        for bad in ("python.exe -c", "C:\\", "python.exe\\", "python.exe\n"):
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(ValueError, "guest_python"),
            ):
                self.make_env(guest_python=bad)

    async def test_close_error_cannot_replace_start_failure_or_block_release(self):
        client = AsyncMock()
        client.close.side_effect = RuntimeError("close failed")
        with (
            patch.object(self.env, "_wait_for_cua"),
            patch.object(windows_vm.cua, "CuaServerClient", return_value=client),
            patch.object(
                windows_vm.JobRunner,
                "install",
                side_effect=RuntimeError("install failed"),
            ),
            self.assertRaisesRegex(RuntimeError, "install failed"),
        ):
            await self.env.start(False)
        self.provider.release.assert_awaited_once_with(self.vm.id)
        self.assertIsNone(self.env._vm)

    async def test_close_error_during_stop_still_releases(self):
        self.env._vm = self.vm
        self.env._client = AsyncMock()
        self.env._client.close.side_effect = RuntimeError("close failed")
        with self.assertRaisesRegex(RuntimeError, "close failed"):
            await self.env.stop(delete=True)
        await self.env.stop(delete=True)
        self.provider.release.assert_awaited_once_with(self.vm.id)

    async def test_repeated_cancellation_does_not_abandon_acquisition_or_release(self):
        acquiring, acquired = asyncio.Event(), asyncio.Event()
        releasing, released = asyncio.Event(), asyncio.Event()

        async def acquire(spec):
            acquiring.set()
            await acquired.wait()
            return self.vm

        async def release(vm_id):
            releasing.set()
            await released.wait()

        self.provider.acquire.side_effect = acquire
        self.provider.release.side_effect = release
        async with asyncio.timeout(2):
            task = asyncio.create_task(self.env.start(False))
            await acquiring.wait()
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            acquired.set()
            await releasing.wait()
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            released.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.provider.release.assert_awaited_once_with(self.vm.id)
        self.assertIsNone(self.env._vm)

    async def test_cancelled_cleanup_does_not_skip_release(self):
        self.env._vm = self.vm
        self.env._client = AsyncMock()
        self.env._client.close.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.env.stop(delete=True)
        self.provider.release.assert_awaited_once_with(self.vm.id)

    async def test_release_exhaustion_keeps_instance_for_retry(self):
        self.env._vm = self.vm
        self.provider.logger = logging.getLogger(__name__)
        self.provider.release.side_effect = RuntimeError("sensitive-api-response")
        with (
            patch("asyncio.sleep"),
            self.assertLogs(self.provider.logger, level="WARNING") as messages,
            self.assertRaisesRegex(RuntimeError, "delete trial-vm"),
        ):
            await self.env.stop(delete=True)
        self.assertRegex(messages.output[-1], r"ERROR:.*fake trial-vm.*delete trial-vm")
        self.assertNotIn("sensitive-api-response", "".join(messages.output))
        self.assertIs(self.env._vm, self.vm)
        self.provider.release.side_effect = None
        await self.env.stop(delete=True)
        self.assertIsNone(self.env._vm)
        self.assertEqual(self.provider.release.await_count, 4)

    def test_collection_preserves_both_environment_records_and_replaces_retries(self):
        verifier = self.make_env(session_id="trial__verifier__0")
        self.env._collector = SimpleNamespace(records=[])
        self.env._not_collected[("file", "a", "b")] = "retry"
        self.env._write_collection_record()
        verifier._collector = SimpleNamespace(records=[{"source": "reward"}])
        verifier._write_collection_record()
        self.env._not_collected.clear()
        self.env._collector.records.append({"source": "output"})
        self.env._write_collection_record()
        record = json.loads((self.root / "trial/collection.json").read_text())
        self.assertEqual(record["not_collected"], [])
        self.assertEqual(
            {row["session_id"]: row["source"] for row in record["collected"]},
            {self.env.session_id: "output", verifier.session_id: "reward"},
        )
