"""Host advances directly on Odx native ALL OK without running check-pass."""
import copy
import types
import unittest
from unittest.mock import Mock

if __package__:
    from . import test_gui as gui_fixture
else:
    import test_gui as gui_fixture


class HostAuditWaitTests(unittest.TestCase):
    setUp = gui_fixture.GuiTests.setUp

    def host(self):
        self.gui.is_validating = True
        self.gui.finish_validation = Mock()
        self.gui.follower.last_round_result = ("round-02", "all ok")
        self.gui.wait_player_audits = Mock()
        self.backend.validate_finalized_capture = Mock(side_effect=AssertionError("check-pass removed"))
        self.now = 0.0
        def sleep(seconds):
            self.now += seconds
        self.ns["time"] = types.SimpleNamespace(monotonic=lambda: self.now, sleep=sleep)

    def test_native_all_ok_completes_without_running_local_check_pass_or_player_audits(self):
        self.host()
        self.gui.run_post_capture_validation("round-02", 0)
        self.backend.validate_finalized_capture.assert_not_called()
        self.gui.wait_player_audits.assert_not_called()
        self.gui.finish_validation.assert_called_once_with(0, "round-02", True, True, None)

    def test_native_room_failure_keeps_task_without_advancing_progress(self):
        finish = self.gui.finish_validation
        self.host()
        self.gui.finish_validation = Mock(wraps=finish)
        self.gui.follower.last_round_result = ("round-02", "failed: player data")
        self.gui.record_task_completion = Mock()
        before = copy.deepcopy(self.gui.progress)

        self.gui.run_post_capture_validation("round-02", 0)

        self.gui.finish_validation.assert_called_once_with(
            0, "round-02", False, False, "failed: player data")
        self.backend.validate_finalized_capture.assert_not_called()
        self.gui.wait_player_audits.assert_not_called()
        self.gui.record_task_completion.assert_not_called()
        self.assertEqual(self.gui.progress, before)
        self.assertFalse(self.gui.is_validating)
        self.assertFalse(self.gui.is_in_cooldown)
        self.backend.cleanup_all_odx.assert_not_called()

    def test_timeout_waiting_for_all_ok_holds_task_without_progress(self):
        self.host()
        self.gui.follower.last_round_result = None
        self.gui.follower.get_round_outcome = Mock(return_value=("pending", ""))
        self.gui.run_post_capture_validation("round-02", 0)
        args = self.gui.finish_validation.call_args.args
        self.assertEqual(args[:4], (0, "round-02", False, False))
        self.assertIn("ALL OK", args[4])

    def test_stale_token_cannot_apply_to_new_host_task(self):
        self.host()
        self.gui.follower.last_round_result = None
        def bump_token():
            self.gui._transition_token += 1
        self.gui.follower.check_new_lines.side_effect = bump_token
        self.gui.run_post_capture_validation("round-02", 0)
        self.gui.finish_validation.assert_not_called()
        self.backend.cleanup_all_odx.assert_not_called()

    def test_host_odx_exit_aborts_wait_immediately(self):
        self.host()
        self.gui.follower.last_round_result = None
        self.gui._host_process = Mock(poll=Mock(return_value=0xC0000005))
        self.gui.owned_odx_window = Mock(return_value=None)
        self.gui.run_post_capture_validation("round-02", 0)
        args = self.gui.finish_validation.call_args.args
        self.assertEqual(args[:4], (0, "round-02", False, False))
        self.assertIn("0xC0000005", args[4])


if __name__ == "__main__":
    unittest.main()
