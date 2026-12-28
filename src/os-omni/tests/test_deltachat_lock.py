"""Regression tests for the desktop-to-Oracle RPC handoff."""

import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from os_omni.oracle_support.deltachat.profile_lock import lock_owner, release_profile


class ProfileLockTests(unittest.TestCase):
    def test_absent_lock_does_not_create_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            accounts = Path(tmp) / "accounts"
            release_profile(accounts, "missing")
            self.assertFalse(accounts.exists())

    @unittest.skipUnless(
        sys.platform == "linux" and hasattr(os, "pidfd_open"),
        "Requires guest Linux file locks and pidfds",
    )
    def test_only_release_the_expected_profile_owner(self):
        holder = """
import fcntl, signal, sys, time
with open(sys.argv[1], 'w') as f:
    fcntl.flock(f, fcntl.LOCK_EX)
    if sys.argv[2] == 'stuck':
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    print('ready', flush=True)
    time.sleep(20)
"""
        for mode, expected in [("normal", signal.SIGTERM), ("stuck", signal.SIGKILL)]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                accounts = Path(tmp)
                lock = accounts / "accounts.lock"
                with subprocess.Popen(
                    [sys.executable, "-c", holder, str(lock), mode],
                    stdout=subprocess.PIPE,
                    text=True,
                ) as child:
                    try:
                        self.assertEqual(child.stdout.readline().strip(), "ready")
                        self.assertEqual(lock_owner(lock), child.pid)
                        with self.assertRaisesRegex(RuntimeError, "Unexpected"):
                            release_profile(accounts, "/bin/sh")
                        self.assertIsNone(child.poll())
                        release_profile(accounts, sys.executable)
                        self.assertEqual(child.wait(timeout=2), -expected)
                        self.assertIsNone(lock_owner(lock))
                        self.assertTrue(lock.exists())
                    finally:
                        if child.poll() is None:
                            child.kill()
