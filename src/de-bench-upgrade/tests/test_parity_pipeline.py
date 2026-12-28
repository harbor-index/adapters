import json
import tempfile
from unittest.mock import patch
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import run_full_local_parity as pipeline
from run_full_local_parity import stats


class SummaryTest(unittest.TestCase):
    def test_uses_sample_sem_not_standard_deviation(self):
        summary=stats([0,0.5,1])
        self.assertEqual(summary['mean'],0.5)
        self.assertAlmostEqual(summary['sample_sem'],math.sqrt(1/12))

    def test_rejects_incomplete_and_invalid_measurements(self):
        for values in ([1], [1,1], [1,1,1,1], [0,1,float('nan')], [0,1,1.1]):
            with self.assertRaises(ValueError):stats(values)

class CrosscheckTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        replacement = patch.object(pipeline, 'OUTPUT', self.root)
        replacement.start()
        self.addCleanup(replacement.stop)

    def make_report(self, phase):
        base = self.root / phase
        score = {'pass': True, 'checks': {'test': {'passed': True}}}
        for name in ('original/task/score.json', 'harbor/task/trial/verifier/result.json',
                     'crosschecks/task/harbor-patch-original-score.json',
                     'crosschecks/task/original-patch-harbor-score.json'):
            pipeline.write(base/name, score)
        pipeline.write(base/'crosschecks.json', [
            {'task_id': 'task', 'both_submissions_match_all_check_decisions': True}])

    def test_fresh_sanity_launches_offline_replay(self):
        def replay(argv, **kwargs):
            self.assertTrue(argv[1].endswith('crosscheck_local_parity.py'))
            self.assertEqual(argv[2], 'sanity')
            self.make_report('sanity')
        with patch.object(pipeline.subprocess, 'run', side_effect=replay) as run:
            pipeline.crosscheck_phase('sanity', ['task'], reuse=True)
            run.assert_called_once()

    def test_resume_rechecks_saved_decisions_and_preserves_logs(self):
        self.make_report('round-1')
        log = self.root/'round-1-crosschecks.log'
        log.write_text('complete')
        with patch.object(pipeline.subprocess, 'run') as run:
            pipeline.crosscheck_phase('round-1', ['task'], reuse=True)
            replay = self.root/'round-1/crosschecks/task/harbor-patch-original-score.json'
            score = json.loads(replay.read_text())
            score['checks']['test']['passed'] = False
            pipeline.write(replay, score)
            with self.assertRaisesRegex(RuntimeError, 'disagreement'):
                pipeline.crosscheck_phase('round-1', ['task'], reuse=True)
            run.assert_not_called()
        self.assertEqual(log.read_text(), 'complete')

    def test_partial_or_duplicate_reports_stop_resume(self):
        (self.root/'round-1/crosschecks/task').mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, 'Partial'):
            pipeline.crosscheck_phase('round-1', ['task'], reuse=True)
        self.make_report('round-1')
        report = self.root/'round-1/crosschecks.json'
        pipeline.write(report, json.loads(report.read_text()) * 2)
        with self.assertRaisesRegex(RuntimeError, 'Incomplete'):
            pipeline.crosscheck_phase('round-1', ['task', 'other'], reuse=True)
