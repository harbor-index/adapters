import unittest
from pathlib import Path

from agentswe.adapter import DEFAULT_CACHE_DIR, EXCLUDED_TASKS, PARITY_TASKS, AgentSWEAdapter, ensure_upstream


class SelectTasksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = ensure_upstream(None, DEFAULT_CACHE_DIR)

    def select(self, **options):
        return {task.task_id for task in AgentSWEAdapter(Path("unused"), **options).select_tasks(self.upstream)}

    def test_splits(self):
        full = self.select()
        self.assertEqual(len(full), 20)
        self.assertTrue(full.isdisjoint(EXCLUDED_TASKS))
        self.assertEqual(len(self.select(split="lite")), 8)
        self.assertEqual(self.select(split="parity"), set(PARITY_TASKS))

    def test_excluded_task_by_name(self):
        self.assertEqual(self.select(task_ids=["tbench", "osworld"]), {"terminalbench", "osworld"})


if __name__ == "__main__":
    unittest.main()
