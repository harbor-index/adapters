"""The seeder builds the input chats; it must not seed any task replies."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from os_omni.adapter import DELTACHAT_INITIALIZER, ORACLE_SUPPORT, split_task_inputs
from os_omni.oracle_support.deltachat_guest_seed import RpcClient

RPC = shutil.which("deltachat-rpc-server")


class DeltaChatTests(unittest.TestCase):
    def test_offline_cache_is_not_shared_with_live_profiles(self):
        params = {"app_command": "deltachat-desktop"}
        original = {
            "init": {"initializer_id": DELTACHAT_INITIALIZER, "params": params},
            "evaluation": {"params": {"expectations": ["private"]}},
        }
        public, fixtures = split_task_inputs(original)
        self.assertEqual(fixtures, [])
        self.assertNotIn("evaluation", public)
        self.assertNotIn("cache_archive", params)
        self.assertEqual(
            public["init"]["params"]["cache_archive"],
            "/tmp/os-omni-deltachat-offline.tar.gz",
        )

    @unittest.skipUnless(RPC, "requires the v3-era deltachat-rpc-server")
    def test_desktop_rpc_can_read_the_offline_inbox_and_queue_a_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "profile"
            contact = {
                "key": "alice",
                "display_name": "Alice",
                "messages": ["First message", "Second message"],
            }
            group = {"name": "Test", "members": ["alice"], "messages": ["Agenda"]}
            spec = {
                "profile_root": str(root),
                "temp_root": str(Path(tmp) / "temp"),
                "rpc_path": RPC,
                "contacts": [contact],
                "group": group,
            }
            subprocess.run(
                [sys.executable, "-I", str(ORACLE_SUPPORT / "deltachat_guest_seed.py")],
                env={**os.environ, "HELLOWORLD_DELTA_SEED_JSON": json.dumps(spec)},
                capture_output=True,
                check=True,
                timeout=30,
            )
            fixture = json.loads((root / "benchmark_manifest.json").read_text())
            self.assertEqual(
                fixture["main_account"]["address"], "owner@os-omni.invalid"
            )
            client = RpcClient(RPC, root / "accounts")
            try:
                (owner,) = client.call("get_all_account_ids")
                visible = client.call("get_chatlist_entries", [owner, None, None, None])
                direct = fixture["contacts"]["alice"]["chat_id_on_main"]
                team = fixture["groups"]["ops_sprint"]["chat_id_on_main"]
                self.assertIn(direct, visible)
                self.assertIn(team, visible)
                for chat, seed in ((direct, contact), (team, group)):
                    ids = client.call("get_message_ids", [owner, chat, False, False])
                    messages = [client.call("get_message", [owner, n]) for n in ids]
                    texts = [m["text"] for m in messages if not m["isInfo"]]
                    self.assertEqual(texts, seed["messages"])
                    self.assertEqual(messages[-1]["fromId"] == 1, chat == team)
                reply = client.call("misc_send_text_message", [owner, direct, "Reply"])
                self.assertEqual(
                    client.call("get_message", [owner, reply])["fromId"], 1
                )
            finally:
                client.close()
