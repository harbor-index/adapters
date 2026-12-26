"""Offline checks for the optional, proxy-aware logging path."""

import asyncio
import io
import json
import unittest
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from agents_last_exam.runtime.guest import egress_proxy as proxy

HAS_YAML = find_spec("yaml") is not None
if HAS_YAML:
    from agents_last_exam.runtime.plugins.egress import (
        DEFAULT_POLICY,
        EgressPlugin,
        load_policy,
    )


class EgressTests(unittest.IsolatedAsyncioTestCase):
    def test_domain_matching_and_empty_policy(self):
        self.assertFalse(proxy.Policy.from_dict({}).allows("api.example.org"))
        policy = proxy.Policy.from_dict(
            {"allow": ["EXAMPLE.ORG."], "deny": ["internal.example.org"]}
        )
        self.assertTrue(policy.allows("api.example.org"))
        self.assertFalse(policy.allows("notexample.org"))
        self.assertFalse(policy.allows("a.internal.example.org"))

    @unittest.skipUnless(HAS_YAML, "requires the optional runtime dependencies")
    async def test_custom_endpoint_must_be_allowed_after_setup(self):
        policy = load_policy(DEFAULT_POLICY)
        self.assertEqual(set(policy.allow), {"api.openai.com", "api.anthropic.com"})
        plugin = EgressPlugin()
        vm = SimpleNamespace(
            guest_python="python.exe",
            exec=AsyncMock(return_value=SimpleNamespace(return_code=0)),
        )
        session = SimpleNamespace(
            upstream_host="api.openai.com",
            environment=vm,
            env={},
            logger=Mock(),
            model={},
        )
        for url in (
            "https://gateway.example.org",
            "http://api.openai.com",
            "https://api.openai.com:8888",
        ):
            session.model["base_url"] = url
            with self.subTest(url=url), self.assertRaises(ValueError):
                await plugin.on_agent_start(session)
        vm.exec.assert_not_awaited()
        session.model["base_url"] = "https://api.openai.com/v1"
        await plugin.on_agent_start(session)
        await plugin.on_agent_stop(session)
        self.assertEqual(vm.exec.await_count, 2)

    async def test_mixed_dns_answers_fail_closed(self):
        loop = asyncio.get_running_loop()
        for ip in (
            "127.0.0.1",
            "10.1.2.3",
            "100.96.0.96",
            "169.254.169.254",
            "::1",
            "fc00::1",
            "::ffff:127.0.0.1",
            "224.0.0.1",
        ):
            answers = [(0, 0, 0, "", (address, 443)) for address in ("1.1.1.1", ip)]
            with (
                self.subTest(ip=ip),
                patch.object(loop, "getaddrinfo", return_value=answers),
                patch.object(asyncio, "open_connection") as dial,
                self.assertRaises(PermissionError),
            ):
                await proxy.connect("api.example.org")
            dial.assert_not_awaited()

    async def test_only_connect_to_an_allowed_domain_on_443(self):
        log = io.StringIO()
        handler = proxy.Proxy(proxy.Policy(("api.example.org",)), log)
        for target in (
            "GET http://api.example.org/",
            "CONNECT api.example.org:80",
            "CONNECT wrong.example.org:443",
            "CONNECT 127.0.0.1:443",
        ):
            reader = asyncio.StreamReader()
            reader.feed_data(
                f"{target} HTTP/1.1\r\nAuthorization: secret\r\n\r\n".encode()
            )
            writer = Mock(drain=AsyncMock())
            with self.subTest(target=target), patch.object(proxy, "connect") as connect:
                await handler.handle(reader, writer)
                connect.assert_not_awaited()
                self.assertTrue(
                    writer.write.call_args.args[0].startswith(b"HTTP/1.1 4")
                )
        self.assertNotIn("secret", log.getvalue())

    async def test_allowed_tunnel_only_dials_checked_ip_and_logs_host(self):
        log = io.StringIO()
        handler = proxy.Proxy(proxy.Policy(("api.example.org",)), log)
        reader = asyncio.StreamReader()
        reader.feed_data(
            b"CONNECT api.example.org:443 HTTP/1.1\r\nAuthorization: secret\r\n\r\npayload"
        )
        reader.feed_eof()
        remote = asyncio.StreamReader()
        client = Mock(drain=AsyncMock())
        peer = Mock(drain=AsyncMock())
        loop = asyncio.get_running_loop()
        answers = [(0, 0, 0, "", ("1.1.1.1", 443))]
        with (
            patch.object(loop, "getaddrinfo", return_value=answers),
            patch.object(
                asyncio, "open_connection", return_value=(remote, peer)
            ) as dial,
        ):
            await handler.handle(reader, client)
        dial.assert_awaited_once_with("1.1.1.1", 443)
        peer.write.assert_called_once_with(b"payload")
        event = json.loads(log.getvalue())
        self.assertEqual(
            (event["host"], event["verdict"]), ("api.example.org", "allow")
        )
        self.assertNotIn("secret", log.getvalue())
        self.assertNotIn("payload", log.getvalue())
