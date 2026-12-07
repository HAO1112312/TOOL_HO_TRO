"""Player readiness follows Odx native ALL OK directly without local check-pass.

The shared GUI fixture creates no Tk windows, Odx processes or network requests.
"""
import types
import unittest
from unittest.mock import Mock

if __package__:
    from . import test_gui as gui_fixture
else:
    import test_gui as gui_fixture


class PlayerAuditWaitTests(unittest.TestCase):
    setUp = gui_fixture.GuiTests.setUp

    def player(self):
        self.gui.current_mode = self.gui.view_mode = "PLAYER"
        self.gui.player_connection_active = True
        self.gui._player_round_token = 1
        self.gui._player_validation_token = (0, "round-02", 1)
        self.gui._player_validation_failed = False
        self.gui._player_failed_audit = None
        self.gui._player_ready_after_round = None
        self.gui.is_validating = True
        self.gui.follower.last_round_result = ("round-02", "all ok")
        self.gui.auto_ready_player_next_round = Mock()
        self.backend.validate_finalized_capture = Mock(side_effect=AssertionError("check-pass removed"))
        self.clock = 0.0
        def sleep(seconds):
            self.clock += seconds
        self.ns["time"] = types.SimpleNamespace(monotonic=lambda: self.clock, sleep=sleep)

    def test_native_all_ok_automatically_requests_ready_without_check_pass(self):
        self.player()
        self.gui.post_player_round(0, "round-02", 1)
        self.backend.validate_finalized_capture.assert_not_called()
        self.assertFalse(self.gui.is_validating)
        self.assertFalse(self.gui._player_validation_failed)
        self.assertEqual(self.gui._player_ready_after_round, (0, 1, "round-02"))
        self.gui.auto_ready_player_next_round.assert_called_once()
        self.assertIn("ODX ALL OK", self.gui.lbl_p_status.options["text"])

    def test_crash_after_stop_preserves_outcome_and_releases_reconnect(self):
        self.player()
        self.gui.player_odx_exited(0, 0xC0000005, "round-02", 1, False)
        self.assertEqual(self.gui._player_validation_token, (0, "round-02", 1))
        self.assertTrue(self.gui.is_validating)
        self.gui.post_player_round(0, "round-02", 1)

        self.assertFalse(self.gui.player_connection_active)
        self.assertFalse(self.gui.is_validating)
        self.assertIn("MỞ LẠI ODX", self.gui.btn_p_connect.options["text"])
        self.assertIn("ALL OK", self.gui.lbl_p_status.options["text"])
        self.assertIn("0xC0000005", self.gui.lbl_p_status.options["text"])
        self.gui.auto_ready_player_next_round.assert_not_called()
        self.backend.cleanup_all_odx.assert_not_called()

    def test_owned_process_exit_during_recording_without_stop_reports_failure(self):
        self.player()
        self.gui.is_validating = False
        self.gui._player_round_token = 0
        self.gui._player_validation_token = None
        self.gui.follower.last_round_result = None
        self.gui.follower.current_recording = "round-02"
        self.gui.player_proc = Mock()
        self.gui.player_proc.poll.return_value = 0xC0000005
        self.gui.owned_odx_window = Mock(return_value=None)
        self.backend.get_recording_start_time.return_value = 1

        self.gui.player_follow_worker(0, "ABC123", "p1")

        self.assertFalse(self.gui.is_player_recording)
        self.assertFalse(self.gui.player_connection_active)
        self.assertIn("chưa có xác nhận kết thúc", self.gui.lbl_p_status.options["text"])
        self.assertIn("MỞ LẠI ODX", self.gui.btn_p_connect.options["text"])
        self.backend.validate_finalized_capture.assert_not_called()
        self.gui.auto_ready_player_next_round.assert_not_called()

    def test_native_failure_keeps_ready_blocked_and_allows_recheck(self):
        self.player()
        detail = "RECORD AGAIN · player: failed"
        self.gui.follower.last_round_result = ("round-02", detail)
        self.gui.post_player_round(0, "round-02", 1)
        self.assertTrue(self.gui._player_validation_failed)
        self.assertFalse(self.gui.is_validating)
        self.gui.auto_ready_player_next_round.assert_not_called()
        self.assertEqual(self.gui._player_failed_audit, (0, "round-02", 1))
        self.assertIn(detail, self.gui.lbl_p_status.options["text"])
        self.assertIn("KIỂM TRA LẠI", self.gui.btn_p_connect.options["text"])
        self.backend.cleanup_all_odx.assert_not_called()

    def test_stale_state_during_wait_cannot_latch_failure_or_ready(self):
        for field, stale in (
            ("_player_connection_generation", 1),
            ("_player_round_token", 2),
            ("_player_validation_token", (0, "different-task", 1)),
            ("is_running", False),
        ):
            with self.subTest(field=field):
                self.player()
                self.gui.follower.last_round_result = ("round-02", "ok")
                def mutate():
                    setattr(self.gui, field, stale)
                self.gui.follower.check_new_lines.side_effect = mutate
                self.gui.finish_player_validation = Mock()
                self.gui.post_player_round(0, "round-02", 1)
                self.gui.finish_player_validation.assert_not_called()
                self.gui.auto_ready_player_next_round.assert_not_called()
                self.assertFalse(self.gui._player_validation_failed)

    def test_new_round_during_wait_discards_old_success(self):
        self.player()
        def next_round():
            self.gui._player_round_token = 2
            self.gui._player_validation_token = (0, "round-03", 2)
        self.gui.follower.check_new_lines.side_effect = next_round
        self.gui.post_player_round(0, "round-02", 1)
        self.assertTrue(self.gui.is_validating)
        self.assertEqual(self.gui._player_validation_token, (0, "round-03", 2))
        self.assertIsNone(self.gui._player_ready_after_round)
        self.gui.auto_ready_player_next_round.assert_not_called()

    def test_tool_close_during_wait_does_not_request_ready(self):
        self.player()
        def closed():
            self.gui.is_running = False
        self.gui.follower.check_new_lines.side_effect = closed
        self.gui.post_player_round(0, "round-02", 1)
        self.gui.auto_ready_player_next_round.assert_not_called()
        self.assertIsNone(self.gui._player_ready_after_round)

    def test_ui_installs_validation_token_before_starting_worker(self):
        self.player()
        self.gui.is_validating = False
        self.gui._player_round_token = 0
        self.gui._player_validation_token = None
        self.gui.begin_player_round_validation(0, "round-02", 1)
        self.assertTrue(self.gui.is_validating)
        self.assertEqual(self.gui._player_validation_token, (0, "round-02", 1))
        self.backend.validate_finalized_capture.assert_not_called()
        self.assertEqual(len(gui_fixture.DeferredThread.created), 1)
        gui_fixture.DeferredThread.created[0].run()
        self.assertFalse(self.gui.is_validating)
        self.gui.auto_ready_player_next_round.assert_called_once()

    def test_worker_waits_for_queued_ui_state_before_waiting_all_ok(self):
        self.player()
        self.gui._ui_thread_id = -1
        self.gui.is_validating = False
        self.gui._player_round_token = 0
        self.gui._player_validation_token = None
        self.gui.post_ui(self.gui.begin_player_round_validation, 0, "round-02", 1)
        self.assertFalse(gui_fixture.DeferredThread.created)
        self.backend.validate_finalized_capture.assert_not_called()
        callback, args, kwargs = self.gui.ui_queue.get_nowait()
        callback(*args, **kwargs)
        self.assertTrue(self.gui.is_validating)
        self.assertEqual(self.gui._player_validation_token, (0, "round-02", 1))
        self.assertEqual(len(gui_fixture.DeferredThread.created), 1)

    def test_stale_queued_begin_cannot_replace_a_newer_round(self):
        self.player()
        self.gui._player_round_token = 2
        self.gui._player_validation_token = (0, "round-03", 2)
        self.gui.begin_player_round_validation(0, "round-02", 1)
        self.assertEqual(self.gui._player_validation_token, (0, "round-03", 2))
        self.assertFalse(gui_fixture.DeferredThread.created)

    def test_recheck_button_rechecks_all_ok_without_reconnecting_or_closing_odx(self):
        self.player()
        self.gui.follower.last_round_result = ("round-02", "RECORD AGAIN · temporary")
        self.gui.post_player_round(0, "round-02", 1)
        self.assertTrue(self.gui._player_validation_failed)
        self.gui.player_start_connection()
        self.assertEqual(self.gui._player_connection_generation, 0)
        self.assertTrue(self.gui.player_connection_active)
        self.assertTrue(self.gui.is_validating)
        self.assertEqual(self.gui._player_validation_token, (0, "round-02", 1))
        self.backend.fetch_room_status.assert_not_called()
        self.gui.follower.reset_to_end.assert_not_called()
        self.backend.cleanup_all_odx.assert_not_called()
        self.assertEqual(len(gui_fixture.DeferredThread.created), 1)
        self.gui.follower.last_round_result = ("round-02", "all ok")
        gui_fixture.DeferredThread.created[0].run()
        self.assertFalse(self.gui._player_validation_failed)
        self.assertIsNone(self.gui._player_failed_audit)
        self.gui.auto_ready_player_next_round.assert_called_once()

    def test_unsuccessful_recheck_still_blocks_ready(self):
        self.player()
        self.gui.follower.last_round_result = ("round-02", "RECORD AGAIN · failed")
        self.gui.post_player_round(0, "round-02", 1)
        self.gui.player_start_connection()
        gui_fixture.DeferredThread.created[0].run()
        self.assertTrue(self.gui._player_validation_failed)
        self.gui.auto_ready_player_next_round.assert_not_called()
        self.assertEqual(self.gui._player_connection_generation, 0)
        self.backend.cleanup_all_odx.assert_not_called()


if __name__ == "__main__":
    unittest.main()
