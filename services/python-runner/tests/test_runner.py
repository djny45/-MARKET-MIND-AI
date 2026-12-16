import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app import main


class PythonRunnerTests(unittest.TestCase):
    def setUp(self):
        main.RUNNER_TOKEN = "t" * 40
        main.RUN_SLOTS = main.threading.BoundedSemaphore(main.MAX_CONCURRENT_RUNS)

    def test_token_is_constant_time_checked_and_minimum_length_enforced(self):
        main.require_token("Bearer " + "t" * 40)
        with self.assertRaises(HTTPException) as denied:
            main.require_token("Bearer wrong")
        self.assertEqual(denied.exception.status_code, 401)

        main.RUNNER_TOKEN = "short"
        with self.assertRaises(HTTPException):
            main.require_token("Bearer short")

    def test_execute_uses_ephemeral_isolated_container_and_caps_output(self):
        fake_container = Mock()
        fake_container.wait.return_value = {"StatusCode": 0}
        fake_container.logs.return_value = iter([b"hello world"])
        fake_client = Mock()
        fake_client.containers.run.return_value = fake_container

        with patch.object(main, "client", fake_client):
            result = main.execute(main.ExecuteRequest(code="print('hello')"))

        self.assertTrue(result["ok"])
        self.assertEqual(result["stdout"], "hello world")
        self.assertEqual(result["exitCode"], 0)
        kwargs = fake_client.containers.run.call_args.kwargs
        self.assertTrue(kwargs["network_disabled"])
        self.assertTrue(kwargs["read_only"])
        self.assertEqual(kwargs["user"], "65534:65534")
        self.assertEqual(kwargs["cap_drop"], ["ALL"])
        self.assertEqual(kwargs["mem_limit"], "128m")
        self.assertEqual(kwargs["pids_limit"], 32)
        self.assertTrue(kwargs["init"])
        fake_container.remove.assert_called_once_with(force=True)

    def test_runtime_timeout_kills_and_removes_only_the_job_container(self):
        from requests.exceptions import ReadTimeout

        fake_container = Mock()
        fake_container.wait.side_effect = ReadTimeout("runner timeout")
        fake_client = Mock()
        fake_client.containers.run.return_value = fake_container

        with patch.object(main, "client", fake_client):
            result = main.execute(main.ExecuteRequest(code="while True: pass"))

        self.assertFalse(result["ok"])
        self.assertIn("5-second time limit", result["error"])
        fake_container.kill.assert_called_once()
        fake_container.remove.assert_called_once_with(force=True)

    def test_concurrency_limit_rejects_extra_execution(self):
        main.RUN_SLOTS.acquire()
        main.RUN_SLOTS.acquire()
        try:
            with self.assertRaises(HTTPException) as denied:
                main.execute(main.ExecuteRequest(code="print(1)"))
            self.assertEqual(denied.exception.status_code, 429)
        finally:
            main.RUN_SLOTS.release()
            main.RUN_SLOTS.release()

    def test_output_is_truncated(self):
        fake_container = Mock()
        fake_container.wait.return_value = {"StatusCode": 0}
        fake_container.logs.return_value = iter([b"x" * (main.MAX_OUTPUT_BYTES + 100)])
        fake_client = Mock()
        fake_client.containers.run.return_value = fake_container

        with patch.object(main, "client", fake_client):
            result = main.execute(main.ExecuteRequest(code="print('x')"))

        self.assertEqual(len(result["stdout"]), main.MAX_OUTPUT_BYTES)
        self.assertTrue(result["truncated"])


if __name__ == "__main__":
    unittest.main()
