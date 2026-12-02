import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest import mock

import odx_autopilot
import odx_check_pass
import odx_validation as validation


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="odx_validation_test_")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "bin").mkdir()
        (self.root / "bin" / "odx.exe").write_bytes(b"test fixture; never executed")
        self.capture = self.root / "data" / "captures" / "task01"
        (self.capture / "raw").mkdir(parents=True)
        for filename in validation.REQUIRED_FILES + ("events.jsonl",):
            (self.capture / filename).write_text("fixture", encoding="utf-8")
        (self.capture / "key_bindings.json").write_text('{"bindings":{"W":"Forward","Left":"Fire"}}', encoding="utf-8")
        (self.capture / "raw" / "input_events.csv").write_text(
            "t_qpc_ms,kind,value,dx,dy\n0,key_down,W,0,0\n1,button_down,Left,0,0\n", encoding="utf-8")
        (self.capture / "frames.csv").write_text("frame_id,input_mouse_buttons\n0,Left\n", encoding="utf-8")

    def audit(self, issues=None, returncode=0, stdout=None, stderr="", on_message=None, is_room_mode=True):
        result = subprocess.CompletedProcess(
            [], returncode, stdout if stdout is not None else json.dumps({str(self.capture): issues or []}), stderr)
        output = io.StringIO()
        with mock.patch.object(validation.subprocess, "run", return_value=result) as run:
            with contextlib.redirect_stdout(output):
                passed = validation.validate_and_inspect_capture(
                    self.capture, odx_root=self.root, on_message=on_message, is_room_mode=is_room_mode)
        self.assertIn("--json", run.call_args.args[0])
        return passed, output.getvalue()

    def native051_layout(self):
        for name in validation.REQUIRED_FILES + ("events.jsonl",):
            if name == "video.mp4":
                destination = self.capture / "videos" / "pov.mp4"
                destination.parent.mkdir()
                (self.capture / name).rename(destination)
            elif not name.startswith("raw/"):
                (self.capture / name).rename(self.capture / "raw" / name)
        for name in validation.DELIVERED_FILES:
            (self.capture / name).write_text("{}" if name.endswith(".json") else "PAR1fixturePAR1", encoding="utf-8")
        self.write_native_manifest()

    def test_default_native_budget_is_ten_seconds_including_prior_python_checks(self):
        clock = [100.0]
        native = subprocess.CompletedProcess([], 0, json.dumps({str(self.capture): []}), "")

        def inspect(*args):
            clock[0] += 3
            return True, []

        with mock.patch.object(validation.time, "monotonic", side_effect=lambda: clock[0]), \
             mock.patch.object(validation, "inspect_input_data", side_effect=inspect), \
             mock.patch.object(validation.subprocess, "run", return_value=native) as run, \
             contextlib.redirect_stdout(io.StringIO()):
            passed = validation.validate_and_inspect_capture(self.capture, odx_root=self.root)
        self.assertTrue(passed)
        self.assertEqual(run.call_args.kwargs["timeout"], 7)

    def test_exhausted_python_checks_budget_cannot_launch_native_or_return_pass(self):
        clock = [100.0]

        def inspect(*args):
            clock[0] += 11
            return True, []

        output = io.StringIO()
        with mock.patch.object(validation.time, "monotonic", side_effect=lambda: clock[0]), \
             mock.patch.object(validation, "inspect_input_data", side_effect=inspect), \
             mock.patch.object(validation.subprocess, "run") as run, \
             contextlib.redirect_stdout(output):
            passed = validation.validate_and_inspect_capture(self.capture, odx_root=self.root)
        self.assertFalse(passed)
        run.assert_not_called()
        self.assertIn("Het 10s", output.getvalue())

    def write_native_manifest(self):
        manifest = self.capture / "raw" / "manifest.json"
        entries = [{"path": path.relative_to(self.capture).as_posix(), "bytes": path.stat().st_size,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                   for path in self.capture.rglob("*") if path.is_file() and path != manifest]
        manifest.write_text(json.dumps({"files": entries}), encoding="utf-8")

    def test_native051_layout_audits_without_moving_or_rewriting_files(self):
        (self.capture / "session.json").write_text('{"duration_seconds":239.7}', encoding="utf-8")
        self.native051_layout()
        original = {str(path.relative_to(self.capture)): path.read_bytes()
                    for path in self.capture.rglob("*") if path.is_file()}
        self.assertTrue(self.audit()[0])
        self.assertEqual(validation.capture_duration_seconds(self.capture), 239.7)
        self.assertEqual(original, {str(path.relative_to(self.capture)): path.read_bytes()
                                    for path in self.capture.rglob("*") if path.is_file()})

    def test_native051_missing_deliverable_or_final_manifest_cannot_pass(self):
        self.native051_layout()
        for name in validation.DELIVERED_FILES + ("raw/manifest.json",):
            with self.subTest(name=name):
                path = self.capture / name
                original = path.read_bytes()
                path.unlink()
                passed, output = self.audit()
                self.assertFalse(passed)
                self.assertIn(Path(name).name, output)
                path.write_bytes(original)
                path.write_bytes(b"")
                self.assertFalse(self.audit()[0])
                path.write_bytes(original)

    def test_native051_standalone_capture_does_not_need_room_manifest_or_events(self):
        self.native051_layout()
        (self.capture / "raw" / "manifest.json").unlink()
        (self.capture / "raw" / "events.jsonl").unlink()
        self.assertTrue(self.audit(is_room_mode=False)[0])
        self.assertFalse(self.audit(is_room_mode=True)[0])
        (self.capture / "episode.json").write_bytes(b'{"unfinished":')
        self.assertFalse(self.audit(is_room_mode=False)[0])

    def test_native051_raw_metadata_and_video_preferences_match_native_validator(self):
        self.native051_layout()
        self.assertEqual(validation.capture_file(self.capture, "session.json"), self.capture / "raw" / "session.json")
        root_session = self.capture / "session.json"
        root_session.write_text('{"duration_seconds":1.5}', encoding="utf-8")
        self.assertEqual(validation.capture_file(self.capture, "session.json"), root_session)
        self.assertEqual(validation.capture_duration_seconds(self.capture), 1.5)
        (self.capture / "video.mp4").write_bytes(b"old video")
        self.assertEqual(validation.capture_file(self.capture, "video.mp4"), self.capture / "videos" / "pov.mp4")
        (self.capture / "videos" / "pov.mp4").write_bytes(b"")
        self.assertFalse(self.audit()[0], "An empty preferred native video cannot fall back to an older video")

    def test_native051_layout_still_rejects_unbound_delivered_keys(self):
        self.native051_layout()
        (self.capture / "raw" / "frames.csv").write_text(
            "frame_id,input_keys,input_mouse_buttons\n0,Undeclared,null\n", encoding="utf-8")
        self.write_native_manifest()
        passed, output = self.audit()
        self.assertFalse(passed)
        self.assertIn("Undeclared", output)

    def test_native051_json_must_be_complete_even_when_native_reports_success(self):
        self.native051_layout()
        for name in ("episode.json", "sensors.json", "raw/manifest.json"):
            for value in (b'{"partially_written":', b'[]'):
                with self.subTest(name=name, value=value):
                    path = self.capture / name
                    original = path.read_bytes()
                    path.write_bytes(value)
                    if name != "raw/manifest.json":
                        self.write_native_manifest()
                    passed, output = self.audit()
                    self.assertFalse(passed)
                    self.assertIn(Path(name).name, output)
                    path.write_bytes(original)
                    self.write_native_manifest()

    def test_native051_manifest_inventory_must_cover_required_files_and_final_byte_counts(self):
        self.native051_layout()
        manifest = self.capture / "raw" / "manifest.json"
        original = json.loads(manifest.read_text(encoding="utf-8"))
        for mode in ("missing", "size", "duplicate", "bad_hash", "outside"):
            with self.subTest(mode=mode):
                data = json.loads(json.dumps(original))
                if mode == "missing":
                    data["files"].pop(0)
                elif mode == "size":
                    data["files"][0]["bytes"] += 1
                elif mode == "duplicate":
                    data["files"].append(data["files"][0])
                elif mode == "bad_hash":
                    data["files"][0]["sha256"] = "unfinished"
                else:
                    data["files"][0]["path"] = "../outside-capture"
                manifest.write_text(json.dumps(data), encoding="utf-8")
                self.assertFalse(self.audit()[0])
        self.write_native_manifest()
        self.assertTrue(self.audit()[0])

    def test_native051_manifest_must_inventory_optional_native_files_too(self):
        self.native051_layout()
        optional = self.capture / "raw" / "capture_report.json"
        optional.write_bytes(b'{"native_optional_report":true}')
        passed, output = self.audit()
        self.assertFalse(passed)
        self.assertIn("unlisted capture file", output)
        self.assertIn("capture_report.json", output)
        self.write_native_manifest()
        self.assertTrue(self.audit()[0])
        optional.unlink()
        self.assertFalse(self.audit()[0], "A listed optional file cannot disappear after the final inventory")

    def test_native_flat_capture_paths_match_native_raw_folder_fallback(self):
        (self.capture / "raw" / "input_events.csv").rename(self.capture / "input_events.csv")
        (self.capture / "raw").rmdir()
        self.assertEqual(validation.capture_file(self.capture, "raw/input_events.csv"), self.capture / "input_events.csv")
        self.assertTrue(self.audit()[0])

    def test_success_requires_native_success_and_all_artifacts(self):
        self.assertTrue(self.audit()[0])
        (self.capture / "video.mp4").unlink()
        passed, output = self.audit()
        self.assertFalse(passed)
        self.assertIn("video.mp4", output)

    def test_saved_duration_uses_native_session_without_modifying_it(self):
        path = self.capture / "session.json"
        original = b'{"duration_seconds":241.3,"frame_count":7239,"fps":30}'
        path.write_bytes(original)
        self.assertEqual(validation.capture_duration_seconds(self.capture), 241.3)
        self.assertEqual(path.read_bytes(), original)

    def test_unavailable_or_invalid_saved_duration_never_invents_a_clock(self):
        path = self.capture / "session.json"
        for value in (None, True, "241.3", -1, 0, float("nan"), float("inf")):
            with self.subTest(value=value):
                path.write_text(json.dumps({"duration_seconds": value}), encoding="utf-8")
                self.assertIsNone(validation.capture_duration_seconds(self.capture))
        path.write_bytes(b"partially written JSON")
        self.assertIsNone(validation.capture_duration_seconds(self.capture))

    def test_nonzero_exit_cannot_pass_even_without_reported_errors(self):
        self.assertFalse(self.audit(returncode=1)[0])

    def test_explicit_native_error_cannot_pass_even_with_zero_exit(self):
        self.assertFalse(self.audit([{"severity": "error", "rule": "video.bad", "message": "bad data"}])[0])

    def test_invalid_or_unrelated_report_fails_closed(self):
        for stdout in ("PASS (0 errors, 0 warnings)", "{}", "[]", '{"other": []}'):
            with self.subTest(stdout=stdout):
                self.assertFalse(self.audit(stdout=stdout)[0])

    def test_unknown_issue_severity_and_stderr_fail_closed(self):
        self.assertFalse(self.audit([{"severity": "unexpected", "message": "data"}])[0])
        self.assertFalse(self.audit(stderr="FAIL: native error")[0])

    def test_warning_count_is_reported_accurately(self):
        issues = [{"severity": "warning", "rule": "camera.sparse_nulls", "message": "sparse"}] * 7
        passed, output = self.audit(issues)
        self.assertTrue(passed)
        self.assertIn("0 errors, 7 warnings", output)
        self.assertNotIn("0 errors, 0 warnings", output)

    def test_callback_receives_native_error_details_and_keeps_cli_output(self):
        messages = []
        passed, output = self.audit(
            [{"severity": "error", "rule": "camera.missing", "message": "No camera telemetry for frame 7"}],
            returncode=1, on_message=messages.append)
        self.assertFalse(passed)
        detail = "  [ERROR] camera.missing: No camera telemetry for frame 7"
        self.assertIn(detail, messages)
        self.assertIn(detail, output)
        self.assertTrue(any("1 errors, 0 warnings" in line for line in messages))

    def test_callback_failure_cannot_change_validation_result(self):
        def unavailable_display(line):
            raise RuntimeError("window already closed")
        self.assertTrue(self.audit(on_message=unavailable_display)[0])

    def test_audit_never_repairs_camera_or_creates_backup(self):
        path = self.capture / "frames.csv"
        original = b"frame_id,input_mouse_buttons,camera_c2w_matrix_0\n0,Left,null\n1,null,1\n"
        path.write_bytes(original)
        self.assertTrue(self.audit()[0])
        self.assertEqual(original, path.read_bytes())
        self.assertFalse(path.with_name(path.name + ".before-heal.bak").exists())

    def test_malformed_input_schema_fails_instead_of_passing_mouse_role(self):
        (self.capture / "raw" / "input_events.csv").write_text("other,column\n1,2\n", encoding="utf-8")
        self.assertFalse(self.audit()[0])

    def test_forbidden_buttons_detected_in_frames_and_raw_input(self):
        (self.capture / "frames.csv").write_text("frame_id,input_mouse_buttons\n0,XButton1\n", encoding="utf-8")
        self.assertFalse(self.audit()[0])
        (self.capture / "frames.csv").write_text("frame_id,input_mouse_buttons\n0,null\n", encoding="utf-8")
        (self.capture / "raw" / "input_events.csv").write_text("kind,value\nbutton_down,XButton2\n", encoding="utf-8")
        self.assertFalse(self.audit()[0])

    def test_wheel_delta_is_not_mistaken_for_a_button_name(self):
        (self.capture / "raw" / "input_events.csv").write_text("kind,value\nmouse_wheel,-120\n", encoding="utf-8")
        self.assertTrue(self.audit()[0])

    def test_button_lists_support_json_and_delimiters(self):
        self.assertEqual(["Left", "Right"], validation._button_values('["Left","Right"]'))
        self.assertEqual(["Left", "Right", "Middle"], validation._button_values("Left;Right|Middle"))
        for name in ("MouseLeft", "mouse_right", "MiddleButton"):
            self.assertTrue(validation._button_allowed(name))

    def test_explicit_heal_rejects_entirely_missing_column_and_nonfinite_values(self):
        path = self.capture / "frames.csv"
        for values in ("camera_c2w_matrix_0,camera_c2w_matrix_1\n1,null\nnull,null\n",
                       "camera_c2w_matrix_0\nNaN\nnull\n",
                       "camera_c2w_matrix_0\nInfinity\nnull\n"):
            with self.subTest(values=values):
                path.write_text(values, encoding="utf-8")
                original = path.read_bytes()
                self.assertFalse(validation.heal_camera_nulls_if_needed(self.capture))
                self.assertEqual(original, path.read_bytes())
                self.assertFalse(path.with_name(path.name + ".before-heal.bak").exists())

    def test_explicit_heal_keeps_original_backup_and_untouched_binary(self):
        path = self.capture / "frames.csv"
        original = b"camera_c2w_matrix_0,other\nnull,001\n1.25,002\nnull,003\n"
        path.write_bytes(original)
        binary = (self.capture / "frames_bin.bin").read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(validation.heal_camera_nulls_if_needed(self.capture))
        self.assertEqual(original, path.with_name(path.name + ".before-heal.bak").read_bytes())
        self.assertIn("1.25,001", path.read_text(encoding="utf-8"))
        self.assertEqual(binary, (self.capture / "frames_bin.bin").read_bytes())

    def test_heal_refuses_to_overwrite_existing_backup(self):
        path = self.capture / "frames.csv"
        original = b"camera_c2w_matrix_0\n1\nnull\n"
        path.write_bytes(original)
        backup = path.with_name(path.name + ".before-heal.bak")
        backup.write_bytes(b"older original")
        self.assertFalse(validation.heal_camera_nulls_if_needed(self.capture))
        self.assertEqual(original, path.read_bytes())
        self.assertEqual(b"older original", backup.read_bytes())

    def test_failed_atomic_replace_preserves_original(self):
        path = self.capture / "frames.csv"
        original = b"camera_c2w_matrix_0\n1\nnull\n"
        path.write_bytes(original)
        with mock.patch.object(validation.os, "replace", side_effect=OSError("locked capture")):
            self.assertFalse(validation.heal_camera_nulls_if_needed(self.capture))
        self.assertEqual(original, path.read_bytes())
        self.assertEqual([], list(self.capture.glob(".frames-heal-*.tmp")))

    def test_checker_default_scan_and_exit_codes_use_shared_root(self):
        with mock.patch.object(odx_check_pass, "resolve_odx_root", return_value=str(self.root)):
            with mock.patch.object(odx_check_pass, "validate_folder", return_value=True) as validate:
                self.assertEqual(0, odx_check_pass.main([]))
                validate.assert_called_once_with(self.capture, self.root)
            with mock.patch.object(odx_check_pass, "validate_folder", return_value=False):
                self.assertEqual(1, odx_check_pass.main(["task01"]))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(2, odx_check_pass.main(["missing-task"]))


class CompatibilityLauncherTests(unittest.TestCase):
    def test_legacy_aliases_route_to_the_maintained_gui(self):
        for argument, expected in (("--host", "host"), ("master", "host"), ("--server", "host"),
                                   ("--player", "player"), ("client", "player"), ("--p", "player")):
            with self.subTest(argument=argument):
                with mock.patch.object(odx_autopilot, "_launch") as launch:
                    odx_autopilot.main([argument])
                    launch.assert_called_once_with(expected)

    def test_no_role_routes_to_unified_gui(self):
        with mock.patch.object(odx_autopilot, "_launch") as launch:
            odx_autopilot.main([])
            launch.assert_called_once_with(None)

    def test_gui_arguments_are_restored_without_starting_real_gui(self):
        import sys
        before = sys.argv
        seen = []
        fake_gui = types.SimpleNamespace(main=lambda: seen.append(list(sys.argv)))
        with mock.patch.dict(sys.modules, {"odx_gui": fake_gui}):
            odx_autopilot.run_player()
        self.assertEqual("--player", seen[0][1])
        self.assertIs(before, sys.argv)


if __name__ == "__main__":
    unittest.main()
