"""Protect expensive trial launches against silent model drift or exhausted quota."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    'local_parity', Path(__file__).resolve().parents[1]/'scripts/run_local_parity.py')
parity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(parity)


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.old = parity.OUTPUT
        parity.OUTPUT = Path(self.temp.name)
        self.addCleanup(setattr, parity, 'OUTPUT', self.old)

    def session(self, model='gpt-6-astra', effort='medium', version='0.163.0'):
        path = parity.OUTPUT/'session.jsonl'
        rows = [dict(type='session_meta', payload=dict(cli_version=version)),
                dict(type='turn_context', payload=dict(model=model, effort=effort))]
        path.write_text('\n'.join(json.dumps(r) for r in rows))
        return path

    def test_rejects_silent_model_fallback(self):
        with self.assertRaisesRegex(RuntimeError, 'actual model'):
            parity.validate_sessions([self.session(model='gpt-5.6-luna')])

    def test_rejects_missing_trace_and_version_drift(self):
        for paths in ([], [self.session(version='0.146.1')]):
            with self.assertRaisesRegex(RuntimeError, 'version'):
                parity.validate_sessions(paths)

    def test_accepts_matched_native_context(self):
        parity.validate_sessions([self.session()])

    def test_stops_before_launch_when_capacity_is_unknown_or_exhausted(self):
        with self.assertRaisesRegex(RuntimeError, 'No observed'):
            parity.check_quota()
        for quota in ({'primary': None, 'secondary': None}, {},
                      {'primary': {}}, {'primary': {'used_percent': False}},
                      {'primary': {'used_percent': -1}}, {'primary': {'used_percent': float('nan')}},
                      {'primary': {'used_percent': 90}},
                      {'secondary': {'used_percent': 99}},
                      {'spend_control_reached': True}):
            parity.write(parity.OUTPUT/'latest-quota.json', quota)
            with self.assertRaises(RuntimeError):
                parity.check_quota()
        parity.write(parity.OUTPUT/'latest-quota.json', {'primary': {'used_percent': 9}})
        parity.check_quota()

    def test_missing_new_measurement_cannot_reuse_old_capacity(self):
        parity.write(parity.OUTPUT/'latest-quota.json', {'primary': {'used_percent': 9}})
        parity.validate_sessions([self.session()])
        with self.assertRaisesRegex(RuntimeError, 'No observed'):
            parity.check_quota()

    def test_pair_audit_rejects_prompt_drift(self):
        old_dataset = parity.DATASET
        parity.DATASET = parity.OUTPUT/'dataset'
        self.addCleanup(setattr, parity, 'DATASET', old_dataset)
        task = 'example'
        folder = parity.DATASET/task
        folder.mkdir(parents=True)
        (folder/'instruction.md').write_text('original task')
        paths = [parity.OUTPUT/'sanity/original'/task/'session.jsonl',
                 parity.OUTPUT/'sanity/harbor'/task/'trial/agent/sessions/trace.jsonl']
        events = [dict(type='session_meta', payload=dict(base_instructions={'text':'base'})),
                  dict(type='turn_context', payload=dict(model='gpt-6-astra', effort='medium', cwd='/work',
                                                         approval_policy='never', sandbox_policy={'type':'restricted'})),
                  dict(type='response_item', payload=dict(role='user', content=[{'text':'original task'}]))]
        for path in paths:
            path.parent.mkdir(parents=True)
            path.write_text('\n'.join(json.dumps(e) for e in events))
        self.assertTrue(parity.audit_pair(task, 'sanity')['matched'])
        for key, value in [('cwd', '/elsewhere'), ('approval_policy', 'always'),
                           ('sandbox_policy', {'type': 'other'})]:
            earlier = dict(type='turn_context', payload={**events[1]['payload'], key: value})
            paths[1].write_text('\n'.join(json.dumps(e) for e in [earlier, *events]))
            with self.assertRaisesRegex(RuntimeError, 'frozen context'):
                parity.audit_pair(task, 'sanity')
        paths[1].write_text('\n'.join(json.dumps(e) for e in events))
        (parity.OUTPUT/'base-instructions.txt').write_text('base\n')
        self.assertTrue(parity.audit_pair(task, 'sanity')['matched'])
        (parity.OUTPUT/'base-instructions.txt').write_text('base')
        # Provenance can change from model-provided to explicit configuration;
        # only byte-identical effective instruction text may be reused.
        events[0]['payload']['base_instructions']['provenance'] = {'type': 'custom'}
        paths[1].write_text('\n'.join(json.dumps(e) for e in events))
        self.assertTrue(parity.audit_pair(task, 'sanity')['matched'])
        (parity.OUTPUT/'base-instructions.txt').write_text('different base')
        with self.assertRaisesRegex(RuntimeError, 'frozen text'):
            parity.audit_pair(task, 'sanity')
        (parity.OUTPUT/'base-instructions.txt').write_text('base')
        events[-1]['payload']['content'][0]['text'] = 'modified task'
        paths[1].write_text('\n'.join(json.dumps(e) for e in events))
        with self.assertRaisesRegex(RuntimeError, 'prompt/context mismatch'):
            parity.audit_pair(task, 'sanity')
