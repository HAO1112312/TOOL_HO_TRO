"""Host advances and Player auto-readies directly on Odx native ALL OK (no check-pass sync).

GUI state and time are simulated. No real network, Odx process, room, recording
or keyboard hook is used; the fixture keeps file writes inside a temporary root.
"""
import copy
import types
import unittest
from unittest.mock import Mock

if __package__:
    from . import test_gui as fixture
else:
    import test_gui as fixture


class GuiAuditSyncTests(unittest.TestCase):
    setUp = fixture.GuiTests.setUp
    task = "round-02"
    nonce = "a" * 32
    instance = "b" * 32

    def clock(self):
        self.now, self.on_sleep = 0.0, None

        def sleep(seconds):
            self.now += seconds
            if self.on_sleep is not None:
                self.on_sleep()

        self.ns["time"] = types.SimpleNamespace(monotonic=lambda: self.now, sleep=sleep)

    def host(self):
        self.clock()
        self.gui.is_validating = True
        self.gui._sync_required = True
        self.gui.room_code = "ABC123"
        self.gui._round_audit_task = self.task
        self.gui._round_audit_nonce = self.nonce
        self.gui._round_audit_players = {"p1": "Alpha", "p2": "Bravo", "p3": "Charlie"}
        self.server = Mock(room_code="ABC123", host_id="host")
        self.server.audit_results.return_value = {}
        self.gui._sync_server = self.server
        self.gui.follower.last_round_result = (self.task, "all ok")
        self.backend.validate_finalized_capture = Mock(side_effect=AssertionError("check-pass removed"))
        self.gui.finish_validation = Mock(wraps=self.gui.finish_validation)
        self.gui.record_task_completion = Mock(return_value=("recorded", "round-03"))
        self.gui.select_task_id = Mock()
        self.gui.batch_complete = Mock(return_value=False)
        self.gui.cooldown_tick = Mock()
        self.progress_before = copy.deepcopy(self.gui.progress)

    def finish_verdict(self):
        args = self.gui.finish_validation.call_args.args
        self.assertEqual(args[:2], (0, self.task))
        return args[2:5]

    def test_host_completes_and_fills_next_task_directly_on_native_all_ok(self):
        self.host()
        self.gui.run_post_capture_validation(self.task, 0)
        self.assertEqual(self.finish_verdict(), (True, True, None))
        self.gui.record_task_completion.assert_called_once_with(self.task)
        self.gui.select_task_id.assert_called_once_with("round-03")
        self.server.audit_results.assert_not_called()
        self.backend.validate_finalized_capture.assert_not_called()

    def test_host_waits_for_native_all_ok_before_advancing_progress(self):
        self.host()
        self.gui.follower.last_round_result = (self.task, "ok")
        observed = []

        def all_ok_arrives():
            observed.append(self.gui.record_task_completion.call_count)
            self.gui.follower.last_round_result = (self.task, "all ok")

        self.on_sleep = all_ok_arrives
        self.gui.run_post_capture_validation(self.task, 0)
        self.assertEqual(observed, [0])
        self.assertEqual(self.finish_verdict(), (True, True, None))
        self.gui.record_task_completion.assert_called_once_with(self.task)

    def test_host_native_failure_does_not_claim_progress(self):
        self.host()
        self.gui.follower.last_round_result = (self.task, "RECORD AGAIN · Bravo: not done")
        self.gui.run_post_capture_validation(self.task, 0)
        passed, native_all_ok, error = self.finish_verdict()
        self.assertFalse(passed)
        self.assertFalse(native_all_ok)
        self.assertIn("Bravo", error)
        self.gui.record_task_completion.assert_not_called()
        self.assertEqual(self.gui.progress, self.progress_before)
        self.backend.cleanup_all_odx.assert_not_called()

    def player(self):
        self.clock()
        self.gui.current_mode = self.gui.view_mode = "PLAYER"
        self.gui._sync_required = True
        self.gui.player_connection_active = True
        self.gui.room_code = "ABC123"
        self.gui.config["player_id"] = "p1"
        self.gui._player_round_token = 1
        self.gui._player_validation_token = (0, self.task, 1)
        self.gui.is_validating = True
        self.gui._player_ready_after_round = None
        self.gui.follower.last_round_result = (self.task, "all ok")
        self.gui.auto_ready_player_next_round = Mock()
        self.client = Mock(instance_id=self.instance, last_error=None)
        self.gui._sync_client = self.client

    def test_player_readies_immediately_on_native_all_ok_without_reporting_audit(self):
        self.player()
        self.gui.finish_player_validation(0, self.task, 1, True)
        self.assertFalse(self.gui.is_validating)
        self.client.report_audit.assert_not_called()
        self.gui.auto_ready_player_next_round.assert_called_once()
        self.assertEqual(self.gui._player_ready_after_round, (0, 1, self.task))

    def test_player_without_native_all_ok_never_readies(self):
        self.player()
        self.gui.follower.last_round_result = (self.task, "RECORD AGAIN · p1: failed")
        self.gui.finish_player_validation(0, self.task, 1, True)
        self.assertTrue(self.gui._player_validation_failed)
        self.assertIsNone(self.gui._player_ready_after_round)
        self.gui.auto_ready_player_next_round.assert_not_called()
        self.client.report_audit.assert_not_called()
        self.backend.cleanup_all_odx.assert_not_called()

    def test_stale_connection_generation_cannot_ready_old_round(self):
        self.player()
        self.gui._player_connection_generation += 1
        self.gui.finish_player_validation(0, self.task, 1, True)
        self.gui.auto_ready_player_next_round.assert_not_called()
        self.assertIsNone(self.gui._player_ready_after_round)

    def test_reset_batch_params_resets_var_autoincrement_and_host_exit_disables_start(self):
        self.gui.var_autoincrement = types.SimpleNamespace(set=Mock(), get=Mock(return_value=False))
        self.gui.reset_batch_params_to_default()
        self.gui.var_autoincrement.set.assert_called_once_with(True)

        self.gui.odx_opened = True
        self.gui.host_odx_exited(0xC0000005)
        self.assertFalse(self.gui.odx_opened)
        self.assertEqual(self.gui.btn_host_start.options["state"], "disabled")
        self.assertIn("0xC0000005", self.gui.lbl_host_status.options["text"])

    def test_finish_settings_fetch_applies_envelope_despite_stale_error_and_avoids_ready_spam(self):
        self.player()
        self.gui.is_validating = False
        self.gui._player_validation_token = None
        self.gui._sync_key = ("ABC123", "host", "")
        self.gui._player_ready_confirmed_round = (0, 1)
        self.gui.tracker.latest_data["members"][1].update(player_id="p1", ready=True)
        self.gui._sync_client.last_error = "transient timeout"
        envelope = dict(
            revision=2,
            instance_id=self.instance,
            settings=dict(task_id="round-03", phase="idle", target_duration=240,
                          game_selection="arma-reforger", record_audio=True, test_mode=False),
        )
        self.gui.finish_settings_fetch(self.gui._sync_key, 0, self.gui._sync_client, envelope)
        self.assertEqual(self.gui._shared_settings.get("task_id"), "round-03")
        self.assertEqual(self.gui._sync_applied_revision, 2)
        # Already confirmed ready for (0, 1) -> must not spam auto_ready again.
        self.gui.auto_ready_player_next_round.assert_not_called()

    def test_amrf_s01_to_s15_suffix_flow_and_start_num_sync(self):
        self.gui.var_autoincrement = types.SimpleNamespace(set=Mock(), get=Mock(return_value=True))
        self.gui.combo_batch.delete(0, "end")
        self.gui.combo_batch.insert(0, "AMRF-518-")
        self.gui.reset_batch_params_to_default()
        self.gui.task_id_override = None
        self.gui.update_task_id_preview()
        self.assertEqual(self.gui.ent_subtask.get(), "S01")
        self.assertEqual(self.gui.active_task_id, "AMRF-518-S01")

        # Complete S01 through S14 -> advances S02 .. S15 and keeps ent_subtask/ent_start_num in sync.
        for idx in range(1, 15):
            current_task = f"AMRF-518-S{idx:02d}"
            expected_next = f"AMRF-518-S{idx + 1:02d}"
            result, next_task = self.gui.record_task_completion(current_task)
            self.assertEqual(result, "saved")
            self.assertEqual(next_task, expected_next)
            self.gui.select_task_id(next_task)
            self.assertEqual(self.gui.active_task_id, expected_next)
            self.assertEqual(self.gui.ent_subtask.get(), f"S{idx + 1:02d}")
            self.assertEqual(self.gui.ent_start_num.get(), str(idx + 1))

        # Lowercase prefix preserved when edited in Số:
        self.gui.ent_subtask.delete(0, "end")
        self.gui.ent_subtask.insert(0, "s01")
        self.gui.ent_start_num.delete(0, "end")
        self.gui.ent_start_num.insert(0, "5")
        self.gui.on_start_num_changed()
        self.assertEqual(self.gui.ent_subtask.get(), "s05")
        self.assertEqual(self.gui.active_task_id, "AMRF-518-s05")

        # Completing a -fix retake still advances S05 -> S06 cleanly.
        self.gui.select_task_id("AMRF-518-s05-fix1")
        self.assertEqual(self.gui.ent_subtask.get(), "s05")
        self.assertEqual(self.gui.ent_start_num.get(), "5")

    def test_player_roster_triggers_instant_auto_ready_after_all_ok(self):
        self.player()
        self.gui.p_slot_labels = [fixture.Widget() for _ in range(4)]
        self.gui.tracker.latest_data["current_session"] = {"task": self.task}
        self.gui.tracker.latest_data["members"][1].update(player_id="p1", ready=False)
        self.gui.finish_player_validation(0, self.task, 1, True)
        self.assertEqual(self.gui._player_ready_after_round, (0, 1, self.task))
        self.gui.auto_ready_player_next_round.reset_mock()
        # Once session clears on next tracker tick, update_player_roster triggers Ready immediately.
        self.gui.tracker.latest_data["current_session"] = None
        self.gui.update_player_roster(0, "host", self.gui.tracker.latest_data["members"])
        self.gui.auto_ready_player_next_round.assert_called_once()

    def test_auto_ntp_sync_scheduled_after_host_and_player_tasks_and_skipped_while_recording(self):
        self.backend.sync_system_clock = Mock(return_value=(True, "Clock synced +1 ms"))
        self.gui.badge_ntp = fixture.Widget()

        # Host completion schedules auto NTP sync
        self.host()
        self.gui.schedule_auto_ntp_sync = Mock()
        self.gui.run_post_capture_validation(self.task, 0)
        self.gui.schedule_auto_ntp_sync.assert_called_once_with(self.task)

        # Player completion schedules auto NTP sync
        self.player()
        self.gui.schedule_auto_ntp_sync = Mock()
        self.gui.finish_player_validation(0, self.task, 1, True)
        self.gui.schedule_auto_ntp_sync.assert_called_once_with(self.task)

        # Skipped while recording
        fixture.DeferredThread.created.clear()
        self.gui.is_recording = True
        self.gui._run_auto_ntp_sync(self.task)
        self.assertFalse(fixture.DeferredThread.created)
        self.gui.is_recording = False

        # Runs silently in background when idle, updates badge, no modal dialogs, deduplicates inflight
        self.gui._run_auto_ntp_sync(self.task)
        self.assertEqual(len(fixture.DeferredThread.created), 1)
        self.gui._run_auto_ntp_sync(self.task)  # ignored while inflight
        self.assertEqual(len(fixture.DeferredThread.created), 1)
        fixture.DeferredThread.created[0].run()
        self.backend.sync_system_clock.assert_called_once_with()
        self.assertEqual(self.gui.badge_ntp.options["text"], "NTP: [OK]")
        self.assertFalse(self.gui._ntp_sync_inflight)
        self.messages.showinfo.assert_not_called()
        self.messages.showwarning.assert_not_called()

    def test_host_and_player_slots_display_live_recording_and_saving_states(self):
        self.gui.slot_labels = [fixture.Widget() for _ in range(4)]
        self.gui.p_slot_labels = [fixture.Widget() for _ in range(4)]
        members = [
            {"player_id": "host", "name": "Hao", "ready": True, "state": "recording"},
            {"player_id": "p1", "name": "Puer", "ready": True, "state": "saving"},
            {"player_id": "p2", "name": "Minh", "ready": True, "state": "starting"},
            {"player_id": "p3", "name": "Khang", "ready": False, "state": "idle"},
        ]
        self.gui.tracker.latest_data = {"host": "host", "members": members, "current_session": {"task": "AMRF-518-S01"}}
        self.gui.current_mode = "HOST"
        self.gui._refresh_roster_slots()
        self.assertIn("[H] Hao", self.gui.slot_labels[0].options["text"])
        self.assertIn("ĐANG QUAY", self.gui.slot_labels[0].options["text"])
        self.assertIn("Đang lưu", self.gui.slot_labels[1].options["text"])
        self.assertIn("Chuẩn bị", self.gui.slot_labels[2].options["text"])
        self.assertIn("Đang chờ", self.gui.slot_labels[3].options["text"])

        self.gui.current_mode = "PLAYER"
        self.gui.update_player_roster(0, "host", members)
        self.assertIn("[H] Hao", self.gui.p_slot_labels[0].options["text"])
        self.assertIn("ĐANG QUAY", self.gui.p_slot_labels[0].options["text"])
        self.assertIn("Đang lưu", self.gui.p_slot_labels[1].options["text"])
        self.assertIn("Chuẩn bị", self.gui.p_slot_labels[2].options["text"])
        self.assertIn("Chờ", self.gui.p_slot_labels[3].options["text"])


if __name__ == "__main__":
    unittest.main()
