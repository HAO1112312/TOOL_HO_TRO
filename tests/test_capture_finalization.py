"""Post-round audits must follow finalized local data, even on a slow VM.

Only temporary files and a deterministic clock are used. Native processes,
recorders, keyboard hooks, room requests and the real capture tree are untouched.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest import mock

import odx_validation as validation


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.events = []

    def monotonic(self):
        return self.now

    def later(self, when, callback):
        self.events.append((when, callback))
        self.events.sort(key=lambda event: event[0])

    def sleep(self, seconds):
        destination = round(self.now + seconds, 9)
        while self.events and self.events[0][0] <= destination:
            when, callback = self.events.pop(0)
            self.now = when
            callback()
        self.now = destination


class CaptureFinalizationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="odx_finalization_test_")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.task = "round-02"
        self.target = self.root / "odx" / "data" / "captures" / self.task
        self.odx_root = self.root / "odx"
        self.clock = FakeClock()
        self.messages = []
        self.follower = types.SimpleNamespace(
            check_new_lines=mock.Mock(), current_stopped=(self.task, "round_end"),
            current_recording=None, last_armed=None,
            last_round_result=(self.task, "ok"), last_all_ok=None,
            last_kept_path=str(self.target),
        )
        self.audit_times = []
        self.audit_effect = lambda *args, **kwargs: True
        self.validator = mock.Mock(side_effect=self.perform_audit)

    def perform_audit(self, *args, **kwargs):
        self.audit_times.append(self.clock.monotonic())
        return self.audit_effect(*args, **kwargs)

    def populate(self, target=None):
        target = target or self.target
        (target / "raw").mkdir(parents=True, exist_ok=True)
        for name in validation.REQUIRED_FILES + ("events.jsonl",):
            (target / name).write_bytes(b"complete fixture\n")
        return target

    def populate_native051(self):
        self.populate()
        for name in validation.REQUIRED_FILES + ("events.jsonl",):
            if name == "video.mp4":
                destination = self.target / "videos" / "pov.mp4"
                destination.parent.mkdir()
                (self.target / name).rename(destination)
            elif not name.startswith("raw/"):
                (self.target / name).rename(self.target / "raw" / name)
        for name in validation.DELIVERED_FILES:
            (self.target / name).write_bytes(b"{}" if name.endswith(".json") else b"PAR1fixturePAR1")
        self.write_native_manifest()

    def write_native_manifest(self):
        manifest = self.target / "raw" / "manifest.json"
        entries = [{"path": path.relative_to(self.target).as_posix(), "bytes": path.stat().st_size,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                   for path in self.target.rglob("*") if path.is_file() and path != manifest]
        manifest.write_text(json.dumps({"files": entries}), encoding="utf-8")

    def wait(self, *, timeout=30, can_continue=lambda: True):
        with mock.patch.object(validation, "time", self.clock):
            with mock.patch.object(validation, "validate_and_inspect_capture", self.validator):
                return validation.validate_finalized_capture(
                    self.task, self.follower, odx_root=self.odx_root,
                    timeout=timeout, should_continue=can_continue,
                    on_message=self.messages.append,
                )

    def test_complete_files_wait_for_stability_before_auditing(self):
        self.populate()
        result = self.wait()
        self.assertTrue(result.passed)
        self.validator.assert_called_once()
        self.assertGreaterEqual(self.audit_times[0], 1.0)
        self.assertEqual(Path(result.target), self.target)

    def test_native051_all_ok_waits_for_late_final_manifest(self):
        self.populate_native051()
        manifest = self.target / "raw" / "manifest.json"
        manifest.unlink()
        self.clock.later(20, self.write_native_manifest)
        result = self.wait(timeout=30)
        self.assertTrue(result.passed)
        self.assertGreaterEqual(self.audit_times[0], 21)
        self.validator.assert_called_once()

    def test_native051_partial_json_after_all_ok_waits_until_complete(self):
        self.populate_native051()
        episode = self.target / "episode.json"
        episode.write_bytes(b'{"unfinished":')
        self.write_native_manifest()
        def finish_sealing():
            episode.write_bytes(b'{"sealed":true}')
            self.write_native_manifest()
        self.clock.later(20, finish_sealing)
        self.assertTrue(self.wait(timeout=30).passed)
        self.assertGreaterEqual(self.audit_times[0], 21)
        self.validator.assert_called_once()

    def test_native051_late_parquet_and_sealing_must_settle(self):
        self.populate_native051()
        parquet = self.target / "frames.parquet"
        parquet.write_bytes(b"")
        (self.target / "raw" / "manifest.json").unlink()
        self.clock.later(8, lambda: parquet.write_bytes(b"finished parquet"))
        def seal_episode():
            (self.target / "episode.json").write_bytes(b'{"sealed":true}')
            self.write_native_manifest()
        self.clock.later(8.4, seal_episode)
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertGreaterEqual(self.audit_times[0], 9.4)

    def test_native051_delivered_file_mutation_during_audit_discards_pass(self):
        self.populate_native051()
        def changing_first_audit(*args, **kwargs):
            if self.validator.call_count == 1:
                (self.target / "sensors.json").write_bytes(b'{"sealed":true}')
                self.write_native_manifest()
            return True
        self.audit_effect = changing_first_audit
        self.assertTrue(self.wait().passed)
        self.assertEqual(self.validator.call_count, 2)
        self.assertGreaterEqual(self.audit_times[1] - self.audit_times[0], 1)

    def test_native051_snapshot_tracks_relocated_metadata_and_saved_duration(self):
        self.populate_native051()
        (self.target / "raw" / "session.json").write_text('{"duration_seconds":239.7}', encoding="utf-8")
        self.write_native_manifest()
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(result.duration_seconds, 239.7)
        snapshot, problems = validation._capture_snapshot(self.target)
        self.assertFalse(problems)
        watched = {Path(item[0]) for item in snapshot}
        self.assertTrue({self.target / name for name in validation.DELIVERED_FILES}.issubset(watched))
        self.assertIn(self.target / "raw" / "manifest.json", watched)
        self.assertIn(self.target / "raw" / "frames_bin.bin", watched)

    def test_native051_native_inventory_tracks_optional_files_and_allows_empty_ones(self):
        self.populate_native051()
        extra = self.target / "raw" / "optional-empty.log"
        extra.write_bytes(b"")
        self.write_native_manifest()
        snapshot, problems = validation._capture_snapshot(self.target)
        self.assertFalse(problems)
        self.assertIn(extra, {Path(item[0]) for item in snapshot})
        self.assertTrue(self.wait().passed)

    def test_native051_late_unlisted_optional_file_discards_pass_until_final_inventory(self):
        self.populate_native051()
        optional = self.target / "raw" / "capture_report.json"
        def optional_arrives_during_first_audit(*args, **kwargs):
            if self.validator.call_count == 1:
                optional.write_bytes(b'{"writing":true}')
                self.clock.later(3, lambda: optional.write_bytes(b'{"writing":false,"finished":true}'))
                self.clock.later(5, self.write_native_manifest)
            return True
        self.audit_effect = optional_arrives_during_first_audit
        self.assertTrue(self.wait().passed)
        self.assertEqual(self.validator.call_count, 2)
        self.assertGreaterEqual(self.audit_times[1], 6)

    def test_success_exposes_saved_duration_for_host_and_player_final_clocks(self):
        self.populate()
        (self.target / "session.json").write_text('{"duration_seconds":241.3}', encoding="utf-8")
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(result.duration_seconds, 241.3)

    def test_artifacts_arriving_after_fifteen_seconds_are_still_audited(self):
        self.clock.later(20, self.populate)
        result = self.wait(timeout=40)
        self.assertTrue(result.passed)
        self.assertGreaterEqual(self.audit_times[0], 21)
        self.assertGreater(self.follower.check_new_lines.call_count, 1)

    def test_events_file_alone_does_not_trigger_a_partial_audit(self):
        self.target.mkdir(parents=True)
        (self.target / "events.jsonl").write_bytes(b"{}\n")
        self.clock.later(18, self.populate)
        result = self.wait()
        self.assertTrue(result.passed)
        self.validator.assert_called_once()
        self.assertGreaterEqual(self.audit_times[0], 19)

    def test_zero_length_artifact_waits_until_data_is_written(self):
        self.populate()
        video = self.target / "video.mp4"
        video.write_bytes(b"")
        self.clock.later(5, lambda: video.write_bytes(b"finalized video"))
        self.assertTrue(self.wait().passed)
        self.assertGreaterEqual(self.audit_times[0], 6)

    def test_continuously_growing_file_must_settle(self):
        self.populate()
        video = self.target / "video.mp4"
        for number in range(1, 9):
            self.clock.later(number * 0.4, lambda number=number: video.write_bytes(b"video" * number))
        self.assertTrue(self.wait().passed)
        self.validator.assert_called_once()
        self.assertGreaterEqual(self.audit_times[0], 4.2)

    def test_stop_without_local_save_result_does_not_audit_existing_files(self):
        self.populate()
        self.follower.last_round_result = None
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertTrue(result.error)

    def test_late_matching_saved_result_releases_wait(self):
        self.populate()
        self.follower.last_round_result = ("round-01", "all ok")
        self.clock.later(18, lambda: setattr(self.follower, "last_round_result", (self.task, "ok")))
        self.assertTrue(self.wait().passed)
        self.assertGreaterEqual(self.audit_times[0], 18)

    def test_unrelated_round_result_cannot_authorize_an_audit(self):
        self.populate()
        self.follower.last_round_result = ("another-task", "all ok")
        self.follower.last_all_ok = "another-task"
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()

    def test_actual_saved_path_is_preferred_when_installation_was_moved(self):
        self.populate()
        actual = self.populate(self.root / "moved-installation" / self.task)
        self.follower.last_kept_path = str(actual)
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(Path(result.target), actual)
        self.assertEqual(Path(self.validator.call_args.args[0]), actual)

    def test_unrelated_kept_path_is_not_audited(self):
        other = self.populate(self.root / "captures" / "unrelated-task")
        self.follower.last_kept_path = str(other)
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertNotEqual(Path(result.target), other)

    def test_unrelated_kept_path_does_not_replace_valid_default_target(self):
        self.populate()
        other = self.populate(self.root / "captures" / "unrelated-task")
        self.follower.last_kept_path = str(other)
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(Path(self.validator.call_args.args[0]), self.target)

    def test_matching_terminal_result_can_finalize_default_target(self):
        self.populate()
        self.follower.last_kept_path = None
        self.follower.last_round_result = (self.task, "all ok")
        self.assertTrue(self.wait().passed)

    def test_quoted_kept_path_with_trailing_separator_is_normalized(self):
        actual = self.populate(self.root / "saved elsewhere" / self.task)
        self.follower.last_kept_path = '  "' + str(actual) + os.sep + '"  '
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(Path(result.target), actual)

    @unittest.skipUnless(os.name == "nt", "Windows capture paths are case insensitive")
    def test_kept_path_case_does_not_change_task_protocol_identity(self):
        actual = self.populate(self.root / "saved elsewhere" / self.task.upper())
        self.follower.last_kept_path = str(actual)
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(Path(result.target), actual)
        self.assertEqual(self.follower.last_round_result[0], self.task)

    def test_recording_path_api_is_used_without_a_kept_line(self):
        actual = self.populate(self.root / "recording destination" / self.task)
        self.follower.last_kept_path = None
        self.follower.capture_path_for = mock.Mock(return_value=str(actual))
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(Path(result.target), actual)
        self.assertEqual(Path(self.validator.call_args.args[0]), actual)
        self.follower.capture_path_for.assert_called_with(self.task)

    def test_invalid_native_paths_cannot_select_another_capture(self):
        other = self.populate(self.root / "other-task")
        for path in (str(other), self.task, str(Path("relative") / self.task),
                     str(self.target) + "\x00", '"' + str(self.target)):
            with self.subTest(path=path):
                self.assertIsNone(validation.native_capture_path(path, self.task))

    def test_invalid_recording_api_path_does_not_authorize_another_target(self):
        other = self.populate(self.root / "unrelated-task")
        self.follower.capture_path_for = mock.Mock(return_value=str(other))
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertEqual(Path(result.target), self.target)

    def test_event_bound_missing_target_never_falls_back_to_existing_default(self):
        self.populate()
        actual = self.root / "actual output" / self.task
        self.follower.capture_path_for = mock.Mock(return_value=str(actual))
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertEqual(Path(result.target), actual)
        self.assertIn("không thấy thư mục task", result.error)

    def test_recording_path_cannot_replace_missing_terminal_save_proof(self):
        actual = self.populate(self.root / "actual output" / self.task)
        self.follower.capture_path_for = mock.Mock(return_value=str(actual))
        self.follower.last_round_result = None
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertEqual(Path(result.target), actual)

    def test_late_recording_path_restarts_stability_wait(self):
        self.populate()
        actual = self.populate(self.root / "actual output" / self.task)
        current_path = [None]
        self.follower.capture_path_for = lambda task: current_path[0]
        self.clock.later(0.8, lambda: current_path.__setitem__(0, str(actual)))
        result = self.wait()
        self.assertTrue(result.passed)
        self.validator.assert_called_once()
        self.assertEqual(Path(result.target), actual)
        self.assertGreaterEqual(self.audit_times[0], 1.8)

    def test_missing_task_directory_reports_one_concise_reason(self):
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertIn("không thấy thư mục task", result.error)
        self.assertIn(str(self.target), result.error)
        self.assertNotIn("video.mp4", result.error)
        self.assertNotIn("WinError", result.error)

    def test_cancelled_native_round_never_audits_complete_default_files(self):
        self.populate()
        self.follower.last_round_result = (self.task, "cancelled")
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertIn("huỷ", result.error)

    def test_native_cancellation_during_successful_audit_never_returns_pass(self):
        self.populate()

        def native_cancel_during_audit(*args, **kwargs):
            self.follower.last_round_result = (self.task, "cancelled")
            return True

        self.audit_effect = native_cancel_during_audit
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_called_once()
        self.assertIn("huỷ", result.error)

    def test_native_path_change_during_successful_audit_rechecks_actual_destination(self):
        self.populate()
        actual = self.populate(self.root / "actual output" / self.task)
        current_path = [None]
        self.follower.capture_path_for = lambda task: current_path[0]

        def change_path_during_first_audit(*args, **kwargs):
            if self.validator.call_count == 1:
                current_path[0] = str(actual)
            return True

        self.audit_effect = change_path_during_first_audit
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(self.validator.call_count, 2)
        self.assertEqual(Path(self.validator.call_args_list[0].args[0]), self.target)
        self.assertEqual(Path(self.validator.call_args_list[1].args[0]), actual)
        self.assertEqual(Path(result.target), actual)
        self.assertGreaterEqual(self.audit_times[1] - self.audit_times[0], 1)

    def test_temporary_validator_lock_is_retried_without_file_changes(self):
        self.populate()
        self.audit_effect = mock.Mock(side_effect=[False, True])
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(self.validator.call_count, 2)
        self.assertGreaterEqual(self.audit_times[1] - self.audit_times[0], 2)

    def test_saved_result_does_not_release_a_still_recording_native_task(self):
        self.populate()
        self.follower.current_recording = self.task
        self.clock.later(5, lambda: setattr(self.follower, "current_recording", None))
        self.assertTrue(self.wait().passed)
        self.assertGreaterEqual(self.audit_times[0], 6)

    def test_saved_result_does_not_release_a_still_armed_native_task(self):
        self.populate()
        self.follower.last_armed = self.task
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()

    def test_cancellation_after_failed_attempt_does_not_start_another_audit(self):
        self.populate()
        allowed = [True]
        def failed_then_closed(*args, **kwargs):
            self.clock.later(self.clock.monotonic() + 0.5, lambda: allowed.__setitem__(0, False))
            return False
        self.audit_effect = failed_then_closed
        result = self.wait(can_continue=lambda: allowed[0])
        self.assertFalse(result.passed)
        self.validator.assert_called_once()

    def test_transient_validator_exception_remains_pending_then_recovers(self):
        self.populate()
        self.audit_effect = mock.Mock(side_effect=[OSError("sharing violation"), True])
        self.assertTrue(self.wait().passed)
        self.assertEqual(self.validator.call_count, 2)
        self.assertTrue(any("sharing violation" in line for line in self.messages))

    def test_success_during_file_mutation_is_discarded_and_rechecked(self):
        self.populate()
        def changing_first_audit(*args, **kwargs):
            if self.validator.call_count == 1:
                with open(self.target / "frames_bin.bin", "ab") as stream:
                    stream.write(b"last buffered frames")
            return True
        self.audit_effect = changing_first_audit
        result = self.wait()
        self.assertTrue(result.passed)
        self.assertEqual(self.validator.call_count, 2)
        self.assertGreaterEqual(self.audit_times[1] - self.audit_times[0], 1)

    def test_permanent_validation_failure_stays_failed_at_deadline(self):
        self.populate()
        self.audit_effect = lambda *args, **kwargs: False
        result = self.wait(timeout=8)
        self.assertFalse(result.passed)
        self.assertGreaterEqual(self.validator.call_count, 2)
        self.assertGreaterEqual(self.clock.monotonic(), 8)
        self.assertLess(self.clock.monotonic(), 9)
        self.assertTrue(result.error)
        self.assertIn(str(self.target), "\n".join(self.messages))

    def test_stable_failure_stops_after_ten_second_audit_budget_not_ninety(self):
        self.populate()
        self.audit_effect = lambda *args, **kwargs: False
        result = self.wait(timeout=90)
        self.assertFalse(result.passed)
        self.assertIn("Hết 10s kiểm định dữ liệu ổn định", result.error)
        self.assertGreaterEqual(self.clock.monotonic() - self.audit_times[0], 10)
        self.assertLess(self.clock.monotonic() - self.audit_times[0], 10.4)
        budgets = [call.kwargs["native_timeout"] for call in self.validator.call_args_list]
        self.assertTrue(all(0 < value <= 10 for value in budgets))
        self.assertEqual(budgets, sorted(budgets, reverse=True))

    def test_native_timeout_cannot_exceed_shorter_outer_wait(self):
        self.populate()
        self.audit_effect = lambda *args, **kwargs: False
        result = self.wait(timeout=4)
        self.assertFalse(result.passed)
        for at, call in zip(self.audit_times, self.validator.call_args_list):
            self.assertLessEqual(call.kwargs["native_timeout"], 4 - at + 1e-8)
        self.assertLess(self.clock.monotonic(), 4.4)

    def test_file_change_restarts_audit_budget_and_backoff(self):
        self.populate()
        self.audit_effect = lambda *args, **kwargs: self.clock.monotonic() >= 12
        self.clock.later(10.5, lambda: (self.target / "frames_bin.bin").write_bytes(b"new final data"))
        result = self.wait(timeout=90)
        self.assertTrue(result.passed)
        self.assertGreaterEqual(self.clock.monotonic(), 12)
        self.assertLess(self.audit_times[-2], 12)
        self.assertTrue(any(value > 9 for value in [call.kwargs["native_timeout"]
                                                   for call in self.validator.call_args_list[1:]]))

    def test_resumed_native_save_restarts_short_audit_budget(self):
        self.populate()
        self.audit_effect = lambda *args, **kwargs: self.clock.monotonic() >= 14
        self.clock.later(10.5, lambda: setattr(self.follower, "current_recording", self.task))
        self.clock.later(13, lambda: setattr(self.follower, "current_recording", None))
        self.assertTrue(self.wait(timeout=90).passed)
        self.assertGreaterEqual(self.audit_times[-1], 14)
        self.assertAlmostEqual(self.validator.call_args.kwargs["native_timeout"], 10)

    def test_path_change_restarts_short_audit_budget(self):
        self.populate()
        actual = self.populate(self.root / "completed elsewhere" / self.task)
        self.audit_effect = lambda target, **kwargs: Path(target) == actual
        self.clock.later(10.5, lambda: setattr(self.follower, "last_kept_path", str(actual)))
        result = self.wait(timeout=90)
        self.assertTrue(result.passed)
        self.assertEqual(Path(result.target), actual)
        self.assertGreaterEqual(self.audit_times[-1], 11.5)
        self.assertAlmostEqual(self.validator.call_args.kwargs["native_timeout"], 10)

    def test_missing_artifact_timeout_reports_the_missing_name(self):
        self.populate()
        (self.target / "raw" / "input_events.csv").unlink()
        result = self.wait(timeout=3)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertIn("input_events.csv", result.error + "\n".join(self.messages))

    def test_cancellation_before_wait_does_not_audit(self):
        self.populate()
        result = self.wait(can_continue=lambda: False)
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertLess(self.clock.monotonic(), 1)

    def test_cancellation_while_waiting_stops_without_failing_into_audit(self):
        allowed = [True]
        self.clock.later(2, lambda: allowed.__setitem__(0, False))
        result = self.wait(can_continue=lambda: allowed[0])
        self.assertFalse(result.passed)
        self.validator.assert_not_called()
        self.assertLess(self.clock.monotonic(), 3)

    def test_cancellation_during_successful_audit_never_returns_pass(self):
        self.populate()
        allowed = [True]
        def cancel_during_audit(*args, **kwargs):
            allowed[0] = False
            return True
        self.audit_effect = cancel_during_audit
        result = self.wait(can_continue=lambda: allowed[0])
        self.assertFalse(result.passed)
        self.validator.assert_called_once()

    def test_true_corruption_is_not_overridden_by_native_all_ok(self):
        self.populate()
        self.follower.last_all_ok = self.task
        self.follower.last_round_result = (self.task, "all ok")
        (self.target / "raw" / "input_events.csv").write_text("wrong,columns\n1,2\n", encoding="utf-8")
        (self.target / "frames.csv").write_text("frame_id,input_mouse_buttons\n0,null\n", encoding="utf-8")
        (self.target / "key_bindings.json").write_text('{"bindings":{"W":"Forward"}}', encoding="utf-8")
        (self.odx_root / "bin").mkdir()
        (self.odx_root / "bin" / "odx.exe").write_bytes(b"fixture, never executed")
        native_result = subprocess.CompletedProcess([], 0, json.dumps({str(self.target): []}), "")
        actual_validator = validation.validate_and_inspect_capture
        self.audit_effect = actual_validator
        with mock.patch.object(validation.subprocess, "run", return_value=native_result):
            with contextlib.redirect_stdout(io.StringIO()):
                result = self.wait(timeout=6)
        self.assertFalse(result.passed)
        self.assertGreaterEqual(self.validator.call_count, 2)
        self.assertIn("input_events.csv", "\n".join(self.messages))

    def keyboard_fixture(self, timestamp):
        self.populate()
        self.follower.last_all_ok = self.task
        self.follower.last_round_result = (self.task, "all ok")
        (self.target / "raw" / "input_events.csv").write_text(
            f"t_qpc_ms,kind,value,dx,dy\n{timestamp},key_down,F10,0,0\n", encoding="utf-8")
        (self.target / "frames.csv").write_text(
            "frame_id,input_keys,input_mouse_buttons\n0,null,null\n1,null,null\n", encoding="utf-8")
        (self.target / "key_bindings.json").write_text('{"bindings":{"W":"Forward"}}', encoding="utf-8")
        (self.target / "session.json").write_text('{"frame_count":2,"fps":30}', encoding="utf-8")
        (self.odx_root / "bin").mkdir()
        (self.odx_root / "bin" / "odx.exe").write_bytes(b"fixture, never executed")
        self.audit_effect = validation.validate_and_inspect_capture
        return subprocess.CompletedProcess([], 0, json.dumps({str(self.target): []}), "")

    def keyboard_timing(self):
        (self.target / "raw" / "video_frames.csv").write_text(
            "frame_index,t_grid_qpc_ms,t_source_qpc_ms,duplicate\n0,100,100,0\n1,200,200,0\n", encoding="utf-8")

    def test_unbound_in_video_key_never_passes_even_after_native_all_ok(self):
        native = self.keyboard_fixture(150)
        self.keyboard_timing()
        before = {path.name: path.read_bytes() for path in self.target.rglob("*") if path.is_file()}
        with mock.patch.object(validation.subprocess, "run", return_value=native), contextlib.redirect_stdout(io.StringIO()):
            result = self.wait(timeout=6)
        self.assertFalse(result.passed)
        self.assertIn("F10", result.error)
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.target.rglob("*") if path.is_file()})

    def test_late_native_timing_can_prove_a_stop_key_is_outside_video(self):
        native = self.keyboard_fixture(250)
        self.clock.later(3, self.keyboard_timing)
        with mock.patch.object(validation.subprocess, "run", return_value=native), contextlib.redirect_stdout(io.StringIO()):
            result = self.wait(timeout=10)
        self.assertTrue(result.passed)
        self.assertGreaterEqual(len(self.audit_times), 2)
        self.assertGreaterEqual(self.audit_times[-1], 4)
        self.assertTrue(any("F10" in line for line in self.messages), "Do not silently accept it before timing arrives")


if __name__ == "__main__":
    unittest.main()
