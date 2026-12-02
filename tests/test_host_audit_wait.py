"""Host uses the same finalization gate while retaining room ALL OK checks."""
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

    def host(self, *, passed=True, error="", cancelled=False):
        self.gui.is_validating = True
        self.gui.finish_validation = Mock()
        self.gui.follower.last_round_result = ("round-02", "all ok")
        self.backend.validate_finalized_capture = Mock(return_value=types.SimpleNamespace(
            passed=passed, target="actual-capture/round-02", error=error, cancelled=cancelled))

    def test_waited_local_pass_and_room_all_ok_are_forwarded(self):
        self.host()
        self.gui.run_post_capture_validation("round-02", 0)
        self.backend.validate_finalized_capture.assert_called_once()
        self.gui.finish_validation.assert_called_once_with(0, "round-02", True, True, None)

    def test_room_all_ok_cannot_override_failed_local_audit(self):
        self.host(passed=False, error="video.mp4 incomplete")
        self.gui.run_post_capture_validation("round-02", 0)
        self.gui.finish_validation.assert_called_once_with(
            0, "round-02", False, False, "video.mp4 incomplete")

    def test_local_failure_is_reported_without_room_wait_or_progress(self):
        finish = self.gui.finish_validation
        self.host(passed=False, error="raw/input_events.csv row 19: UNBOUND_KEY")
        self.gui.finish_validation = Mock(wraps=finish)
        self.gui.follower.last_round_result = None
        self.gui.follower.get_round_outcome = Mock(return_value=("pending", "render pending"))
        self.gui.wait_player_audits = Mock()
        self.gui.record_task_completion = Mock()
        before = copy.deepcopy(self.gui.progress)
        clock = types.SimpleNamespace(monotonic=Mock(return_value=0), sleep=Mock())
        self.ns["time"] = clock

        self.gui.run_post_capture_validation("round-02", 0)

        self.gui.finish_validation.assert_called_once_with(
            0, "round-02", False, False, "raw/input_events.csv row 19: UNBOUND_KEY")
        clock.sleep.assert_not_called()
        self.gui.follower.check_new_lines.assert_not_called()
        self.gui.follower.get_round_outcome.assert_not_called()
        self.gui.wait_player_audits.assert_not_called()
        self.gui.record_task_completion.assert_not_called()
        self.assertEqual(self.gui.progress, before)
        self.assertFalse(self.gui.is_validating)
        self.assertFalse(self.gui.is_in_cooldown)
        self.assertIn("UNBOUND_KEY", self.gui.lbl_host_status.options["text"])
        self.backend.cleanup_all_odx.assert_not_called()

    def test_native_room_failure_does_not_become_completion_after_local_pass(self):
        self.host()
        self.gui.follower.last_round_result = ("round-02", "failed: player data")
        self.gui.run_post_capture_validation("round-02", 0)
        self.gui.finish_validation.assert_called_once_with(
            0, "round-02", True, False, "failed: player data")

    def test_stale_or_cancelled_wait_cannot_apply_to_new_host_task(self):
        self.host(cancelled=True)
        self.gui.run_post_capture_validation("round-02", 0)
        self.gui.finish_validation.assert_not_called()
        self.backend.validate_finalized_capture.return_value.cancelled = False
        def newer_task(*args, **kwargs):
            active = kwargs["should_continue"]
            self.assertTrue(active())
            self.gui._transition_token += 1
            self.assertFalse(active())
            return types.SimpleNamespace(passed=True, target="round-02", error="", cancelled=False)
        self.backend.validate_finalized_capture.side_effect = newer_task
        self.gui.run_post_capture_validation("round-02", 0)
        self.gui.finish_validation.assert_not_called()
        self.backend.cleanup_all_odx.assert_not_called()


if __name__ == "__main__":
    unittest.main()
