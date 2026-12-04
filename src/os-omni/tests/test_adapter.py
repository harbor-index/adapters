"""Contract checks without Docker or model calls."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from os_omni import adapter


class AdapterContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'upstream'
        self.repo.mkdir()
        self.git('init', '-q')
        (self.repo / 'evaluators').mkdir()
        (self.repo / 'evaluators/__init__.py').write_text('')
        (self.repo / 'evaluators/fake.py').write_text('# evaluator-private-sentinel\n')
        tasks = self.repo / 'tasks/v1/linux'
        tasks.mkdir(parents=True)
        self.ids = ['linux.app.a', 'linux.app.b']
        entries = []
        self.instruction = 'Use the GUI.\nPreserve this exact instruction.'
        for ident in self.ids:
            path = tasks / f'{ident}.yaml'
            raw = {'task_id': ident, 'platform': 'linux', 'instruction': self.instruction,
                   'init': {'initializer_id': 'initializers.fake:Setup', 'params': {}},
                   'evaluation': {'evaluator_id': 'evaluators.fake:Evaluate', 'params': {'secret': 'answer-private-sentinel'}},
                   'limits': {'max_steps': 20, 'step_timeout_seconds': 30},
                   'metadata': {'difficulty': 'hard', 'oracle_task': 'private-oracle-reference'}}
            if ident == self.ids[0]:
                raw['init'] = {
                    'initializer_id': adapter.OFFICE_INITIALIZER,
                    'params': {'seed_downloads': [
                        {'url': 'https://example.test/input.xlsx', 'path': '/tmp/input.xlsx'},
                        {'url': 'https://example.test/gold.xlsx', 'path': '/tmp/gold.xlsx'},
                    ], 'open_documents_after_download': ['/tmp/input.xlsx']},
                }
                raw['evaluation']['params']['expected_path'] = '/tmp/gold.xlsx'
            path.write_text(json.dumps(raw))  # JSON is also valid YAML.
            entries.append({'task_id': ident, 'track': 'linux', 'task_path': str(path.relative_to(self.repo))})
        (self.repo / 'tasks/v1/manifest.json').write_text(json.dumps({'release': 'v1', 'task_count': 2, 'tasks': entries}))
        self.git('add', '.')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', 'commit', '-qm', 'Fixture')
        revision = self.git('rev-parse', 'HEAD').strip()
        pin = patch.object(adapter, 'UPSTREAM_REVISION', revision)
        pin.start()
        self.addCleanup(pin.stop)

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True, text=True).stdout

    def build(self, **kwargs):
        return adapter.OSOmniAdapter(self.root/'out', source_dir=self.repo, **kwargs).run()

    def test_preserves_instruction_and_hides_evaluation(self):
        self.build()
        dest = self.root/'out/linux-app-a'
        self.assertEqual((dest/'instruction.md').read_text(), self.instruction)
        public = (dest/'environment/task.json').read_text()
        self.assertNotIn('answer-private-sentinel', public)
        self.assertNotIn('private-oracle-reference', public)
        private = (dest/'tests/task.yaml').read_text()
        self.assertIn('answer-private-sentinel', private)
        config = tomllib.loads((dest/'task.toml').read_text())
        self.assertEqual(config['task']['name'], 'os-copilot/os-omni--linux-app-a')
        self.assertEqual(config['agent']['timeout_sec'], 600)
        self.assertFalse((dest/'solution/reference.py').exists())

    def test_comparison_fixture_is_only_available_to_verifier(self):
        self.build(task_ids=['linux.app.a'])
        dest = self.root/'out/linux-app-a'
        public = json.loads((dest/'environment/task.json').read_text())
        fixtures = json.loads((dest/'tests/comparison-fixtures.json').read_text())
        raw = json.loads((dest/'tests/task.yaml').read_text())
        original = raw['init']['params']['seed_downloads']
        self.assertEqual(public['init']['params']['seed_downloads'], original[:1])
        self.assertEqual(fixtures, original[1:])
        self.assertEqual(public['init']['params']['open_documents_after_download'], ['/tmp/input.xlsx'])

    def test_generation_is_pinned_even_with_worktree_edits(self):
        (self.repo/'tasks/v1/linux/linux.app.a.yaml').write_text('not the original task')
        self.build(task_ids=['linux.app.a'])
        self.assertEqual((self.root/'out/linux-app-a/instruction.md').read_text(), self.instruction)

    def test_no_overwrite_by_default(self):
        self.build()
        sentinel = self.root/'out/linux-app-a/keep.txt'
        sentinel.write_text('local change')
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(sentinel.read_text(), 'local change')

    def test_unknown_id_and_missing_oracles_do_not_write(self):
        with self.assertRaises(ValueError):
            self.build(task_ids=['typo'])
        with self.assertRaises(ValueError):
            self.build(require_oracles=True)
        self.assertFalse((self.root/'out').exists())

    def test_extra_oracle_is_private_and_unverified(self):
        oracles = self.root/'references'
        oracles.mkdir()
        (oracles/'linux-app-a.py').write_text('# private-reference-sentinel\n')
        report = self.build(task_ids=['linux.app.a'], oracle_dir=oracles, require_oracles=True)
        dest = self.root/'out/linux-app-a'
        self.assertEqual(report['oracle_available'], 1)
        self.assertFalse(report['tasks'][0]['oracle_verified'])
        self.assertIn('private-reference-sentinel', (dest/'solution/reference.py').read_text())
        self.assertNotIn('private-reference-sentinel', (dest/'environment/task.json').read_text())

    def test_invalid_limit(self):
        with self.assertRaises(ValueError):
            self.build(limit=0)

    def test_probe_rejects_changed_task_before_contacting_runtime(self):
        from os_omni import probe

        self.build(task_ids=['linux.app.a'])
        task_dir = self.root/'out/linux-app-a'
        private = task_dir/'tests/task.yaml'
        private.write_text(private.read_text() + '\n# changed verifier input\n')
        revision = self.git('rev-parse', 'HEAD').strip()
        with patch.object(probe, 'UPSTREAM_REVISION', revision):
            with self.assertRaisesRegex(ValueError, 'differs from the original'):
                probe.probe_task(task_dir, self.repo, self.root/'evidence',
                                 'http://127.0.0.1:9', 'UNUSED_TEST_TOKEN', 30)
        self.assertFalse((self.root/'evidence').exists())


class PruningTests(unittest.TestCase):
    def test_pruning_removes_answers_but_keeps_initializers_and_assets(self):
        source = adapter.TEMPLATE/'environment/prune_source.py'
        spec = importlib.util.spec_from_file_location('prune_source', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = ['.git/objects/secret', 'evaluators/answer.py', 'core/llm/providers/gui_oracle_adapter.py',
                     'tasks/v1/linux/task.yaml', 'tasks/v1/linux/oracle_expected/expected.json',
                     'tasks/v1/manifest.json', 'initializers/linux/setup.py', 'tasks/v1/linux/files/input.txt']
            for name in paths:
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('fixture')
            module.prune(root)
            for name in paths[:-2]:
                self.assertFalse((root/name).exists(), name)
            for name in paths[-2:]:
                self.assertTrue((root/name).exists(), name)


class MusicSetupTests(unittest.TestCase):
    def test_seed_generation_uses_original_transport_for_upload(self):
        source = adapter.TEMPLATE / "environment/common.py"
        spec = importlib.util.spec_from_file_location("adapter_common", source)
        module = importlib.util.module_from_spec(spec)
        runtime = "platforms.linux.runtime_env.controller"
        with patch.dict(sys.modules, {runtime: SimpleNamespace(LinuxRuntimeController=object)}):
            spec.loader.exec_module(module)
        task = SimpleNamespace(init=SimpleNamespace(
            initializer_id="initializers.linux.spotube:SpotubeInitializer", params={}
        ))
        transport = Mock()
        setup = module.initializer_context(task, transport, Path("."))
        script = 'music_root = pathlib.Path("/home/user/Music")'
        with patch.object(module, "stage_music_fixtures") as stage:
            setup["controller"].run_bash_script(script, timeout=120)
            stage.assert_called_once_with(transport, script)
        setup["controller"].run_bash_script("test -x /usr/bin/rhythmbox", timeout=10)
        transport.run_bash_script.assert_called_once_with("test -x /usr/bin/rhythmbox", timeout=10)


class RewardContractTests(unittest.TestCase):
    def setUp(self):
        source = adapter.TEMPLATE/'tests/reward.py'
        spec = importlib.util.spec_from_file_location('reward', source)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def test_only_pass_and_fail_produce_rewards(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            for status, code, reward in [('PASS', 0, '1\n'), ('FAIL', 1, '0\n')]:
                self.assertEqual(self.module.record_result({'status': status}, output), code)
                self.assertEqual((output/'reward.txt').read_text(), reward)

    def test_errors_never_reuse_an_old_success_reward(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            for status in ['ERROR', 'UNDETERMINED', 'UNKNOWN']:
                (output/'reward.txt').write_text('1\n')
                with self.assertRaises(RuntimeError):
                    self.module.record_result({'status': status, 'message': 'infra'}, output)
                self.assertFalse((output/'reward.txt').exists())
                self.assertEqual(json.loads((output/'evaluation.json').read_text())['status'], status)


if __name__ == '__main__':
    unittest.main()
