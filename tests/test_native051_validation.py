"""Optional real 0.5.1 validator checks against disposable synthetic captures.

Set ODX_NATIVE_TEST_ROOT to an extracted package to run these checks. Only the
native validation CLI and bundled ffmpeg encode temporary fixture data; this
never starts Odx Capture, a room, a keyboard hook, or a screen recorder.

The episode/parquet stubs exercise file layout and finalization gates. They do
not claim to certify the delivered episode schema or proprietary review rules.
"""
import contextlib
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import odx_validation as validation


@unittest.skipUnless(os.environ.get("ODX_NATIVE_TEST_ROOT"), "Set ODX_NATIVE_TEST_ROOT for real native CLI checks")
class Native051ValidationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.environ["ODX_NATIVE_TEST_ROOT"])
        self.binary = self.root / "bin" / "odx.exe"
        self.assertTrue(self.binary.is_file())
        temporary = tempfile.TemporaryDirectory(prefix="odx051-validation-fixture-")
        self.addCleanup(temporary.cleanup)
        self.target = Path(temporary.name) / "synthetic-round"
        self.raw = self.target / "raw"
        self.raw.mkdir(parents=True)
        profile = json.loads((self.root / "bin" / "games" / "arma3.json").read_text(encoding="utf-8-sig"))
        session = {
            "vendor_name": "synthetic-test", "game_title": "Arma 3", "session_id": "synthetic-round",
            "created_at_utc": "2026-11-29T00:00:00Z", "ended_at_utc": "2026-11-29T00:00:00.1Z",
            "duration_ms": 100, "duration_seconds": 0.1, "fps": 30, "frame_count": 3,
            "record_width_px": 320, "record_height_px": 240, "screen_width_px": 320,
            "screen_height_px": 240, "localization": "en-US", "platform": "PC",
            "input_mouse_convention": profile["input_mouse_convention"],
        }
        (self.raw / "session.json").write_text(json.dumps(session), encoding="utf-8")
        (self.raw / "key_bindings.json").write_text(json.dumps(profile), encoding="utf-8")
        (self.raw / "player.json").write_text("{}", encoding="utf-8")
        (self.raw / "frames_bin.bin").write_bytes(b"synthetic legacy binary fixture")
        (self.raw / "events.jsonl").write_text('{}\n', encoding="utf-8")
        (self.raw / "input_events.csv").write_text(
            "t_qpc_ms,kind,value,dx,dy\n1000,key_down,W,0,0\n1060,key_up,W,0,0\n", encoding="utf-8")
        with (self.raw / "video_frames.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("frame_index", "t_grid_qpc_ms", "t_source_qpc_ms", "duplicate"))
            writer.writerows((index, 1000 + index * 1000 / 30, 1000 + index * 1000 / 30, 0) for index in range(3))
        self.write_frames()
        for name in validation.DELIVERED_FILES:
            (self.target / name).write_bytes(b"{}" if name.endswith(".json") else b"PAR1syntheticPAR1")
        source = Path(temporary.name) / "black.rgb"
        source.write_bytes(bytes(320 * 240 * 3 * 3))
        video = self.target / "videos" / "pov.mp4"
        video.parent.mkdir()
        encoded = subprocess.run(
            [str(self.root / "bin" / "ffmpeg" / "ffmpeg.exe"), "-hide_banner", "-v", "error",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "320x240", "-r", "30", "-i", str(source),
             "-frames:v", "3", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)],
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(encoded.returncode, 0, encoded.stderr)
        self.write_manifest()

    def write_frames(self, dx="0.0"):
        fields = (["frame_id", "timestamp_ms"] + [f"C2W_M{i // 4}{i % 4}" for i in range(16)] +
                  ["camera_model", "camera_fx", "camera_fy", "camera_cx", "camera_cy", "input_keys",
                   "input_actions", "input_mouse_buttons", "input_mouse_dx", "input_mouse_dy"])
        with (self.raw / "frames.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields)
            writer.writerows([index, round(index * 1000 / 30)] + ["null"] * 21 +
                             ["W", "Forward", "null", dx, "0.0"] for index in range(3))

    def write_manifest(self):
        manifest = self.raw / "manifest.json"
        entries = [{"path": path.relative_to(self.target).as_posix(), "bytes": path.stat().st_size,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                   for path in self.target.rglob("*") if path.is_file() and path != manifest]
        manifest.write_text(json.dumps({"files": entries}), encoding="utf-8")

    def native_issues(self):
        result = subprocess.run([str(self.binary), "validate", str(self.target), "--json"],
                                capture_output=True, text=True, encoding="utf-8-sig", timeout=20)
        self.assertFalse(result.stderr.strip(), result.stderr)
        return result.returncode, validation._native_report(result.stdout, self.target)

    def tool_audit(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            passed = validation.validate_and_inspect_capture(self.target, odx_root=self.root, native_timeout=20)
        return passed, output.getvalue()

    def test_actual_native_validator_accepts_relocated_csv_metadata_and_video(self):
        before = {path.relative_to(self.target): path.read_bytes() for path in self.target.rglob("*") if path.is_file()}
        self.assertEqual(self.native_issues(), (0, []))
        self.assertTrue(self.tool_audit()[0])
        self.assertEqual(validation.capture_duration_seconds(self.target), 0.1)
        self.assertEqual(before, {path.relative_to(self.target): path.read_bytes()
                                  for path in self.target.rglob("*") if path.is_file()})

    def test_actual_native_input_error_remains_a_failure(self):
        self.write_frames(dx="invalid")
        self.write_manifest()
        code, issues = self.native_issues()
        self.assertEqual(code, 1)
        self.assertTrue(any(issue["rule"] == "input.mouse_delta" and issue["severity"] == "error" for issue in issues))
        passed, output = self.tool_audit()
        self.assertFalse(passed)
        self.assertIn("input.mouse_delta", output)

    def test_actual_native_pass_and_allowed_raw_two_need_no_binding_repair(self):
        self.assertNotIn("2", json.loads((self.raw / "key_bindings.json").read_text())["bindings"])
        (self.raw / "input_events.csv").write_text(
            "t_qpc_ms,kind,value,dx,dy\n1000,key_down,2,0,0\n1050,key_up,2,0,0\n", encoding="utf-8")
        self.write_manifest()
        before = {path.relative_to(self.target): path.read_bytes()
                  for path in self.target.rglob("*") if path.is_file()}
        self.assertEqual(self.native_issues(), (0, []))
        self.assertTrue(self.tool_audit()[0])
        self.assertEqual(before, {path.relative_to(self.target): path.read_bytes()
                                  for path in self.target.rglob("*") if path.is_file()})

    def test_actual_native_pass_cannot_bypass_missing_final_manifest(self):
        (self.raw / "manifest.json").unlink()
        self.assertEqual(self.native_issues(), (0, []))
        passed, output = self.tool_audit()
        self.assertFalse(passed)
        self.assertIn("manifest.json", output)


if __name__ == "__main__":
    unittest.main()
