import unittest

from seika_runtime_policy import should_start_codex_worker


class SeikaRuntimePolicyTests(unittest.TestCase):
    def test_should_start_codex_worker_true_only_for_enabled_leader(self) -> None:
        self.assertTrue(should_start_codex_worker(leader=True, worker_enabled=True))
        self.assertFalse(should_start_codex_worker(leader=True, worker_enabled=False))
        self.assertFalse(should_start_codex_worker(leader=False, worker_enabled=True))
        self.assertFalse(should_start_codex_worker(leader=False, worker_enabled=False))


if __name__ == "__main__":
    unittest.main()
