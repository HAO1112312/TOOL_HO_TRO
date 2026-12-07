"""Shared, read-only capture audits. Camera repair requires an explicit call."""

import csv
from dataclasses import dataclass
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

REQUIRED_FILES = (
    "video.mp4", "frames.csv", "frames_bin.bin", "player.json",
    "session.json", "key_bindings.json", "raw/input_events.csv",
)
DELIVERED_FILES = ("episode.json", "frames.parquet", "sensors.json")
# User-approved literal key exception; this never edits native key bindings.
_ALLOWED_UNBOUND_KEYS = frozenset({"2"})
_BUTTONS = {
    "left", "mouseleft", "leftbutton", "lbutton", "right", "mouseright",
    "rightbutton", "rbutton", "middle", "mousemiddle", "middlebutton", "mbutton",
    "wheel", "scroll", "mousewheel",
}
_RAW_KINDS = {
    "key_down", "key_up", "button_down", "button_up", "mouse_move",
    "action_start", "action_end", "mouse_wheel", "mouse_scroll", "wheel", "scroll",
}


def native_capture_path(value, task_id):
    """Accept only an absolute native log path for this exact task directory.

    Windows directory names ignore case; protocol task IDs still keep their
    original spelling. Do not search other installations for a same-named take.
    """
    if (not isinstance(value, str) or not isinstance(task_id, str) or
            not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task_id)):
        return None
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        value = value[1:-1].strip()
    if not value or "\x00" in value or not Path(value).is_absolute():
        return None
    path = os.path.normpath(value)
    if os.path.normcase(os.path.basename(path)) != os.path.normcase(task_id):
        return None
    return path


def capture_file(capture_dir, name):
    """Resolve old and 0.5.1 capture paths using native CaptureFolder rules.

    Native 0.5.1 keeps its delivered episode at the root, the video under videos,
    and legacy audit data under raw. During finalization those files may still
    be at the root, so resolve each file as the native validator does.
    """
    target = Path(capture_dir)
    if name == "video.mp4":
        video = target / "videos" / "pov.mp4"
        return video if video.is_file() else target / name
    relative = Path(name)
    if relative.parts[:1] == ("raw",):
        return (target / "raw" if (target / "raw").is_dir() else target) / Path(*relative.parts[1:])
    original = target / relative
    if original.is_file() or name in DELIVERED_FILES:
        return original
    return (target / "raw" if (target / "raw").is_dir() else target) / relative


def _required_capture_files(target, is_room_mode=True):
    names = REQUIRED_FILES + (("events.jsonl",) if is_room_mode else ())
    target = Path(target)
    if (target / "videos" / "pov.mp4").exists() or any((target / name).exists() for name in DELIVERED_FILES):
        # KeepRoundFiles emits ALL OK before sealing the episode and writing
        # the final manifest. Its presence is a required local save barrier.
        names += DELIVERED_FILES + (("raw/manifest.json",) if is_room_mode else ())
    return tuple((name, capture_file(target, name)) for name in names)


def _delivered_capture_files(target, required):
    """Read the native final inventory; do not infer gameplay quality rules."""
    if not any(name == "episode.json" for name, _ in required):
        return (), []
    target = Path(target)
    problems = []
    for name in ("episode.json", "sensors.json"):
        try:
            with (target / name).open("r", encoding="utf-8-sig") as stream:
                if not isinstance(json.load(stream), dict):
                    raise ValueError("must be a JSON object")
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            problems.append(f"{name}: {exc}")
    manifest = capture_file(target, "raw/manifest.json")
    if not any(name == "raw/manifest.json" for name, _ in required) and not manifest.exists():
        # Standalone builds seal an episode without AgentClient's room manifest.
        return (), problems
    try:
        with manifest.open("r", encoding="utf-8-sig") as stream:
            data = json.load(stream)
        entries = data.get("files") if isinstance(data, dict) else None
        if not isinstance(entries, list) or not entries:
            raise ValueError("files must be a nonempty array")
        files = {}
        for entry in entries:
            name = entry.get("path") if isinstance(entry, dict) else None
            size = entry.get("bytes") if isinstance(entry, dict) else None
            digest = entry.get("sha256") if isinstance(entry, dict) else None
            if (not isinstance(name, str) or not name or "\\" in name or ":" in name or
                    name.startswith("/") or any(part in {"", ".", ".."} for part in name.split("/"))):
                raise ValueError("invalid relative file path")
            path = target / name
            if not path.resolve().is_relative_to(target.resolve()) or path == manifest:
                raise ValueError("file path is outside capture or refers to manifest itself")
            key = os.path.normcase(str(path))
            if key in files:
                raise ValueError(f"duplicate file: {name}")
            if type(size) is not int or size < 0 or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                raise ValueError(f"invalid native bytes/sha256 fields: {name}")
            files[key] = (path, size)
        for name, path in required:
            if path != manifest and os.path.normcase(str(path)) not in files:
                problems.append(f"raw/manifest.json: missing inventory entry for {path.relative_to(target)}")
        # Native Manifest.Write inventories every recursive capture file. A late
        # optional report/stream must not escape stability checks merely because
        # an earlier inventory did not list it yet.
        for path in target.rglob("*"):
            if path.is_file() and path != manifest and os.path.normcase(str(path)) not in files:
                problems.append(f"raw/manifest.json: unlisted capture file {path.relative_to(target)}")
        for path, expected_size in files.values():
            try:
                if not path.is_file() or path.stat().st_size != expected_size:
                    raise ValueError("file missing or byte count does not match final manifest")
            except (OSError, ValueError) as exc:
                problems.append(f"{path.relative_to(target)}: {exc}")
        return tuple(path for path, _ in files.values()), problems
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        problems.append(f"raw/manifest.json: {exc}")
        return (), problems


def _button_allowed(value):
    return re.sub(r"[\s_\-]", "", value.lower()) in _BUTTONS


def _button_values(value):
    text = value.strip()
    if text.lower() in {"", "null", "none", "[]"}:
        return []
    if text.startswith("["):
        parsed = json.loads(text)
        if not isinstance(parsed, list) or not all(isinstance(v, str) for v in parsed):
            raise ValueError("button array must contain names")
        return parsed
    return [v.strip().strip("\"'") for v in re.split(r"[,;|]", text) if v.strip()]


def _csv_rows(path, required_columns):
    with open(path, "r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
            raise ValueError("missing CSV columns: " + ", ".join(sorted(required_columns)))
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("duplicate CSV columns")
        for row_number, row in enumerate(reader, 2):
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"malformed CSV row {row_number}")
            yield row_number, row


def _keyboard_name(value):
    """Mirror native ordinal lookup, without case folding or invented aliases."""
    return value


def _input_video_window(target):
    """Find the native input aggregation window, without editing metadata.

    Input collection starts before recording. Session frame_count also prevents
    a raw encoder tail from extending the bounds of the delivered video.
    This metadata is used only to scope key-binding checks.
    """
    try:
        with open(capture_file(target, "session.json"), "r", encoding="utf-8-sig") as stream:
            session = json.load(stream)
        count, fps = session.get("frame_count"), session.get("fps")
        if type(count) is not int or count <= 0:
            raise ValueError("session.json has no valid frame_count")
        if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
            raise ValueError("session.json has no valid fps")
        delivered_rows = sum(1 for _ in _csv_rows(capture_file(target, "frames.csv"), {"input_mouse_buttons"}))
        if delivered_rows != count:
            raise ValueError("session.json frame_count does not match delivered frames.csv rows")
        first, last, rows = None, None, 0
        for number, row in _csv_rows(capture_file(target, "raw/video_frames.csv"), {"frame_index", "t_grid_qpc_ms"}):
            if int(row["frame_index"]) != rows:
                raise ValueError(f"raw/video_frames.csv has unexpected frame_index at row {number}")
            grid = float(row["t_grid_qpc_ms"])
            if not math.isfinite(grid) or grid < 0 or (last is not None and grid <= last):
                raise ValueError(f"raw/video_frames.csv has invalid grid time at row {number}")
            if first is None:
                first = grid
            last, rows = grid, rows + 1
            if rows == count:
                return (first - 1000 / fps, last), ""
        raise ValueError("raw/video_frames.csv has fewer rows than delivered frame_count")
    except (OSError, UnicodeError, csv.Error, ValueError, TypeError, AttributeError, OverflowError) as exc:
        return None, str(exc)


def inspect_input_data(target_path):
    """Read-only key-binding checks plus the existing mouse/schema checks.

    Raw QPC timestamps are absolute milliseconds, so equal adjacent times and
    values larger than the video duration are valid. Do not invent bindings,
    exempt control hotkeys, or require a key-down/up pair inside this capture.
    """
    target = Path(target_path)
    problems = []
    issue_count = 0

    def report(problem):
        nonlocal issue_count
        issue_count += 1
        if len(problems) < 50:
            problems.append(problem)

    keyboard_bindings = None
    try:
        with open(capture_file(target, "key_bindings.json"), "r", encoding="utf-8-sig") as stream:
            data = json.load(stream)
        bindings = data.get("bindings") if isinstance(data, dict) else None
        if not isinstance(bindings, dict) or not bindings:
            raise ValueError("bindings must be a nonempty object")
        keyboard_bindings = set()
        for name, action in bindings.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("binding names must be nonempty strings")
            if not isinstance(action, str) or not action.strip():
                raise ValueError(f"binding {name!r} must have a nonempty action string")
            if any(marker in name.lower() for marker in ("mouse", "button", "click", "xbutton", "side", "thumb")):
                if not _button_allowed(name):
                    report(f"key_bindings.json: disallowed mouse binding {name!r}")
            if not _button_allowed(name):
                # Native MapInputs uses binding names directly, without expanding
                # chords or 2xV into undeclared standalone physical key bindings.
                keyboard_bindings.add(_keyboard_name(name))
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        report(f"key_bindings.json: {exc}")

    def inspect_keyboard(name, source, row):
        if not name.strip():
            report(f"{source} row {row}: empty keyboard key")
        elif (keyboard_bindings is not None and _keyboard_name(name) not in keyboard_bindings
              and _keyboard_name(name) not in _ALLOWED_UNBOUND_KEYS):
            report(f"{source} row {row}: keyboard key {name[:128]!r} is not in key_bindings.json")

    window, window_error = _input_video_window(target)
    held_before_video = {}
    entered_video = False

    def report_held_keys():
        for name, number in held_before_video.values():
            inspect_keyboard(name, "raw/input_events.csv (held at video start)", number)
        held_before_video.clear()

    try:
        for number, row in _csv_rows(capture_file(target, "raw/input_events.csv"), {"kind", "value"}):
            kind = row["kind"].strip().lower()
            value = row["value"] if kind in {"key_down", "key_up"} else row["value"].strip()
            if kind not in _RAW_KINDS:
                raise ValueError(f"unknown input kind {kind!r} at row {number}")
            if kind in {"key_down", "key_up"}:
                if (keyboard_bindings is None or _keyboard_name(value) in keyboard_bindings
                        or _keyboard_name(value) in _ALLOWED_UNBOUND_KEYS):
                    continue
                if window is None:
                    inspect_keyboard(value, "raw/input_events.csv", number)
                    report(f"raw/input_events.csv row {number}: cannot confirm video range for key {value[:128]!r}: {window_error}")
                    continue
                try:
                    timestamp = float(row.get("t_qpc_ms", ""))
                    if not math.isfinite(timestamp) or timestamp < 0:
                        raise ValueError("invalid QPC timestamp")
                except (ValueError, OverflowError):
                    inspect_keyboard(value, "raw/input_events.csv", number)
                    report(f"raw/input_events.csv row {number}: cannot locate key {value[:128]!r} in video without valid t_qpc_ms")
                    continue
                if timestamp <= window[0]:
                    if entered_video:
                        inspect_keyboard(value, "raw/input_events.csv (unordered key timestamp)", number)
                    elif kind == "key_down":
                        held_before_video[_keyboard_name(value)] = (value, number)
                    else:
                        held_before_video.pop(_keyboard_name(value), None)
                else:
                    if not entered_video:
                        report_held_keys()
                        entered_video = True
                    if timestamp <= window[1]:
                        inspect_keyboard(value, "raw/input_events.csv", number)
            elif kind in {"button_down", "button_up"}:
                if not _button_allowed(value):
                    report(f"raw/input_events.csv row {number}: disallowed mouse button {value!r}")
            elif kind in {"mouse_wheel", "mouse_scroll", "wheel", "scroll"}:
                if not math.isfinite(float(value)):
                    raise ValueError(f"invalid wheel delta at row {number}")
        if not entered_video:
            report_held_keys()
    except (OSError, UnicodeError, csv.Error, ValueError, TypeError) as exc:
        report(f"raw/input_events.csv: {exc}")

    try:
        rows = 0
        for number, row in _csv_rows(capture_file(target, "frames.csv"), {"input_mouse_buttons"}):
            rows += 1
            for button in _button_values(row["input_mouse_buttons"]):
                if not _button_allowed(button):
                    report(f"frames.csv row {number}: disallowed mouse button {button!r}")
            if "input_keys" in row:
                for key in _button_values(row["input_keys"]):
                    inspect_keyboard(key, "frames.csv", number)
        if not rows:
            report("frames.csv: no frame data")
    except (OSError, UnicodeError, csv.Error, ValueError, TypeError) as exc:
        report(f"frames.csv: {exc}")
    if issue_count > len(problems):
        problems.append(f"... {issue_count - len(problems)} additional input problems omitted from this summary")
    return not problems, problems


def _native_report(stdout, target_path):
    """Parse native `validate --json`: an object mapping capture paths to issues."""
    report = json.loads(stdout)
    if not isinstance(report, dict) or len(report) != 1:
        raise ValueError("ODX report must be an object keyed by capture path")
    expected = os.path.normcase(os.path.abspath(target_path))
    matching = [issues for path, issues in report.items()
                if os.path.normcase(os.path.abspath(path)) == expected]
    if len(matching) != 1 or not isinstance(matching[0], list):
        raise ValueError("ODX report does not contain the requested capture")
    issues = matching[0]
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("severity") not in {"error", "warning", "info"}:
            raise ValueError("ODX report contains an unrecognized issue")
    return issues


def validate_and_inspect_capture(target_path, is_room_mode=True, odx_root=None, on_message=None,
                                 native_timeout=10):
    """Audit without repair; return True only for a verified successful audit."""
    native_deadline = time.monotonic() + max(0, native_timeout)
    def emit(message):
        for line in str(message).splitlines() or [""]:
            try:
                print(line)
            except (OSError, ValueError, UnicodeError):
                pass
            if on_message is not None:
                try:
                    on_message(line)
                except Exception:
                    # A display callback must never alter the audit's outcome.
                    pass

    target = Path(target_path).resolve()
    emit("\n" + "=" * 72)
    emit(f"  [KIEM DINH] {target}")
    if not target.is_dir():
        emit("  [FAIL] Khong tim thay thu muc capture.")
        return False
    missing = []
    required = _required_capture_files(target, is_room_mode)
    for name, path in required:
        try:
            present = path.is_file() and path.stat().st_size > 0
        except OSError:
            present = False
        if not present:
            missing.append(name)
            emit(f"  [FAIL] File thieu hoac rong: {path.relative_to(target)}")
    _, delivered_problems = _delivered_capture_files(target, required)
    for problem in delivered_problems:
        emit(f"  [FAIL] {problem}")
    input_ok, input_problems = inspect_input_data(target)
    for problem in input_problems:
        emit(f"  [FAIL] {problem}")
    native_ok = False
    errors = warnings = 0
    native_summary = "chua xac nhan duoc"
    try:
        if odx_root is None:
            from odx_runtime import resolve_odx_root
            odx_root = resolve_odx_root()
        binary = Path(odx_root) / "bin" / "odx.exe"
        if not binary.is_file():
            raise FileNotFoundError(f"Khong tim thay validator: {binary}")
        remaining = native_deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Het {native_timeout:g}s kiem dinh; chua xac nhan PASS.")
        result = subprocess.run(
            [str(binary), "validate", str(target), "--json"], capture_output=True,
            text=True, encoding="utf-8-sig", errors="strict", timeout=remaining,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        issues = _native_report(result.stdout, str(target))
        errors = sum(issue["severity"] == "error" for issue in issues)
        warnings = sum(issue["severity"] == "warning" for issue in issues)
        native_summary = f"{errors} errors, {warnings} warnings"
        for issue in issues:
            emit(f"  [{issue['severity'].upper()}] {issue.get('rule', '')}: {issue.get('message', '')}")
        native_ok = result.returncode == 0 and errors == 0 and not result.stderr.strip()
        if result.returncode != 0:
            emit(f"  [FAIL] ODX validate exit code: {result.returncode}")
        if result.stderr.strip():
            emit(f"  [FAIL] ODX validator stderr: {result.stderr.strip()}")
    except (OSError, ValueError, TypeError, UnicodeError, subprocess.SubprocessError) as exc:
        emit(f"  [FAIL] Khong the xac nhan ket qua ODX validate: {exc}")
    passed = not missing and not delivered_problems and input_ok and native_ok
    status = "PASS" if passed else "FAIL / CHUA DAT"
    emit(f"  ==> {status} (ODX: {native_summary})")
    emit("=" * 72)
    return passed


@dataclass(frozen=True)
class CaptureAuditResult:
    passed: bool
    target: str
    error: str = ""
    cancelled: bool = False
    duration_seconds: float | None = None


def capture_duration_seconds(target):
    """Read the actual native session duration without changing capture data."""
    try:
        data = json.loads(capture_file(target, "session.json").read_text(encoding="utf-8-sig"))
        value = data.get("duration_seconds")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
            return float(value)
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError, OverflowError):
        pass
    return None


def _capture_snapshot(target):
    """All room artifacts must exist and stop changing before/through an audit."""
    try:
        if not Path(target).is_dir():
            return (), ["không thấy thư mục task"]
    except OSError as exc:
        return (), [f"không đọc được thư mục task: {exc}"]
    signature, problems = [], []
    required = _required_capture_files(target)
    inventory, delivered_problems = _delivered_capture_files(target, required)
    problems.extend(delivered_problems)
    paths = dict((str(path), path) for _, path in required)
    required_paths = set(paths)
    paths.update((str(path), path) for path in inventory)
    for path in paths.values():
        try:
            stat = path.stat()
            if not path.is_file() or (str(path) in required_paths and stat.st_size <= 0):
                raise ValueError("thiếu hoặc rỗng")
            signature.append((str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
        except (OSError, ValueError) as exc:
            problems.append(f"{path.relative_to(Path(target))}: {exc}")
    # Optional native frame timing scopes raw keyboard events. Watch both late
    # arrival and changes through the audit without requiring it for old files
    # whose keyboard inputs are all explicitly bound.
    name = "raw/video_frames.csv"
    try:
        path = capture_file(target, name)
        stat = path.stat()
        signature.append((str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    except OSError:
        signature.append((name, None))
    return tuple(signature), problems


def validate_finalized_capture(task_id, follower, *, odx_root=None, should_continue=None,
                               on_message=None, timeout=90, settle_seconds=1.0,
                               retry_seconds=2.0, audit_seconds=10):
    """Wait for Odx's local save and stable artifacts; retry read-only audits.

    A stop event or the existence of events.jsonl alone is not a saved capture.
    Slow VM disks and temporarily locked files remain pending within this budget;
    neither a native ALL OK nor a timeout can substitute for a successful audit.
    Once files are stable, failed audits retry for at most audit_seconds. Changes
    restart that shorter budget; waiting for native save still uses timeout.
    """
    if odx_root is None:
        from odx_runtime import resolve_odx_root
        odx_root = resolve_odx_root()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", str(task_id)):
        return CaptureAuditResult(False, "", "Mã task không hợp lệ.")
    target = str(Path(odx_root) / "data" / "captures" / task_id)
    deadline = time.monotonic() + max(0, timeout)
    previous, stable_since = None, None
    attempts, retry_at, last_notice = 0, 0, float("-inf")
    audit_deadline, audit_exhausted = None, False
    reason = "chưa nhận xác nhận Odx lưu xong đúng task"

    def active():
        return should_continue is None or should_continue()

    def note(message):
        try:
            if on_message is not None:
                on_message(message)
            else:
                print(message)
        except Exception:
            pass

    def logged_target():
        path_for = getattr(follower, "capture_path_for", None)
        logged = native_capture_path(path_for(task_id), task_id) if callable(path_for) else None
        return logged or native_capture_path(getattr(follower, "last_kept_path", None), task_id)

    def save_state():
        result = getattr(follower, "last_round_result", None)
        cancelled = bool(result and result[0] == task_id and
                         str(result[1]).strip().casefold() == "cancelled")
        saved = bool(result and result[0] == task_id and result[1] and not cancelled)
        busy = (getattr(follower, "current_recording", None) == task_id or
                getattr(follower, "last_armed", None) == task_id)
        return saved, busy, cancelled

    def pending_reason(saved, busy, cancelled, problems):
        if cancelled:
            return "Odx đã huỷ round; không xác nhận bản quay hoàn tất"
        if not saved or busy:
            return "chưa nhận xác nhận Odx lưu xong đúng task"
        return "file chưa sẵn sàng: " + "; ".join(problems)

    while time.monotonic() < deadline:
        if not active():
            return CaptureAuditResult(False, target, cancelled=True)
        follower.check_new_lines()
        # The recorder can use an output root different from its install. Keep
        # the path from this task's own log, even after a later task's kept line.
        logged = logged_target()
        if logged is not None and logged != target:
            target = logged
            note(f"[AUDIT] Đường dẫn lưu [{task_id}] từ log Odx: {target}")
        saved, busy, round_cancelled = save_state()
        snapshot, problems = _capture_snapshot(target)
        identity = (os.path.normcase(os.path.abspath(target)), snapshot)
        now = time.monotonic()
        if round_cancelled:
            reason = pending_reason(saved, busy, round_cancelled, problems)
            break
        if not saved or busy or problems:
            previous, stable_since = None, None
            audit_deadline, attempts, retry_at = None, 0, 0
            reason = pending_reason(saved, busy, round_cancelled, problems)
        elif identity != previous:
            previous, stable_since = identity, now
            audit_deadline, attempts, retry_at = None, 0, 0
            reason = "đang chờ toàn bộ file ngừng thay đổi"
        elif audit_deadline is not None and now >= audit_deadline:
            audit_exhausted = True
            break
        elif now - stable_since >= settle_seconds and now >= retry_at:
            if not active():
                return CaptureAuditResult(False, target, cancelled=True)
            if audit_deadline is None:
                audit_deadline = min(deadline, time.monotonic() + max(0, audit_seconds))
            remaining = audit_deadline - time.monotonic()
            if remaining <= 0:
                audit_exhausted = True
                break
            attempts += 1
            details = []

            def audit_message(line):
                if any(tag in line for tag in ("[FAIL]", "[ERROR]")) and len(details) < 3:
                    details.append(line.strip())
                note(line)

            note(f"[AUDIT] Kiểm định [{task_id}], lần {attempts}: {target}")
            try:
                passed = validate_and_inspect_capture(
                    target, is_room_mode=True, odx_root=odx_root, on_message=audit_message,
                    native_timeout=remaining)
            except Exception as exc:
                passed = False
                details.append(str(exc))
            if not active():
                return CaptureAuditResult(False, target, cancelled=True)
            follower.check_new_lines()
            logged = logged_target()
            if logged is not None and logged != target:
                target = logged
                previous, stable_since = None, None
                audit_deadline, attempts, retry_at = None, 0, 0
                reason = "Odx cập nhật đường dẫn lưu; chờ dữ liệu ổn định tại thư mục mới"
                note(f"[WAIT] [{task_id}] {reason}: {target}")
                continue
            saved, busy, round_cancelled = save_state()
            after, after_problems = _capture_snapshot(target)
            if round_cancelled:
                reason = pending_reason(saved, busy, round_cancelled, after_problems)
                break
            if not saved or busy:
                previous, stable_since = None, None
                audit_deadline, attempts, retry_at = None, 0, 0
                reason = pending_reason(saved, busy, round_cancelled, after_problems)
            elif after != snapshot or after_problems:
                previous, stable_since = None, None
                audit_deadline, attempts, retry_at = None, 0, 0
                reason = "file tiếp tục thay đổi trong lúc kiểm định; chờ ghi xong rồi kiểm tra lại"
            elif passed:
                return CaptureAuditResult(True, target, duration_seconds=capture_duration_seconds(target))
            else:
                reason = "; ".join(details) or "kiểm định chưa đạt; xem chi tiết AUDIT phía trên"
            retry_at = time.monotonic() + min(10, retry_seconds * attempts)
            note(f"[WAIT] [{task_id}] {reason}. Sẽ tự kiểm tra lại trong thời gian chờ.")
        if now - last_notice >= 5:
            note(f"[WAIT] Chờ dữ liệu [{task_id}]: {reason}. Thư mục: {target}")
            last_notice = now
        time.sleep(min(0.2, max(0, deadline - time.monotonic())))
    if not active():
        return CaptureAuditResult(False, target, cancelled=True)
    limit = (f"Hết {audit_seconds:g}s kiểm định dữ liệu ổn định" if audit_exhausted
             else f"Hết {timeout:g}s chờ lưu/kiểm định")
    error = f"{limit}: {reason}. Thư mục: {target}"
    note(f"[FAIL] [{task_id}] {error}")
    return CaptureAuditResult(False, target, error)


def heal_camera_nulls_if_needed(target_path):
    """Explicit CSV-only repair with a backup and atomic write; never invent zeros.

    An entirely missing column, nonfinite value, malformed CSV, or existing backup
    aborts the repair. Audits never call this function. Binary data is untouched.
    """
    path = Path(target_path) / "frames.csv"
    temporary = None
    try:
        original = path.read_bytes()
        reader = csv.DictReader(io.StringIO(original.decode("utf-8-sig"), newline=""), strict=True)
        fields = reader.fieldnames
        if not fields or len(fields) != len(set(fields)):
            return False
        columns = [name for name in fields if name.startswith(("camera_c2w_matrix_", "C2W_"))]
        if not columns:
            return False
        rows = list(reader)
        if not rows or any(None in row or any(value is None for value in row.values()) for row in rows):
            return False
        changed = False
        for column in columns:
            known = []
            for index, row in enumerate(rows):
                value = row[column].strip()
                if value.lower() in {"", "null"}:
                    changed = True
                elif not math.isfinite(float(value)):
                    return False
                else:
                    known.append(index)
            if not known:
                return False
            previous = rows[known[0]][column]
            for row in rows:
                if row[column].strip().lower() in {"", "null"}:
                    row[column] = previous
                else:
                    previous = row[column]
        if not changed or path.read_bytes() != original:
            return False
        backup = path.with_name(path.name + ".before-heal.bak")
        with open(backup, "xb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=path.parent,
                                         prefix=".frames-heal-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        if path.read_bytes() != original:
            return False
        os.replace(temporary, path)
        temporary = None
        print(f"[REPAIR] frames.csv repaired; original: {backup}. frames_bin.bin was not changed.")
        return True
    except (OSError, UnicodeError, csv.Error, ValueError, TypeError):
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass
