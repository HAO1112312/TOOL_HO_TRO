"""
ODX CAPTURE AUTO-PILOT SUITE - MODERN UNIFIED DESKTOP GUI (v3.0)
- Giao diện UX/UI hiện đại, nhỏ gọn, trực quan, dễ thao tác.
- Tích hợp đầy đủ 100% chức năng của cả 2 chế độ MÁY CHỦ (HOST) và MÁY CON (PLAYER).
- Kết nối chặt chẽ với Backend Engine: Quản lý tiến trình, Windows Job Object, NTP, Roster, Auto-Heal & Validate.
- Hỗ trợ phím nóng toàn cục trong game F10 / F11 / F8 không cần Alt-Tab.
- Tích hợp OSD HUD tàng hình trước video.
"""

import sys
import os
import time
import json
import subprocess
import random
import re
import threading
import queue
import tempfile
import ctypes
from ctypes import wintypes
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog

# Import Backend Engine
import odx_backend as be
import odx_games as games
from odx_overlay import OdxOverlay
from odx_sync import HostSettingsServer, PlayerSettingsClient
from odx_window import WindowPreferences
from odx_hotkeys import replace_keyboard_hook, route_physical_hotkey
from odx_timing import format_elapsed, format_recording_clock

try:
    from odx_logger import log_event, export_debug_logs
except Exception:
    def log_event(*args, **kwargs): pass
    def export_debug_logs(*args, **kwargs): return ""

try:
    from odx_updater import check_for_updates_async, download_and_apply_update, get_current_version_info
except Exception:
    def check_for_updates_async(*args, **kwargs): pass
    def download_and_apply_update(*args, **kwargs): return False, ""
    def get_current_version_info(): return {"version": "3.1.0"}

# Win32 Constants
user32 = ctypes.windll.user32

class ModernTheme:
    BG_DARK = "#070B12"
    BG_HEADER = "#0C121E"
    BG_CARD = "#111827"
    BG_CARD_ALT = "#0D1422"
    BG_CARD_LIGHT = "#172033"
    BG_CARD_HOVER = "#212E47"
    CLOCK_BG = "#060A11"
    BORDER = "#1F2D42"
    BORDER_LIGHT = "#2E405C"
    TEXT_MAIN = "#F8FAFC"
    TEXT_SOFT = "#CBD5E1"
    TEXT_MUTED = "#7E90AC"
    ACCENT_GREEN = "#10B981"
    ACCENT_GREEN_HOVER = "#059669"
    ACCENT_GREEN_DIM = "#064E3B"
    ACCENT_BLUE = "#3B82F6"
    ACCENT_BLUE_HOVER = "#2563EB"
    ACCENT_BLUE_DIM = "#172554"
    ACCENT_CYAN = "#22D3EE"
    ACCENT_VIOLET = "#8B5CF6"
    ACCENT_RED = "#EF4444"
    ACCENT_RED_HOVER = "#DC2626"
    ACCENT_RED_DIM = "#450A0A"
    ACCENT_AMBER = "#F59E0B"
    ACCENT_AMBER_HOVER = "#D97706"
    ACCENT_AMBER_DIM = "#451A03"
    CONSOLE_BG = "#05080F"

class OdxAutoPilotGUI:
    def __init__(self, root, initial_mode=None):
        self.root = root
        self.app_version = get_current_version_info().get("version", "3.1.3")
        self.root.title(f"ODX CAPTURE AUTO-PILOT STUDIO v{self.app_version}")
        self.root.geometry("1040x840")
        self.root.configure(bg=ModernTheme.BG_DARK)

        # State Variables
        self.current_mode = "HOST" if initial_mode == "host" else ("PLAYER" if initial_mode == "player" else "HOST")
        self.view_mode = self.current_mode
        self.is_recording = False
        self.is_counting_down = False
        self.rec_start_time = 0
        self._scheduled_start_at = None
        self._scheduled_start_task = ""
        self._stop_elapsed = None
        self._prepared_host_stop = None
        self._prepared_host_stop_key = None
        self._prepared_host_stop_attempted = False
        self.target_duration = 240
        self.active_task_id = ""
        self.room_code = ""
        self.fix_counter = 0
        self.abort_state = None
        self.pending_fix_task = ""
        self.pending_next_task = ""
        self.original_task_before_abort = ""
        self.is_in_cooldown = False
        self.is_validating = False
        self.ignore_f10_until = 0
        self.last_start_trigger_time = 0
        self.last_stop_trigger_time = 0
        self.announced_all_ok = set()
        self.log_queue = queue.Queue()
        self.is_running = True
        self.odx_opened = False
        self.is_host_opening = False
        self._host_launch_generation = 0
        self._host_room_cancel_event = None
        self._host_process = None
        self.is_stopping = False
        self.is_updating = False
        self.is_player_recording = False
        self.p_counting_down = False
        self.task_id_override = None
        self._transition_token = 0
        self._player_connection_generation = 0
        self.player_connection_active = False
        self.is_connecting = False
        self._connection_operation_token = 0
        self._connection_cancel_event = None
        self._ready_inflight = False
        self._ready_operation_token = 0
        self._ready_cancel_event = None
        self._player_round_token = 0
        self._player_validation_token = None
        self._player_validation_failed = False
        self._player_failed_audit = None
        self._player_ready_after_round = None
        self._player_ready_confirmed_round = None
        self.ui_queue = queue.Queue()
        self._ui_thread_id = threading.get_ident()
        self.hotkeys_ready = False
        self._keyboard_hook = None
        self._hook_thread_id = None
        self._hotkey_precedence_required = True
        self._hotkey_owner_identity = None
        self._hotkey_refresh_target = None
        self._hotkey_refresh_generation = 0
        self._hotkey_refresh_retry_at = 0
        self._hotkey_last_verified_at = 0.0
        self._debounce_task_after = None
        self._debounce_full_task_after = None
        self._debounce_player_after = None
        self._closing = False
        self._action_lock = threading.RLock()
        self._start_command_sent = False
        self._stop_confirmation_failed = False
        self.capture_state_unknown = False
        self._pending_stop_action = None
        self._pending_stop_task = ""
        self._completed_validation_tokens = set()
        self._sync_required = True
        self._sync_server = None
        self._sync_client = None
        self._sync_key = None
        self._sync_polling = False
        self._shared_settings = {}
        self._shared_targets = {}
        self._shared_audit_rounds = {}
        self._round_audit_task = None
        self._round_audit_nonce = None
        self._round_audit_players = {}
        self._player_report_inflight = None
        self._action_prompt_plans = {}
        self._action_prompt_seen = {}
        self._game_configuring = False
        self._game_config_cancel = None
        self._game_config_generation = 0
        self._room_game_selection = None
        self._round_start_epoch = None
        self._pending_sync_start_task = None
        self._sync_start_after = None
        self._sync_start_task = None
        self._sync_start_nonce = None
        self._room_test_mode = None
        self._round_test_mode = False

        # Backend Components
        self.overlay = OdxOverlay(self.root)
        self.follower = be.LiveLogFollower()
        self.tracker = None
        self.player_proc = None
        self._player_odx_exit = None

        # Load Saved Config & Progress
        self.cfg_file = os.path.join(be.TOOL_DIR, "autopilot_config.json")
        self.prog_file = os.path.join(be.TOOL_DIR, "autopilot_progress.json")
        self.config = self.load_config()
        if initial_mode is None:
            saved_role = str(self.config.get("role", "host")).strip().lower()
            self.current_mode = "PLAYER" if saved_role == "player" else "HOST"
            self.view_mode = self.current_mode
        self.task_id_override = self.config.get("task_id_override") or None
        self.progress = self.load_progress()

        self.batch_list = list(self.config.get("batches", ["AMRF-518-", "AMRF-156-", "batch1-ASRM", "batch2-ASRM", "asm-s221-"]))
        self.current_batch = self.config.get("current_batch", self.batch_list[0] if self.batch_list else "AMRF-518-")
        self.sub_task = str(self.config.get("sub_task", "S01"))

        # Build UI
        self.create_widgets()
        self.restore_progress_task()
        self.window_preferences = WindowPreferences(self.root, os.path.join(be.TOOL_DIR, "autopilot_ui.json"))
        self.window_preferences.restore()

        # Start Background Listeners & Timers
        self.start_hotkey_listener()
        self.start_system_health_checks()
        self.poll_log_queue()
        self.update_live_timer()
        self.root.after(200, self.sync_settings_tick)

        # Check for online updates in background (silent if no update)
        self.root.after(3500, lambda: self.run_check_update(silent_if_no_update=True))
        self.root.after(500, self.show_update_status)

        # Protocol cleanup on close [X]
        self.root.protocol("WM_DELETE_WINDOW", self.on_close_window)

    def load_config(self):
        default_batches = ["AMRF-518-", "AMRF-156-", "batch1-ASRM", "batch2-ASRM", "asm-s221-"]
        default_cfg = {
            "player_id": "hao",
            "player_name": "Hao",
            "host_id": "puer",
            "host_name": "Puer",
            "batches": default_batches,
            "current_batch": "AMRF-518-",
            "sub_task": "S01",
            "start_num": 1,
            "total_tasks": 15,
            "auto_increment": True,
            "test_mode": False,
            "action_prompt_enabled": True,
            "record_audio": True
        }
        if os.path.exists(self.cfg_file):
            try:
                with open(self.cfg_file, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                    if "batches" not in data:
                        old_p = data.get("prefix") or data.get("task_prefix")
                        if old_p and old_p not in default_batches:
                            default_batches.insert(0, old_p)
                        data["batches"] = default_batches
                    if "current_batch" not in data:
                        data["current_batch"] = data.get("prefix") or data.get("task_prefix") or default_batches[0]
                    if "sub_task" not in data:
                        s_idx = data.get("start_index") or data.get("start_num") or 1
                        digits = data.get("digits", 2)
                        data["sub_task"] = f"S{str(s_idx).zfill(digits)}"
                    if "auto_increment" not in data:
                        data["auto_increment"] = True
                    default_cfg.update(data)
            except Exception as exc:
                self.log(f"Không đọc được cấu hình; đang dùng mặc định: {exc}", "ERROR")
        return default_cfg

    def save_config(self):
        if self.operation_busy():
            return False
        temporary_path = None
        try:
            fd, temporary_path = tempfile.mkstemp(prefix=".autopilot-", suffix=".tmp", dir=be.TOOL_DIR)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary_path, self.cfg_file)
            return True
        except Exception as exc:
            self.log(f"Không lưu được cấu hình: {exc}", "ERROR")
            return False
        finally:
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass

    def save_current_task_config(self, event=None):
        if self.operation_busy():
            return
        self.config["batches"] = self.batch_list
        self.config["task_id_override"] = self.task_id_override
        if hasattr(self, "combo_batch"):
            self.config["current_batch"] = self.combo_batch.get().strip()
        if hasattr(self, "ent_subtask"):
            self.config["sub_task"] = self.ent_subtask.get().strip()
        if hasattr(self, "ent_start_num"):
            try:
                self.config["start_num"] = int(self.ent_start_num.get().strip())
            except Exception:
                pass
        if hasattr(self, "ent_total"):
            try:
                self.config["total_tasks"] = int(self.ent_total.get().strip())
            except Exception:
                pass
        if hasattr(self, "var_autoincrement"):
            self.config["auto_increment"] = self.var_autoincrement.get()
        self.save_config()
        self._refresh_batch_progress_ui()

    def load_progress(self):
        try:
            if not os.path.isfile(self.prog_file):
                return {"schema": 1, "batches": {}}
            with open(self.prog_file, "r", encoding="utf-8-sig") as stream:
                progress = json.load(stream)
            if not isinstance(progress.get("batches"), dict):
                raise ValueError("Nhật ký tiến độ không có danh sách batch hợp lệ")
            for state in progress["batches"].values():
                completed = state.get("completed", [])
                if not isinstance(completed, list) or any(not self.valid_task_id(task) for task in completed):
                    raise ValueError("Mã task trong nhật ký tiến độ không hợp lệ")
                state["completed"] = list(dict.fromkeys(re.sub(r"-fix\d+$", "", task) for task in completed))
            return progress
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            self.log(f"Không đọc được nhật ký tiến độ: {exc}", "ERROR")
            return {"schema": 1, "batches": {}}

    def batch_progress(self):
        batch = self.combo_batch.get().strip()
        return self.progress.get("batches", {}).get(batch, {})

    def configured_task_total(self):
        try:
            total = int(self.ent_total.get().strip())
            return total if total > 0 else None
        except (TypeError, ValueError):
            return None

    def batch_complete(self):
        if self.capture_test_mode():
            return False
        total = self.configured_task_total()
        return total is not None and len(self.batch_progress().get("completed", [])) >= total

    def completion_text(self):
        return f"BATCH HOÀN TẤT {len(self.batch_progress().get('completed', []))}/{self.configured_task_total()} TASK. Tăng Tổng hoặc chọn batch khác để tiếp tục."

    def record_task_completion(self, task_id):
        """Commit the completion and resumable next ID before updating the UI/config."""
        base = re.sub(r"-fix\d+$", "", task_id)
        batch = self.combo_batch.get().strip()
        progress = json.loads(json.dumps(self.progress))
        state = progress.setdefault("batches", {}).setdefault(batch, {"completed": []})
        if base in state["completed"]:
            return "duplicate", state.get("next_task")
        match = re.search(r"(\d+)$", base)
        next_task = (base[:match.start(1)] + str(int(match.group(1)) + 1).zfill(len(match.group(1)))
                     if match else base + "-next")
        state["completed"].append(base)
        state["last_completed"] = base
        state["suggested_next_task"] = next_task
        state["next_task"] = next_task if self.var_autoincrement.get() else None
        temporary = None
        try:
            fd, temporary = tempfile.mkstemp(prefix=".progress-", suffix=".tmp", dir=be.TOOL_DIR)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(progress, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.prog_file)
            self.progress = progress
            return "saved", state["next_task"]
        except OSError as exc:
            self.log(f"Không lưu được tiến độ; giữ nguyên task để tránh bỏ sót: {exc}", "ERROR")
            return "failed", None
        finally:
            if temporary and os.path.exists(temporary):
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def restore_progress_task(self):
        if self.capture_test_mode():
            return
        state = self.batch_progress()
        if re.sub(r"-fix\d+$", "", self.active_task_id) in state.get("completed", []):
            next_task = state.get("next_task")
            if next_task and self.valid_task_id(next_task) and self.var_autoincrement.get():
                self.select_task_id(next_task)
                self.log(f"Khôi phục tiến độ đã lưu. Task tiếp: [{next_task}].", "PROGRESS")
            else:
                self.log(f"Task hiện tại đã hoàn tất. Task đề xuất: [{state.get('suggested_next_task', '')}].", "PROGRESS")
        if self.batch_complete():
            self.lbl_host_status.config(text=self.completion_text(), fg=ModernTheme.ACCENT_GREEN)
        self._refresh_batch_progress_ui()

    # ==================================================================
    # UI THEME HELPERS & NATIVE DARK CHROME
    # ==================================================================
    def _apply_app_icon(self):
        """Render a crisp 32x32 Studio recording icon without external image files."""
        try:
            size = 32
            img = tk.PhotoImage(width=size, height=size)
            cx = cy = (size - 1) / 2.0
            rows = []
            for y in range(size):
                row = []
                for x in range(size):
                    dx, dy = x - cx, y - cy
                    r2 = dx * dx + dy * dy
                    if r2 <= 20.0:
                        row.append("#22D3EE")
                    elif r2 <= 52.0:
                        row.append("#060A11")
                    elif r2 <= 105.0:
                        row.append("#10B981")
                    elif r2 <= 165.0:
                        row.append("#0C121E")
                    elif r2 <= 215.0:
                        row.append("#1F2D42")
                    else:
                        row.append("#070B12")
                rows.append("{" + " ".join(row) + "}")
            img.put(" ".join(rows))
            self._app_icon = img
            self.root.iconphoto(True, img)
        except Exception:
            pass

    def _apply_native_dark_titlebar(self, event=None):
        """Enable native Windows 10/11 dark title bar & matching caption color."""
        if sys.platform != "win32":
            return
        try:
            wid = self.root.winfo_id()
            if not isinstance(wid, int) or wid <= 0:
                return
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            u32.GetParent.argtypes = [wintypes.HWND]
            u32.GetParent.restype = wintypes.HWND
            hwnd = u32.GetParent(wid) or wid
            dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
            dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
            dwm.DwmSetWindowAttribute.restype = ctypes.c_long
            dark = ctypes.c_int(1)
            for attr in (20, 19):
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), ctypes.sizeof(dark))
            # Windows 11 custom caption (#0C121E), border (#1F2D42), text (#F8FAFC) in BGR COLORREF
            for attr, bgr in ((35, 0x001E120C), (34, 0x00422D1F), (36, 0x00FCFAF8)):
                color = ctypes.c_uint32(bgr)
                dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(color), ctypes.sizeof(color))
        except Exception:
            pass

    def _configure_ttk_theme(self):
        try:
            style = ttk.Style(self.root)
            if "clam" in style.theme_names():
                style.theme_use("clam")
            style.configure(
                "Studio.TCombobox",
                fieldbackground=ModernTheme.BG_CARD_LIGHT,
                background=ModernTheme.BORDER,
                foreground=ModernTheme.TEXT_MAIN,
                arrowcolor=ModernTheme.TEXT_SOFT,
                bordercolor=ModernTheme.BORDER_LIGHT,
                lightcolor=ModernTheme.BG_CARD_LIGHT,
                darkcolor=ModernTheme.BG_CARD_LIGHT,
                insertcolor=ModernTheme.ACCENT_CYAN,
                padding=(6, 3),
            )
            style.map(
                "Studio.TCombobox",
                fieldbackground=[("readonly", ModernTheme.BG_CARD_LIGHT), ("disabled", ModernTheme.BG_CARD_ALT)],
                foreground=[("readonly", ModernTheme.TEXT_MAIN), ("disabled", ModernTheme.TEXT_MUTED)],
                background=[("active", ModernTheme.BG_CARD_HOVER), ("pressed", ModernTheme.BORDER_LIGHT)],
                arrowcolor=[("active", ModernTheme.ACCENT_CYAN), ("disabled", ModernTheme.TEXT_MUTED)],
                bordercolor=[("focus", ModernTheme.ACCENT_CYAN)],
            )
            style.configure(
                "Studio.Vertical.TScrollbar",
                troughcolor=ModernTheme.CONSOLE_BG,
                background=ModernTheme.BORDER,
                bordercolor=ModernTheme.CONSOLE_BG,
                arrowcolor=ModernTheme.TEXT_MUTED,
                lightcolor=ModernTheme.BORDER,
                darkcolor=ModernTheme.BORDER,
                gripcount=0,
                width=10,
            )
            style.map(
                "Studio.Vertical.TScrollbar",
                background=[("active", ModernTheme.BORDER_LIGHT), ("pressed", ModernTheme.ACCENT_BLUE)],
            )
            style.configure(
                "Batch.Horizontal.TProgressbar",
                troughcolor=ModernTheme.CLOCK_BG,
                background=ModernTheme.ACCENT_VIOLET,
                bordercolor=ModernTheme.BORDER,
                lightcolor=ModernTheme.ACCENT_VIOLET,
                darkcolor=ModernTheme.ACCENT_VIOLET,
                thickness=6,
            )
            style.configure(
                "Round.Horizontal.TProgressbar",
                troughcolor=ModernTheme.CLOCK_BG,
                background=ModernTheme.ACCENT_GREEN,
                bordercolor=ModernTheme.BORDER,
                lightcolor=ModernTheme.ACCENT_GREEN,
                darkcolor=ModernTheme.ACCENT_GREEN,
                thickness=5,
            )
            style.configure(
                "RoundWarn.Horizontal.TProgressbar",
                troughcolor=ModernTheme.CLOCK_BG,
                background=ModernTheme.ACCENT_AMBER,
                bordercolor=ModernTheme.BORDER,
                lightcolor=ModernTheme.ACCENT_AMBER,
                darkcolor=ModernTheme.ACCENT_AMBER,
                thickness=5,
            )
            self.root.option_add("*TCombobox*Listbox.background", ModernTheme.BG_CARD)
            self.root.option_add("*TCombobox*Listbox.foreground", ModernTheme.TEXT_MAIN)
            self.root.option_add("*TCombobox*Listbox.selectBackground", ModernTheme.ACCENT_BLUE)
            self.root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
            self.root.option_add("*TCombobox*Listbox.font", ("Consolas", 10))
        except Exception:
            pass

    def _make_card(self, parent, accent_color=None, bg=None):
        card_bg = bg or ModernTheme.BG_CARD
        card = tk.Frame(
            parent, bg=card_bg,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            highlightcolor=ModernTheme.BORDER_LIGHT,
        )
        if accent_color:
            strip = tk.Frame(card, bg=accent_color, height=2)
            strip.pack(fill="x", side="top")
        return card

    def _style_entry(self, entry, *, bg=None, fg=None, focus_color=None):
        base_bg = bg or ModernTheme.BG_CARD_LIGHT
        base_fg = fg or ModernTheme.TEXT_MAIN
        accent = focus_color or ModernTheme.ACCENT_CYAN
        entry.configure(
            bg=base_bg, fg=base_fg, relief="flat",
            insertbackground=ModernTheme.ACCENT_CYAN,
            selectbackground=ModernTheme.ACCENT_BLUE,
            selectforeground="#FFFFFF",
            disabledbackground=ModernTheme.BG_CARD_ALT,
            disabledforeground=ModernTheme.TEXT_MUTED,
            highlightthickness=1,
            highlightbackground=ModernTheme.BORDER_LIGHT,
            highlightcolor=accent,
            bd=3,
        )
        return entry

    def _bind_hover(self, btn, hover_bg):
        def _enter(_event):
            try:
                if str(btn.cget("state")) != "disabled":
                    btn._hover_orig_bg = btn.cget("bg")
                    btn.configure(bg=hover_bg)
            except Exception:
                pass
        def _leave(_event):
            try:
                orig = getattr(btn, "_hover_orig_bg", None)
                if orig and str(btn.cget("state")) != "disabled":
                    btn.configure(bg=orig)
            except Exception:
                pass
        btn.bind("<Enter>", _enter, add="+")
        btn.bind("<Leave>", _leave, add="+")

    def _configure_log_tags(self):
        if not hasattr(self, "txt_log") or not hasattr(self.txt_log, "tag_configure"):
            return
        tags = {
            "ts": ("#64748B", None),
            "SUCCESS": ("#34D399", "bold"),
            "READY": ("#34D399", "bold"),
            "AUTO": ("#6EE7B7", None),
            "RECORD": ("#22D3EE", "bold"),
            "HUD": ("#38BDF8", "bold"),
            "HOST": ("#60A5FA", "bold"),
            "PLAYER": ("#60A5FA", "bold"),
            "MODE": ("#818CF8", "bold"),
            "TASK": ("#A78BFA", "bold"),
            "FIX": ("#C084FC", "bold"),
            "PROGRESS": ("#34D399", "bold"),
            "NTP": ("#2DD4BF", None),
            "SYSTEM": ("#94A3B8", None),
            "CONFIG": ("#93C5FD", None),
            "CONNECT": ("#38BDF8", None),
            "GAME": ("#60A5FA", None),
            "WARN": ("#FBBF24", "bold"),
            "WAIT": ("#F59E0B", None),
            "CANCEL": ("#FBBF24", "bold"),
            "ERROR": ("#F87171", "bold"),
            "body": ("#E2E8F0", None),
        }
        try:
            for name, (color, weight) in tags.items():
                if weight == "bold":
                    self.txt_log.tag_configure(name, foreground=color, font=("Consolas", 9, "bold"))
                else:
                    self.txt_log.tag_configure(name, foreground=color)
        except Exception:
            pass

    def _insert_colored_log(self, line):
        match = re.match(r"^(\[\d{2}:\d{2}:\d{2}\])(\[([A-Z0-9_]+)\])(\s*.*)$", line)
        if match and hasattr(self.txt_log, "tag_configure"):
            try:
                ts_part, tag_part, tag_name, body_part = match.groups()
                self.txt_log.insert("end", ts_part, "ts")
                self.txt_log.insert("end", tag_part, tag_name if tag_name in {
                    "SUCCESS", "READY", "AUTO", "RECORD", "HUD", "HOST", "PLAYER", "MODE",
                    "TASK", "FIX", "PROGRESS", "NTP", "SYSTEM", "CONFIG", "CONNECT",
                    "GAME", "WARN", "WAIT", "CANCEL", "ERROR"
                } else "body")
                body_tag = "ERROR" if tag_name == "ERROR" else ("WARN" if tag_name == "WARN" else "body")
                self.txt_log.insert("end", body_part + "\n", body_tag)
                return
            except Exception:
                pass
        self.txt_log.insert("end", line + "\n")

    def _refresh_batch_progress_ui(self):
        try:
            completed = len(self.batch_progress().get("completed", []))
            total = self.configured_task_total() or 15
            pct = min(100.0, (completed / max(1, total)) * 100.0)
            lbl = getattr(self, "lbl_batch_progress", None)
            if lbl is not None:
                done = completed >= total
                lbl.config(
                    text=f"Tiến độ: {completed}/{total}",
                    fg=ModernTheme.ACCENT_GREEN if done else ModernTheme.TEXT_SOFT,
                )
            bar = getattr(self, "progress_batch", None)
            if bar is not None:
                bar["value"] = pct
        except Exception:
            pass

    def _set_round_progress(self, pct, *, is_player=False, warn=False):
        bar = getattr(self, "progress_p_round" if is_player else "progress_round", None)
        if bar is None:
            return
        try:
            bar["value"] = max(0.0, min(100.0, float(pct)))
            bar.configure(style="RoundWarn.Horizontal.TProgressbar" if warn else "Round.Horizontal.TProgressbar")
        except Exception:
            pass

    # ==================================================================
    # UI CONSTRUCTION
    # ==================================================================
    def create_widgets(self):
        self._apply_app_icon()
        self._configure_ttk_theme()
        self.root.bind("<Map>", self._apply_native_dark_titlebar, add="+")
        self.root.after(10, self._apply_native_dark_titlebar)

        # 1. Elevated Studio Header Bar
        header = tk.Frame(
            self.root, bg=ModernTheme.BG_HEADER,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
        )
        header.pack(fill="x", padx=10, pady=(8, 4))

        h_left = tk.Frame(header, bg=ModernTheme.BG_HEADER)
        h_left.pack(side="left", padx=14, pady=8)

        title_row = tk.Frame(h_left, bg=ModernTheme.BG_HEADER)
        title_row.pack(anchor="w")
        tk.Label(
            title_row, text="●", font=("Segoe UI", 11, "bold"),
            fg=ModernTheme.ACCENT_GREEN, bg=ModernTheme.BG_HEADER,
        ).pack(side="left", padx=(0, 6))
        tk.Label(
            title_row, text="ODX AUTO-PILOT",
            font=("Segoe UI", 13, "bold"), fg=ModernTheme.TEXT_MAIN, bg=ModernTheme.BG_HEADER,
        ).pack(side="left")
        tk.Label(
            title_row, text=f"STUDIO v{self.app_version}",
            font=("Consolas", 8, "bold"), fg=ModernTheme.ACCENT_CYAN, bg="#0E2238",
            padx=7, pady=1, highlightthickness=1, highlightbackground="#1E3A5F",
        ).pack(side="left", padx=(8, 0))

        tk.Label(
            h_left, text="Điều khiển quay đa máy · Đồng bộ QPC & Auto-Ready",
            font=("Segoe UI", 8), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_HEADER,
        ).pack(anchor="w", pady=(1, 0))

        # Health Telemetry Pills (Admin, NTP, Game, Odx)
        h_right = tk.Frame(header, bg=ModernTheme.BG_HEADER)
        h_right.pack(side="right", padx=14, pady=8)

        pill_opts = dict(
            font=("Segoe UI", 8, "bold"), fg=ModernTheme.TEXT_SOFT, bg=ModernTheme.BG_CARD_LIGHT,
            padx=9, pady=3, highlightthickness=1, highlightbackground=ModernTheme.BORDER_LIGHT,
        )
        self.badge_admin = tk.Label(h_right, text="Admin: [..]", **pill_opts)
        self.badge_admin.pack(side="left", padx=3)

        self.badge_ntp = tk.Label(h_right, text="NTP: [..]", **pill_opts)
        self.badge_ntp.pack(side="left", padx=3)

        self.badge_game = tk.Label(h_right, text="Game: [..]", **pill_opts)
        self.badge_game.pack(side="left", padx=3)

        self.badge_odx = tk.Label(h_right, text="Odx: [..]", **pill_opts)
        self.badge_odx.pack(side="left", padx=3)

        # 2. Segmented Mode Bar + Hotkey Chips
        nav_bar = tk.Frame(self.root, bg=ModernTheme.BG_DARK)
        nav_bar.pack(fill="x", padx=10, pady=(2, 4))

        seg_box = tk.Frame(
            nav_bar, bg=ModernTheme.BG_HEADER,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER, padx=3, pady=3,
        )
        seg_box.pack(side="left")

        self.btn_nav_host = tk.Button(
            seg_box, text="👑 MÁY CHỦ (HOST)", font=("Segoe UI", 9, "bold"),
            relief="flat", cursor="hand2", padx=16, pady=5, bd=0,
            activebackground=ModernTheme.ACCENT_GREEN_HOVER, activeforeground="#FFFFFF",
            command=lambda: self.switch_mode("HOST"),
        )
        self.btn_nav_host.pack(side="left", padx=(0, 3))

        self.btn_nav_player = tk.Button(
            seg_box, text="🎮 MÁY CON (PLAYER)", font=("Segoe UI", 9, "bold"),
            relief="flat", cursor="hand2", padx=16, pady=5, bd=0,
            activebackground=ModernTheme.ACCENT_GREEN_HOVER, activeforeground="#FFFFFF",
            command=lambda: self.switch_mode("PLAYER"),
        )
        self.btn_nav_player.pack(side="left")

        # Keep btn_nav_audit off the main bar; automatic check-pass is disabled.
        self.btn_nav_audit = tk.Button(
            nav_bar, text="🔍 KIỂM ĐỊNH CAPTURE", font=("Segoe UI", 9, "bold"),
            relief="flat", cursor="hand2", padx=14, pady=5,
            command=lambda: self.switch_mode("AUDIT"),
        )

        hotkey_bar = tk.Frame(nav_bar, bg=ModernTheme.BG_DARK)
        hotkey_bar.pack(side="right", pady=2)
        for key_txt, desc_txt in (("F10", "Quay / Dừng"), ("F11", "-fix"), ("F9", "Task gốc")):
            tk.Label(
                hotkey_bar, text=key_txt, font=("Consolas", 8, "bold"),
                fg=ModernTheme.ACCENT_CYAN, bg=ModernTheme.BG_CARD_LIGHT,
                padx=5, pady=1, highlightthickness=1, highlightbackground=ModernTheme.BORDER_LIGHT,
            ).pack(side="left", padx=(6, 3))
            tk.Label(
                hotkey_bar, text=desc_txt, font=("Segoe UI", 8),
                fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_DARK,
            ).pack(side="left")

        # 3. Bottom Studio Utility Bar (Packed to BOTTOM first to guarantee 100% visibility)
        bottom_bar = tk.Frame(
            self.root, bg=ModernTheme.BG_HEADER,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
        )
        bottom_bar.pack(side="bottom", fill="x", padx=10, pady=(2, 8))

        b_inner = tk.Frame(bottom_bar, bg=ModernTheme.BG_HEADER)
        b_inner.pack(fill="x", padx=8, pady=5)

        btn_clean = tk.Button(
            b_inner, text="↻ Làm mới kết nối", font=("Segoe UI", 9, "bold"),
            bg=ModernTheme.BG_CARD_LIGHT, fg=ModernTheme.TEXT_MAIN,
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=11, pady=4,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER_LIGHT,
            command=self.run_clean_all,
        )
        btn_clean.pack(side="left", padx=(0, 5))
        self._bind_hover(btn_clean, ModernTheme.BG_CARD_HOVER)

        btn_sync = tk.Button(
            b_inner, text="🔄 Đồng bộ NTP", font=("Segoe UI", 9),
            bg=ModernTheme.BG_CARD, fg=ModernTheme.TEXT_SOFT,
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=9, pady=4,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            command=self.run_sync_ntp,
        )
        btn_sync.pack(side="left", padx=3)
        self._bind_hover(btn_sync, ModernTheme.BG_CARD_HOVER)

        btn_open_captures = tk.Button(
            b_inner, text="📁 Mở Captures", font=("Segoe UI", 9),
            bg=ModernTheme.BG_CARD, fg=ModernTheme.TEXT_SOFT,
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=9, pady=4,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            command=self.open_captures_folder,
        )
        btn_open_captures.pack(side="left", padx=3)
        self._bind_hover(btn_open_captures, ModernTheme.BG_CARD_HOVER)

        btn_export_logs = tk.Button(
            b_inner, text="📦 Xuất Log Debug", font=("Segoe UI", 9),
            bg=ModernTheme.BG_CARD, fg="#38BDF8",
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground="#7DD3FC",
            relief="flat", cursor="hand2", padx=9, pady=4,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            command=self.run_export_logs,
        )
        btn_export_logs.pack(side="left", padx=3)
        self._bind_hover(btn_export_logs, ModernTheme.BG_CARD_HOVER)

        btn_update = tk.Button(
            b_inner, text="🚀 Cập Nhật Online", font=("Segoe UI", 9, "bold"),
            bg=ModernTheme.ACCENT_GREEN_DIM, fg="#6EE7B7",
            activebackground="#065F46", activeforeground="#A7F3D0",
            relief="flat", cursor="hand2", padx=12, pady=4,
            highlightthickness=1, highlightbackground="#047857",
            command=lambda: self.run_check_update(silent_if_no_update=False),
        )
        btn_update.pack(side="right", padx=2)
        self._bind_hover(btn_update, "#065F46")

        # 4. Syntax-Highlighted Real-Time Console Card
        log_card = self._make_card(self.root, accent_color=ModernTheme.ACCENT_CYAN)
        log_card.pack(side="bottom", fill="both", expand=True, padx=10, pady=4)

        log_header = tk.Frame(log_card, bg=ModernTheme.BG_CARD)
        log_header.pack(fill="x", padx=10, pady=(5, 3))
        tk.Label(
            log_header, text="●", font=("Segoe UI", 8, "bold"),
            fg=ModernTheme.ACCENT_CYAN, bg=ModernTheme.BG_CARD,
        ).pack(side="left", padx=(0, 5))
        tk.Label(
            log_header, text="NHẬT KÝ HOẠT ĐỘNG REAL-TIME",
            font=("Segoe UI", 8, "bold"), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD,
        ).pack(side="left")

        btn_clr_log = tk.Button(
            log_header, text="Xóa Log", font=("Segoe UI", 8),
            bg=ModernTheme.BG_CARD_LIGHT, fg=ModernTheme.TEXT_MUTED,
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground=ModernTheme.TEXT_MAIN,
            relief="flat", cursor="hand2", padx=8, pady=1,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            command=self.clear_log,
        )
        btn_clr_log.pack(side="right")
        self._bind_hover(btn_clr_log, ModernTheme.BG_CARD_HOVER)

        log_body = tk.Frame(
            log_card, bg=ModernTheme.CONSOLE_BG,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
        )
        log_body.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        log_scroll = ttk.Scrollbar(log_body, orient="vertical", style="Studio.Vertical.TScrollbar")
        log_scroll.pack(side="right", fill="y")

        self.txt_log = tk.Text(
            log_body, bg=ModernTheme.CONSOLE_BG, fg="#E2E8F0", font=("Consolas", 9),
            relief="flat", height=6, wrap="word", padx=10, pady=6,
            insertbackground=ModernTheme.ACCENT_CYAN,
            selectbackground=ModernTheme.ACCENT_BLUE, selectforeground="#FFFFFF",
            yscrollcommand=log_scroll.set,
        )
        self.txt_log.pack(side="left", fill="both", expand=True)
        log_scroll.config(command=self.txt_log.yview)
        self._configure_log_tags()

        # 5. Main Content Container (Contains active tab, fixed natural height)
        self.container = tk.Frame(self.root, bg=ModernTheme.BG_DARK)
        self.container.pack(side="top", fill="x", padx=10, pady=2)

        # Construct Tabs
        self.tab_host = tk.Frame(self.container, bg=ModernTheme.BG_DARK)
        self.tab_player = tk.Frame(self.container, bg=ModernTheme.BG_DARK)
        self.tab_audit = tk.Frame(self.container, bg=ModernTheme.BG_DARK)

        self.build_host_tab()
        self.build_player_tab()
        self.build_audit_tab()

        # Initial Mode Activation
        self.switch_mode(self.current_mode)

        # Reserve the control panel before giving the remaining height to logs.
        log_card.pack_forget()
        log_card.pack(side="bottom", fill="both", expand=True, padx=10, pady=4)

    # ------------------------------------------------------------------
    # TAB: HOST CONTROLS
    # ------------------------------------------------------------------
    def build_host_tab(self):
        # 1. Room & Squad Card (Blue accent)
        card_room = self._make_card(self.tab_host, accent_color=ModernTheme.ACCENT_BLUE)
        card_room.pack(fill="x", pady=(2, 4))

        r_top = tk.Frame(card_room, bg=ModernTheme.BG_CARD)
        r_top.pack(fill="x", padx=12, pady=(7, 6))

        tk.Label(
            r_top, text="MÃ PHÒNG", font=("Segoe UI", 8, "bold"),
            fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD,
        ).pack(side="left", padx=(0, 6))

        self.ent_host_room = tk.Entry(
            r_top, font=("Consolas", 13, "bold"), width=8, justify="center",
        )
        self._style_entry(self.ent_host_room, bg=ModernTheme.CLOCK_BG, fg=ModernTheme.ACCENT_GREEN)
        self.ent_host_room.insert(0, self.room_code if self.room_code else "")
        self.ent_host_room.pack(side="left", padx=(0, 6))
        self.ent_host_room.bind("<Return>", lambda e: self.host_apply_room_code())
        self.setup_entry_clipboard(self.ent_host_room, is_room_code=True)

        btn_apply_room = tk.Button(
            r_top, text="Áp dụng", font=("Segoe UI", 8, "bold"),
            bg=ModernTheme.ACCENT_GREEN_DIM, fg="#A7F3D0",
            activebackground="#065F46", activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=10, pady=4,
            highlightthickness=1, highlightbackground="#047857",
            command=self.host_apply_room_code,
        )
        btn_apply_room.pack(side="left", padx=2)
        self._bind_hover(btn_apply_room, "#065F46")

        btn_copy_room = tk.Button(
            r_top, text="📋 Copy Mã", font=("Segoe UI", 8, "bold"),
            bg=ModernTheme.BG_CARD_LIGHT, fg=ModernTheme.TEXT_SOFT,
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=9, pady=4,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER_LIGHT,
            command=self.copy_room_code,
        )
        btn_copy_room.pack(side="left", padx=4)
        self._bind_hover(btn_copy_room, ModernTheme.BG_CARD_HOVER)

        self.btn_open_odx = tk.Button(
            r_top, text="🖥 Mở Odx Capture (Tạo Room)", font=("Segoe UI", 9, "bold"),
            bg=ModernTheme.ACCENT_BLUE, fg="#FFFFFF",
            activebackground=ModernTheme.ACCENT_BLUE_HOVER, activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=14, pady=4,
            command=self.host_open_odx,
        )
        self.btn_open_odx.pack(side="right")
        self._bind_hover(self.btn_open_odx, ModernTheme.ACCENT_BLUE_HOVER)

        # Roster Slot Tiles (4 Individual Bordered Cards)
        self.roster_frame = tk.Frame(card_room, bg=ModernTheme.BG_CARD)
        self.roster_frame.pack(fill="x", padx=10, pady=(0, 8))

        self.slot_labels = []
        for i in range(4):
            lbl = tk.Label(
                self.roster_frame, text=f"Slot {i+1}: Đang chờ...",
                font=("Segoe UI", 9, "bold"), fg=ModernTheme.TEXT_MUTED,
                bg=ModernTheme.BG_CARD_ALT, padx=8, pady=5,
                highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            )
            lbl.pack(side="left", expand=True, fill="x", padx=3)
            self.slot_labels.append(lbl)

        # 2. Batch & Task Engine Card (Violet accent)
        card_task = self._make_card(self.tab_host, accent_color=ModernTheme.ACCENT_VIOLET)
        card_task.pack(fill="x", pady=4)

        # Row 1: Batch selector + live progress bar
        t_row1 = tk.Frame(card_task, bg=ModernTheme.BG_CARD)
        t_row1.pack(fill="x", padx=12, pady=(7, 4))

        tk.Label(
            t_row1, text="Tên Batch:", font=("Segoe UI", 9, "bold"),
            fg=ModernTheme.TEXT_SOFT, bg=ModernTheme.BG_CARD,
        ).pack(side="left")

        self.combo_batch = ttk.Combobox(
            t_row1, values=self.batch_list, font=("Consolas", 10), width=17,
            state="normal", style="Studio.TCombobox",
        )
        if self.current_batch in self.batch_list:
            self.combo_batch.set(self.current_batch)
        elif self.batch_list:
            self.combo_batch.set(self.batch_list[0])
        self.combo_batch.pack(side="left", padx=6)
        self.combo_batch.bind("<<ComboboxSelected>>", self.on_batch_selected)
        self.combo_batch.bind("<KeyRelease>", self._schedule_task_preview)
        self.combo_batch.bind("<FocusOut>", self.update_task_id_preview)

        btn_add_b = tk.Button(
            t_row1, text="＋ Thêm", font=("Segoe UI", 8, "bold"),
            bg=ModernTheme.ACCENT_GREEN_DIM, fg="#A7F3D0",
            activebackground="#065F46", activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=8, pady=3,
            highlightthickness=1, highlightbackground="#047857",
            command=self.add_batch_dialog,
        )
        btn_add_b.pack(side="left", padx=2)
        self._bind_hover(btn_add_b, "#065F46")

        btn_del_b = tk.Button(
            t_row1, text="✕ Xóa", font=("Segoe UI", 8),
            bg=ModernTheme.BG_CARD_LIGHT, fg=ModernTheme.TEXT_MUTED,
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground=ModernTheme.TEXT_MAIN,
            relief="flat", cursor="hand2", padx=8, pady=3,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            command=self.delete_current_batch,
        )
        btn_del_b.pack(side="left", padx=3)
        self._bind_hover(btn_del_b, ModernTheme.BG_CARD_HOVER)

        # Compact Batch Progress Meter
        self.lbl_batch_progress = tk.Label(
            t_row1, text="Tiến độ: 0/15", font=("Consolas", 9, "bold"),
            fg=ModernTheme.TEXT_SOFT, bg=ModernTheme.BG_CARD,
        )
        self.lbl_batch_progress.pack(side="left", padx=(12, 6))
        self.progress_batch = ttk.Progressbar(
            t_row1, orient="horizontal", length=88, mode="determinate",
            maximum=100, style="Batch.Horizontal.TProgressbar",
        )
        self.progress_batch.pack(side="left", padx=(0, 6))

        self.var_autoincrement = tk.BooleanVar(value=self.config.get("auto_increment", True))
        chk_auto = tk.Checkbutton(
            t_row1, text="Tự động tăng số", variable=self.var_autoincrement,
            font=("Segoe UI", 9), fg=ModernTheme.TEXT_SOFT, bg=ModernTheme.BG_CARD,
            selectcolor=ModernTheme.CLOCK_BG, activebackground=ModernTheme.BG_CARD,
            activeforeground=ModernTheme.TEXT_MAIN, cursor="hand2",
            command=self.save_current_task_config,
        )
        chk_auto.pack(side="right", padx=2)

        # Row 2: Sub-task, index, full task ID & quick actions
        t_row2 = tk.Frame(card_task, bg=ModernTheme.BG_CARD)
        t_row2.pack(fill="x", padx=12, pady=(3, 5))

        tk.Label(t_row2, text="Task con:", font=("Segoe UI", 9, "bold"), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD).pack(side="left")
        self.ent_subtask = tk.Entry(t_row2, font=("Consolas", 10), width=7)
        self._style_entry(self.ent_subtask)
        self.ent_subtask.insert(0, str(self.config.get("sub_task", "S01")))
        self.ent_subtask.pack(side="left", padx=4)
        self.ent_subtask.bind("<KeyRelease>", self._schedule_task_preview)
        self.ent_subtask.bind("<FocusOut>", self.update_task_id_preview)
        self.setup_entry_clipboard(self.ent_subtask)

        tk.Label(t_row2, text="Số:", font=("Segoe UI", 9), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD).pack(side="left", padx=(5, 2))
        self.ent_start_num = tk.Entry(t_row2, font=("Consolas", 10), width=4, justify="center")
        self._style_entry(self.ent_start_num)
        self.ent_start_num.insert(0, str(self.config.get("start_num", 1)))
        self.ent_start_num.pack(side="left", padx=2)
        self.ent_start_num.bind("<KeyRelease>", self._schedule_start_num_sync)
        self.ent_start_num.bind("<FocusOut>", self.on_start_num_changed)

        tk.Label(t_row2, text="Tổng:", font=("Segoe UI", 9), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD).pack(side="left", padx=(5, 2))
        self.ent_total = tk.Entry(t_row2, font=("Consolas", 10), width=4, justify="center")
        self._style_entry(self.ent_total)
        self.ent_total.insert(0, str(self.config.get("total_tasks", 15)))
        self.ent_total.pack(side="left", padx=2)
        self.ent_total.bind("<FocusOut>", self.save_current_task_config)

        tk.Label(t_row2, text="Mã Task:", font=("Segoe UI", 9, "bold"), fg=ModernTheme.ACCENT_GREEN, bg=ModernTheme.BG_CARD).pack(side="left", padx=(7, 2))
        self.ent_full_task = tk.Entry(t_row2, font=("Consolas", 10, "bold"), width=14)
        self._style_entry(self.ent_full_task, bg=ModernTheme.CLOCK_BG, fg=ModernTheme.ACCENT_GREEN, focus_color=ModernTheme.ACCENT_GREEN)
        self.ent_full_task.pack(side="left", fill="x", expand=True, padx=3)
        self.ent_full_task.bind("<KeyRelease>", self._schedule_full_task_edit)
        self.ent_full_task.bind("<FocusOut>", self.on_full_task_manual_edit)
        self.setup_entry_clipboard(self.ent_full_task)

        self.btn_inject_task = tk.Button(
            t_row2, text="⚡ Điền Odx", font=("Segoe UI", 8, "bold"),
            bg=ModernTheme.ACCENT_BLUE_HOVER, fg="#FFFFFF",
            activebackground="#1D4ED8", activeforeground="#FFFFFF",
            disabledforeground="#94A3B8",
            relief="flat", cursor="hand2", padx=8, pady=3, state="disabled",
            command=self.btn_inject_task_id,
        )
        self.btn_inject_task.pack(side="left", padx=2)
        self._bind_hover(self.btn_inject_task, ModernTheme.ACCENT_BLUE)

        self.btn_auto_fix = tk.Button(
            t_row2, text="+ Sửa lỗi (-fix)", font=("Segoe UI", 8, "bold"),
            bg=ModernTheme.ACCENT_AMBER_HOVER, fg="#FFFFFF",
            activebackground="#B45309", activeforeground="#FFFFFF",
            disabledforeground="#94A3B8",
            relief="flat", cursor="hand2", padx=8, pady=3, state="disabled",
            command=self.btn_auto_add_fix,
        )
        self.btn_auto_fix.pack(side="left", padx=2)
        self._bind_hover(self.btn_auto_fix, ModernTheme.ACCENT_AMBER)

        self.lbl_task_display = tk.Label(
            card_task, text="", font=("Consolas", 9, "bold"),
            fg=ModernTheme.ACCENT_GREEN, bg=ModernTheme.BG_CARD,
            anchor="w", justify="left", wraplength=700,
        )
        self.lbl_task_display.pack(fill="x", padx=12, pady=(0, 6))
        self.wrap_label_to_width(self.lbl_task_display)

        # Initial preview & progress sync
        self.update_task_id_preview()
        self._refresh_batch_progress_ui()

        # 3. Broadcast Control Deck Card (Emerald accent)
        card_action = self._make_card(self.tab_host, accent_color=ModernTheme.ACCENT_GREEN)
        card_action.pack(fill="x", pady=4)

        act_top = tk.Frame(card_action, bg=ModernTheme.BG_CARD)
        act_top.pack(fill="x", padx=12, pady=(8, 5))
        act_top.columnconfigure(0, weight=1)

        self.lbl_host_status = tk.Label(
            act_top, text="⚠️ BƯỚC 1: HÃY BẤM NÚT [MỞ ODX CAPTURE (TẠO ROOM)] TRƯỚC TIÊN!",
            font=("Segoe UI", 11, "bold"), fg=ModernTheme.ACCENT_AMBER, bg=ModernTheme.BG_CARD,
            anchor="w", justify="left", width=1, wraplength=650,
        )
        self.lbl_host_status.grid(row=0, column=0, sticky="ew")
        self.wrap_label_to_width(self.lbl_host_status)

        self.lbl_timer = tk.Label(
            act_top, text="00:00 / 04:00 (±5s)",
            font=("Consolas", 12, "bold"), fg=ModernTheme.ACCENT_CYAN,
            bg=ModernTheme.CLOCK_BG, padx=12, pady=5,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER_LIGHT,
        )
        self.lbl_timer.grid(row=0, column=1, sticky="ne", padx=(12, 0))

        # Live Round Progress Track
        self.progress_round = ttk.Progressbar(
            card_action, orient="horizontal", mode="determinate",
            maximum=100, style="Round.Horizontal.TProgressbar",
        )
        self.progress_round.pack(fill="x", padx=12, pady=(0, 8))

        # Dual Hero CTA Buttons (keep strictly [btn_host_start, btn_host_emergency] in act_btns)
        act_btns = tk.Frame(card_action, bg=ModernTheme.BG_CARD)
        act_btns.pack(fill="x", padx=10, pady=(0, 8))

        self.btn_host_start = tk.Button(
            act_btns, text="▶  BẮT ĐẦU QUAY (F10)", font=("Segoe UI", 10, "bold"),
            bg=ModernTheme.ACCENT_GREEN_HOVER, fg="#FFFFFF",
            activebackground=ModernTheme.ACCENT_GREEN, activeforeground="#FFFFFF",
            disabledforeground="#94A3B8",
            relief="flat", cursor="hand2", padx=10, pady=9, state="disabled",
            command=lambda: self.handle_host_hotkey(0x79),
        )
        self.btn_host_start.pack(side="left", expand=True, fill="x", padx=3)
        self._bind_hover(self.btn_host_start, ModernTheme.ACCENT_GREEN)

        self.btn_host_emergency = tk.Button(
            act_btns, text="■  DỪNG KHẨN CẤP (F10)", font=("Segoe UI", 10, "bold"),
            bg=ModernTheme.ACCENT_RED_HOVER, fg="#FFFFFF",
            activebackground=ModernTheme.ACCENT_RED, activeforeground="#FFFFFF",
            disabledforeground="#94A3B8",
            relief="flat", cursor="hand2", padx=10, pady=9, state="disabled",
            command=self.host_trigger_emergency_stop,
        )
        self.btn_host_emergency.pack(side="left", expand=True, fill="x", padx=3)
        self._bind_hover(self.btn_host_emergency, ModernTheme.ACCENT_RED)

        # Recessed Configuration Sub-Panel
        cfg_box = tk.Frame(
            card_action, bg=ModernTheme.BG_CARD_ALT,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER,
        )
        cfg_box.pack(fill="x", padx=12, pady=(0, 6))

        params = tk.Frame(cfg_box, bg=ModernTheme.BG_CARD_ALT)
        params.pack(fill="x", padx=10, pady=(6, 4))
        for name, label, key, default in (
            ("ent_round_seconds", "Thời lượng (s)", "round_duration_seconds", 240),
            ("ent_random_spread", "Random ± (s)", "random_offset_seconds", 5),
            ("ent_cooldown_seconds", "Nghỉ (s)", "cooldown_between_rounds_seconds", 12),
            ("ent_target_players", "Số máy ≥", "target_players", 4),
        ):
            tk.Label(params, text=label, bg=ModernTheme.BG_CARD_ALT, fg=ModernTheme.TEXT_MUTED,
                     font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
            entry = tk.Entry(params, width=5, font=("Consolas", 9), justify="center")
            self._style_entry(entry)
            entry.insert(0, str(self.config.get(key, default)))
            entry.pack(side="left", padx=(0, 10))
            entry.bind("<FocusOut>", lambda event: self.save_shared_controls())
            setattr(self, name, entry)

        game_row = tk.Frame(cfg_box, bg=ModernTheme.BG_CARD_ALT)
        game_row.pack(fill="x", padx=10, pady=(0, 4))
        tk.Label(game_row, text="Game:", bg=ModernTheme.BG_CARD_ALT, fg=ModernTheme.TEXT_MUTED,
                 font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 5))
        self.var_game_selection = tk.StringVar(self.root, value=self.selected_game_name())
        self.combo_game = ttk.Combobox(
            game_row, values=("Arma 3", "Arma Reforger"),
            textvariable=self.var_game_selection, state="readonly", width=16,
            style="Studio.TCombobox",
        )
        self.combo_game.pack(side="left", padx=(0, 10))
        self.combo_game.bind("<<ComboboxSelected>>", lambda event: self.on_game_selection_changed())
        tk.Label(game_row, text="🔊 Âm thanh: tự bật", bg=ModernTheme.BG_CARD_ALT,
                 fg="#6EE7B7", font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 12))
        self.var_test_mode = tk.BooleanVar(self.root, value=self.capture_test_mode())
        self.check_test_mode = tk.Checkbutton(
            game_row, text="TEST: quay màn hình, không cần game", variable=self.var_test_mode,
            command=self.on_test_mode_changed, bg=ModernTheme.BG_CARD_ALT, fg=ModernTheme.ACCENT_AMBER,
            selectcolor=ModernTheme.CLOCK_BG, activebackground=ModernTheme.BG_CARD_ALT,
            activeforeground=ModernTheme.ACCENT_AMBER, cursor="hand2",
        )
        self.check_test_mode.pack(side="left")

        hud_row = tk.Frame(cfg_box, bg=ModernTheme.BG_CARD_ALT)
        hud_row.pack(fill="x", padx=10, pady=(0, 4))
        for name, label, key in (
            ("check_hud_enabled", "HUD", "hud_enabled"),
            ("check_hud_timer", "Thời gian", "hud_show_timer"),
            ("check_hud_task", "Mã task", "hud_show_task"),
            ("check_hud_roster", "Danh sách phòng", "hud_show_roster"),
            ("check_action_prompt", "Nhắc đổi hành động (02:05–02:10)", "action_prompt_enabled"),
        ):
            variable = tk.BooleanVar(self.root, value=bool(self.config.get(key, True)))
            setattr(self, "var_" + key, variable)
            checkbox = tk.Checkbutton(
                hud_row, text=label, variable=variable, command=self.save_shared_controls,
                bg=ModernTheme.BG_CARD_ALT, fg=ModernTheme.TEXT_SOFT,
                selectcolor=ModernTheme.CLOCK_BG, activebackground=ModernTheme.BG_CARD_ALT,
                activeforeground=ModernTheme.TEXT_MAIN, cursor="hand2",
            )
            checkbox.pack(side="left", padx=(0, 10))
            setattr(self, name, checkbox)

        self.lbl_host_sync = tk.Label(
            cfg_box, text="Đồng bộ: chờ tạo room", anchor="w",
            bg=ModernTheme.BG_CARD_ALT, fg=ModernTheme.TEXT_MUTED, font=("Segoe UI", 8),
        )
        self.lbl_host_sync.pack(fill="x", padx=10, pady=(0, 6))
        self.wrap_label_to_width(self.lbl_host_sync)

        # Post-Stop Choice Deck (preserve winfo_children()[1] as button row!)
        self.frame_host_choices = tk.Frame(
            card_action, bg="#181F30",
            highlightthickness=1, highlightbackground=ModernTheme.ACCENT_AMBER,
        )
        tk.Label(
            self.frame_host_choices, text="⚡ CHỌN CÁCH QUAY TIẾP", font=("Segoe UI", 9, "bold"),
            bg="#181F30", fg=ModernTheme.ACCENT_AMBER,
        ).pack(anchor="w", padx=10, pady=(6, 3))
        choice_row = tk.Frame(self.frame_host_choices, bg="#181F30")
        choice_row.pack(fill="x", padx=6, pady=(0, 7))
        for label, choice, color, hover in (
            ("QUAY -FIX (F11)", "FIX", ModernTheme.ACCENT_AMBER_HOVER, ModernTheme.ACCENT_AMBER),
            ("QUAY TASK TIẾP (F10)", "NEXT", ModernTheme.ACCENT_BLUE_HOVER, ModernTheme.ACCENT_BLUE),
            ("QUAY TASK GỐC (F9)", "CANCEL", ModernTheme.ACCENT_GREEN_HOVER, ModernTheme.ACCENT_GREEN),
        ):
            btn_choice = tk.Button(
                choice_row, text=label, font=("Segoe UI", 9, "bold"),
                bg=color, fg="#FFFFFF", activebackground=hover, activeforeground="#FFFFFF",
                relief="flat", cursor="hand2", padx=8, pady=7,
                command=lambda value=choice: self.host_choose_option(value),
            )
            btn_choice.pack(side="left", fill="x", expand=True, padx=3)
            self._bind_hover(btn_choice, hover)

    # ------------------------------------------------------------------
    # TAB: PLAYER CONTROLS
    # ------------------------------------------------------------------
    def build_player_tab(self):
        # 1. Room Connection Card (Blue accent)
        card_p_input = self._make_card(self.tab_player, accent_color=ModernTheme.ACCENT_BLUE)
        card_p_input.pack(fill="x", pady=(2, 4))

        p_row1 = tk.Frame(card_p_input, bg=ModernTheme.BG_CARD)
        p_row1.pack(fill="x", padx=12, pady=(9, 6))

        tk.Label(
            p_row1, text="MÃ PHÒNG (6 KÝ TỰ)", font=("Segoe UI", 9, "bold"),
            fg=ModernTheme.TEXT_SOFT, bg=ModernTheme.BG_CARD,
        ).pack(side="left")
        self.ent_p_room = tk.Entry(p_row1, font=("Consolas", 13, "bold"), width=9, justify="center")
        self._style_entry(self.ent_p_room, bg=ModernTheme.CLOCK_BG, fg=ModernTheme.ACCENT_GREEN)
        self.ent_p_room.pack(side="left", padx=8)
        self.setup_entry_clipboard(self.ent_p_room, is_room_code=True)

        btn_paste = tk.Button(
            p_row1, text="📋 Dán Mã", font=("Segoe UI", 8, "bold"),
            bg=ModernTheme.BG_CARD_LIGHT, fg=ModernTheme.TEXT_SOFT,
            activebackground=ModernTheme.BG_CARD_HOVER, activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=9, pady=4,
            highlightthickness=1, highlightbackground=ModernTheme.BORDER_LIGHT,
            command=self.player_paste_code,
        )
        btn_paste.pack(side="left", padx=3)
        self._bind_hover(btn_paste, ModernTheme.BG_CARD_HOVER)

        self.btn_p_connect = tk.Button(
            p_row1, text="🚀 KẾT NỐI VÀO PHÒNG (TỰ ĐỘNG 100%)", font=("Segoe UI", 10, "bold"),
            bg=ModernTheme.ACCENT_GREEN_HOVER, fg="#FFFFFF",
            activebackground=ModernTheme.ACCENT_GREEN, activeforeground="#FFFFFF",
            disabledforeground="#94A3B8",
            relief="flat", cursor="hand2", padx=16, pady=6,
            command=self.player_start_connection,
        )
        self.btn_p_connect.pack(side="right")
        self._bind_hover(self.btn_p_connect, ModernTheme.ACCENT_GREEN)

        p_row2 = tk.Frame(card_p_input, bg=ModernTheme.BG_CARD)
        p_row2.pack(fill="x", padx=12, pady=(0, 9))

        tk.Label(p_row2, text="Player ID:", font=("Segoe UI", 9), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD).pack(side="left")
        self.ent_p_id = tk.Entry(p_row2, font=("Consolas", 10), width=11)
        self._style_entry(self.ent_p_id)
        self.ent_p_id.insert(0, self.config.get("player_id", "hao"))
        self.ent_p_id.pack(side="left", padx=6)
        self.ent_p_id.bind("<KeyRelease>", self._schedule_player_info_change)
        self.ent_p_id.bind("<FocusOut>", lambda e: self.on_player_info_change())
        self.setup_entry_clipboard(self.ent_p_id)

        tk.Label(p_row2, text="Tên hiển thị:", font=("Segoe UI", 9), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD).pack(side="left", padx=(8, 2))
        self.ent_p_name = tk.Entry(p_row2, font=("Consolas", 10), width=13)
        self._style_entry(self.ent_p_name)
        self.ent_p_name.insert(0, self.config.get("player_name", "Hao"))
        self.ent_p_name.pack(side="left", padx=6)
        self.ent_p_name.bind("<KeyRelease>", self._schedule_player_info_change)
        self.ent_p_name.bind("<FocusOut>", lambda e: self.on_player_info_change())
        self.setup_entry_clipboard(self.ent_p_name)

        btn_apply_p_info = tk.Button(
            p_row2, text="⚡ Điền Odx", font=("Segoe UI", 8, "bold"),
            bg=ModernTheme.ACCENT_BLUE_HOVER, fg="#FFFFFF",
            activebackground=ModernTheme.ACCENT_BLUE, activeforeground="#FFFFFF",
            relief="flat", cursor="hand2", padx=9, pady=3,
            command=self.player_apply_info_to_odx,
        )
        btn_apply_p_info.pack(side="left", padx=6)
        self._bind_hover(btn_apply_p_info, ModernTheme.ACCENT_BLUE)

        # 2. Player Status & Live Clock Card (Emerald accent)
        card_p_banner = self._make_card(self.tab_player, accent_color=ModernTheme.ACCENT_GREEN)
        card_p_banner.pack(fill="x", pady=4)

        b_frame = tk.Frame(card_p_banner, bg=ModernTheme.BG_CARD)
        b_frame.pack(fill="x", padx=12, pady=(10, 8))

        self.lbl_p_status = tk.Label(
            b_frame, text="CHƯA KẾT NỐI - HÃY NHẬP MÃ PHÒNG VÀ BẤM KẾT NỐI",
            font=("Segoe UI", 11, "bold"), fg=ModernTheme.ACCENT_AMBER, bg=ModernTheme.BG_CARD,
        )
        self.lbl_p_status.pack(fill="x", anchor="w")
        self.wrap_label_to_width(self.lbl_p_status)

        self.lbl_p_timer = tk.Label(
            b_frame, text="CHỜ HOST", font=("Consolas", 12, "bold"),
            fg=ModernTheme.ACCENT_CYAN, bg=ModernTheme.CLOCK_BG,
            padx=12, pady=6, highlightthickness=1, highlightbackground=ModernTheme.BORDER_LIGHT,
        )
        self.lbl_p_timer.pack(fill="x", anchor="w", pady=(6, 4))
        self.wrap_label_to_width(self.lbl_p_timer)

        self.progress_p_round = ttk.Progressbar(
            b_frame, orient="horizontal", mode="determinate",
            maximum=100, style="Round.Horizontal.TProgressbar",
        )
        self.progress_p_round.pack(fill="x", pady=(0, 6))

        sync_row = tk.Frame(b_frame, bg=ModernTheme.BG_CARD)
        sync_row.pack(fill="x", pady=(2, 0))
        tk.Label(
            sync_row, text="IP Host (để trống để tự tìm):", bg=ModernTheme.BG_CARD,
            fg=ModernTheme.TEXT_MUTED, font=("Segoe UI", 9),
        ).pack(side="left")
        self.ent_sync_host = tk.Entry(sync_row, width=24, font=("Consolas", 9))
        self._style_entry(self.ent_sync_host)
        self.ent_sync_host.insert(0, self.config.get("sync_host_address", ""))
        self.ent_sync_host.pack(side="left", padx=6)

        self.lbl_player_sync = tk.Label(
            b_frame, text="Đồng bộ: chờ Host", bg=ModernTheme.BG_CARD,
            fg=ModernTheme.ACCENT_AMBER, font=("Segoe UI", 9),
        )
        self.lbl_player_sync.pack(fill="x", anchor="w", pady=(5, 0))
        self.wrap_label_to_width(self.lbl_player_sync)

        self.lbl_p_sub = tk.Label(
            b_frame, text="● Tự động mở Odx Capture, vào phòng và bật Sẵn sàng ngay khi Odx báo ALL OK.",
            font=("Segoe UI", 8), fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD,
        )
        self.lbl_p_sub.pack(fill="x", anchor="w", pady=(4, 0))
        self.wrap_label_to_width(self.lbl_p_sub)

        # Player Roster Tiles (4 Bordered Cards)
        self.p_roster_frame = tk.Frame(card_p_banner, bg=ModernTheme.BG_CARD)
        self.p_roster_frame.pack(fill="x", padx=10, pady=(0, 10))

        self.p_slot_labels = []
        for i in range(4):
            lbl = tk.Label(
                self.p_roster_frame, text=f"Slot {i+1}: Chờ...",
                font=("Segoe UI", 9, "bold"), fg=ModernTheme.TEXT_MUTED,
                bg=ModernTheme.BG_CARD_ALT, padx=8, pady=5,
                highlightthickness=1, highlightbackground=ModernTheme.BORDER,
            )
            lbl.pack(side="left", expand=True, fill="x", padx=3)
            self.p_slot_labels.append(lbl)

    # ------------------------------------------------------------------
    # TAB: AUDIT & CHECK PASS
    # ------------------------------------------------------------------
    def build_audit_tab(self):
        card_audit = self._make_card(self.tab_audit, accent_color=ModernTheme.ACCENT_BLUE)
        card_audit.pack(fill="x", pady=4)

        a_top = tk.Frame(card_audit, bg=ModernTheme.BG_CARD)
        a_top.pack(fill="x", padx=12, pady=10)

        tk.Label(a_top, text="Chọn Thư mục Capture:", font=("Segoe UI", 10, "bold"), fg=ModernTheme.TEXT_MAIN, bg=ModernTheme.BG_CARD).pack(side="left")
        self.ent_audit_path = tk.Entry(a_top, font=("Consolas", 10), width=40)
        self._style_entry(self.ent_audit_path)
        self.ent_audit_path.pack(side="left", padx=8)

        btn_browse = tk.Button(
            a_top, text="📁 Chọn...", font=("Segoe UI", 9),
            bg=ModernTheme.BG_CARD_LIGHT, fg=ModernTheme.TEXT_MAIN,
            relief="flat", cursor="hand2", padx=8, command=self.browse_audit_folder,
        )
        btn_browse.pack(side="left", padx=4)
        self._bind_hover(btn_browse, ModernTheme.BG_CARD_HOVER)

        btn_run_val = tk.Button(
            a_top, text="🔍 KIỂM ĐỊNH (CHỈ ĐỌC)", font=("Segoe UI", 10, "bold"),
            bg=ModernTheme.ACCENT_BLUE, fg="#FFFFFF", relief="flat", cursor="hand2", padx=14, pady=4,
            command=self.run_manual_audit,
        )
        btn_run_val.pack(side="right")
        self._bind_hover(btn_run_val, ModernTheme.ACCENT_BLUE_HOVER)

    # ==================================================================
    # NAVIGATION & MODE SWITCHING
    # ==================================================================
    def switch_mode(self, mode):
        if mode != self.view_mode and self.operation_busy():
            self.log("Hãy chờ quay/lưu dữ liệu hoàn tất trước khi chuyển chế độ.", "WARN")
            return
        changing_role = mode in ("HOST", "PLAYER") and mode != self.current_mode
        if changing_role and (self.odx_opened or self.player_connection_active):
            messagebox.showwarning("Phiên Odx đang mở", "Hãy đóng tool rồi mở lại với vai trò mới. Odx được giữ nguyên khi làm mới kết nối hoặc có lỗi.")
            return
        if changing_role and self.current_mode == "PLAYER":
            self.cancel_player_ready(cancel_connection=True)
            self._player_connection_generation += 1
            self.player_connection_active = False
            if self.tracker:
                self.tracker.stop()
                self.tracker = None
        if mode in ("HOST", "PLAYER"):
            self.current_mode = mode
            if self.config.get("role") != mode.lower():
                self.config["role"] = mode.lower()
                self.save_config()
        self.view_mode = mode
        self.tab_host.pack_forget()
        self.tab_player.pack_forget()
        self.tab_audit.pack_forget()

        # Reset nav buttons style
        self.btn_nav_host.config(bg=ModernTheme.BG_HEADER, fg=ModernTheme.TEXT_MUTED)
        self.btn_nav_player.config(bg=ModernTheme.BG_HEADER, fg=ModernTheme.TEXT_MUTED)
        self.btn_nav_audit.config(bg=ModernTheme.BG_HEADER, fg=ModernTheme.TEXT_MUTED)

        if mode == "HOST":
            self.tab_host.pack(fill="both", expand=True)
            self.btn_nav_host.config(bg=ModernTheme.ACCENT_GREEN_HOVER, fg="#FFFFFF")
            self.log("Đã chuyển sang chế độ MÁY CHỦ (HOST).", "MODE")
        elif mode == "PLAYER":
            self.tab_player.pack(fill="both", expand=True)
            self.btn_nav_player.config(bg=ModernTheme.ACCENT_BLUE_HOVER, fg="#FFFFFF")
            self.log("Đã chuyển sang chế độ MÁY CON (PLAYER).", "MODE")
        elif mode == "AUDIT":
            self.tab_audit.pack(fill="both", expand=True)
            self.btn_nav_audit.config(bg=ModernTheme.ACCENT_BLUE, fg="#FFFFFF")
            self.log("Đã chuyển sang tab KIỂM ĐỊNH TẬP TIN.", "MODE")

    # ==================================================================
    # LOGGING & CONSOLE OUTPUT
    # ==================================================================
    def log(self, msg, tag="AUTO"):
        now = datetime.now().strftime("%H:%M:%S")
        self.log_queue.put(f"[{now}][{tag}] {msg}")
        try:
            log_event(tag, level="INFO", source="UI", message=msg)
        except Exception:
            pass

    def poll_log_queue(self):
        while not self.ui_queue.empty():
            callback, args, kwargs = self.ui_queue.get_nowait()
            try:
                callback(*args, **kwargs)
            except Exception as exc:
                self.log(f"Lỗi cập nhật giao diện: {exc}", "ERROR")
            if not self.is_running:
                return
        inserted = False
        while not self.log_queue.empty():
            line = self.log_queue.get_nowait()
            self._insert_colored_log(line)
            inserted = True
        if inserted:
            try:
                line_count = int(self.txt_log.index("end-1c").split(".")[0])
                if line_count > 2000:
                    self.txt_log.delete("1.0", f"{line_count - 1800}.0")
            except Exception:
                pass
            self.txt_log.see("end")
        if self.is_running:
            self.root.after(100, self.poll_log_queue)

    def post_ui(self, callback, *args, **kwargs):
        """Worker threads enqueue UI work; only the Tk thread executes it."""
        if self.is_running:
            if threading.get_ident() == self._ui_thread_id:
                callback(*args, **kwargs)
            else:
                self.ui_queue.put((callback, args, kwargs))

    @staticmethod
    def wrap_label_to_width(label):
        label.configure(anchor="w", justify="left", wraplength=650)
        def resized(event):
            if event.width > 1:
                width = max(1, event.width - 4)
                if int(float(label.cget("wraplength"))) != width:
                    label.configure(wraplength=width)
        label.bind("<Configure>", resized, add="+")

    def operation_busy(self):
        return any(getattr(self, name, False) for name in (
            "is_recording", "is_counting_down", "is_stopping", "is_validating",
            "is_updating", "is_player_recording", "p_counting_down", "capture_state_unknown",
            "is_connecting", "_ready_inflight", "is_host_opening", "_game_configuring"))

    def set_task_controls_enabled(self, enabled):
        for name in ("combo_batch", "ent_subtask", "ent_start_num", "ent_total",
                     "ent_full_task", "btn_inject_task", "btn_auto_fix", "ent_round_seconds",
                     "ent_random_spread", "ent_cooldown_seconds", "ent_target_players", "check_hud_enabled",
                     "check_hud_timer", "check_hud_task", "check_hud_roster", "check_action_prompt"):
            widget = getattr(self, name, None)
            if widget:
                widget.config(state="normal" if enabled else "disabled")
        selector = getattr(self, "combo_game", None)
        if selector is not None:
            selector.config(state="readonly" if enabled and not self.room_code and self.current_mode == "HOST" else "disabled")

    def hide_host_choices(self):
        panel = getattr(self, "frame_host_choices", None)
        if panel is not None:
            panel.pack_forget()

    def plan_action_prompt(self, task_id, renew=False):
        if self.current_mode != "HOST" or not self.valid_task_id(task_id):
            return None
        plans = getattr(self, "_action_prompt_plans", None)
        if plans is None:
            plans = self._action_prompt_plans = {}
        upper = min(130, self.round_target_duration(task_id) - 1)
        if upper < 125:
            plans.pop(task_id, None)
            return None
        nonce = getattr(self, "_sync_start_nonce", None) if getattr(self, "_sync_start_task", None) == task_id else None
        cue_id = f"{task_id}:{nonce or 'native'}"
        previous = plans.get(task_id)
        if (renew or previous is None or previous["cue_id"] != cue_id
                or not 125 <= previous["at"] <= upper):
            plans[task_id] = {"at": random.randint(125, upper), "cue_id": cue_id}
            if len(plans) > 128:
                plans.pop(next(iter(plans)))
        return plans[task_id]["at"]

    def action_prompt_at(self, task_id):
        if not self.config.get("action_prompt_enabled", True):
            return None
        plan = getattr(self, "_action_prompt_plans", {}).get(task_id)
        return plan["at"] if plan is not None else None

    def remember_shared_action_prompt(self, settings):
        task, at = settings.get("task_id"), settings.get("action_prompt_at_seconds")
        if not task or not self.valid_task_id(task):
            return
        if not hasattr(self, "_action_prompt_plans"):
            self._action_prompt_plans = {}
        if type(at) is not int or not 125 <= at <= 130:
            self._action_prompt_plans.pop(task, None)
            return
        cue_id = f"{task}:{settings.get('start_request_id') or 'native'}"
        epoch = settings.get("round_start_epoch")
        plan = {"at": at, "cue_id": cue_id}
        if type(epoch) in (int, float) and 0 < epoch < 100_000_000_000:
            previous = self._action_prompt_plans.get(task, {})
            if previous.get("cue_id") == cue_id and previous.get("epoch") == epoch:
                plan["start"] = previous["start"]
            else:
                plan["start"] = time.monotonic() + (epoch - time.time())
            plan["epoch"] = epoch
        self._action_prompt_plans[task] = plan
        if len(self._action_prompt_plans) > 128:
            self._action_prompt_plans.pop(next(iter(self._action_prompt_plans)))

    def maybe_show_action_prompt(self, task_id, elapsed, target):
        with self._action_lock:
            active = self.is_recording if self.current_mode == "HOST" else self.is_player_recording
            if (not self.is_running or not active or self.is_stopping or self.is_validating
                    or self.follower.current_recording != task_id
                    or not self.config.get("hud_enabled", True)
                    or not self.config.get("action_prompt_enabled", True)):
                return False
            plan = getattr(self, "_action_prompt_plans", {}).get(task_id)
            if plan is None or elapsed < plan["at"]:
                return False
            seen = getattr(self, "_action_prompt_seen", None)
            if seen is None:
                seen = self._action_prompt_seen = {}
            identity = task_id, plan["cue_id"]
            if identity in seen:
                return False
            seen[identity] = True
            if len(seen) > 128:
                seen.pop(next(iter(seen)))
            remaining = min(plan["at"] + 5, target) - elapsed
            if remaining < 0.1:
                self.log(f"Bỏ nhắc hành động [{task_id}]: đã qua mốc đồng bộ {plan['at']}s.", "WAIT")
                return False
            queued = self.overlay.show_action_change(task_id, duration_sec=remaining, cue_id=plan["cue_id"])
            if queued:
                self.log(f"THAY ĐỔI HÀNH ĐỘNG [{task_id}] tại {elapsed:.1f}s (Host chọn {plan['at']}s).", "HUD")
            return bool(queued)

    def player_action_prompt_tick(self, generation, task, round_token, started, target):
        if (generation != self._player_connection_generation or self._player_round_token != round_token
                or self.current_mode != "PLAYER" or started is None):
            return
        anchor = getattr(self, "_action_prompt_plans", {}).get(task, {}).get("start")
        if anchor is not None:
            self.maybe_show_action_prompt(task, time.monotonic() - anchor, target)

    def round_target_duration(self, task_id):
        shared = getattr(self, "_shared_settings", {})
        if self.current_mode == "PLAYER" and task_id in getattr(self, "_shared_targets", {}):
            return self._shared_targets[task_id]
        if self.current_mode == "PLAYER" and shared.get("task_id") == task_id and shared.get("target_duration"):
            return int(shared["target_duration"])
        import hashlib
        try:
            base = max(1, min(86400, int(self.config.get("round_duration_seconds", 240))))
            spread = max(0, min(base - 1, 300, int(self.config.get("random_offset_seconds", 5))))
        except (ValueError, TypeError):
            base, spread = 240, 5
        if not self.config.get("random_enabled", True) or not spread:
            return base
        clean = re.sub(r"[^a-zA-Z0-9_-]", "", str(task_id)).lower()
        value = int(hashlib.md5(clean.encode("utf-8")).hexdigest()[:8], 16)
        return base + value % (2 * spread + 1) - spread

    def save_shared_controls(self):
        if self.operation_busy():
            return
        try:
            values = self.read_shared_controls()
            self.config.update(values)
            self.save_config()
        except ValueError as exc:
            self.log(str(exc), "WARN")

    def read_shared_controls(self):
        values = {}
        for widget_name, key, default, minimum, maximum in (
            ("ent_round_seconds", "round_duration_seconds", 240, 1, 3600),
            ("ent_random_spread", "random_offset_seconds", 5, 0, 60),
            ("ent_cooldown_seconds", "cooldown_between_rounds_seconds", 12, 0, 600),
            ("ent_target_players", "target_players", 4, 1, 16),
        ):
            widget = getattr(self, widget_name, None)
            value = int(widget.get() if widget is not None else self.config.get(key, default))
            if not minimum <= value <= maximum:
                raise ValueError(f"{key}: nhập số từ {minimum} đến {maximum}.")
            values[key] = value
        if values["random_offset_seconds"] >= values["round_duration_seconds"]:
            raise ValueError("Khoảng random phải nhỏ hơn thời lượng quay.")
        for field in ("hud_enabled", "hud_show_timer", "hud_show_task", "hud_show_roster", "action_prompt_enabled"):
            variable = getattr(self, "var_" + field, None)
            values[field] = bool(variable.get()) if variable is not None else bool(self.config.get(field, True))
        values["test_mode"] = self.capture_test_mode()
        values["game_selection"] = self.selected_game()
        values["record_audio"] = True
        return values

    def capture_test_mode(self):
        return self.config.get("test_mode", False) is True

    def selected_game(self):
        selected = self.config.get("game_selection")
        if selected in ("arma3", "arma-reforger"):
            return selected
        return "arma3" if "arma3" in str(self.config.get("game_process", "")).lower() else "arma-reforger"

    def selected_game_name(self):
        return "Arma 3" if self.selected_game() == "arma3" else "Arma Reforger"

    def selected_game_running(self):
        return games.game_process_running(self.selected_game())

    def prepare_selected_capture_launch(self, test_mode, game_selection=None):
        ok, error = be.prepare_capture_mode_launch(test_mode)
        if not ok:
            return ok, error
        return (games.prepare_audio_capture_launch() if test_mode else
                games.prepare_game_capture_launch(game_selection or self.selected_game()))

    def cancel_game_configuration(self):
        event = getattr(self, "_game_config_cancel", None)
        if event is not None:
            event.set()
        self._game_config_generation = getattr(self, "_game_config_generation", 0) + 1
        self._game_config_cancel = None
        self._game_configuring = False

    def on_game_selection_changed(self):
        if (self.current_mode != "HOST" or self.operation_busy() or self.room_code
                or self.player_connection_active):
            self.var_game_selection.set(self.selected_game_name())
            self.log("Chọn game trước khi tạo room; giữ nguyên phiên Odx hiện tại.", "WAIT")
            return
        selected = {"Arma 3": "arma3", "Arma Reforger": "arma-reforger"}.get(self.var_game_selection.get())
        if selected is None:
            self.var_game_selection.set(self.selected_game_name())
            return
        self.config.update(game_selection=selected, record_audio=True,
                           game_process="arma3_x64" if selected == "arma3" else "ArmaReforgerSteam")
        self.save_config()
        self.log(f"Đã chọn {self.selected_game_name()}; tự quét nguồn quay, hồ sơ game và bật âm thanh.", "GAME")
        if self.capture_test_mode() or not self.owned_odx_window():
            return
        self.cancel_game_configuration()
        generation = self._game_config_generation
        cancel_event = threading.Event()
        self._game_config_cancel = cancel_event
        self._game_configuring = True

        def status(message, tag="WAIT"):
            if not cancel_event.is_set():
                self.log(message, tag)

        def worker():
            result, error = None, ""
            try:
                result = games.set_game_capture(selected, timeout=30, cancel_event=cancel_event, on_status=status)
                if result is None:
                    raise RuntimeError("Không khởi tạo được bộ chọn nguồn game.")
                result.join()
                if not result.success:
                    error = result.error
            except Exception as exc:
                error = str(exc)
            self.post_ui(self.finish_game_configuration, generation, selected, error)
        threading.Thread(target=worker, daemon=True).start()

    def finish_game_configuration(self, generation, selected, error):
        if generation != self._game_config_generation or not self.is_running:
            return
        self._game_configuring = False
        self._game_config_cancel = None
        text = (f"CHƯA CHỌN ĐƯỢC NGUỒN GAME: {error}" if error else
                f"ĐÃ CHỌN {self.selected_game_name()} + NGUỒN QUAY + GHI ÂM")
        self.lbl_host_status.config(text=text, fg=ModernTheme.ACCENT_AMBER if error else ModernTheme.ACCENT_GREEN)
        self.log(text, "ERROR" if error else "GAME")

    def on_test_mode_changed(self):
        if self.operation_busy() or self.room_code or self.player_connection_active:
            self.var_test_mode.set(self.capture_test_mode())
            self.log("Hãy đóng tool rồi mở lại để đổi chế độ TEST trước khi tạo room mới.", "WARN")
            return
        self.config["test_mode"] = bool(self.var_test_mode.get())
        self.overlay.set_preferences(self.config)
        self.save_config()
        self.update_task_id_preview()
        self.log("Đã bật TEST: quay màn hình chính, không cần game; không tính tiến độ sản xuất."
                 if self.capture_test_mode() else "Đã tắt TEST; quay game theo cấu hình thông thường.", "MODE")

    def configure_capture_mode_for_room(self, enabled, current, game_selection=None):
        """Configure the owned native UI before its room snapshots the source."""
        mode = self.current_mode

        def on_status(message, tag="WAIT"):
            def display():
                if not current():
                    return
                label = self.lbl_host_status if mode == "HOST" else self.lbl_p_status
                label.config(text=message, fg=ModernTheme.ACCENT_AMBER)
                self.log(message, tag)
            if current():
                self.post_ui(display)

        on_status("ĐANG CHỜ ODX KHỞI TẠO GIAO DIỆN VÀ NGUỒN QUAY...")
        deadline = time.monotonic() + 15
        while current() and not self.owned_odx_window() and time.monotonic() < deadline:
            time.sleep(.1)
        if not current():
            raise RuntimeError("Phiên kết nối đã bị hủy.")
        if not self.owned_odx_window():
            raise RuntimeError("Chưa tìm thấy cửa sổ Odx do tool quản lý để chọn nguồn quay.")
        cancel_event = threading.Event()
        try:
            worker = be.set_capture_test_mode(enabled, timeout=30, cancel_event=cancel_event, on_status=on_status)
            deadline = time.monotonic() + 32
            if worker:
                worker.join(timeout=.1)
                while worker.is_alive():
                    if not current():
                        raise RuntimeError("Phiên kết nối đã bị hủy.")
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Hết thời gian chờ Odx khởi tạo nguồn quay; chưa tạo hoặc vào room.")
                    worker.join(timeout=.1)
            if not current():
                raise RuntimeError("Phiên kết nối đã bị hủy.")
            if not worker or not getattr(worker, "success", False):
                raise RuntimeError(getattr(worker, "error", "") or "Không xác nhận được nguồn quay màn hình trên Odx.")
            worker = (games.ensure_capture_audio(timeout=30, cancel_event=cancel_event, on_status=on_status)
                      if enabled else games.set_game_capture(game_selection or self.selected_game(), timeout=30,
                                                           cancel_event=cancel_event, on_status=on_status))
            deadline = time.monotonic() + 32
            if worker:
                worker.join(timeout=.1)
                while worker.is_alive():
                    if not current() or time.monotonic() >= deadline:
                        raise RuntimeError("Hết phiên hoặc hết thời gian chờ chọn game/ghi âm trên Odx.")
                    worker.join(timeout=.1)
            if not current():
                raise RuntimeError("Phiên kết nối đã bị hủy.")
            if not worker or not getattr(worker, "success", False):
                raise RuntimeError(getattr(worker, "error", "") or "Chưa xác nhận nguồn game/hồ sơ game/ghi âm.")
        finally:
            cancel_event.set()

    def room_capture_mode_matches(self):
        configured = getattr(self, "_room_test_mode", None)
        test_matches = configured == self.capture_test_mode() if configured is not None else not self.capture_test_mode()
        room_game = getattr(self, "_room_game_selection", None)
        return test_matches and (self.capture_test_mode() or room_game is None or room_game == self.selected_game())

    def expected_players(self):
        """Configured minimum, including Host; all joined Players still count."""
        return max(1, min(16, int(self.config.get("target_players", 4))))

    def room_expected_players(self, members=None):
        from odx_backend import effective_room_size
        if members is None:
            data = getattr(self.tracker, "latest_data", None) if self.tracker else None
            members = data.get("members", []) if isinstance(data, dict) else []
        return effective_room_size(members, self.expected_players())

    def round_participant_count(self):
        players = getattr(self, "_round_audit_players", None)
        return max(self.expected_players(), len(players) + 1) if isinstance(players, dict) else self.room_expected_players()

    def current_member_ready(self, member, host_id, index):
        from odx_backend import member_is_ready
        return member_is_ready(member, host_id, index)

    def start_roster_identity(self, data):
        members = data.get("members") if isinstance(data, dict) else None
        host = str(data.get("host") or "").strip() if isinstance(data, dict) else ""
        if not isinstance(members, list) or not members or not host:
            raise ValueError("Chưa xác nhận Host và danh sách thành viên của phòng.")
        ids = [str(member.get("player_id") or "").strip() if isinstance(member, dict) else ""
               for member in members]
        if any(not player for player in ids) or len(ids) != len(set(ids)) or host not in ids:
            raise ValueError("Danh sách phòng thiếu hoặc trùng Player ID; chưa cho quay.")
        return host, frozenset(ids)

    def check_prepared_start(self, guard, task_id):
        if not guard or guard["token"] != self._transition_token or task_id != self.active_task_id:
            raise RuntimeError("Yêu cầu bắt đầu đã thay đổi; hãy bấm F10 lại.")
        if self.room_code != guard["room"] or not self.tracker:
            raise RuntimeError("Phiên phòng đã thay đổi; chưa phát lệnh quay.")
        def check_snapshot(data):
            if self.start_roster_identity(data) != guard["roster"]:
                raise RuntimeError("Thành viên phòng đã thay đổi; hãy bấm F10 để xác nhận lại tất cả Player.")
            if len(data["members"]) < guard["minimum"] or data.get("current_session"):
                raise RuntimeError("Trạng thái phòng thay đổi trong lúc chuẩn bị; chưa phát lệnh quay.")
            waiting = [str(member.get("name") or member.get("player_id"))
                       for index, member in enumerate(data["members"])
                       if not self.current_member_ready(member, data["host"], index)]
            if waiting:
                raise RuntimeError("Thành viên chưa sẵn sàng hoặc còn bận: " + ", ".join(waiting))
        check_snapshot(self.tracker.latest_data)
        if (self.tracker.last_error or self.tracker.last_success_at is None
                or time.monotonic() - self.tracker.last_success_at > 10):
            raise RuntimeError("Trạng thái phòng đã cũ hoặc mất kết nối; chưa phát lệnh quay.")
        if guard["server"] is not None:
            server = guard["server"]
            if (self._sync_server is not server or server.instance_id != guard["instance"]
                    or getattr(self, "_sync_start_nonce", None) != guard["nonce"]):
                raise RuntimeError("Phiên đồng bộ đã thay đổi; hãy bấm F10 lại.")
            waiting = guard["players"] - server.applied_players(guard["revision"], after=guard["after"])
            if waiting:
                raise RuntimeError("Chưa xác nhận cấu hình mới của Player: " + ", ".join(sorted(waiting)))
        # The tracker can receive another API response while ACKs are checked.
        # Re-evaluate identity and readiness together on that latest snapshot.
        check_snapshot(self.tracker.latest_data)

    def refresh_tracker_settings(self):
        if self.tracker and getattr(self.tracker, "expected_players", None) != self.expected_players():
            self.tracker.expected_players = self.expected_players()
            self.tracker._force_hud_update = True

    def shared_phase(self):
        if self.capture_state_unknown:
            return "error"
        for flag, phase in (("is_stopping", "stopping"), ("is_validating", "validating"),
                            ("is_recording", "recording"), ("is_counting_down", "countdown"),
                            ("is_in_cooldown", "cooldown")):
            if getattr(self, flag, False):
                return phase
        if self._pending_sync_start_task and self._sync_start_after is not None:
            return "preparing"
        return "choices" if self.abort_state else "idle"

    def host_settings_snapshot(self):
        guard = getattr(self, "_host_start_guard", None)
        if (guard and guard["token"] == self._transition_token and self.is_counting_down
                and not self._start_command_sent and guard["settings"] is not None):
            # Publishing a status-only countdown revision here would clear the
            # exact configuration ACKs while TaskBox is still being prepared.
            return dict(guard["settings"])
        self.config.update(self.read_shared_controls())
        task = self.active_task_id
        if (getattr(self, "_sync_start_task", None) == task
                and getattr(self, "_sync_start_after", None) is not None):
            # Revalidate a pending cue before publishing the revision Players
            # acknowledge, if duration controls changed while waiting for them.
            self.plan_action_prompt(task)
        return dict(
            **{key: self.config[key] for key in ("round_duration_seconds", "random_offset_seconds",
                "cooldown_between_rounds_seconds", "target_players")},
            random_enabled=bool(self.config.get("random_enabled", True)), random_algorithm="task-md5-v1",
            test_mode=self.capture_test_mode(),
            game_selection=self.selected_game(), record_audio=True,
            action_prompt_enabled=bool(self.config.get("action_prompt_enabled", True)),
            action_prompt_at_seconds=self.action_prompt_at(task),
            task_id=task, target_duration=self.round_target_duration(task),
            current_batch=self.combo_batch.get().strip(),
            sub_task=self.ent_subtask.get().strip(), start_num=int(self.ent_start_num.get().strip()),
            total_tasks=int(self.ent_total.get().strip()), auto_increment=bool(self.var_autoincrement.get()),
            phase=self.shared_phase(), round_start_epoch=self._round_start_epoch,
            start_request_id=getattr(self, "_sync_start_nonce", None),
            base_task_id=self.original_task_before_abort or task,
            pending_fix_task=self.pending_fix_task, pending_next_task=self.pending_next_task,
            app_version=self.app_version,
            **{key: self.config.get(key, default) for key, default in (
                ("hud_enabled", True), ("hud_show_timer", True), ("hud_show_task", True),
                ("hud_show_roster", True), ("hud_scale", 1.0), ("hud_opacity", .95), ("hud_language", "vi"))})

    def stop_settings_sync(self):
        if self._pending_sync_start_task:
            self.host_trigger_emergency_stop()
            self._pending_sync_start_task = self._sync_start_after = None
        server = getattr(self, "_sync_server", None)
        if server is not None:
            server.stop()
        self._sync_server = self._sync_client = None
        self._sync_key = None
        self._sync_polling = False
        self._shared_settings = {}
        self._shared_targets = {}
        self._sync_applied_revision = None
        self._sync_applied_instance = None

    def sync_settings_tick(self):
        if not self.is_running:
            return
        try:
            data = self.tracker.latest_data if self.tracker else None
            host_id = str(data.get("host") or "") if data else ""
            room = (self.room_code if self.current_mode == "HOST" else
                    getattr(self.tracker, "room_code", ""))
            address = self.ent_sync_host.get().strip() if self.current_mode == "PLAYER" else ""
            key = (self.current_mode, room, host_id, address)
            if room and host_id and self.valid_room_code(room):
                if key != self._sync_key:
                    self.stop_settings_sync()
                    if self.current_mode == "HOST":
                        self._sync_server = HostSettingsServer(room, host_id).start()
                    else:
                        self._sync_client = PlayerSettingsClient(room, host_id, host_address=address or None)
                        self.config["sync_host_address"] = address
                    self._sync_key = key
                if self.current_mode == "HOST":
                    revision = self._sync_server.publish(self.host_settings_snapshot())
                    self.refresh_tracker_settings()
                    self.overlay.set_preferences(self.config)
                    prefix = "[TEST màn hình] " if self.capture_test_mode() else ""
                    self.lbl_host_sync.config(text=f"{prefix}Đồng bộ Host: bản {revision} · cổng {self._sync_server.port}", fg=ModernTheme.ACCENT_GREEN)
                    pending = self._pending_sync_start_task
                    if pending and pending != self.active_task_id:
                        self.host_trigger_emergency_stop()
                    elif pending and not self.operation_busy() and not data.get("current_session"):
                        members = data.get("members", [])
                        players = {str(m.get("player_id")) for m in members if str(m.get("player_id")) != host_id}
                        after = getattr(self, "_sync_start_after", None)
                        if (self.tracker.is_all_ready(expected=self.expected_players())
                                and (after is None or players <= self._sync_server.applied_players(revision, after=after))):
                            self.host_trigger_start()
                elif not self._sync_polling:
                    self._sync_polling = True
                    client, generation = self._sync_client, self._player_connection_generation
                    def fetch_settings():
                        envelope = client.fetch()
                        self.post_ui(self.finish_settings_fetch, key, generation, client, envelope)
                    threading.Thread(target=fetch_settings, daemon=True).start()
            elif self._sync_key is not None:
                self.stop_settings_sync()
        except (OSError, ValueError, TypeError) as exc:
            label = self.lbl_host_sync if self.current_mode == "HOST" else self.lbl_player_sync
            label.config(text=f"Chưa đồng bộ: {exc}", fg=ModernTheme.ACCENT_AMBER)
        self.root.after(1000, self.sync_settings_tick)

    def finish_settings_fetch(self, key, generation, client, envelope):
        if (key != self._sync_key or generation != self._player_connection_generation
                or self.current_mode != "PLAYER" or client is not self._sync_client):
            return
        self._sync_polling = False
        if envelope is None and client.last_error:
            self.lbl_player_sync.config(text="Chưa đồng bộ Host: kiểm tra IP Host và kết nối mạng.", fg=ModernTheme.ACCENT_AMBER)
            return
        if envelope is not None:
            settings = dict(envelope["settings"])
            if settings.get("test_mode", False) != bool(getattr(self, "_room_test_mode", False)):
                self._sync_applied_revision = self._sync_applied_instance = None
                self.lbl_player_sync.config(text="Chế độ quay khác Host; hãy đóng tool rồi mở lại để kết nối đúng chế độ.", fg=ModernTheme.ACCENT_RED)
                return
            room_game = getattr(self, "_room_game_selection", None)
            if (not settings.get("test_mode", False) and room_game is not None
                    and settings.get("game_selection", room_game) != room_game):
                self._sync_applied_revision = self._sync_applied_instance = None
                self.lbl_player_sync.config(text="Game trong room khác Host; kết nối lại đúng cấu hình game trước khi Ready.", fg=ModernTheme.ACCENT_RED)
                return
            self._shared_settings = settings
            self.remember_shared_audit_round(settings, client, envelope["instance_id"])
            task = settings.get("task_id")
            if task and settings.get("target_duration"):
                self._shared_targets[task] = int(settings["target_duration"])
                if len(self._shared_targets) > 128:
                    self._shared_targets.pop(next(iter(self._shared_targets)))
            for field in ("test_mode", "round_duration_seconds", "random_offset_seconds", "random_enabled", "target_players",
                          "cooldown_between_rounds_seconds", "hud_enabled", "hud_show_timer", "hud_show_task",
                          "hud_show_roster", "hud_scale", "hud_opacity", "hud_language", "game_selection",
                          "record_audio", "action_prompt_enabled"):
                if field in settings:
                    self.config[field] = settings[field]
            self.remember_shared_action_prompt(settings)
            self.overlay.set_preferences(settings)
            self.consider_player_round_recovery(settings)
            self.refresh_tracker_settings()
            self._sync_applied_revision = envelope["revision"]
            self._sync_applied_instance = envelope["instance_id"]
            if not (self.is_player_recording or self.p_counting_down or self.is_validating):
                phase = settings.get("phase", "idle")
                duration = settings.get("target_duration", 240)
                self.lbl_p_timer.config(text=f"{task or 'CHỜ TASK'} · {duration}s · Host: {phase}")
                if phase == "choices":
                    self.lbl_p_status.config(text="HOST ĐANG CHỌN: -FIX / TASK TIẾP / QUAY LẠI BAN ĐẦU", fg=ModernTheme.ACCENT_AMBER)
        revision = getattr(self, "_sync_applied_revision", None)
        shared = self._shared_settings
        task = shared.get("task_id")
        active_local = task and (self.follower.current_recording == task or self.follower.last_armed == task)
        already_ready_here = (
            getattr(self, "_player_ready_confirmed_round", None) == (generation, self._player_round_token)
            and self._player_is_currently_ready_on_tracker()
        )
        if task and shared.get("phase", "idle") in ("idle", "preparing", "countdown") and not active_local:
            exists, path = be.is_task_already_recorded(task)
            if exists:
                self.lbl_player_sync.config(text=f"CHẶN TASK [{task}]: đã có trên Player hoặc chưa kiểm tra được thư mục.", fg=ModernTheme.ACCENT_RED)
                # Completed-round readiness is separate from permission to
                # acknowledge/start this exact folder again.
                if envelope is not None and not already_ready_here and shared.get("phase") != "preparing":
                    self.root.after(0, self.auto_ready_player_next_round)
                return
        if revision is not None:
            player_id = str(self.config.get("player_id", ""))
            threading.Thread(target=client.acknowledge, args=(revision, player_id), daemon=True).start()
        prefix = "[TEST màn hình] " if self.capture_test_mode() else ""
        self.lbl_player_sync.config(text=prefix + f"Đã đồng bộ Host · {self.selected_game_name()} · Ghi âm tự bật", fg=ModernTheme.ACCENT_GREEN)
        if envelope is not None and not already_ready_here and shared.get("phase") != "preparing":
            self.root.after(0, self.auto_ready_player_next_round)

    def _player_is_currently_ready_on_tracker(self):
        data = getattr(getattr(self, "tracker", None), "latest_data", None)
        if not isinstance(data, dict) or data.get("current_session"):
            return False
        pid = str(self.config.get("player_id", "")).strip()
        if not pid:
            return False
        for idx, member in enumerate(data.get("members", [])):
            if isinstance(member, dict) and str(member.get("player_id", "")).strip() == pid:
                return self.current_member_ready(member, data.get("host"), idx)
        return False

    def synced_settings_ready(self, *, allow_finished_task=False):
        if not getattr(self, "_sync_required", False):
            return True
        client = self._sync_client
        fresh = bool(client and client.last_seen_at and time.monotonic() - client.last_seen_at < 6
                    and not client.last_error and self._shared_settings
                    and self._sync_applied_revision == client.current_revision
                    and self._sync_applied_instance == client.instance_id)
        task = self._shared_settings.get("task_id")
        mode_matches = (self._shared_settings.get("test_mode", False)
                        == bool(getattr(self, "_room_test_mode", False)))
        if not (fresh and mode_matches and task):
            return False
        if not be.is_task_already_recorded(task)[0]:
            return True
        return (allow_finished_task and getattr(self, "_player_ready_after_round", None)
                == (self._player_connection_generation, self._player_round_token, task))

    @staticmethod
    def valid_task_id(task_id):
        return bool(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", str(task_id)))

    def owned_odx_window(self):
        if be.find_unmanaged_odx_window():
            return None
        hwnd = be.find_odx_window()
        return hwnd if hwnd and be.is_managed_odx_window(hwnd) else None

    def odx_gui_executable(self):
        from odx_runtime import odx_compatibility_error
        minimum = get_current_version_info().get("min_odx_version")
        if minimum:
            error = odx_compatibility_error(be.ODX_ROOT, minimum)
            if error:
                raise RuntimeError(error)
        # Own the actual GUI PID. The package bootstrap can spawn it and exit
        # before the job assignment, leaving a visible but unowned window.
        for relative in (("bin", "odx-app.exe"), ("Odx Capture.exe",)):
            executable = os.path.join(be.ODX_ROOT, *relative)
            if os.path.isfile(executable):
                return executable
        raise FileNotFoundError(f"Không tìm thấy Odx Capture tại: {be.ODX_ROOT}")

    def cancel_player_ready(self, cancel_connection=False):
        """Stop pending readiness work without pretending its worker has exited."""
        event = getattr(self, "_ready_cancel_event", None)
        if event is not None:
            event.set()
        if cancel_connection:
            event = getattr(self, "_connection_cancel_event", None)
            if event is not None:
                event.set()

    def player_ready_request_allowed(self, generation, round_token, player_id,
                                     operation_token, connecting=False):
        """A worker-safe guard: no widget reads and no dependency on window visibility."""
        if (not self.is_running or self.current_mode != "PLAYER"
                or generation != self._player_connection_generation
                or round_token != self._player_round_token):
            return False
        if any(getattr(self, name, False) for name in (
                "is_player_recording", "p_counting_down", "is_validating",
                "_player_validation_failed", "is_recording", "is_counting_down",
                "is_stopping", "is_updating", "capture_state_unknown", "is_host_opening")):
            return False
        if (getattr(self.follower, "current_recording", None)
                or getattr(self.follower, "last_armed", None)):
            return False
        tracker_data = getattr(getattr(self, "tracker", None), "latest_data", None)
        if isinstance(tracker_data, dict) and tracker_data.get("current_session"):
            return False
        if not self.synced_settings_ready(allow_finished_task=True):
            return False
        configured_id = str(self.config.get("player_id", player_id)).strip()
        if not player_id or configured_id != player_id:
            return False
        if connecting:
            return operation_token == self._connection_operation_token
        return (operation_token == self._ready_operation_token
                and not self.is_connecting)

    def select_task_id(self, task_id):
        self.cancel_prepared_host_stop()
        self.task_id_override = task_id
        self.active_task_id = task_id
        batch = self.combo_batch.get().strip()
        prefix = batch if batch.endswith(("-", "_")) else batch + "-"
        suffix = task_id[len(prefix):] if task_id.startswith(prefix) else ""
        match = re.fullmatch(r"([A-Za-z_-]*(\d+))(?:-fix\d+)?", suffix)
        if match:
            self.ent_subtask.delete(0, "end")
            self.ent_subtask.insert(0, match.group(1))
            self.ent_start_num.delete(0, "end")
            self.ent_start_num.insert(0, str(int(match.group(2))))
        self.ent_full_task.delete(0, "end")
        self.ent_full_task.insert(0, task_id)
        self.update_task_id_preview()

    def clear_log(self):
        self.txt_log.delete("1.0", "end")

    # ==================================================================
    # SYSTEM HEALTH BACKGROUND CHECKS
    # ==================================================================
    def start_system_health_checks(self):
        def _check_loop():
            try:
                version = be.get_odx_version_display()
                self.post_ui(self.badge_odx.config, text=f"Odx: [{version}]", bg=ModernTheme.ACCENT_GREEN_DIM, fg="#6EE7B7")
                self.log(f"Odx Engine ({version}): {be.ODX_ROOT}", "SYSTEM")
                admin = be.is_admin()
                self.post_ui(
                    self.badge_admin.config,
                    text="Admin: [OK]" if admin else "Admin: [CẦN]",
                    bg=ModernTheme.ACCENT_GREEN_DIM if admin else ModernTheme.ACCENT_RED_DIM,
                    fg="#6EE7B7" if admin else "#FCA5A5",
                )
                ok, message = be.sync_system_clock()
                self.post_ui(
                    self.badge_ntp.config,
                    text="NTP: [OK]" if ok else "NTP: [CHƯA XÁC NHẬN]",
                    bg=ModernTheme.ACCENT_GREEN_DIM if ok else ModernTheme.ACCENT_AMBER_DIM,
                    fg="#6EE7B7" if ok else "#FCD34D",
                )
                self.log(message, "NTP")
            except Exception as exc:
                self.log(f"Kiểm tra hệ thống: {exc}", "WARN")
            while self.is_running:
                game = self.selected_game_running()
                self.post_ui(
                    self.badge_game.config,
                    text="Game: [ĐANG CHẠY]" if game else "Game: [CHƯA MỞ]",
                    bg=ModernTheme.ACCENT_GREEN_DIM if game else ModernTheme.BG_CARD_LIGHT,
                    fg="#6EE7B7" if game else ModernTheme.TEXT_MUTED,
                )
                if self.odx_opened and self.current_mode == "HOST":
                    host_proc = getattr(self, "_host_process", None)
                    exit_code = host_proc.poll() if host_proc is not None else None
                    if exit_code is not None and not be.find_odx_window():
                        self.post_ui(self.host_odx_exited, exit_code)
                    elif time.monotonic() - getattr(self, "odx_launch_time", 0) > 10 and not be.find_odx_window():
                        if not self.operation_busy():
                            self.post_ui(self.reset_host_to_unopened_state)
                        else:
                            self.log("Không tìm thấy cửa sổ Odx khi đang xử lý; giữ trạng thái để tránh mất dữ liệu.", "WARN")
                time.sleep(3)
        threading.Thread(target=_check_loop, daemon=True).start()

    def host_odx_exited(self, exit_code):
        if not self.is_running or self.current_mode != "HOST" or not self.odx_opened:
            return
        detail = f"Odx đã thoát trên Host (mã 0x{exit_code & 0xffffffff:08X})"
        self.log(detail, "ERROR")
        self._transition_token += 1
        self._host_process = None
        self.is_stopping = False
        self.is_validating = False
        self.is_recording = False
        self.is_counting_down = False
        self.reset_host_to_unopened_state()
        if hasattr(self, "lbl_host_status"):
            self.lbl_host_status.config(text=f"{detail} - HÃY MỞ LẠI ODX CAPTURE", fg=ModernTheme.ACCENT_RED)

    # ==================================================================
    # HOST CONTROLLER WORKFLOW
    # ==================================================================
    def reset_batch_params_to_default(self):
        """Reset toàn bộ thông số subtask, start_num, total về mặc định ban đầu (S01, 1, 15)"""
        if hasattr(self, "ent_subtask"):
            self.ent_subtask.delete(0, "end")
            self.ent_subtask.insert(0, "S01")
        if hasattr(self, "ent_start_num"):
            self.ent_start_num.delete(0, "end")
            self.ent_start_num.insert(0, "1")
        if hasattr(self, "ent_total"):
            self.ent_total.delete(0, "end")
            self.ent_total.insert(0, "15")
        if hasattr(self, "var_autoincrement"):
            self.var_autoincrement.set(True)

        self.sub_task = "S01"
        self.start_num = 1
        self.total_tasks = 15
        self.fix_counter = 0
        self.abort_state = None
        self.hide_host_choices()
        self.pending_fix_task = ""
        self.pending_next_task = ""

    def on_batch_selected(self, event=None):
        if self.operation_busy():
            return
        self.task_id_override = None
        sel = self.combo_batch.get().strip()
        if sel != self.current_batch:
            self.current_batch = sel
            self.reset_batch_params_to_default()
            self.save_current_task_config()
            self.update_task_id_preview()
            self.restore_progress_task()
            self.log(f"Đã chuyển sang Batch: [{sel}] (đặt lại về Task con: S01, Số: 1)", "CONFIG")
        else:
            self.update_task_id_preview()

    def add_batch_dialog(self):
        if self.operation_busy():
            return
        name = simpledialog.askstring("Thêm Batch Mới", "Nhập tên Batch mới (Ví dụ: AMRF-518- hoặc batch3-ASRM):", parent=self.root)
        if name and name.strip():
            name = name.strip()
            if name not in self.batch_list:
                self.batch_list.append(name)
                self.combo_batch["values"] = self.batch_list
            self.combo_batch.set(name)
            self.current_batch = name
            self.task_id_override = None

            # Reset ngay lập tức toàn bộ thông số về mặc định: Task con S01, Số 1, Tổng 15
            self.reset_batch_params_to_default()

            self.save_current_task_config()
            self.update_task_id_preview()
            self.log(f"★ Đã thêm Batch mới [{name}] & TỰ ĐỘNG RESET toàn bộ thông số về mặc định: Task con: S01, Số: 1, Tổng: 15!", "CONFIG")

    def delete_current_batch(self):
        if self.operation_busy():
            return
        self.task_id_override = None
        cur = self.combo_batch.get().strip()
        if not cur:
            return
        if len(self.batch_list) <= 1:
            messagebox.showwarning("Không thể xóa", "Phải giữ lại ít nhất 1 Batch trong danh sách!")
            return

        confirm = messagebox.askyesno("Xác nhận xóa", f"Bạn có chắc muốn xóa Batch '{cur}' khỏi danh sách?")
        if confirm:
            if cur in self.batch_list:
                self.batch_list.remove(cur)
            new_val = self.batch_list[0]
            self.combo_batch["values"] = self.batch_list
            self.combo_batch.set(new_val)
            self.current_batch = new_val
            self.save_current_task_config()
            self.update_task_id_preview()
            self.log(f"Đã xóa Batch: [{cur}], chuyển sang: [{new_val}]", "CONFIG")

    def update_task_id_preview(self, event=None):
        if self.operation_busy():
            return
        if event is not None:
            self.task_id_override = None
        batch = self.combo_batch.get().strip() if hasattr(self, "combo_batch") else self.current_batch
        subtask = self.ent_subtask.get().strip() if hasattr(self, "ent_subtask") else self.sub_task

        if not subtask:
            try:
                num = int(self.ent_start_num.get().strip()) if hasattr(self, "ent_start_num") else 1
                subtask = f"S{str(num).zfill(2)}"
            except Exception:
                subtask = "S01"

        if not batch:
            tid = subtask
        elif batch.endswith("-") or batch.endswith("_"):
            tid = f"{batch}{subtask}"
        else:
            tid = f"{batch}-{subtask}"

        tid = self.task_id_override or tid
        self.active_task_id = tid
        if hasattr(self, "ent_full_task"):
            cur_txt = self.ent_full_task.get().strip()
            if self.root.focus_get() != self.ent_full_task and cur_txt != tid:
                self.ent_full_task.delete(0, "end")
                self.ent_full_task.insert(0, tid)

        # Kiem tra xem task_id nay da tung duoc quay va co du lieu chua
        exists, exist_path = be.is_task_already_recorded(tid)
        if hasattr(self, "lbl_task_display"):
            if exists:
                self.lbl_task_display.config(text=f"⚠️ [ĐÃ CÓ TRÊN MÁY]: {tid}!", fg="#EF4444")
                if hasattr(self, "ent_full_task"):
                    self.ent_full_task.config(fg="#EF4444")
            else:
                self.lbl_task_display.config(text=f"[✓ Task mới: {tid}]", fg="#10B981")
                if hasattr(self, "ent_full_task"):
                    self.ent_full_task.config(fg="#10B981")

        self.save_current_task_config()
        # Tu dong cap nhat vao Odx Capture va config
        if self.valid_task_id(tid) and self.odx_opened and self.current_mode == "HOST" and self.owned_odx_window():
            be.set_task_box(tid)

    def _schedule_task_preview(self, event=None):
        if self._debounce_task_after is not None:
            try:
                self.root.after_cancel(self._debounce_task_after)
            except Exception:
                pass
        self._debounce_task_after = self.root.after(250, self._run_debounced_task_preview)

    def _run_debounced_task_preview(self):
        self._debounce_task_after = None
        self.update_task_id_preview(event=True)

    def _schedule_start_num_sync(self, event=None):
        if self._debounce_task_after is not None:
            try:
                self.root.after_cancel(self._debounce_task_after)
            except Exception:
                pass
        self._debounce_task_after = self.root.after(250, self._run_debounced_start_num_sync)

    def _run_debounced_start_num_sync(self):
        self._debounce_task_after = None
        self.on_start_num_changed()

    def on_start_num_changed(self, event=None):
        if self.operation_busy():
            return
        if hasattr(self, "ent_start_num") and hasattr(self, "ent_subtask"):
            raw_num = self.ent_start_num.get().strip()
            if raw_num.isdigit() and int(raw_num) > 0:
                cur_sub = self.ent_subtask.get().strip()
                m = re.fullmatch(r"([A-Za-z_-]*)(\d+)", cur_sub)
                if m:
                    prefix_part, digits_part = m.group(1), m.group(2)
                    width = max(2, len(digits_part))
                else:
                    prefix_part, width = ("S" if not cur_sub else cur_sub), 2
                new_sub = f"{prefix_part}{str(int(raw_num)).zfill(width)}"
                if cur_sub != new_sub:
                    self.ent_subtask.delete(0, "end")
                    self.ent_subtask.insert(0, new_sub)
        self.update_task_id_preview(event=True)

    def _schedule_full_task_edit(self, event=None):
        if self._debounce_full_task_after is not None:
            try:
                self.root.after_cancel(self._debounce_full_task_after)
            except Exception:
                pass
        self._debounce_full_task_after = self.root.after(250, self._run_debounced_full_task_edit)

    def _run_debounced_full_task_edit(self):
        self._debounce_full_task_after = None
        self.on_full_task_manual_edit()

    def _schedule_player_info_change(self, event=None):
        if self._debounce_player_after is not None:
            try:
                self.root.after_cancel(self._debounce_player_after)
            except Exception:
                pass
        self._debounce_player_after = self.root.after(300, self._run_debounced_player_info_change)

    def _run_debounced_player_info_change(self):
        self._debounce_player_after = None
        self.on_player_info_change()

    def on_full_task_manual_edit(self, event=None):
        if self.operation_busy():
            return
        custom_id = self.ent_full_task.get().strip()
        if custom_id:
            self.task_id_override = custom_id
            self.active_task_id = custom_id
            if not self.valid_task_id(custom_id):
                self.lbl_task_display.config(text="Mã Task chứa ký tự không hợp lệ", fg="#EF4444")
                return
            if self.odx_opened and self.current_mode == "HOST" and self.owned_odx_window():
                be.set_task_box(custom_id)
            else:
                be.set_clipboard(custom_id)
            exists, exist_path = be.is_task_already_recorded(custom_id)
            if hasattr(self, "lbl_task_display"):
                if exists:
                    self.lbl_task_display.config(text=f"⚠️ [ĐÃ CÓ TRÊN MÁY]: {custom_id}!", fg="#EF4444")
                    self.ent_full_task.config(fg="#EF4444")
                else:
                    self.lbl_task_display.config(text=f"[✓ Task mới: {custom_id}]", fg="#10B981")
                    self.ent_full_task.config(fg="#10B981")
            self.save_current_task_config()

    def btn_auto_add_fix(self):
        if self.operation_busy():
            return
        if not getattr(self, "odx_opened", False):
            messagebox.showwarning(
                "Chưa mở Odx Capture",
                "Bạn phải nhấn nút '[🖥 Mở Odx Capture (Tạo Room)]' trước tiên!\n\nNếu chưa mở Odx Capture, các thao tác sau đó sẽ bị khóa hoàn toàn."
            )
            return
        cur_id = self.ent_full_task.get().strip() if hasattr(self, "ent_full_task") else self.active_task_id
        try:
            next_fix = be.get_next_available_fix_task_id(cur_id or self.active_task_id)
        except (OSError, RuntimeError, ValueError) as exc:
            self.log(f"Chưa chọn được mã -fix: {exc}", "ERROR")
            self.lbl_host_status.config(text=f"CHƯA CHỌN ĐƯỢC TASK -FIX: {exc}", fg=ModernTheme.ACCENT_RED)
            return
        self.task_id_override = next_fix
        self.active_task_id = next_fix
        if hasattr(self, "ent_full_task"):
            self.ent_full_task.delete(0, "end")
            self.ent_full_task.insert(0, next_fix)
        be.set_clipboard(next_fix)
        self.update_task_id_preview()
        self.log(f"Đã tự động tạo mã Task Sửa Lỗi an toàn (tránh trùng): [{next_fix}]!", "FIX")

    def btn_inject_task_id(self):
        if self.operation_busy():
            return
        if not self.owned_odx_window():
            self.log("Không có cửa sổ Odx do tool quản lý để điền mã task.", "WARN")
            return
        if not getattr(self, "odx_opened", False):
            messagebox.showwarning(
                "Chưa mở Odx Capture",
                "Bạn phải nhấn nút '[🖥 Mở Odx Capture (Tạo Room)]' trước tiên!\n\nNếu chưa mở Odx Capture, các thao tác sau đó sẽ bị khóa hoàn toàn."
            )
            return
        self.update_task_id_preview()
        be.set_task_box(self.active_task_id)
        exists, exist_path = be.is_task_already_recorded(self.active_task_id)
        if exists:
            self.log(f"⚠️ CẢNH BÁO: Task ID [{self.active_task_id}] ĐÃ TỒN TẠI TRÊN MÁY! Có thể bị Odx từ chối hoặc đè file.", "WARN")
            messagebox.showwarning(
                "Cảnh báo: Trùng mã Task",
                f"Task ID [{self.active_task_id}] ĐÃ CÓ DỮ LIỆU TRÊN MÁY!\n({exist_path})\n\n"
                f"Nếu Odx báo lỗi kẹt, hãy bấm nút '+ Sửa lỗi (-fix)' để tự động tạo đuôi sửa lỗi (ví dụ: {self.active_task_id}-fix1)."
            )
        else:
            self.log(f"Đã tự động gửi Task ID: [{self.active_task_id}] vào Odx Capture & Clipboard!", "TASK")
            messagebox.showinfo("Đã điền Task ID", f"Đã gửi mã Task: [{self.active_task_id}]\nvào Odx Capture và bộ nhớ tạm (Clipboard)!\n\nNếu ô Task ID trên Odx chưa cập nhật, bạn chỉ cần bấm chuột vào ô Task ID trên Odx rồi bấm Ctrl+V.")

    def increment_task_number(self):
        if not self.var_autoincrement.get():
            return
        self.task_id_override = None

        # 1. Increment subtask if it ends with numbers
        sub = self.ent_subtask.get().strip()
        m = re.search(r'(\d+)$', sub)
        if m:
            digits = m.group(1)
            next_val = int(digits) + 1
            new_digits = str(next_val).zfill(len(digits))
            new_sub = sub[:m.start(1)] + new_digits
            self.ent_subtask.delete(0, "end")
            self.ent_subtask.insert(0, new_sub)

        # 2. Increment start_num
        try:
            c_num = int(self.ent_start_num.get().strip())
            self.ent_start_num.delete(0, "end")
            self.ent_start_num.insert(0, str(c_num + 1))
        except Exception:
            pass

        self.update_task_id_preview()
        self.save_current_task_config()
        self.log(f"Đã tự động tăng sang task tiếp theo: [{self.active_task_id}]", "AUTO")

    def host_apply_room_code(self):
        if self.operation_busy():
            return
        rcode = self.ent_host_room.get().strip().upper()
        if self.valid_room_code(rcode):
            self.room_code = rcode
            be.set_clipboard(self.room_code)
            self.log(f"ĐÃ ÁP DỤNG MÃ PHÒNG HOST: [{self.room_code}]! Đã tự động copy vào Clipboard.", "HOST")
            self.start_host_room_tracking(self.room_code)
        else:
            messagebox.showwarning("Mã không hợp lệ", "Mã phòng phải gồm đúng 6 ký tự chữ/số (Ví dụ: UNJQEV)!")

    def copy_room_code(self):
        code = self.ent_host_room.get().strip().upper() if hasattr(self, "ent_host_room") else self.room_code
        if self.valid_room_code(code):
            be.set_clipboard(code)
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(code)
            except Exception:
                pass
            self.log(f"Đã sao chép mã phòng [{code}] vào Clipboard.", "HOST")
            messagebox.showinfo("Đã sao chép", f"Mã phòng: {code}\nHãy gửi cho 3 thành viên còn lại!")
        else:
            self.log("Chưa có mã phòng được xác nhận; hãy chờ tool tạo room xong.", "WAIT")

    def unlock_host_controls(self):
        """Mở khóa điều khiển sau khi đã xác nhận mã phòng thật của Odx."""
        self.odx_opened = True
        self.odx_launch_time = time.monotonic()
        if hasattr(self, "btn_open_odx"):
            self.btn_open_odx.config(
                text=f"✓ Room {self.room_code}", bg="#059669", activebackground="#047857", state="normal"
            )
        if hasattr(self, "btn_host_start"):
            self.btn_host_start.config(state="normal", bg="#059669", fg="#FFFFFF")
        if hasattr(self, "btn_host_emergency"):
            self.btn_host_emergency.config(state="disabled", bg="#DC2626", fg="#FFFFFF")
        if hasattr(self, "btn_inject_task"):
            self.btn_inject_task.config(state="normal", bg="#2563EB", fg="#FFFFFF")
        if hasattr(self, "btn_auto_fix"):
            self.btn_auto_fix.config(state="normal", bg="#D97706", fg="#FFFFFF")
        if hasattr(self, "lbl_host_status"):
            self.lbl_host_status.config(
                text=f"{'[TEST MÀN HÌNH] ' if self.capture_test_mode() else ''}ROOM [{self.room_code}] ĐÃ XÁC NHẬN - CHỜ TỐI THIỂU {self.expected_players()} MÁY",
                fg=ModernTheme.ACCENT_GREEN
            )
        self.log(f"Đã xác nhận phòng [{self.room_code}]. Chờ tối thiểu {self.expected_players()} máy; mọi thành viên trong phòng đều phải sẵn sàng.", "SUCCESS")

    def reset_host_to_unopened_state(self):
        """Khóa toàn bộ thao tác, reset nút Mở Odx, xóa mã phòng và slot khi Odx bị tắt/dọn sạch"""
        self.cancel_host_room_creation()
        self.cancel_player_ready(cancel_connection=True)
        self.stop_settings_sync()
        self.odx_opened = False
        self.room_code = ""
        self._room_test_mode = None
        self.is_recording = False
        self.is_counting_down = False
        self.is_in_cooldown = False
        self.rec_start_time = 0
        self.abort_state = None
        self.hide_host_choices()
        self._pending_stop_action = None
        self._pending_stop_task = ""
        self.capture_state_unknown = False
        self._pending_sync_start_task = None
        self._stop_confirmation_failed = False
        self._start_command_sent = False
        self._transition_token += 1
        self._player_connection_generation += 1
        self.player_connection_active = False
        self._ready_inflight = False

        if hasattr(self, "btn_open_odx"):
            self.btn_open_odx.config(
                text="🖥 Mở Odx Capture (Tạo Room)",
                bg=ModernTheme.ACCENT_BLUE,
                activebackground=ModernTheme.ACCENT_BLUE_HOVER,
                state="normal"
            )
        if hasattr(self, "ent_host_room"):
            self.ent_host_room.delete(0, "end")

        if hasattr(self, "btn_host_start"):
            self.btn_host_start.config(state="disabled", bg="#1E293B", fg="#64748B")
        if hasattr(self, "btn_host_emergency"):
            self.btn_host_emergency.config(state="disabled", bg="#1E293B", fg="#64748B")
        if hasattr(self, "btn_inject_task"):
            self.btn_inject_task.config(state="disabled", bg="#1E293B", fg="#64748B")
        if hasattr(self, "btn_auto_fix"):
            self.btn_auto_fix.config(state="disabled", bg="#1E293B", fg="#64748B")

        if hasattr(self, "lbl_host_status"):
            self.lbl_host_status.config(
                text="⚠️ BƯỚC 1: HÃY BẤM NÚT [MỞ ODX CAPTURE (TẠO ROOM)] TRƯỚC TIÊN!",
                fg=ModernTheme.ACCENT_AMBER
            )
        if hasattr(self, "lbl_timer"):
            self.lbl_timer.config(text="00:00 / 04:00 (±5s)")

        if hasattr(self, "slot_labels"):
            for i, lbl in enumerate(self.slot_labels):
                lbl.config(text=f"Slot {i+1}: Trống...", fg=ModernTheme.TEXT_MUTED, bg=ModernTheme.BG_CARD_LIGHT)

        # Reset ca ben Player tab neu dang ton tai
        if hasattr(self, "btn_p_connect"):
            self.btn_p_connect.config(text="🚀 KẾT NỐI VÀO PHÒNG (TỰ ĐỘNG 100%)", bg="#059669", state="normal")
        if hasattr(self, "lbl_p_status"):
            self.lbl_p_status.config(text="CHƯA KẾT NỐI - HÃY NHẬP MÃ PHÒNG VÀ BẤM KẾT NỐI", fg=ModernTheme.ACCENT_AMBER)
        if hasattr(self, "p_slot_labels"):
            for i, lbl in enumerate(self.p_slot_labels):
                lbl.config(text=f"Slot {i+1}: Chờ...", fg=ModernTheme.TEXT_MUTED)

        if self.tracker:
            self.tracker.stop()
            self.tracker = None

        if self.overlay:
            self.overlay.clear()

    @staticmethod
    def valid_room_code(code):
        return bool(re.fullmatch(r"[A-Z0-9]{6}", str(code or "").strip()))

    def cancel_host_room_creation(self):
        event = getattr(self, "_host_room_cancel_event", None)
        if event:
            event.set()
        self._host_launch_generation = getattr(self, "_host_launch_generation", 0) + 1
        self.is_host_opening = False

    def host_open_odx(self):
        if self.operation_busy():
            return
        if self.room_code and not self.room_capture_mode_matches():
            self.log("Chế độ TEST đã đổi; hãy đóng tool rồi mở lại để tạo room mới.", "ERROR")
            return
        if not self.hotkeys_ready:
            messagebox.showerror("Chưa sẵn sàng", "Bộ bảo vệ phím nóng chưa hoạt động. Hãy đợi hoặc khởi động lại tool.")
            return
        existing = be.find_odx_window()
        if be.find_unmanaged_odx_window() or (existing and not be.is_managed_odx_window(existing)):
            messagebox.showwarning("Odx đang được mở bên ngoài", "Hãy đóng cửa sổ Odx đang mở rồi mở lại bằng tool. Tool sẽ không nhận điều khiển hoặc dừng phiên bên ngoài.")
            return
        self.follower.check_new_lines()
        if self.follower.current_recording or self.follower.last_armed:
            self.log("Odx đang quay hoặc đếm ngược; chưa tạo lại phòng.", "WAIT")
            return
        self.update_task_id_preview()
        if not existing:
            try:
                exe_path = self.odx_gui_executable()
            except (FileNotFoundError, RuntimeError) as exc:
                messagebox.showerror("Lỗi", str(exc))
                return
        else:
            exe_path = None

        # Reuse a managed window on retry; never kill a room just because the
        # operator clicked this button again.
        self._host_launch_generation = getattr(self, "_host_launch_generation", 0) + 1
        self._room_test_mode = self.capture_test_mode()
        self._room_game_selection = self.selected_game()
        generation = self._host_launch_generation
        cancel_event = threading.Event()
        self._host_room_cancel_event = cancel_event
        self.is_host_opening = True
        self.odx_opened = False
        self.room_code = ""
        self.set_task_controls_enabled(False)
        for name in ("btn_host_start", "btn_host_emergency"):
            widget = getattr(self, name, None)
            if widget:
                widget.config(state="disabled")
        self.btn_open_odx.config(text="⏳ ĐANG MỞ / TẠO ROOM...", state="disabled", bg=ModernTheme.ACCENT_AMBER)
        self.ent_host_room.delete(0, "end")
        self.ent_host_room.insert(0, "ĐANG TẠO...")
        self.lbl_host_status.config(text="ĐANG TỰ ĐỘNG TẠO ROOM - CHƯA XÁC NHẬN MÃ PHÒNG", fg=ModernTheme.ACCENT_AMBER)
        if self.tracker:
            self.tracker.pause_hud()
        if not existing:
            self.follower.reset_to_end()
        else:
            # Keep the cursor, but never treat an earlier room event as proof
            # that this request completed. An existing room is read from the UI.
            self.follower.room_code = None
        try:
            if not existing:
                process = getattr(self, "_host_process", None)
                if process is None or process.poll() is not None:
                    ok, error = self.prepare_selected_capture_launch(self.capture_test_mode())
                    if not ok:
                        raise RuntimeError(error)
                    be.set_task_box(self.active_task_id)
                    self.log(f"Đang mở Odx Capture ({os.path.basename(exe_path)}) và tạo phòng...", "HOST")
                    self._host_process = be.register_managed_process(subprocess.Popen([exe_path], cwd=be.ODX_ROOT))
            else:
                self.log("Đang kiểm tra phòng hiện tại hoặc tự bấm [Tạo room] trên Odx...", "HOST")
            threading.Thread(target=self.wait_host_room_created, args=(generation, cancel_event), daemon=True).start()
        except Exception as exc:
            self.finish_host_room_creation(generation, "", f"Không khởi chạy được Odx/tạo phòng: {exc}")

    def host_room_creation_status(self, generation, message, tag):
        if generation != self._host_launch_generation or not self.is_host_opening:
            return
        self.log(message, tag)
        self.lbl_host_status.config(text=str(message), fg=ModernTheme.ACCENT_RED if tag == "ERROR" else ModernTheme.ACCENT_AMBER)

    def wait_host_room_created(self, generation, cancel_event):
        def current():
            return (self.is_running and generation == self._host_launch_generation
                    and not cancel_event.is_set())

        def room_code_supplier():
            if not current():
                return ""
            self.follower.check_new_lines()
            code = str(getattr(self.follower, "room_code", "") or "").strip().upper()
            return code if self.valid_room_code(code) else ""

        def on_status(message, tag):
            if current():
                self.post_ui(self.host_room_creation_status, generation, message, tag)

        code, error = "", "Không xác nhận được mã phòng. Có thể bấm nút tạo room để thử lại."
        try:
            if not current():
                return
            self.configure_capture_mode_for_room(bool(self._room_test_mode), current)
            worker = be.host_auto_create_room(on_status=on_status, cancel_event=cancel_event,
                                              room_code_supplier=room_code_supplier)
            if worker is None:
                raise RuntimeError("Không khởi chạy được luồng tự tạo phòng.")
            worker.join()
            if not current():
                return
            confirmed = getattr(worker, "room_code", "") if getattr(worker, "success", False) else ""
            code = str(confirmed or "").strip().upper()
            if not self.valid_room_code(code):
                code = ""
                error = str(getattr(worker, "error", "") or error)
            elif not self.owned_odx_window():
                code, error = "", "Cửa sổ Odx đã đóng hoặc quyền sở hữu thay đổi trước khi xác nhận phòng."
        except Exception as exc:
            error = str(exc)
        if current():
            self.post_ui(self.finish_host_room_creation, generation, code, error)

    def finish_host_room_creation(self, generation, code, error=""):
        if generation != self._host_launch_generation or not self.is_running:
            return
        event = getattr(self, "_host_room_cancel_event", None)
        if event and event.is_set():
            return
        self.is_host_opening = False
        if not self.valid_room_code(code):
            self.odx_opened = False
            self.room_code = ""
            self.ent_host_room.delete(0, "end")
            self.btn_open_odx.config(text="↻ THỬ TẠO ROOM LẠI", state="normal", bg=ModernTheme.ACCENT_BLUE)
            self.lbl_host_status.config(text=f"CHƯA TẠO ĐƯỢC ROOM: {error}", fg=ModernTheme.ACCENT_RED)
            if self.tracker:
                self.tracker.stop()
                self.tracker = None
            self.log(f"Tự tạo phòng chưa hoàn tất: {error}", "ERROR")
            return
        self.room_code = code
        self.ent_host_room.delete(0, "end")
        self.ent_host_room.insert(0, code)
        self.set_task_controls_enabled(True)
        self.unlock_host_controls()
        be.set_clipboard(code)
        be.set_task_box(self.active_task_id)
        self.log(f"Mã phòng [{code}] đã được xác nhận và sao chép vào Clipboard.", "HOST")
        self.ensure_host_hotkey_priority(force=True)
        self.start_host_room_tracking(code)

    def _format_member_slot_style(self, member, host_id, index, *, uppercase_ready=True):
        state = str(member.get("state") or "").strip().casefold()
        data = getattr(getattr(self, "tracker", None), "latest_data", None)
        session_active = isinstance(data, dict) and bool(data.get("current_session"))
        local_recording = self.is_recording if self.current_mode == "HOST" else self.is_player_recording
        if state == "recording" or (not state and session_active and local_recording):
            return "● ĐANG QUAY", "#F87171", "#2A1218", "#991B1B"
        if state == "starting":
            return "⏳ Chuẩn bị", "#38BDF8", "#0C1F33", "#1D4ED8"
        if state in {"saving", "stopping", "processing"}:
            return "⏳ Đang lưu", "#C084FC", "#1E1533", "#6D28D9"
        if self.current_member_ready(member, host_id, index):
            return ("✓ SẴN SÀNG" if uppercase_ready else "✓ Sẵn sàng"), ModernTheme.ACCENT_GREEN, "#0C2420", "#14532D"
        return ("● Đang chờ" if uppercase_ready else "● Chờ"), ModernTheme.ACCENT_AMBER, "#231B0E", "#78350F"

    def _refresh_roster_slots(self):
        data = getattr(getattr(self, "tracker", None), "latest_data", None)
        if not isinstance(data, dict) or not isinstance(data.get("members"), list):
            return
        host_id = data.get("host")
        members = data["members"]
        is_host_mode = self.current_mode == "HOST"
        labels = getattr(self, "slot_labels" if is_host_mode else "p_slot_labels", ())
        empty_text = "Trống..." if is_host_mode else "Chờ..."
        for idx, lbl in enumerate(labels):
            if idx < len(members):
                m = members[idx]
                pname = str(m.get("name") or m.get("player_id"))
                is_h = (str(m.get("player_id")) == str(host_id) or (idx == 0 and not host_id))
                tag = "[H] " if is_h else ""
                st, col, bg_slot, bd_slot = self._format_member_slot_style(
                    m, host_id, idx, uppercase_ready=is_host_mode
                )
                lbl.config(text=f"{tag}{pname} · {st}", fg=col, bg=bg_slot, highlightbackground=bd_slot)
            else:
                lbl.config(
                    text=f"Slot {idx + 1}: {empty_text}", fg=ModernTheme.TEXT_MUTED,
                    bg=ModernTheme.BG_CARD_ALT, highlightbackground=ModernTheme.BORDER,
                )

    def start_host_room_tracking(self, room_code):
        if self.tracker:
            self.tracker.stop()

        def _on_roster_update(rc, host_id, members):
            def _update():
                try:
                    ready_cnt = sum(self.current_member_ready(m, host_id, idx) for idx, m in enumerate(members))
                    expected = self.room_expected_players(members)

                    # Update UI slot cards with exact live states (recording / saving / ready / waiting)
                    for idx in range(len(self.slot_labels)):
                        if idx < len(members):
                            m = members[idx]
                            pname = str(m.get("name") or m.get("player_id"))
                            is_h = (str(m.get("player_id")) == str(host_id) or (idx == 0 and not host_id))
                            tag = "[H] " if is_h else ""
                            st, col, bg_slot, bd_slot = self._format_member_slot_style(
                                m, host_id, idx, uppercase_ready=True
                            )
                            self.slot_labels[idx].config(
                                text=f"{tag}{pname} · {st}", fg=col, bg=bg_slot, highlightbackground=bd_slot
                            )
                        else:
                            self.slot_labels[idx].config(
                                text=f"Slot {idx+1}: Trống...", fg=ModernTheme.TEXT_MUTED,
                                bg=ModernTheme.BG_CARD_ALT, highlightbackground=ModernTheme.BORDER,
                            )

                    if self.operation_busy() or self.is_in_cooldown or self.abort_state:
                        return
                    tracker_ready = (self.tracker.is_all_ready(expected=self.expected_players())
                                     if self.tracker and callable(getattr(self.tracker, "is_all_ready", None)) else True)
                    all_ready = ready_cnt == expected and tracker_ready
                    if all_ready:
                        self.lbl_host_status.config(text=f"ĐỦ {expected}/{expected} NGƯỜI SẴN SÀNG - F10 ĐỂ BẮT ĐẦU", fg=ModernTheme.ACCENT_GREEN)
                    else:
                        self.lbl_host_status.config(text=f"Đang chờ thành viên ({ready_cnt}/{expected} sẵn sàng)...", fg=ModernTheme.ACCENT_AMBER)
                except Exception:
                    pass
            try:
                self.post_ui(_update)
            except Exception:
                pass

        self.tracker = be.RoomTracker(room_code, overlay=self.overlay, on_change_callback=_on_roster_update,
                                      expected_players=self.expected_players(), follower=self.follower)
        self.tracker.start()

    def wait_to_start_host_task(self, detail):
        self._pending_sync_start_task = self.active_task_id
        self.btn_host_emergency.config(state="normal")
        if self.tracker:
            self.tracker.pause_hud()
        text = f"CHỜ QUAY [{self.active_task_id}] · {detail} · F10: HỦY CHỜ"
        self.lbl_host_status.config(text=text, fg=ModernTheme.ACCENT_AMBER)
        self.overlay.show_roster_hud(text, fg_color="#F59E0B")

    def host_trigger_start(self, *, wait_for_ready=False):
        if self.current_mode != "HOST" or not self.odx_opened:
            self.log("Hãy mở Odx Capture ở chế độ HOST trước khi bắt đầu.", "WARN")
            return
        if self.operation_busy() or self.is_in_cooldown:
            self.log("Đang quay, lưu hoặc nghỉ giữa các task; chưa thể bắt đầu.", "WAIT")
            return
        try:
            self.config.update(self.read_shared_controls())
        except (ValueError, TypeError) as exc:
            self.log(f"Thông số quay không hợp lệ: {exc}", "ERROR")
            return
        if self.configured_task_total() is None:
            messagebox.showwarning("Tổng task không hợp lệ", "Tổng số task phải là số nguyên lớn hơn 0.")
            return
        if self.batch_complete():
            self.lbl_host_status.config(text=self.completion_text(), fg=ModernTheme.ACCENT_GREEN)
            self._refresh_batch_progress_ui()
            self.log(self.completion_text(), "PROGRESS")
            return
        if not self.hotkeys_ready:
            self.ensure_host_hotkey_priority()
            self.log("Bộ xử lý F10 đang khởi tạo hoặc chờ xác nhận; chưa phát lệnh quay.", "WAIT")
            return
        if not self.ensure_host_hotkey_priority():
            self.log("Đang xác nhận F10 đi qua Auto-Pilot; chưa phát lệnh quay.", "WAIT")
            return
        if be.find_unmanaged_odx_window():
            self.log("Một cửa sổ Odx bên ngoài tool có thể nhận phím nóng toàn cục. Hãy đóng cửa sổ đó trước khi quay.", "ERROR")
            return
        if not self.room_capture_mode_matches():
            self.log("Nguồn quay chưa được xác nhận; giữ nguyên Odx và thử Làm mới kết nối. Đổi chế độ cần đóng/mở lại tool.", "ERROR")
            return
        if not self.capture_test_mode() and not self.selected_game_running():
            self.log("Game chưa chạy; chưa phát lệnh quay.", "WARN")
            return
        hwnd = be.find_odx_window()
        if not hwnd:
            self.log("Không tìm thấy cửa sổ Odx Capture; chưa phát lệnh quay.", "WARN")
            return
        if not be.is_managed_odx_window(hwnd):
            self.log("Cửa sổ Odx hiện tại không do tool khởi chạy; chưa nhận quyền điều khiển.", "ERROR")
            return
        room_data = self.tracker.latest_data if self.tracker else None
        if self.tracker and (self.tracker.last_error or self.tracker.last_success_at is None
                             or time.monotonic() - self.tracker.last_success_at > 10):
            self.log(f"Trạng thái phòng chưa xác nhận: {self.tracker.last_error or 'dữ liệu đã cũ'}", "WARN")
            return
        if not room_data or not isinstance(room_data.get("members"), list):
            self.log("Chưa xác nhận trạng thái phòng; hãy chờ kết nối trước khi bắt đầu.", "WARN")
            return
        members = room_data["members"]
        host_id = room_data.get("host")
        try:
            roster = self.start_roster_identity(room_data)
        except ValueError as exc:
            self.log(str(exc), "WARN")
            return
        if room_data.get("current_session"):
            detail = "Odx đang xử lý round trước"
            if wait_for_ready:
                self.wait_to_start_host_task(detail)
            self.log(detail, "WAIT")
            return
        unready = [str(m.get("name") or m.get("player_id")) for idx, m in enumerate(members)
                   if not ((str(m.get("player_id")) == str(host_id)) or (idx == 0 and not host_id))
                   and not self.current_member_ready(m, host_id, idx)]
        expected = self.room_expected_players(members)
        if (len(members) < self.expected_players() or unready
                or not self.tracker.is_all_ready(expected=self.expected_players())):
            ready_count = sum(self.current_member_ready(m, host_id, idx) for idx, m in enumerate(members))
            if len(members) < self.expected_players():
                detail = f"Phòng có {len(members)}/{expected} máy; còn thiếu {expected - len(members)} máy vào phòng."
            elif unready:
                detail = "Player chưa sẵn sàng: " + ", ".join(unready) + "."
            else:
                detail = "Phòng hoặc thành viên còn bận; chưa xác nhận sẵn sàng."
            self.log(detail, "WARN")
            if wait_for_ready:
                self.wait_to_start_host_task(f"{ready_count}/{expected} SẴN SÀNG")
            else:
                self.overlay.show_roster_hud(f"{ready_count}/{expected} SAN SANG - CHUA BAT DAU", fg_color="#EF4444")
            return
        self.update_task_id_preview()
        if not self.valid_task_id(self.active_task_id):
            messagebox.showwarning("Mã Task không hợp lệ", "Chỉ dùng chữ, số, dấu gạch dưới và gạch ngang (tối đa 128 ký tự).")
            return
        exists, path = be.is_task_already_recorded(self.active_task_id)
        if exists:
            self._pending_sync_start_task = None
            self._sync_start_after = None
            self.btn_host_emergency.config(state="disabled")
            self.original_task_before_abort = re.sub(r"-fix\d+$", "", self.active_task_id)
            self.show_abort_choices()
            self.log(f"CHẶN QUAY TRÙNG [{self.active_task_id}]: {path}. Chọn F11 để dùng mã -fix mới.", "WARN")
            return
        start_guard = dict(room=self.room_code, roster=roster, minimum=self.expected_players(),
                           players=roster[1] - {roster[0]}, server=None, settings=None)
        if getattr(self, "_sync_required", False):
            server = self._sync_server
            if server is None or server.room_code != self.room_code or server.host_id != str(host_id):
                self.log("Đang khởi tạo đồng bộ Host; hãy chờ trước khi bắt đầu.", "WAIT")
                return
            try:
                if getattr(self, "_sync_start_task", None) != self.active_task_id or getattr(self, "_sync_start_after", None) is None:
                    import secrets
                    self._sync_start_task = self.active_task_id
                    self._sync_start_after = time.monotonic()
                    self._sync_start_nonce = secrets.token_hex(16)
                    self.plan_action_prompt(self.active_task_id, renew=True)
                settings = self.host_settings_snapshot()
                revision = server.publish(settings)
                waiting = {str(m.get("player_id")) for m in members
                           if str(m.get("player_id")) != str(host_id)} - server.applied_players(revision, after=self._sync_start_after)
            except (ValueError, OSError) as exc:
                self.log(f"Chưa đồng bộ cấu hình: {exc}", "ERROR")
                return
            if waiting:
                self.wait_to_start_host_task("CHỜ PLAYER ĐỒNG BỘ")
                self.log(f"Chờ Player áp dụng cấu hình bản {revision}: {', '.join(sorted(waiting))}.", "WAIT")
                return
            start_guard.update(server=server, settings=settings, revision=revision,
                               instance=server.instance_id, after=self._sync_start_after,
                               nonce=self._sync_start_nonce)
        task_id = self.active_task_id
        self._round_audit_task = task_id
        self._round_audit_nonce = getattr(self, "_sync_start_nonce", None)
        self._round_audit_players = {str(member.get("player_id")): str(member.get("name") or member.get("player_id"))
                                     for member in members if str(member.get("player_id")) != str(host_id)}
        self.plan_action_prompt(task_id)
        self.original_task_before_abort = re.sub(r"-fix\d+$", "", task_id)
        self.target_duration = self.round_target_duration(task_id)
        self.rec_start_time = 0
        self._round_start_epoch = None
        self._scheduled_start_at = None
        self._scheduled_start_task = ""
        self._stop_elapsed = None
        self.follower.last_armed = None
        self.follower.current_stopped = None
        self.follower.last_round_result = None
        self.follower.last_all_ok = None
        self.follower.last_kept_path = None
        self.follower.task_in_use_error = None
        self.follower.id_conflict = None
        self.follower.clock_drift_error = None
        self.abort_state = None
        self.hide_host_choices()
        self._transition_token += 1
        token = self._transition_token
        start_guard["token"] = token
        self._host_start_guard = start_guard
        self._start_command_sent = False
        self._pending_sync_start_task = None
        self._sync_start_after = None
        self._round_test_mode = self.capture_test_mode()
        self.is_counting_down = True
        self.set_task_controls_enabled(False)
        self.btn_host_start.config(state="disabled")
        self.btn_host_emergency.config(state="normal")
        if self.tracker:
            self.tracker.pause_hud()
        self.lbl_host_status.config(text=f"ĐANG CHỜ ODX XÁC NHẬN QUAY [{task_id}]...", fg=ModernTheme.ACCENT_AMBER)
        self.overlay.show_pending_recording(task_id)
        threading.Thread(target=self.prepare_host_start, args=(token, task_id), daemon=True).start()

    def prepare_host_start(self, token, task_id):
        may_have_started = False
        try:
            if not self.is_running or token != self._transition_token:
                return
            guard = getattr(self, "_host_start_guard", None)
            injection = be.set_task_box(task_id)
            if injection:
                injection.join(timeout=8)
            if not injection or injection.is_alive() or not getattr(injection, "success", False):
                raise RuntimeError("Chưa xác nhận ô Task ID trên Odx; không phát lệnh quay.")
            if not self.is_running or token != self._transition_token:
                return
            hwnd = self.owned_odx_window()
            if not hwnd or not be.is_managed_odx_window(hwnd) or not self.room_capture_mode_matches():
                raise RuntimeError("Odx hoặc nguồn quay thay đổi; không phát lệnh quay.")
            if not self.capture_test_mode() and not self.selected_game_running():
                raise RuntimeError("Game hoặc Odx đã đóng; không phát lệnh quay.")
            if not self.tracker or not self.tracker.is_all_ready(expected=self.expected_players()):
                raise RuntimeError("Trạng thái phòng thay đổi trong lúc chuẩn bị; chưa phát lệnh quay.")
            if (self.tracker.latest_data or {}).get("current_session"):
                raise RuntimeError("Phòng vẫn đang xử lý round trước; chưa phát lệnh quay.")
            if not self.ensure_host_hotkey_priority():
                raise RuntimeError("Chưa xác nhận quyền xử lý F10 trước Odx; chưa phát lệnh quay.")
            with self._action_lock:
                if not self.is_running or token != self._transition_token:
                    return
                exists, path = be.is_task_already_recorded(task_id)
                if exists:
                    self.post_ui(self.finish_start_collision, token, task_id, path)
                    return
                self.check_prepared_start(guard, task_id)
                if not self.is_running or token != self._transition_token:
                    return
                self._start_command_sent = True
                may_have_started = True
                if not be.send_toggle_hotkey(hwnd):
                    raise RuntimeError("Không gửi được lệnh F10")
        except Exception as exc:
            self.post_ui(self.finish_start, token, task_id, False, str(exc), may_have_started)
            return
        self.watch_start(token, task_id)

    def finish_start_collision(self, token, task_id, path):
        if not self.is_running or token != self._transition_token:
            return
        self._transition_token += 1
        self.is_counting_down = False
        self._start_command_sent = False
        self._pending_sync_start_task = None
        self._sync_start_after = None
        self.rec_start_time = 0
        self._scheduled_start_at = None
        self._scheduled_start_task = ""
        self.capture_state_unknown = False
        self.set_task_controls_enabled(True)
        self.btn_host_start.config(state="normal")
        self.btn_host_emergency.config(state="disabled")
        self.show_abort_choices()
        self.log(f"CHẶN QUAY TRÙNG [{task_id}]: {path}. Chưa gửi F10; dữ liệu cũ được giữ nguyên.", "WARN")

    def _get_recording_start(self, task_id):
        path_for = getattr(self.follower, "capture_path_for", None)
        expected_path = path_for(task_id) if callable(path_for) else None
        if expected_path:
            try:
                return be.get_recording_start_time(task_id, expected_capture_path=expected_path)
            except TypeError:
                return be.get_recording_start_time(task_id)
        return be.get_recording_start_time(task_id)

    def watch_start(self, token, task_id):
        deadline = time.monotonic() + 25
        error = "Chưa xác định được mốc bắt đầu ghi thật của Odx."
        while self.is_running and token == self._transition_token and time.monotonic() < deadline:
            host_proc = getattr(self, "_host_process", None)
            if host_proc is not None and host_proc.poll() is not None and not self.owned_odx_window():
                error = f"Odx đã thoát trên Host (mã 0x{host_proc.poll() & 0xffffffff:08X})."
                break
            self.follower.check_new_lines()
            if self.follower.current_recording == task_id:
                started_at = self._get_recording_start(task_id)
                if started_at is not None:
                    self.post_ui(self.finish_start, token, task_id, True, "", True, started_at)
                    return
            if self.follower.current_recording and self.follower.current_recording != task_id:
                error = f"Odx đang quay mã khác: {self.follower.current_recording}"
                break
            stopped = self.follower.current_stopped
            if stopped and stopped[0] == task_id:
                self.post_ui(self.finish_start_stopped, token, task_id)
                return
            errors = [getattr(self.follower, name, None) for name in
                      ("task_in_use_error", "id_conflict", "clock_drift_error")]
            if any(errors):
                error = str(next(err for err in errors if err))
                break
            time.sleep(0.1)
        self.post_ui(self.finish_start, token, task_id, False, error)

    def finish_start_stopped(self, token, task_id):
        if token == self._transition_token and self.is_running:
            self.is_counting_down = False
            self.request_host_stop("emergency")

    def finish_start(self, token, task_id, success, error, may_have_started=True, started_at=None):
        if token != self._transition_token or not self.is_running:
            return
        self.is_counting_down = False
        if success:
            self.begin_confirmed_recording(task_id, started_at)
            return
        self.log(f"Không thể bắt đầu task [{task_id}]: {error}", "ERROR")
        self.lbl_host_status.config(text=f"KHÔNG BẮT ĐẦU: {error}", fg=ModernTheme.ACCENT_RED)
        if not may_have_started or (not self.follower.current_recording and not self.follower.last_armed and any(
                getattr(self.follower, name, None) for name in ("task_in_use_error", "id_conflict", "clock_drift_error"))):
            self.set_task_controls_enabled(True)
            self.btn_host_start.config(state="normal")
            self.btn_host_emergency.config(state="disabled")
            if self.tracker:
                self.tracker.resume_hud()
            return
        # Cancel an armed countdown too; do not leave an unobserved capture behind.
        self.capture_state_unknown = True
        self.request_host_stop("emergency")

    def begin_confirmed_recording(self, task_id, started_at=None):
        if self.is_recording:
            return
        if getattr(self, "_prepared_host_stop_key", None) != (self._transition_token, task_id):
            self.cancel_prepared_host_stop()
        self._round_test_mode = bool(getattr(self, "_room_test_mode", False))
        anchor = time.monotonic() if started_at is None else float(started_at)
        if self._round_start_epoch is None or self._scheduled_start_at != anchor:
            self._round_start_epoch = time.time() + anchor - time.monotonic()
        self.active_task_id = task_id
        self.plan_action_prompt(task_id)
        self.task_id_override = task_id
        self.target_duration = self.round_target_duration(task_id)
        if anchor > time.monotonic():
            self._scheduled_start_at = anchor
            self._scheduled_start_task = task_id
            self.is_counting_down = True
            self.rec_start_time = 0
            self.show_host_pending_clock(task_id, anchor)
            self.prepare_host_stop_if_needed(0)
            return
        self._scheduled_start_at = None
        self._scheduled_start_task = ""
        self.is_counting_down = False
        self.is_recording = True
        self.capture_state_unknown = False
        self.rec_start_time = anchor
        self.set_task_controls_enabled(False)
        self.btn_host_start.config(state="disabled")
        self.btn_host_emergency.config(state="normal")
        if self.tracker:
            self.tracker.pause_hud()
        self.lbl_host_status.config(text=f"● ĐANG QUAY [{task_id}] - F10: DỪNG KHẨN CẤP", fg=ModernTheme.ACCENT_GREEN)
        self._set_round_progress(0.0)
        self._refresh_roster_slots()
        self.log(f"Odx đã xác nhận bắt đầu task [{task_id}].", "RECORD")
        self.prepare_host_stop_if_needed(0)

    def show_host_pending_clock(self, task_id, anchor=None):
        remaining = max(0, anchor - time.monotonic()) if anchor is not None else None
        self.lbl_timer.config(text="CHỜ GHI" if remaining is None else f"ĐẾM NGƯỢC {remaining:.1f}s")
        self.lbl_host_status.config(text=f"ODX ĐANG CHUẨN BỊ [{task_id}]", fg=ModernTheme.ACCENT_AMBER)
        self.overlay.show_pending_recording(task_id, remaining)

    def capture_elapsed(self):
        if self.rec_start_time <= 0:
            return 0.0
        stopped = getattr(self.follower, "current_stopped", None)
        stop_at = (getattr(self.follower, "current_stopped_at", None)
                   if stopped and stopped[0] == self.active_task_id else None)
        end = stop_at if stop_at is not None else time.monotonic()
        return max(0.0, end - self.rec_start_time)

    def cancel_prepared_host_stop(self):
        prepared = getattr(self, "_prepared_host_stop", None)
        self._prepared_host_stop = None
        self._prepared_host_stop_key = None
        self._prepared_host_stop_attempted = False
        if prepared is not None:
            try:
                prepared.cancel()
            except Exception:
                pass

    def prepare_host_stop_if_needed(self, elapsed):
        # Keep the native stop action warm from the countdown onward so F10
        # can stop at any point in the round, including well before its target.
        if (not (self.is_recording or self.is_counting_down) or self.is_stopping
                or not 0 <= elapsed < self.target_duration
                or getattr(self, "_prepared_host_stop_attempted", False)):
            return
        self._prepared_host_stop_attempted = True
        prepare = getattr(be, "prepare_recording_stop", None)
        if prepare is None:
            return
        task, token = self.active_task_id, self._transition_token
        hwnd = self.owned_odx_window()
        if not hwnd:
            return

        def current():
            return (self.is_running and self.current_mode == "HOST"
                    and self._transition_token == token and self.active_task_id == task
                    and (self.is_recording or self.is_counting_down) and not self.is_stopping
                    and self.follower.current_recording == task)
        try:
            self._prepared_host_stop = prepare(self.follower, task, hwnd=hwnd,
                                              can_prepare=current)
            self._prepared_host_stop_key = (token, task)
        except Exception as exc:
            self.log(f"Chưa chuẩn bị được lệnh dừng [{task}]: {exc}; vẫn xác minh khi đủ giờ.", "WARN")

    def take_prepared_host_stop(self, task, native_only=False):
        prepared = getattr(self, "_prepared_host_stop", None)
        key = getattr(self, "_prepared_host_stop_key", None)
        if prepared is not None and key == (self._transition_token, task):
            try:
                claimed = prepared.claim(native_only=True) if native_only else prepared.claim()
                if claimed:
                    self._prepared_host_stop = None
                    self._prepared_host_stop_key = None
                    return prepared
            except Exception:
                pass
        self.cancel_prepared_host_stop()
        return None

    def host_trigger_emergency_stop(self):
        if self.current_mode != "HOST" or not self.odx_opened:
            return
        if self._pending_sync_start_task:
            self._pending_sync_start_task = None
            self._sync_start_after = None
            self.btn_host_emergency.config(state="disabled")
            self.log("Đã hủy yêu cầu quay đang chờ đồng bộ; chưa gửi F10.", "CANCEL")
            text = "ĐÃ HỦY CHỜ QUAY - F10 ĐỂ BẮT ĐẦU"
            self.lbl_host_status.config(text=text, fg=ModernTheme.ACCENT_AMBER)
            self.overlay.show_roster_hud(text, fg_color="#F59E0B")
            if self.tracker:
                self.tracker.resume_hud()
            return
        if self.is_stopping or self.is_validating or self.is_updating:
            self.log("Đang chờ Odx hoàn tất; không gửi thêm F10.", "WAIT")
            return
        if self.capture_state_unknown or self._stop_confirmation_failed:
            self.log("Chưa xác nhận trạng thái Odx; không gửi lại F10. Hãy kiểm tra Odx hoặc đóng tiến trình do tool quản lý.", "ERROR")
            return
        if self.is_recording or self.is_counting_down:
            self.is_in_cooldown = False
            action = "emergency" if self.is_counting_down or self.capture_elapsed() < self.target_duration else "validate"
            self.request_host_stop(action)

    def has_round_finished(self, task_id):
        result = self.follower.last_round_result
        # Local "done: kept" reports "ok" before the room finishes its round.
        return bool(result and result[0] == task_id and not self.follower.current_recording
                    and str(result[1]).strip().lower() not in ("", "ok"))

    def wait_capture_finished(self, task_id, timeout=30):
        deadline = time.monotonic() + timeout
        while self.is_running and time.monotonic() < deadline:
            self.follower.check_new_lines()
            if self.has_round_finished(task_id):
                return True
            if self.follower.current_recording and self.follower.current_recording != task_id:
                return False
            time.sleep(0.1)
        return False

    def request_host_stop(self, action, received_at=None):
        with self._action_lock:
            if self.is_stopping:
                return
            task_id = self.active_task_id
            prepared = self.take_prepared_host_stop(task_id, native_only=received_at is not None or action == "emergency")
            preparing_without_capture = self.is_counting_down and not self._start_command_sent and not self.follower.current_recording
            allow_armed = self._start_command_sent
            self._transition_token += 1
            token = self._transition_token
            self.is_stopping = True
            self.is_counting_down = False
            self._pending_stop_action = action
            self._pending_stop_task = task_id
            self._stop_elapsed = self.capture_elapsed()
            received_elapsed = (max(0, received_at - self.rec_start_time)
                                if received_at is not None and self.rec_start_time > 0 else self._stop_elapsed)
            self._scheduled_start_at = None
            self._scheduled_start_task = ""
        if preparing_without_capture:
            if prepared is not None:
                prepared.cancel()
            self.post_ui(self.finish_host_stop, token, task_id, True, action)
            return

        def display_request():
            if not self.is_running or token != self._transition_token:
                return
            self.btn_host_start.config(state="disabled")
            self.btn_host_emergency.config(state="disabled")
            self.set_task_controls_enabled(False)
            stop_label = "ĐANG DỪNG KHẨN CẤP" if action == "emergency" else "ĐANG KẾT THÚC"
            self.lbl_host_status.config(text=f"{stop_label} [{task_id}] - CHỜ ODX...", fg=ModernTheme.ACCENT_AMBER)
            path = "đã chuẩn bị sẵn" if prepared is not None else "đang khởi tạo"
            self.log(f"Yêu cầu kết thúc [{task_id}]; bộ xử lý {path}; mốc nhận lệnh {received_elapsed:.3f}s.", "WAIT")
        self.post_ui(display_request)

        def on_status(message, tag="WAIT"):
            def display():
                if (self.is_running and token == self._transition_token and self.is_stopping
                        and self._pending_stop_task == task_id):
                    self.lbl_host_status.config(text=str(message), fg=ModernTheme.ACCENT_AMBER)
                    self.log(message, tag)
            self.post_ui(display)

        def _worker():
            try:
                if not self.is_running or token != self._transition_token:
                    return
                hwnd = self.owned_odx_window()
                if not hwnd:
                    ok = False
                else:
                    stop_options = {"prepared": prepared} if prepared is not None else {}
                    ok = be.stop_recording_verified(
                        self.follower, task_id, hwnd=hwnd, timeout=30, allow_armed=allow_armed,
                        can_stop=lambda: (self.is_running and token == self._transition_token
                                          and self.owned_odx_window() == hwnd), on_status=on_status,
                        **stop_options)
                if ok and action in ("emergency", "reset", "close"):
                    ok = self.wait_capture_finished(task_id)
                self.post_ui(self.finish_host_stop, token, task_id, bool(ok), action)
            except Exception as exc:
                self.log(f"Lỗi khi dừng Odx: {exc}", "ERROR")
                self.post_ui(self.finish_host_stop, token, task_id, False, action)
            finally:
                if prepared is not None:
                    try:
                        prepared.cancel()
                    except Exception:
                        pass

        threading.Thread(target=_worker, daemon=True).start()

    def finish_host_stop(self, token, task_id, success, action):
        if token != self._transition_token or not self.is_running:
            return
        self.is_stopping = False
        if not success:
            self._stop_confirmation_failed = True
            self.capture_state_unknown = True
            self._closing = False
            self.btn_host_emergency.config(state="disabled")
            self.lbl_host_status.config(text="CHƯA XÁC NHẬN KẾT THÚC - HÃY KIỂM TRA ODX", fg=ModernTheme.ACCENT_RED)
            self.log("Chưa xác nhận Odx kết thúc; giữ nguyên task và thời gian, không lặp lệnh có thể bật quay lại. Odx được giữ mở.", "ERROR")
            return
        self.cancel_prepared_host_stop()
        final_elapsed = self.capture_elapsed()
        self.is_recording = False
        self._stop_confirmation_failed = False
        self.is_counting_down = False
        self._start_command_sent = False
        self.capture_state_unknown = False
        self._round_start_epoch = None
        self._pending_stop_action = None
        self._pending_stop_task = ""
        self.rec_start_time = 0
        self._scheduled_start_at = None
        self._scheduled_start_task = ""
        self.follower.current_recording = None
        self.follower.current_stopped = None
        self.follower.last_armed = None
        self.overlay.clear()
        self.lbl_timer.config(text=format_recording_clock(final_elapsed, self.target_duration))
        self._set_round_progress(0.0)
        self._refresh_roster_slots()
        self.btn_host_emergency.config(state="disabled")
        if self.tracker:
            self.tracker.resume_hud()
        if action == "close":
            self.shutdown_now()
            return
        if action == "reset":
            self.reset_host_task()
            return
        if action == "emergency":
            self.set_task_controls_enabled(True)
            self.btn_host_start.config(state="normal")
            self.show_abort_choices()
            self.schedule_auto_ntp_sync(task_id)
            return
        self.is_validating = True
        threading.Thread(target=self.run_post_capture_validation, args=(task_id, token), daemon=True).start()

    def host_cancel_and_reset(self):
        if self.is_stopping or self.is_validating or self.is_updating:
            self.log("Đang dừng/lưu dữ liệu; hãy chờ hoàn tất trước khi đặt lại.", "WAIT")
            return
        if self.is_recording or self.is_counting_down or getattr(self, "capture_state_unknown", False):
            if self.capture_state_unknown or self._stop_confirmation_failed:
                self.log("Chưa xác nhận trạng thái Odx; chưa thể đặt lại task hoặc gửi thêm F10.", "WAIT")
                return
            self.request_host_stop("reset")
            return
        self.reset_host_task()

    def reset_host_task(self):
        if self.is_recording or self.is_counting_down or self.is_stopping:
            return
        self.cancel_prepared_host_stop()
        self._transition_token += 1
        self.is_in_cooldown = False
        self.abort_state = None
        self.hide_host_choices()
        self._pending_sync_start_task = None
        self._sync_start_after = None
        self.set_task_controls_enabled(True)
        base_id = re.sub(r"-fix\d+$", "", self.original_task_before_abort or self.active_task_id)
        self.select_task_id(base_id)
        self.btn_host_start.config(state="normal" if self.odx_opened else "disabled")
        self.btn_host_emergency.config(state="disabled")
        self.lbl_host_status.config(text=f"SẴN SÀNG: [{base_id}] - BẤM F10 ĐỂ QUAY", fg=ModernTheme.ACCENT_GREEN)
        self.overlay.clear()
        self.log(f"Đã đặt lại task [{base_id}] sau khi xác nhận dừng.", "CANCEL")

    def host_choose_option(self, choice):
        if self.abort_state != "AWAITING_CHOICE" or self.operation_busy():
            return
        if choice not in ("FIX", "NEXT", "CANCEL"):
            return
        self._pending_sync_start_task = None
        self._sync_start_after = None
        self._sync_start_nonce = None
        task_id = {"FIX": self.pending_fix_task, "NEXT": self.pending_next_task,
                   "CANCEL": self.original_task_before_abort}[choice]
        self.abort_state = None
        self.hide_host_choices()
        self.select_task_id(task_id)
        self.btn_host_start.config(state="normal" if self.odx_opened else "disabled")
        self.btn_host_emergency.config(state="disabled")
        self.lbl_host_status.config(text=f"ĐÃ CHỌN [{task_id}]", fg=ModernTheme.ACCENT_AMBER)
        self.overlay.clear()
        self.log(f"Đã chọn quay [{task_id}].", "TASK")
        self.host_trigger_start(wait_for_ready=True)
        if self.tracker and not (self.abort_state or self._pending_sync_start_task or self.operation_busy()):
            self.tracker.resume_hud()

    def show_abort_choices(self):
        base_id = re.sub(r"-fix\d+$", "", self.active_task_id)
        self.original_task_before_abort = base_id
        try:
            self.pending_fix_task = be.get_next_available_fix_task_id(base_id)
        except (OSError, RuntimeError, ValueError) as exc:
            self.abort_state = None
            self.pending_fix_task = ""
            self.hide_host_choices()
            self.lbl_host_status.config(text=f"CHƯA KIỂM TRA ĐƯỢC TASK - CHƯA CHO PHÉP QUAY: {exc}", fg=ModernTheme.ACCENT_RED)
            self.log(f"Không xác định được mã -fix chưa sử dụng: {exc}", "ERROR")
            return
        match = re.search(r"(\d+)$", base_id)
        self.pending_next_task = (base_id[:match.start(1)] + str(int(match.group(1)) + 1).zfill(len(match.group(1)))
                                  if match else base_id + "-next")
        self.abort_state = "AWAITING_CHOICE"
        panel = getattr(self, "frame_host_choices", None)
        if panel is not None:
            panel.pack(fill="x", padx=12, pady=(0, 8))
        if self.tracker:
            self.tracker.pause_hud()
        text = (f"F11: QUAY -FIX [{self.pending_fix_task}]\n"
                f"F10: QUAY TASK TIẾP [{self.pending_next_task}]\n"
                f"F9: QUAY TASK GỐC [{base_id}]")
        self.lbl_host_status.config(text=text, fg=ModernTheme.ACCENT_AMBER)
        self.overlay.show_roster_hud(text, fg_color="#F59E0B")
        self.log(text, "TASK")

    def wait_player_audits(self, task_id, token):
        if not getattr(self, "_sync_required", False):
            return True, None
        if getattr(self, "_round_audit_task", None) != task_id:
            return False, "Chưa xác nhận danh sách kiểm định của round này."
        players = dict(getattr(self, "_round_audit_players", {}))
        if not players:
            return True, None
        nonce = getattr(self, "_round_audit_nonce", None)
        server = self._sync_server
        if not server or not callable(getattr(server, "audit_results", None)) or not re.fullmatch(r"[0-9a-f]{32}", str(nonce or "")):
            return False, "Chưa khởi tạo kênh nhận kiểm định Player; cần cập nhật cùng bản trên mọi máy."
        deadline, next_notice = time.monotonic() + 120, 0
        while self.is_running and token == self._transition_token:
            if self._sync_server is not server:
                return False, "Phiên đồng bộ đã đổi; không dùng kết quả kiểm định cũ."
            results = server.audit_results(task_id, nonce)
            if not isinstance(results, dict):
                return False, "Kết quả kiểm định Player không hợp lệ."
            failed = [(pid, results[pid]) for pid in players if pid in results and
                      (results[pid].get("passed") is False or results[pid].get("error"))]
            if failed:
                return False, "; ".join(f"Player {players[pid]} ({pid}) kiểm định FAIL: {result.get('error') or 'dữ liệu chưa đạt'}"
                                       for pid, result in failed)
            waiting = [pid for pid in players if results.get(pid, {}).get("passed") is not True]
            if not waiting:
                self.log(f"Đã nhận kiểm định PASS đúng round [{task_id}] từ {len(players)} Player.", "AUDIT")
                return True, None
            now = time.monotonic()
            if now >= deadline:
                return False, "Chưa nhận kiểm định PASS từ Player: " + ", ".join(players[pid] for pid in waiting)
            if now >= next_notice:
                next_notice = now + 5
                self.log(f"Chờ kiểm định Player [{task_id}]: {', '.join(players[pid] for pid in waiting)}. Chưa tăng tiến độ.", "WAIT")
            time.sleep(.2)
        return False, "Phiên kiểm định đã kết thúc."

    def _read_saved_duration(self, task_id):
        try:
            from odx_validation import capture_duration_seconds
            path_for = getattr(self.follower, "capture_path_for", None)
            target = path_for(task_id) if callable(path_for) else None
            if not target:
                target = os.path.join(be.ODX_ROOT, "data", "captures", str(task_id))
            return capture_duration_seconds(target)
        except Exception:
            return None

    def run_post_capture_validation(self, task_id, token=None):
        """Chờ Odx xác nhận ALL OK cho round; không chạy check-pass tự động."""
        if token is None:
            token = self._transition_token
        all_ok, error = False, None
        duration_seconds = None
        try:
            deadline = time.monotonic() + 120
            while self.is_running and token == self._transition_token and time.monotonic() < deadline:
                host_proc = getattr(self, "_host_process", None)
                if host_proc is not None and host_proc.poll() is not None and not self.owned_odx_window():
                    error = f"Odx đã thoát trên Host (mã 0x{host_proc.poll() & 0xffffffff:08X}); chưa nhận ALL OK."
                    break
                self.follower.check_new_lines()
                result = self.follower.last_round_result
                outcome = getattr(self.follower, "get_round_outcome", None)
                state, detail = outcome(task_id) if callable(outcome) else ("pending", "")
                if state in ("failed", "cancelled"):
                    error = detail or "Odx chưa xác nhận ALL OK cho round này."
                    break
                if (state == "all_ok" or (not callable(outcome) and
                        (self.follower.last_all_ok == task_id or (result and result[0] == task_id
                         and str(result[1]).strip().lower() == "all ok")))):
                    all_ok = True
                    break
                if result and result[0] == task_id and any(word in str(result[1]).lower() for word in ("failed", "record again", "not done")):
                    error = str(result[1])
                    break
                time.sleep(0.2)
            if not self.is_running or token != self._transition_token:
                return
            if all_ok:
                duration_seconds = self._read_saved_duration(task_id)
            elif not error:
                error = "Hết 120s chờ Odx xác nhận ALL OK cho round này."
        except Exception as exc:
            error = str(exc)
        is_pass = bool(all_ok and not error)
        if duration_seconds is None:
            self.post_ui(self.finish_validation, token, task_id, is_pass, all_ok, error)
        else:
            self.post_ui(self.finish_validation, token, task_id, is_pass, all_ok, error, duration_seconds)

    def finish_validation(self, token, task_id, is_pass, all_ok, error, duration_seconds=None):
        if token != self._transition_token or not self.is_running:
            return
        if (token, task_id) in self._completed_validation_tokens:
            return
        if duration_seconds is not None:
            self.lbl_timer.config(text=format_recording_clock(duration_seconds, self.target_duration))
            self.log(f"Thời lượng video Odx đã lưu [{task_id}]: {duration_seconds:.3f}s.", "RECORD")
        self.is_validating = False
        self.set_task_controls_enabled(True)
        self.btn_host_start.config(state="normal" if self.odx_opened else "disabled")
        if is_pass and all_ok and not error:
            if getattr(self, "_round_test_mode", False):
                self._completed_validation_tokens.add((token, task_id))
                self.log(f"[TEST] Odx báo ALL OK ({self.round_participant_count()} máy): [{task_id}]. Không ghi tiến độ sản xuất.", "SUCCESS")
                if self.var_autoincrement.get():
                    base = re.sub(r"-fix\d+$", "", task_id)
                    match = re.search(r"(\d+)$", base)
                    next_task = (base[:match.start(1)] + str(int(match.group(1)) + 1).zfill(len(match.group(1)))
                                 if match else base + "-next")
                    self.select_task_id(next_task)
                self.is_in_cooldown = True
                self.cooldown_tick(token, int(self.config.get("cooldown_between_rounds_seconds", 12)))
                self.schedule_auto_ntp_sync(task_id)
                return
            result, next_task = self.record_task_completion(task_id)
            if result == "failed":
                self.lbl_host_status.config(text="CHƯA LƯU ĐƯỢC TIẾN ĐỘ - GIỮ NGUYÊN TASK", fg=ModernTheme.ACCENT_RED)
                return
            self._completed_validation_tokens.add((token, task_id))
            if result == "duplicate":
                self.log(f"Task gốc [{task_id}] đã được tính vào tiến độ; không tăng lần hai.", "PROGRESS")
                return
            self.announced_all_ok.add(task_id)
            self.log(f"Odx báo ALL OK ({self.round_participant_count()} máy): [{task_id}].", "SUCCESS")
            self._refresh_batch_progress_ui()
            if next_task:
                self.select_task_id(next_task)
            self.schedule_auto_ntp_sync(task_id)
            if self.batch_complete():
                self.lbl_host_status.config(text=self.completion_text(), fg=ModernTheme.ACCENT_GREEN)
                self.log(self.completion_text(), "PROGRESS")
                return
            self.is_in_cooldown = True
            self.cooldown_tick(token, int(self.config.get("cooldown_between_rounds_seconds", 12)))
        else:
            detail = error or "Chưa nhận ALL OK từ Odx cho round này."
            self.lbl_host_status.config(text=f"CHƯA HOÀN TẤT [{task_id}]: {detail}", fg=ModernTheme.ACCENT_AMBER)
            self.log(f"Giữ nguyên task [{task_id}]: {detail}", "WARN")

    def cooldown_tick(self, token, seconds):
        if token != self._transition_token or not self.is_running or not self.is_in_cooldown:
            return
        if seconds <= 0:
            self.is_in_cooldown = False
            self.lbl_host_status.config(text=f"SẴN SÀNG: [{self.active_task_id}] - BẤM F10 ĐỂ QUAY", fg=ModernTheme.ACCENT_GREEN)
            return
        self.lbl_host_status.config(text=f"NGHỈ {seconds}s - TASK TIẾP: [{self.active_task_id}]", fg=ModernTheme.ACCENT_AMBER)
        self.root.after(1000, lambda: self.cooldown_tick(token, seconds - 1))

    # ------------------------------------------------------------------
    # PLAYER CONTROLLER WORKFLOW & CLIPBOARD HELPERS
    # ------------------------------------------------------------------
    def setup_entry_clipboard(self, entry, is_room_code=False):
        """Kích hoạt Ctrl+V, Ctrl+C, Ctrl+A và menu chuột phải (Dán/Sao chép/Cắt) cho ô nhập liệu."""
        menu = tk.Menu(entry, tearoff=0)

        def do_paste():
            txt = be.get_clipboard()
            if not txt:
                try:
                    txt = self.root.clipboard_get()
                except Exception:
                    txt = ""
            if not txt:
                return
            if is_room_code:
                import re
                m = re.search(r'[A-Za-z0-9]{6}', txt)
                paste_val = m.group(0).upper() if m else re.sub(r'[^A-Za-z0-9]', '', txt)[:6].upper()
                if paste_val:
                    entry.delete(0, "end")
                    entry.insert(0, paste_val)
                    if hasattr(self, "log"):
                        self.log(f"Đã dán mã phòng: [{paste_val}]", "PLAYER")
            else:
                try:
                    sel = entry.selection_get()
                    if sel:
                        entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
                except Exception:
                    pass
                entry.insert(tk.INSERT, txt)

        def do_copy():
            try:
                sel = entry.selection_get()
                if sel:
                    be.set_clipboard(sel)
                    self.root.clipboard_clear()
                    self.root.clipboard_append(sel)
            except Exception:
                val = entry.get()
                if val:
                    be.set_clipboard(val)
                    self.root.clipboard_clear()
                    self.root.clipboard_append(val)

        def do_cut():
            do_copy()
            try:
                entry.delete(tk.SEL_FIRST, tk.SEL_LAST)
            except Exception:
                entry.delete(0, "end")

        def do_select_all():
            entry.select_range(0, "end")
            entry.icursor("end")

        menu.add_command(label="📋 Dán (Paste)", command=do_paste)
        menu.add_command(label="📄 Sao chép (Copy)", command=do_copy)
        menu.add_command(label="✂ Cắt (Cut)", command=do_cut)
        menu.add_separator()
        menu.add_command(label="✔ Chọn tất cả (Select All)", command=do_select_all)

        def show_menu(event):
            menu.tk_popup(event.x_root, event.y_root)

        entry.bind("<Button-3>", show_menu)
        entry.bind("<Control-v>", lambda e: (do_paste(), "break")[1])
        entry.bind("<Control-V>", lambda e: (do_paste(), "break")[1])
        entry.bind("<Control-a>", lambda e: (do_select_all(), "break")[1])
        entry.bind("<Control-A>", lambda e: (do_select_all(), "break")[1])

    def player_paste_code(self):
        try:
            txt = be.get_clipboard()
            if not txt:
                try:
                    txt = self.root.clipboard_get()
                except Exception:
                    txt = ""
            txt = (txt or "").strip().upper()
            import re
            m = re.search(r'[A-Z0-9]{6}', txt)
            if m:
                code = m.group(0)
                self.ent_p_room.delete(0, "end")
                self.ent_p_room.insert(0, code)
                self.log(f"Đã dán mã phòng: [{code}]", "PLAYER")
            elif txt:
                cleaned = re.sub(r'[^A-Z0-9]', '', txt)
                if cleaned:
                    code = cleaned[:6]
                    self.ent_p_room.delete(0, "end")
                    self.ent_p_room.insert(0, code)
                    self.log(f"Đã dán mã phòng: [{code}]", "PLAYER")
                else:
                    self.log(f"Bộ nhớ tạm không chứa mã phòng hợp lệ: '{txt[:20]}'", "WARN")
            else:
                self.log("Bộ nhớ tạm (Clipboard) đang trống!", "WARN")
        except Exception as e:
            self.log(f"Lỗi khi dán mã từ Clipboard: {e}", "WARN")

    def on_player_info_change(self):
        if self.operation_busy():
            return
        pid = self.ent_p_id.get().strip() if hasattr(self, "ent_p_id") else ""
        pname = self.ent_p_name.get().strip() if hasattr(self, "ent_p_name") else ""
        self.config["player_id"] = pid
        self.config["player_name"] = pname
        self.save_config()
        if self.owned_odx_window():
            be.set_player_info(pid, pname)

    def player_apply_info_to_odx(self):
        if self.operation_busy():
            return
        pid = self.ent_p_id.get().strip() if hasattr(self, "ent_p_id") else ""
        pname = self.ent_p_name.get().strip() if hasattr(self, "ent_p_name") else ""
        self.config["player_id"] = pid
        self.config["player_name"] = pname
        self.save_config()
        if not self.owned_odx_window():
            self.log("Đã lưu thông tin cục bộ; hãy kết nối qua tool trước khi điền vào Odx.", "PLAYER")
            return
        be.set_player_info(pid, pname)
        self.log(f"Đã cập nhật Mã người chơi [{pid}] & Tên [{pname}] vào Odx Capture [OK]!", "PLAYER")
        messagebox.showinfo("Đã điền", f"Đã cập nhật vào Odx Capture:\n- Mã người chơi: {pid}\n- Tên người chơi: {pname}")

    def player_start_connection(self):
        failed = getattr(self, "_player_failed_audit", None)
        if (self.current_mode == "PLAYER" and self.player_connection_active
                and self._player_validation_failed and not self.operation_busy() and failed
                and failed[0] == self._player_connection_generation
                and failed[2] == self._player_round_token):
            self.begin_player_round_validation(*failed)
            return
        if self.player_connection_active and self._player_validation_failed and not self.operation_busy():
            self.cancel_player_ready(cancel_connection=True)
            self._player_connection_generation += 1
            if self.tracker:
                self.tracker.stop()
                self.tracker = None
            self.player_connection_active = False
            self._player_validation_failed = False
        if self.current_mode != "PLAYER" or self.operation_busy() or self.player_connection_active:
            self.log("Đang kết nối hoặc xử lý bản quay; không tạo kết nối trùng.", "WAIT")
            return
        rcode = self.ent_p_room.get().strip().upper()
        if len(rcode) != 6 or not rcode.isascii() or not rcode.isalnum():
            messagebox.showwarning("Mã phòng không hợp lệ", "Mã phòng phải gồm đúng 6 chữ/số ASCII.")
            return
        pid = self.ent_p_id.get().strip()
        pname = self.ent_p_name.get().strip()
        if not pid or not pname:
            messagebox.showwarning("Thiếu thông tin", "Hãy nhập Player ID và tên trước khi kết nối.")
            return
        self.config.update(player_id=pid, player_name=pname)
        if hasattr(self, "ent_sync_host"):
            self.config["sync_host_address"] = self.ent_sync_host.get().strip()
        if not self.save_config():
            return
        self.stop_settings_sync()
        self._player_connection_generation += 1
        generation = self._player_connection_generation
        self._connection_operation_token += 1
        operation_token = self._connection_operation_token
        self.cancel_player_ready(cancel_connection=True)
        cancel_event = threading.Event()
        self._connection_cancel_event = cancel_event
        self.is_connecting = True
        self._player_round_token = 0
        self._player_validation_token = None
        self._player_validation_failed = False
        self._player_failed_audit = None
        self._player_ready_after_round = None
        self._player_ready_confirmed_round = None
        self._player_odx_exit = None
        self._action_prompt_plans = {}
        self.player_connection_active = True
        self.btn_p_connect.config(state="disabled", text="ĐANG KẾT NỐI...")
        self.lbl_p_status.config(text=f"ĐANG KIỂM TRA PHÒNG [{rcode}]...", fg=ModernTheme.ACCENT_AMBER)
        self.follower.reset_to_end()
        round_token = self._player_round_token
        host_address = self.config.get("sync_host_address", "")

        def can_ready():
            return (not cancel_event.is_set() and self.player_ready_request_allowed(
                generation, round_token, pid, operation_token, connecting=True))

        def _status(message, tag):
            if (self.is_running and generation == self._player_connection_generation
                    and not cancel_event.is_set()):
                self.log(message, tag)
                self.post_ui(self.player_connection_status, generation, rcode, message, tag)

        def _worker():
            try:
                data = be.fetch_room_status(rcode)
                if not isinstance(data, dict) or data.get("error"):
                    raise RuntimeError(str(data.get("message") or data.get("error")) if isinstance(data, dict) else "Không nhận được trạng thái phòng")
                if generation != self._player_connection_generation or not self.is_running:
                    return
                if str(data.get("host") or "").strip() == pid:
                    raise RuntimeError(f"Player ID [{pid}] trùng với Host. Hãy nhập Player ID khác cho máy ảo rồi kết nối lại; giữ nguyên Odx đang mở.")
                def current():
                    return (self.is_running and generation == self._player_connection_generation
                            and not cancel_event.is_set())
                test_mode = False
                game_selection = self.selected_game()
                if getattr(self, "_sync_required", False):
                    host = str(data.get("host") or "")
                    if not host:
                        raise RuntimeError("Phòng chưa xác nhận danh tính Host; hãy thử kết nối lại.")
                    client = PlayerSettingsClient(rcode, host, host_address=host_address or None, timeout=1)
                    settings = None
                    deadline = time.monotonic() + 10
                    while current() and time.monotonic() < deadline:
                        envelope = client.fetch()
                        if envelope is not None:
                            settings = envelope["settings"]
                            break
                        time.sleep(.2)
                    if settings is None:
                        raise RuntimeError("Chưa lấy được cấu hình Host trước khi vào room; kiểm tra ô IP Host và cổng 45455.")
                    test_mode = settings.get("test_mode", False) is True
                    game_selection = settings.get("game_selection", game_selection)
                    if game_selection not in ("arma3", "arma-reforger"):
                        raise RuntimeError("Game đồng bộ từ Host không hợp lệ.")
                if not current():
                    return
                existing = be.find_odx_window()
                if be.find_unmanaged_odx_window() or (existing and not be.is_managed_odx_window(existing)):
                    raise RuntimeError("Odx đang mở bên ngoài tool. Hãy đóng cửa sổ đó rồi kết nối lại qua tool.")
                be.set_player_info(pid, pname)
                be.set_clipboard(rcode)
                if not existing:
                    exe = self.odx_gui_executable()
                    ok, error = self.prepare_selected_capture_launch(test_mode, game_selection)
                    if not ok:
                        raise RuntimeError(error)
                    if not current():
                        return
                    self.player_proc = be.register_managed_process(subprocess.Popen([exe], cwd=be.ODX_ROOT))
                elif getattr(self, "player_proc", None) is None:
                    host_proc = getattr(self, "_host_process", None)
                    if host_proc is not None and host_proc.poll() is None:
                        self.player_proc = host_proc
                self.configure_capture_mode_for_room(test_mode, current, game_selection)
                if not current():
                    return
                self._room_test_mode = test_mode
                self._room_game_selection = game_selection
                self.post_ui(self.apply_player_capture_mode, generation, test_mode, game_selection)
                self.post_ui(self.install_player_tracking, generation, rcode, pid)
                joining = be.player_auto_join_and_ready(
                    rcode, pid, pname, on_status=_status,
                    cancel_event=cancel_event, can_ready=can_ready)
                if joining is None:
                    raise RuntimeError("Không khởi tạo được luồng kết nối Odx.")
                joining.join()
                if not current():
                    return
                if not getattr(joining, "success", False) or not getattr(joining, "joined", False):
                    raise RuntimeError(getattr(joining, "error", "") or "Odx chưa xác nhận vào đúng phòng; giữ nguyên cửa sổ để thử lại.")
                self.post_ui(self.player_connection_confirmed, generation, rcode,
                             bool(getattr(joining, "ready", False)))
            except Exception as exc:
                self.post_ui(self.player_connection_failed, generation, str(exc))
            finally:
                self.post_ui(self.finish_player_connection_operation, operation_token)
        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception as exc:
            self.player_connection_failed(generation, str(exc))
            self.finish_player_connection_operation(operation_token)

    def apply_player_capture_mode(self, generation, enabled, game_selection=None):
        if generation != self._player_connection_generation or self.current_mode != "PLAYER":
            return
        self.config["test_mode"] = enabled
        if game_selection in ("arma3", "arma-reforger"):
            self.config["game_selection"] = game_selection
        self.config["record_audio"] = True
        if hasattr(self, "var_test_mode"):
            self.var_test_mode.set(enabled)
        self.overlay.set_preferences(self.config)
        self.log("[TEST] Theo Host: quay màn hình chính, không cần game."
                 if enabled else "Theo Host: chế độ quay game thông thường.", "PLAYER")

    def player_connection_confirmed(self, generation, room_code, ready):
        if generation != self._player_connection_generation or not self.is_running:
            return
        self.player_connection_active = True
        self.btn_p_connect.config(text=f"ĐÃ VÀO PHÒNG [{room_code}]", state="disabled")
        self.lbl_p_status.config(text=f"ĐÃ XÁC NHẬN VÀO PHÒNG [{room_code}] - " +
                                 ("SẴN SÀNG" if ready else "CHỜ ĐỒNG BỘ CẤU HÌNH VÀ READY"),
                                 fg=ModernTheme.ACCENT_GREEN if ready else ModernTheme.ACCENT_AMBER)

    def finish_player_connection_operation(self, operation_token):
        # Room generation can change on an error before the automation exits.
        # A separate token keeps cleanup blocked until this exact worker ends.
        if operation_token == self._connection_operation_token:
            self.is_connecting = False
            self._connection_cancel_event = None

    def player_connection_status(self, generation, rcode, message, tag):
        if generation != self._player_connection_generation:
            return
        if self.is_player_recording or self.p_counting_down or self.is_validating:
            return
        self.lbl_p_status.config(text=message, fg=ModernTheme.ACCENT_GREEN if tag == "SUCCESS" else ModernTheme.ACCENT_AMBER)
        if tag == "SUCCESS":
            self.btn_p_connect.config(text=f"ĐÃ KẾT NỐI [{rcode}]", state="disabled")
        elif tag == "ERROR":
            self.player_connection_failed(generation, message)

    def player_connection_failed(self, generation, error, odx_exited=False):
        if generation != self._player_connection_generation:
            return
        self.cancel_player_ready(cancel_connection=True)
        self._player_connection_generation += 1
        self.player_connection_active = False
        self.p_counting_down = False
        self.is_player_recording = False
        self.is_validating = False
        self._player_validation_token = None
        self._player_validation_failed = False
        self._player_failed_audit = None
        self._player_ready_after_round = None
        self._player_ready_confirmed_round = None
        self._player_report_inflight = None
        if self.tracker:
            self.tracker.stop()
            self.tracker = None
        if odx_exited:
            self.stop_settings_sync()
            self.btn_p_connect.config(state="normal", text="MỞ LẠI ODX / VÀO PHÒNG")
            self.lbl_p_status.config(text=error, fg=ModernTheme.ACCENT_RED)
        else:
            self.btn_p_connect.config(state="normal", text="KẾT NỐI VÀO PHÒNG")
            self.lbl_p_status.config(text=f"KẾT NỐI THẤT BẠI: {error}", fg=ModernTheme.ACCENT_RED)
            self.log(f"Kết nối thất bại: {error} Giữ nguyên cửa sổ Odx; có thể thử lại.", "ERROR")

    def player_odx_exited(self, generation, exit_code, task, round_token, interrupted):
        if not self.is_running or generation != self._player_connection_generation:
            return
        detail = f"Odx đã thoát trên Player (mã 0x{exit_code & 0xffffffff:08X})"
        if task:
            detail += f" · [{task}]"
        self._player_odx_exit = detail
        self.log(detail, "ERROR")
        self.cancel_player_ready(cancel_connection=True)
        self.overlay.clear()
        if interrupted:
            self.player_recording_state(generation, task, False, round_token)
            self.finish_player_validation(generation, task, round_token, False,
                                          error=detail + " · chưa có xác nhận kết thúc round.")
        if generation != self._player_connection_generation:
            return
        if self.is_validating:
            self.lbl_p_status.config(text=detail + " · đang kiểm tra dữ liệu đã lưu", fg=ModernTheme.ACCENT_AMBER)
        else:
            self.player_connection_failed(generation, detail, odx_exited=True)

    def install_player_tracking(self, generation, rcode, pid):
        if generation != self._player_connection_generation:
            return
        if self.tracker:
            self.tracker.stop()
        def _roster(room, host_id, members):
            self.post_ui(self.update_player_roster, generation, host_id, members)
        self.tracker = be.RoomTracker(rcode, overlay=self.overlay, on_change_callback=_roster,
                                      expected_players=self.expected_players(), follower=self.follower)
        self.room_code = rcode
        self.tracker.start()
        threading.Thread(target=self.player_follow_worker, args=(generation, rcode, pid), daemon=True).start()

    def update_player_roster(self, generation, host_id, members):
        if generation != self._player_connection_generation:
            return
        for index, label in enumerate(self.p_slot_labels):
            if index >= len(members):
                label.config(
                    text=f"Slot {index + 1}: Chờ...", fg=ModernTheme.TEXT_MUTED,
                    bg=ModernTheme.BG_CARD_ALT, highlightbackground=ModernTheme.BORDER,
                )
                continue
            member = members[index]
            name = member.get("name") or member.get("player_id")
            is_h = (str(member.get("player_id")) == str(host_id) or (index == 0 and not host_id))
            tag = "[H] " if is_h else ""
            state_txt, col, bg_slot, bd_slot = self._format_member_slot_style(
                member, host_id, index, uppercase_ready=False
            )
            label.config(
                text=f"{tag}{name} · {state_txt}",
                fg=col,
                bg=bg_slot,
                highlightbackground=bd_slot,
            )
        ready_after = getattr(self, "_player_ready_after_round", None)
        if (self.player_connection_active and ready_after
                and ready_after[:2] == (generation, self._player_round_token)
                and getattr(self, "_player_ready_confirmed_round", None) != (generation, self._player_round_token)
                and not self._player_is_currently_ready_on_tracker()):
            self.auto_ready_player_next_round()

    def current_member_problem(self, member):
        helper = getattr(be, "member_problem", None)
        if helper is not None:
            return helper(member)
        return str(member.get("problem") or member.get("error") or "").strip()

    def room_error_items(self, data, task=None):
        helper = getattr(be, "room_member_errors", None)
        if helper is not None:
            return helper(data, task)
        errors = []
        for member in (data or {}).get("members", []):
            problem = self.current_member_problem(member)
            if problem:
                errors.append(dict(task_id="", player_id=str(member.get("player_id") or ""),
                                   name=str(member.get("name") or member.get("player_id") or "Odx"), message=problem))
        errors.extend(item for item in (data or {}).get("_round_errors", [])
                      if task is None or item.get("task_id") == task)
        return errors

    def describe_room_errors(self, errors):
        helper = getattr(be, "format_room_error", None)
        return "; ".join(helper(item) if helper is not None else
                         f"{item.get('name') or item.get('player_id') or 'Odx'} ({item.get('player_id') or '-'})"
                         f" [{item.get('task_id') or 'phòng'}]: {item.get('message')}" for item in errors)

    def report_room_errors(self, data):
        """Đã bỏ báo lỗi thành viên trong quá trình quay theo yêu cầu."""
        return []

    def player_round_outcome(self, task):
        helper = getattr(self.follower, "get_round_outcome", None)
        if helper is not None:
            return helper(task)
        result = getattr(self.follower, "last_round_result", None)
        if result and result[0] == task:
            value = str(result[1]).strip()
            if value.casefold() == "all ok":
                return "all_ok", ""
            if value.casefold() == "cancelled":
                return "cancelled", ""
            if value.casefold() not in ("", "ok"):
                return "failed", value
        if getattr(self.follower, "last_all_ok", None) == task:
            return "all_ok", ""
        stopped = getattr(self.follower, "current_stopped", None)
        if stopped and stopped[0] == task and any(word in str(stopped[1]).casefold() for word in ("cancel", "abort")):
            return "cancelled", ""
        return "pending", "Chưa nhận ALL OK của Odx cho round này."

    def player_blocking_room_error(self, task=None):
        """Không chặn Ready bằng cảnh báo lỗi phụ; chỉ căn cứ Odx ALL OK."""
        return ""

    def consider_player_round_recovery(self, settings):
        """A new unused retake can recover; the failed task never gains PASS."""
        failed = getattr(self, "_player_failed_audit", None)
        if (self.current_mode != "PLAYER" or not self.player_connection_active or not failed
                or not self._player_validation_failed or self.operation_busy()
                or failed[0] != self._player_connection_generation or failed[2] != self._player_round_token
                or self.follower.current_recording or self.follower.last_armed
                or settings.get("phase") not in ("idle", "choices", "preparing")):
            return False
        task = settings.get("task_id")
        if not task or task == failed[1] or not self.valid_task_id(task):
            return False
        try:
            exists, _ = be.is_task_already_recorded(task)
        except Exception:
            return False
        if exists:
            return False
        self._player_validation_failed = False
        self._player_failed_audit = None
        self._player_ready_after_round = None
        self.log(f"Host đã chọn task mới [{task}]; cho phép sẵn sàng quay lại.", "PLAYER")
        return True

    def player_follow_worker(self, generation, rcode, pid):
        recording, preparing, task, started = False, False, "", None
        round_token = 0
        ready_at, warned_timeout = 0, False
        target = 240
        handled_tasks = set()
        while self.is_running and generation == self._player_connection_generation:
            process = getattr(self, "player_proc", None)
            exit_code = process.poll() if process is not None and not self.is_connecting else None
            self.follower.check_new_lines()
            actual = self.follower.current_recording
            if actual and not recording and (not preparing or actual != task):
                self.cancel_player_ready(cancel_connection=True)
                handled_tasks.discard(actual)
                preparing, task, started = True, actual, None
                round_token += 1
                warned_timeout = False
                self.post_ui(self.player_countdown_state, generation, task)
            elif self.follower.last_armed and not recording and not preparing:
                self.cancel_player_ready(cancel_connection=True)
                handled_tasks.discard(self.follower.last_armed)
                preparing, task, started = True, self.follower.last_armed, None
                round_token += 1
                self.post_ui(self.player_countdown_state, generation, task)
            if preparing:
                if started is None and actual == task:
                    started = self._get_recording_start(task)
                self.follower.check_new_lines()
                actual = self.follower.current_recording
                if started is not None and time.monotonic() >= started and actual == task:
                    recording, preparing = True, False
                    target = self.round_target_duration(task)
                    self.follower.last_armed = None
                    self.post_ui(self.player_recording_state, generation, task, True, round_token)
                elif actual == task:
                    remaining = max(0, started - time.monotonic()) if started is not None else None
                    self.overlay.show_pending_recording(task, remaining, is_host=False)
                    self.post_ui(self.player_clock_state, generation, task, started, False)
            stopped = self.follower.current_stopped
            result = self.follower.last_round_result
            ended = (recording or preparing) and (
                (stopped and stopped[0] == task) or (result and result[0] == task and not actual))
            if ended:
                handled_tasks.add(task)
                self.cancel_player_ready(cancel_connection=True)
                stop_at = getattr(self.follower, "current_stopped_at", None)
                elapsed = max(0, (stop_at if stop_at is not None else time.monotonic()) - started) if started is not None else 0
                if started is not None:
                    self.post_ui(self.player_clock_state, generation, task, started, True, elapsed)
                cancelled = elapsed < self.round_target_duration(task) or bool(
                    stopped and stopped[0] == task and any(word in str(stopped[1]).lower() for word in ("cancel", "abort")))
                recording, preparing = False, False
                if self.follower.last_armed == task:
                    self.follower.last_armed = None
                self.post_ui(self.begin_player_round_validation, generation, task, round_token, cancelled)
                if self.follower.current_stopped and self.follower.current_stopped[0] == task:
                    self.follower.current_stopped = None
            elif not recording and not preparing and not actual and not self.follower.last_armed:
                # Busy VMs can deliver arm/start/stop/final in one read. The
                # matching final result is still evidence the round ended;
                # without its start clock we never claim a full PASS.
                terminal_task = stopped[0] if stopped else (
                    result[0] if result and str(result[1]).strip().lower() != "ok" else "")
                shared = getattr(self, "_shared_settings", {})
                known_tasks = {shared.get("task_id"), shared.get("base_task_id"), task}
                if terminal_task and terminal_task in known_tasks and terminal_task not in handled_tasks:
                    task, started = terminal_task, None
                    handled_tasks.add(task)
                    round_token += 1
                    self.cancel_player_ready(cancel_connection=True)
                    self.post_ui(self.begin_player_round_validation, generation, task, round_token, True)
                    self.log(f"Đã nhận kết thúc [{task}] nhưng không có mốc bắt đầu; chờ Host, không tự gắn PASS.", "WAIT")
                    ended = True
                if stopped and self.follower.current_stopped == stopped:
                    self.follower.current_stopped = None
                    if not ended:
                        self.post_ui(self.player_countdown_cancelled, generation)
            if exit_code is not None and not self.owned_odx_window():
                self.post_ui(self.player_odx_exited, generation, exit_code, task, round_token, recording or preparing)
                return
            if recording:
                elapsed = time.monotonic() - started
                self.overlay.update_recording(task, elapsed, target, blink=(int(elapsed) % 2 == 0), is_host=False)
                self.post_ui(self.player_clock_state, generation, task, started, True, elapsed)
                self.post_ui(self.player_action_prompt_tick, generation, task, round_token, started, target)
                if elapsed > target + 10 and not warned_timeout:
                    warned_timeout = True
                    self.log("Chưa nhận xác nhận dừng từ Host; chưa tự đánh dấu hoàn tất hoặc bật Ready.", "WARN")
            elif not preparing and not ended and time.monotonic() - ready_at > 1.5 and not self.p_counting_down and not self.is_validating and not self._player_validation_failed:
                data = self.tracker.latest_data if self.tracker else None
                if data and not data.get("current_session"):
                    mine = next((m for m in data.get("members", []) if str(m.get("player_id")) == pid), None)
                    if mine and not mine.get("ready"):
                        ready_at = time.monotonic()
                        self.post_ui(self.auto_ready_player_next_round)
            time.sleep(0.2)

    def player_clock_state(self, generation, task, started_at, recording, elapsed_snapshot=None):
        if generation != self._player_connection_generation:
            return
        label = getattr(self, "lbl_p_timer", None)
        if label is None:
            return
        if not recording or started_at is None:
            label.config(text="CHỜ ODX GHI THẬT")
            self._set_round_progress(0.0, is_player=True)
            return
        elapsed = max(0, time.monotonic() - started_at) if elapsed_snapshot is None else elapsed_snapshot
        target = self.round_target_duration(task)
        label.config(text=f"{task}: {format_recording_clock(elapsed, target)}")
        pct = (elapsed / max(1.0, float(target))) * 100.0
        self._set_round_progress(pct, is_player=True, warn=(target - elapsed) <= 10)

    def player_countdown_state(self, generation, task):
        if generation == self._player_connection_generation and not self.is_player_recording:
            self.cancel_player_ready(cancel_connection=True)
            self.p_counting_down = True
            if self.tracker:
                self.tracker.pause_hud()
            self.lbl_p_status.config(text=f"ODX ĐANG CHUẨN BỊ [{task}]...", fg=ModernTheme.ACCENT_AMBER)

    def player_countdown_cancelled(self, generation):
        if generation == self._player_connection_generation:
            self.p_counting_down = False
            self.lbl_p_status.config(text="ĐÃ HỦY ĐẾM NGƯỢC - ĐANG CHỜ HOST", fg=ModernTheme.ACCENT_AMBER)

    def player_recording_state(self, generation, task, recording, round_token):
        if generation != self._player_connection_generation:
            return
        if round_token < self._player_round_token:
            return
        self.cancel_player_ready(cancel_connection=True)
        self._player_round_token = round_token
        self.p_counting_down = False
        self.is_player_recording = recording
        if recording:
            self._player_ready_after_round = None
            self._player_ready_confirmed_round = None
            self._player_failed_audit = None
            self._round_test_mode = self.capture_test_mode()
        if self.tracker:
            self.tracker.pause_hud() if recording else self.tracker.resume_hud()
        self._refresh_roster_slots()
        self.lbl_p_status.config(text=f"{'ODX ĐÃ XÁC NHẬN QUAY' if recording else 'ĐÃ DỪNG - CHỜ ODX BÁO ALL OK'} [{task}]", fg=ModernTheme.ACCENT_GREEN)
        if not recording:
            self.overlay.clear()
            self.is_validating = True
            self._player_validation_token = (generation, task, round_token)
            self.lbl_p_status.config(text=f"ĐÃ DỪNG [{task}] - CHỜ ODX BÁO ALL OK", fg=ModernTheme.ACCENT_AMBER)
            self.btn_p_connect.config(state="disabled", text="CHỜ ODX ALL OK...")

    def begin_player_round_validation(self, generation, task, round_token, cancelled=False):
        # Install the token on the Tk thread before starting its worker. A busy
        # VM may otherwise run the audit before queued UI state has caught up.
        if (not self.is_running or generation != self._player_connection_generation
                or round_token < self._player_round_token):
            return
        if self._player_validation_token == (generation, task, round_token):
            return
        self.player_recording_state(generation, task, False, round_token)
        threading.Thread(target=self.post_player_round,
                         args=(generation, task, round_token, cancelled), daemon=True).start()

    def post_player_round(self, generation, task, round_token, cancelled=False):
        """Chờ Odx xác nhận ALL OK (hoặc hủy round) rồi tự động Ready; không chạy check-pass."""
        def current():
            return (self.is_running and generation == self._player_connection_generation
                    and round_token == self._player_round_token
                    and self._player_validation_token == (generation, task, round_token))
        if not current():
            return
        ok, error = False, ""
        duration_seconds = None
        try:
            if cancelled:
                self.log(f"Task [{task}] đã kết thúc sớm hoặc bị hủy; chờ xác nhận Odx và lựa chọn từ Host.", "CANCEL")
            deadline, next_notice = time.monotonic() + 120, 0
            while current():
                self.follower.check_new_lines()
                outcome, detail = self.player_round_outcome(task)
                if outcome == "all_ok" or (cancelled and outcome == "cancelled"):
                    ok = True
                    break
                if outcome == "failed":
                    ok, error = False, detail or "Odx chưa báo ALL OK cho round này."
                    break
                exited = getattr(self, "_player_odx_exit", None)
                if exited:
                    ok, error = False, exited + " · Odx chưa xác nhận kết quả round."
                    break
                now = time.monotonic()
                if now >= deadline:
                    ok, error = False, f"Odx chưa xác nhận {'kết thúc' if cancelled else 'ALL OK'} cho [{task}] sau 120 giây."
                    break
                if now >= next_notice:
                    next_notice = now + 5
                    self.log(f"Chờ Odx xác nhận {'kết thúc' if cancelled else 'ALL OK'} [{task}] rồi tự động Sẵn sàng...", "WAIT")
                time.sleep(0.2)
            if ok and not cancelled and current():
                duration_seconds = self._read_saved_duration(task)
        except Exception as exc:
            ok = False
            error = str(exc)
            self.log(f"Chờ xác nhận Odx máy con lỗi: {exc}", "ERROR")
        if current():
            self.post_ui(self.finish_player_validation, generation, task, round_token, bool(ok), cancelled, error, duration_seconds)

    def remember_shared_audit_round(self, settings, client, instance_id):
        task, nonce = settings.get("task_id"), settings.get("start_request_id")
        if (not task or not self.valid_task_id(task) or not re.fullmatch(r"[0-9a-f]{32}", str(nonce or ""))
                or not re.fullmatch(r"[0-9a-f]{32}", str(instance_id or ""))):
            return
        if not hasattr(self, "_shared_audit_rounds"):
            self._shared_audit_rounds = {}
        self._shared_audit_rounds[task] = dict(client=client, instance_id=instance_id,
                                              start_request_id=nonce, generation=self._player_connection_generation)
        if len(self._shared_audit_rounds) > 128:
            self._shared_audit_rounds.pop(next(iter(self._shared_audit_rounds)))

    def report_player_validation(self, generation, task, round_token, ok, error, duration_seconds):
        def current():
            return (self.is_running and generation == self._player_connection_generation
                    and self._player_round_token == round_token
                    and self._player_validation_token == (generation, task, round_token))
        context = getattr(self, "_shared_audit_rounds", {}).get(task, {})
        client, nonce = context.get("client"), context.get("start_request_id")
        sent, failure = False, "Chưa xác định phiên kiểm định của Host."
        deadline = time.monotonic() + 30
        while current():
            if (client is None or client is not self._sync_client
                    or context.get("generation", generation) != generation
                    or getattr(client, "instance_id", None) != context.get("instance_id")
                    or not re.fullmatch(r"[0-9a-f]{32}", str(nonce or ""))):
                break
            try:
                sent = client.report_audit(task, nonce, str(self.config.get("player_id", "")),
                                           bool(ok), str(error or "")[:2000]) is True
                failure = getattr(client, "last_audit_error", None) or "Host chưa xác nhận kết quả kiểm định."
            except Exception as exc:
                failure = str(exc)
            if sent or not ok or time.monotonic() >= deadline:
                break
            time.sleep(.5)
        if not current():
            return
        if not sent:
            self.log(f"Chưa gửi được kiểm định [{task}] về Host: {failure}", "WARN")
            if ok:
                ok, error = False, f"PASS cục bộ nhưng chưa gửi được kết quả về Host: {failure}"
        self.post_ui(self.finish_player_validation, generation, task, round_token, ok, False,
                     error, duration_seconds, audit_reported=True)

    def finish_player_validation(self, generation, task, round_token, ok, cancelled=False, error="", duration_seconds=None,
                                 audit_reported=False):
        if (generation != self._player_connection_generation or
                self._player_validation_token != (generation, task, round_token) or
                self._player_round_token != round_token):
            return
        outcome = ""
        if ok:
            outcome, detail = self.player_round_outcome(task)
            if outcome != "all_ok" and not (cancelled and outcome == "cancelled"):
                ok, error = False, detail or "Odx chưa xác nhận ALL OK cho round này."
        if getattr(self, "_player_report_inflight", None) == (generation, task, round_token):
            self._player_report_inflight = None
        self.is_validating = False
        self._player_validation_token = None
        self._player_validation_failed = not ok
        if duration_seconds is not None:
            self.lbl_p_timer.config(text=f"{task}: {format_recording_clock(duration_seconds, self.round_target_duration(task))}")
            self.log(f"Thời lượng video Odx đã lưu [{task}]: {duration_seconds:.3f}s.", "RECORD")
        exited = getattr(self, "_player_odx_exit", None)
        if exited:
            result = f"Trạng thái [{task}]: {'ALL OK' if ok and outcome == 'all_ok' else 'đã hủy' if ok else 'chưa hoàn tất'}."
            if error:
                result += " " + error
            self.log(result, "PLAYER")
            self.player_connection_failed(generation, f"{exited} · {result}", odx_exited=True)
            return
        if ok:
            self._player_failed_audit = None
            self._player_ready_after_round = (generation, round_token, task)
            prefix = "[TEST] " if getattr(self, "_round_test_mode", False) else ""
            is_cancelled_label = cancelled and outcome != "all_ok"
            self.lbl_p_status.config(text=f"{prefix}{'ĐÃ HỦY' if is_cancelled_label else 'ODX ALL OK'} [{task}] - TỰ ĐỘNG SẴN SÀNG", fg=ModernTheme.ACCENT_GREEN)
            self.btn_p_connect.config(state="disabled", text=f"ĐÃ KẾT NỐI [{self.room_code}]")
            self.auto_ready_player_next_round()
            self.schedule_auto_ntp_sync(task)
        else:
            self._player_ready_after_round = None
            self._player_failed_audit = (generation, task, round_token)
            detail = error or "Odx chưa báo ALL OK."
            self.lbl_p_status.config(text=f"CHƯA NHẬN ALL OK [{task}]: {detail}", fg=ModernTheme.ACCENT_AMBER)
            self.btn_p_connect.config(state="normal", text="KIỂM TRA LẠI ALL OK")

    def auto_ready_player_next_round(self):
        if self.current_mode != "PLAYER" or self.operation_busy() or self._player_validation_failed or getattr(self, "_ready_inflight", False):
            return
        if not self.tracker or not self.tracker.latest_data or self.tracker.latest_data.get("current_session"):
            return
        if not self.owned_odx_window():
            return
        rcode = self.ent_p_room.get().strip().upper()
        player_id = self.ent_p_id.get().strip()
        generation = self._player_connection_generation
        round_token = self._player_round_token
        if not self.valid_room_code(rcode) or not player_id:
            return
        self._ready_inflight = True
        self._ready_operation_token += 1
        operation_token = self._ready_operation_token
        cancel_event = threading.Event()
        self._ready_cancel_event = cancel_event

        def can_ready():
            return (not cancel_event.is_set() and self.player_ready_request_allowed(
                generation, round_token, player_id, operation_token))

        def on_status(message, tag):
            if can_ready():
                self.log(message, tag)

        def _worker():
            result, error = None, ""
            try:
                if not can_ready():
                    return
                if not self.owned_odx_window():
                    raise RuntimeError("Cửa sổ Odx đã đóng hoặc không còn do tool quản lý.")
                result = be.player_ensure_ready_in_room(
                    rcode, player_id=player_id, cancel_event=cancel_event,
                    can_ready=can_ready, on_status=on_status)
                if result is None:
                    raise RuntimeError("Không khởi tạo được luồng xác nhận Ready.")
                result.join()
            except Exception as exc:
                error = str(exc)
                self.log(f"Không thể hoàn tất bật Ready: {exc}", "ERROR")
            finally:
                self.post_ui(self.finish_player_ready_operation, generation, operation_token,
                             round_token, result, error)
        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception as exc:
            self.log(f"Không khởi tạo được luồng Ready: {exc}", "ERROR")
            self.finish_player_ready_operation(generation, operation_token)

    def finish_player_ready_operation(self, generation, operation_token,
                                      round_token=None, result=None, error=""):
        if operation_token != self._ready_operation_token:
            return
        self._ready_inflight = False
        self._ready_cancel_event = None
        if (generation != self._player_connection_generation
                or (round_token is not None and round_token != self._player_round_token)
                or not self.is_running or self.current_mode != "PLAYER"
                or self.is_player_recording or self.p_counting_down or self.is_validating):
            return
        status = str(getattr(result, "status", "")) if result is not None else ""
        if status in {"cancelled", "recording", "busy"}:
            return
        if result is not None and getattr(result, "success", False) is True:
            self._player_ready_confirmed_round = (generation, self._player_round_token)
            self.lbl_p_status.config(text="SẴN SÀNG ĐÃ ĐƯỢC MÁY CHỦ XÁC NHẬN - CHỜ HOST", fg=ModernTheme.ACCENT_GREEN)
        else:
            detail = error or str(getattr(result, "error", "") or "Chưa có xác nhận Ready từ máy chủ.")
            self.lbl_p_status.config(text=f"CHƯA XÁC NHẬN READY: {detail}", fg=ModernTheme.ACCENT_AMBER)

    # ------------------------------------------------------------------
    # TAB: MANUAL AUDIT
    # ------------------------------------------------------------------
    def browse_audit_folder(self):
        c_dir = os.path.join(be.ODX_ROOT, "data", "captures")
        f = filedialog.askdirectory(initialdir=c_dir if os.path.exists(c_dir) else be.ODX_ROOT, title="Chọn thư mục Capture cần kiểm định")
        if f:
            self.ent_audit_path.delete(0, "end")
            self.ent_audit_path.insert(0, f)

    def run_manual_audit(self):
        if self.operation_busy():
            self.log("Hãy chờ thao tác hiện tại hoàn tất trước khi kiểm định.", "WAIT")
            return
        target = self.ent_audit_path.get().strip()
        if not target or not os.path.isdir(target):
            messagebox.showwarning("Thư mục không tồn tại", "Vui lòng chọn thư mục capture hợp lệ!")
            return
        self.is_validating = True
        self.log(f"Bắt đầu kiểm định: [{os.path.basename(target)}]", "AUDIT")
        def _worker():
            try:
                ok = be.validate_and_inspect_capture(target, is_room_mode=True, on_message=lambda line: self.log(line, "AUDIT"))
                self.post_ui(_finish, ok, "")
            except Exception as exc:
                self.post_ui(_finish, False, str(exc))
        def _finish(ok, error):
            self.is_validating = False
            self.log(f"Kiểm định [{'PASS' if ok else 'FAIL'}]: {target} {error}", "SUCCESS" if ok else "ERROR")
            messagebox.showinfo("Kết quả kiểm định", "PASS" if ok else f"FAIL. {error} Xem nhật ký kiểm định để biết chi tiết.")
        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # GLOBAL HOTKEYS & TIMER UPDATES
    # ------------------------------------------------------------------
    def ensure_host_hotkey_priority(self, force=False):
        if not getattr(self, "_hotkey_precedence_required", False):
            return True
        if self.current_mode != "HOST":
            return True
        hwnd = self.owned_odx_window()
        if not hwnd:
            return False
        pid, _ = be._window_process_path(hwnd)
        if not pid:
            return False
        target = (int(hwnd), int(pid))
        if not force and self._hotkey_owner_identity == target and self.hotkeys_ready:
            return True
        if not force and (self._hotkey_refresh_target == target or time.monotonic() < self._hotkey_refresh_retry_at):
            return False
        thread_id = self._hook_thread_id
        if not thread_id:
            return False
        self._hotkey_refresh_generation += 1
        generation = self._hotkey_refresh_generation
        self._hotkey_refresh_target = target
        self.hotkeys_ready = False
        api = ctypes.windll.user32
        api.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        api.PostThreadMessageW.restype = wintypes.BOOL
        if not api.PostThreadMessageW(thread_id, 0x8001, generation, 0):
            self.finish_hotkey_refresh(generation, *target, False, "Không gửi được yêu cầu giành lại F10.")
        return False

    def finish_hotkey_refresh(self, generation, hwnd, pid, success, error=""):
        if (not self.is_running or generation != self._hotkey_refresh_generation
                or self._hotkey_refresh_target != (hwnd, pid)):
            return
        self._hotkey_refresh_target = None
        self.hotkeys_ready = bool(success)
        self._hotkey_owner_identity = (hwnd, pid) if success else None
        self._hotkey_refresh_retry_at = 0 if success else time.monotonic() + 2
        self.log("Đã đặt bộ xử lý F10 của Auto-Pilot trước Odx." if success else f"Chưa bảo vệ được F10: {error}",
                 "HOTKEY" if success else "ERROR")

    def start_hotkey_listener(self):
        """Own physical HOST keys; injected commands continue to Odx unchanged."""
        def _keyboard_worker():
            api = ctypes.windll.user32
            kernel = ctypes.windll.kernel32
            hook = None
            LRESULT = ctypes.c_ssize_t
            HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                            ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                            ("dwExtraInfo", ctypes.c_size_t)]
            api.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
            api.SetWindowsHookExW.restype = wintypes.HANDLE
            api.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            api.CallNextHookEx.restype = LRESULT
            api.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
            api.UnhookWindowsHookEx.restype = wintypes.BOOL
            api.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            api.GetMessageW.restype = wintypes.BOOL
            api.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            api.TranslateMessage.restype = wintypes.BOOL
            api.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            api.DispatchMessageW.restype = LRESULT
            api.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            api.PostThreadMessageW.restype = wintypes.BOOL
            kernel.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel.GetModuleHandleW.restype = wintypes.HMODULE
            kernel.GetCurrentThreadId.restype = wintypes.DWORD
            pressed = set()
            def _callback(code, message, pointer):
                try:
                    if code >= 0:
                        key = ctypes.cast(pointer, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                        if route_physical_hotkey(
                                pressed, message, key.vkCode,
                                injected=bool(key.flags & 0x10),
                                should_capture=self.should_capture_hotkey,
                                dispatch=self.queue_host_hotkey):
                            return 1
                except Exception:
                    pass
                return api.CallNextHookEx(hook, code, message, pointer)
            try:
                self._hook_thread_id = kernel.GetCurrentThreadId()
                self._keyboard_hook_callback = HOOKPROC(_callback)
                hook = api.SetWindowsHookExW(13, self._keyboard_hook_callback, kernel.GetModuleHandleW(None), 0)
                if not hook:
                    raise ctypes.WinError()
                self._keyboard_hook = hook
                self.hotkeys_ready = True
                msg = wintypes.MSG()
                while self.is_running:
                    status = api.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if status <= 0:
                        break
                    if msg.message == 0x8001:
                        generation = int(msg.wParam)
                        target = self._hotkey_refresh_target
                        if generation != self._hotkey_refresh_generation or target is None:
                            continue
                        try:
                            replacement = replace_keyboard_hook(api, self._keyboard_hook_callback,
                                                                kernel.GetModuleHandleW(None), hook)
                        except OSError as exc:
                            extra = getattr(exc, "replacement_handle", None)
                            if extra:
                                api.UnhookWindowsHookEx(extra)
                            replacement = None
                        if replacement:
                            hook = replacement
                            self._keyboard_hook = hook
                        self.post_ui(self.finish_hotkey_refresh, generation, *target, bool(replacement),
                                     "Không cài lại được bộ xử lý phím.")
                        continue
                    api.TranslateMessage(ctypes.byref(msg))
                    api.DispatchMessageW(ctypes.byref(msg))
            except Exception as exc:
                self.post_ui(self.hotkey_install_failed, str(exc))
            finally:
                self.hotkeys_ready = False
                if hook:
                    api.UnhookWindowsHookEx(hook)
                self._keyboard_hook = None
                self._hook_thread_id = None
        threading.Thread(target=_keyboard_worker, daemon=True).start()

    def should_capture_hotkey(self, key, injected=False):
        if not self.is_running or injected:
            return False
        if self.current_mode == "HOST":
            return ((self.odx_opened or self.is_host_opening)
                    and key in (0x79, 0x7A, 0x78, 0x77))
        return (self.current_mode == "PLAYER" and key == 0x7A
                and (self.player_connection_active or self.is_connecting
                     or self.is_player_recording or self.p_counting_down))

    def hotkey_install_failed(self, error):
        self.log(f"Không cài được bộ bảo vệ phím nóng: {error}", "ERROR")
        messagebox.showerror("Lỗi phím nóng", "Không thể chặn phím F10/F11 của Odx. Chế độ Host sẽ chưa được mở. Hãy khởi động lại tool cùng quyền với Odx.")

    def queue_host_hotkey(self, key):
        """Dispatch a recording's F10 immediately; Tk only renders its state.

        Low-level hook callbacks must never wait for native I/O or access Tk.
        The stop worker verifies and invokes the prepared native action while
        an unresponsive/busy UI catches up through its normal queue.
        """
        try:
            if key == 0x79 and self.is_running and self.current_mode == "HOST" and self.odx_opened:
                if (self.is_stopping or self.is_validating or self.is_updating
                        or self.capture_state_unknown or self._stop_confirmation_failed):
                    return
                if self.is_recording or self.is_counting_down:
                    # Never wait for the start/action lock inside a Windows
                    # low-level hook. Capture the exact round, then reserve its
                    # stop on a dedicated worker before any Tk queue work.
                    threading.Thread(target=self.dispatch_recording_stop_hotkey,
                                     args=(self._transition_token, self.active_task_id, time.monotonic()),
                                     daemon=True).start()
                    return
            self.post_ui(self.handle_host_hotkey, key)
        except Exception as exc:
            # The hook must still consume this captured key if dispatch fails;
            # leaking it to Odx could toggle a different/previous task.
            self.post_ui(self.log, f"Không chuyển được phím tới tool: {exc}", "ERROR")

    def dispatch_recording_stop_hotkey(self, token, task, received_at):
        with self._action_lock:
            if (not self.is_running or self.current_mode != "HOST" or not self.odx_opened
                    or token != self._transition_token or task != self.active_task_id
                    or not (self.is_recording or self.is_counting_down)
                    or self.is_stopping or self.is_validating or self.is_updating
                    or self.capture_state_unknown or self._stop_confirmation_failed):
                return
            self.is_in_cooldown = False
            key_elapsed = max(0, received_at - self.rec_start_time) if self.rec_start_time > 0 else 0
            action = ("emergency" if self.is_counting_down or key_elapsed < self.target_duration
                      else "validate")
            self.request_host_stop(action, received_at=received_at)

    def handle_host_hotkey(self, key):
        if self.current_mode != "HOST":
            return
        if self.is_host_opening:
            self.log("Đang mở Odx và tạo phòng; hãy chờ mã room được xác nhận trước khi dùng phím nóng.", "WAIT")
            return
        if not self.odx_opened:
            self.log("Hãy mở Odx Capture trước khi dùng phím nóng.", "WARN")
            return
        self.log(f"Auto-Pilot nhận {'F10' if key == 0x79 else 'F11' if key == 0x7A else 'phím chọn task'}; task [{self.active_task_id}].", "HOTKEY")
        if key == 0x79:
            if self._pending_sync_start_task:
                self.host_trigger_emergency_stop()
            elif self.is_stopping or self.is_validating:
                self.log("Đang kết thúc hoặc kiểm định dữ liệu; F10 không phát thêm lệnh. Hãy chờ hoàn tất.", "WAIT")
            elif self.capture_state_unknown or self._stop_confirmation_failed:
                self.log("Chưa xác nhận trạng thái Odx; không gửi lại F10. Hãy kiểm tra Odx.", "ERROR")
            elif self.abort_state == "AWAITING_CHOICE":
                self.host_choose_option("NEXT")
            elif self.is_recording or self.is_counting_down:
                self.host_trigger_emergency_stop()
            else:
                self.host_trigger_start()
        elif key == 0x7A:
            if self.abort_state == "AWAITING_CHOICE":
                self.host_choose_option("FIX")
            else:
                self.log("F11 quay -fix khi HUD lựa chọn đang hiện.", "WAIT")
        elif key == 0x78 and self.abort_state == "AWAITING_CHOICE":
            self.host_choose_option("CANCEL")
        elif key in (0x78, 0x77):
            self.host_cancel_and_reset()

    def on_side_mouse_button_pressed(self, btn_name):
        """Cảnh báo bằng HUD để không đưa tiếng beep vào bản quay."""
        if self.is_recording or self.is_player_recording:
            self.log(f"🚨 [CẢNH BÁO VI PHẠM ROLE]: Phát hiện bạn vừa bấm NÚT SƯỜN CHUỘT [{btn_name}]! Quy định: CHỈ được dùng Chuột Trái, Chuột Phải và Con lăn.", "WARN")
            self.mouse_warning_until = time.time() + 4.0
            self.mouse_warning_text = f"🚨 VI PHAM ROLE: VUA BAM NUT SUON [{btn_name}]! (CHI DUNG TRAI/PHAI/CON LAN)"
            self.overlay.show_roster_hud(self.mouse_warning_text, fg_color="#EF4444")
            if hasattr(self, "lbl_host_status"):
                self.lbl_host_status.config(
                    text=f"🚨 VI PHẠM ROLE: Vừa bấm nút sườn chuột [{btn_name}]! (Không dùng nút phụ)",
                    fg=ModernTheme.ACCENT_RED
                )
        else:
            self.log(f"⚠️ [TEST CHUỘT]: Đã phát hiện bấm nút sườn chuột [{btn_name}]. Khi quay, nút này BỊ CẤM sử dụng!", "WARN")
            self.overlay.show_roster_hud(f"⚠️ [TEST CHUỘT]: PHAT HIEN NUT SUON [{btn_name}] (CAM DUNG KHI QUAY)", fg_color="#F59E0B")

    def update_live_timer(self):
        if not self.is_running:
            return
        if self.current_mode == "HOST" and (self.odx_opened or self.is_host_opening):
            now_mono = time.monotonic()
            if (not self.hotkeys_ready or self._hotkey_owner_identity is None
                    or now_mono - getattr(self, "_hotkey_last_verified_at", 0.0) >= 2.0):
                if self.ensure_host_hotkey_priority():
                    self._hotkey_last_verified_at = now_mono
        self.follower.check_new_lines()
        if self.current_mode == "HOST":
            actual = self.follower.current_recording
            if (actual and not self.is_recording and not self.is_counting_down
                    and not self.is_stopping and not self._pending_stop_action):
                self.log(f"Odx bắt đầu [{actual}] ngoài lệnh quay của Auto-Pilot; đang đồng bộ trạng thái.", "WARN")
                self.active_task_id = actual
                self.is_counting_down = True
                self._start_command_sent = True
                self._transition_token += 1
                self.set_task_controls_enabled(False)
                if self.tracker:
                    self.tracker.pause_hud()
                threading.Thread(target=self.watch_start, args=(self._transition_token, actual), daemon=True).start()
            stopped = self.follower.current_stopped
            task_id = self._pending_stop_task or self.active_task_id
            matching_stop = stopped and stopped[0] == task_id
            finished = self.has_round_finished(task_id)
            if (not self.is_stopping and (self.is_recording or self.is_counting_down or self._pending_stop_action)
                    and (matching_stop or finished)):
                cancelled = matching_stop and "cancel" in str(stopped[1]).lower()
                early = self.is_counting_down or self.rec_start_time <= 0 or self.capture_elapsed() < self.target_duration
                action = self._pending_stop_action or ("emergency" if cancelled or early else "validate")
                if (matching_stop and not finished and not self._pending_stop_action
                        and not self._stop_confirmation_failed):
                    # A local recorder can stop before the room/other Players.
                    # The scoped backend verifies whether EndRound is still
                    # required; it never toggles a room which already ended.
                    self.request_host_stop(action)
                    self.root.after(200, self.update_live_timer)
                    return
                if action in ("emergency", "reset", "close") and not finished:
                    self._pending_stop_action = action
                    self._pending_stop_task = task_id
                    self.is_counting_down = False
                    self.overlay.show_roster_hud(f"[{task_id}] DANG CHO ODX KET THUC...", fg_color="#F59E0B")
                    self.root.after(200, self.update_live_timer)
                    return
                self.is_stopping = True
                self._transition_token += 1
                self.finish_host_stop(self._transition_token, task_id, True, action)
            if self.is_counting_down and not matching_stop and not self.is_stopping:
                anchor = self._scheduled_start_at
                if anchor is not None and self._scheduled_start_task == actual and time.monotonic() >= anchor:
                    self.begin_confirmed_recording(actual, anchor)
                else:
                    self.show_host_pending_clock(self.active_task_id, anchor)
        if self.is_recording and self.rec_start_time > 0:
            elapsed = self.capture_elapsed()
            self.lbl_timer.config(text=format_recording_clock(elapsed, self.target_duration))
            pct = (elapsed / max(1.0, float(self.target_duration))) * 100.0
            self._set_round_progress(pct, warn=(self.target_duration - elapsed) <= 10)
            active = self.follower.current_recording == self.active_task_id
            if not active:
                self.overlay.show_roster_hud(f"[{self.active_task_id}] DANG CHO ODX KET THUC...", fg_color="#F59E0B")
            else:
                self.overlay.update_recording(self.active_task_id, elapsed, self.target_duration, blink=(int(elapsed) % 2 == 0), is_host=True)
            if active:
                self.maybe_show_action_prompt(self.active_task_id, elapsed, self.target_duration)
                self.prepare_host_stop_if_needed(elapsed)
            if (elapsed >= self.target_duration and not self.is_stopping
                    and active and not self.capture_state_unknown and not self._stop_confirmation_failed):
                self.request_host_stop("validate")
        self.root.after(200, self.update_live_timer)

    # ------------------------------------------------------------------
    # UTILITY ACTIONS & SAFE WINDOW EXIT
    # ------------------------------------------------------------------
    def run_clean_all(self):
        """Compatibility callback: refresh connection without closing Odx."""
        if self.operation_busy():
            messagebox.showwarning("Đang xử lý dữ liệu", "Hãy chờ thao tác hiện tại hoàn tất trước khi làm mới kết nối. Odx được giữ nguyên.")
            return
        if self.follower.current_recording or self.follower.last_armed or (self.tracker and
                (self.tracker.latest_data or {}).get("current_session")):
            self.log("Odx đang quay hoặc xử lý round; giữ nguyên phiên kết nối.", "WAIT")
            return
        self.log("Làm mới kết nối trong cửa sổ Odx hiện tại; không đóng tiến trình.", "CONNECT")
        if self.current_mode == "HOST":
            self.host_open_odx()
        else:
            self.cancel_player_ready(cancel_connection=True)
            self._player_connection_generation += 1
            self.player_connection_active = False
            self.stop_settings_sync()
            if self.tracker:
                self.tracker.stop()
                self.tracker = None
            self.player_start_connection()

    def schedule_auto_ntp_sync(self, task_id=""):
        if not getattr(self, "is_running", False):
            return
        root = getattr(self, "root", None)
        if root is not None and callable(getattr(root, "after", None)):
            try:
                root.after(200, lambda tid=task_id: self._run_auto_ntp_sync(tid))
            except Exception:
                pass

    def _run_auto_ntp_sync(self, task_id=""):
        if (not getattr(self, "is_running", False)
                or getattr(self, "_ntp_sync_inflight", False)
                or self.is_recording or self.is_counting_down
                or self.is_player_recording or self.p_counting_down
                or self.is_stopping):
            return
        sync_fn = getattr(be, "sync_system_clock", None)
        if not callable(sync_fn):
            return
        self._ntp_sync_inflight = True

        def _worker():
            ok, msg = False, ""
            try:
                ok, msg = sync_fn()
            except Exception as exc:
                msg = f"Lỗi đồng bộ NTP tự động: {exc}"
            finally:
                def _done():
                    self._ntp_sync_inflight = False
                    if not getattr(self, "is_running", False):
                        return
                    if hasattr(self, "badge_ntp"):
                        self.badge_ntp.config(
                            text="NTP: [OK]" if ok else "NTP: [CHƯA XÁC NHẬN]",
                            bg=ModernTheme.ACCENT_GREEN_DIM if ok else ModernTheme.ACCENT_AMBER_DIM,
                            fg="#6EE7B7" if ok else "#FCD34D",
                        )
                    suffix = f" sau task [{task_id}]" if task_id else ""
                    self.log(f"Tự động đồng bộ NTP{suffix}: {msg}", "NTP")
                self.post_ui(_done)

        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception:
            self._ntp_sync_inflight = False

    def run_sync_ntp(self):
        if self.operation_busy():
            self.log("Hãy chờ quay/lưu dữ liệu hoàn tất trước khi đồng bộ đồng hồ.", "WAIT")
            return
        self.log("Đang đồng bộ đồng hồ NTP...", "NTP")
        def _worker():
            ok, msg = be.sync_system_clock()
            def _done():
                self.log(msg, "NTP")
                if hasattr(self, "badge_ntp"):
                    self.badge_ntp.config(
                        text="NTP: [OK]" if ok else "NTP: [CHƯA XÁC NHẬN]",
                        bg=ModernTheme.ACCENT_GREEN_DIM if ok else ModernTheme.ACCENT_AMBER_DIM,
                        fg="#6EE7B7" if ok else "#FCD34D",
                    )
                if ok:
                    messagebox.showinfo("NTP", "Đã đồng bộ thời gian Windows với máy chủ NTP thành công!")
                else:
                    messagebox.showwarning("NTP", "Không thể đồng bộ tự động. Vui lòng chạy tool với quyền Administrator!")
            self.post_ui(_done)
        threading.Thread(target=_worker, daemon=True).start()

    def open_captures_folder(self):
        c_dir = os.path.join(be.ODX_ROOT, "data", "captures")
        try:
            if not os.path.exists(c_dir):
                os.makedirs(c_dir, exist_ok=True)
            os.startfile(c_dir)
        except OSError as exc:
            self.log(f"Không mở được thư mục Captures: {exc}", "ERROR")

    def run_export_logs(self):
        """Gom toan bo log JSONL, thong tin telemetry va cau hinh thanh 1 file ZIP de gui debug"""
        pid = self.ent_p_id.get().strip() if hasattr(self, 'ent_p_id') else ""
        pname = self.ent_p_name.get().strip() if hasattr(self, 'ent_p_name') else ""
        self.log("Đang đóng gói log debug...", "SYSTEM")
        def _worker():
            try:
                zip_path = export_debug_logs(player_id=pid, player_name=pname)
                def _done():
                    if zip_path and os.path.exists(zip_path):
                        fn = os.path.basename(zip_path)
                        self.log(f"[✓ EXPORT LOGS] Đã xuất gói log kiểm định: {fn}", "SUCCESS")
                        messagebox.showinfo(
                            "Xuất Gói Log Thành Công",
                            f"Đã đóng gói toàn bộ log hoạt động, số liệu trễ và cấu hình vào file:\n\n{zip_path}\n\nThư mục sẽ được mở tự động để bạn gửi file phân tích."
                        )
                        try:
                            subprocess.Popen(["explorer.exe", f"/select,{zip_path}"])
                        except Exception:
                            pass
                    else:
                        messagebox.showwarning("Cảnh báo", "Không tạo được gói log kiểm định.")
                self.post_ui(_done)
            except Exception as e:
                err = str(e)
                self.post_ui(lambda: messagebox.showerror("Lỗi", f"Lỗi khi xuất gói log: {err}"))
        threading.Thread(target=_worker, daemon=True).start()

    def run_check_update(self, silent_if_no_update=False):
        if self.operation_busy():
            if not silent_if_no_update:
                messagebox.showwarning("Đang bận", "Hãy hoàn tất quay/lưu dữ liệu trước khi cập nhật.")
            return
        def _on_result(has_update, remote_info, error):
            self.post_ui(_show_result, has_update, remote_info, error)
        def _show_result(has_update, remote_info, error):
            if self.operation_busy():
                return
            if error:
                if not silent_if_no_update:
                    messagebox.showwarning("Kiểm tra cập nhật", str(error))
                return
            current = get_current_version_info().get("version", "")
            if not has_update or not remote_info:
                if not silent_if_no_update:
                    messagebox.showinfo("Cập nhật", f"Đang sử dụng phiên bản mới nhất (v{current}).")
                return
            version = remote_info.get("version", "")
            if not messagebox.askyesno("Cập nhật", f"Cài đặt v{version}?\n\n{remote_info.get('changelog', '')}"):
                return
            self.is_updating = True
            self.set_task_controls_enabled(False)
            def _worker():
                try:
                    ok, error = download_and_apply_update(
                        remote_info.get("download_url", ""),
                        on_progress=lambda message, percent: self.log(message, "UPDATE"),
                        expected_sha256=remote_info.get("sha256") or remote_info.get("download_sha256"),
                        expected_version=version)
                    self.post_ui(_finish, ok, error)
                except Exception as exc:
                    self.post_ui(_finish, False, str(exc))
            threading.Thread(target=_worker, daemon=True).start()
        def _finish(ok, error):
            self.is_updating = False
            if ok:
                self.log("Đã chuẩn bị cập nhật; đang đóng tool an toàn.", "UPDATE")
                self.shutdown_now()
            else:
                self.set_task_controls_enabled(True)
                messagebox.showerror("Lỗi cập nhật", str(error))
        check_for_updates_async(_on_result)

    def show_update_status(self):
        path = os.path.join(be.TOOL_DIR, "update_status.json")
        if not os.path.isfile(path):
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as stream:
                status = json.load(stream)
            state = str(status.get("state", ""))
            message = str(status.get("message", ""))
            self.log(f"Cập nhật [{state}]: {message}", "UPDATE")
            if "failed" in state:
                messagebox.showwarning("Trạng thái cập nhật", message)
        except (OSError, ValueError) as exc:
            self.log(f"Không đọc được trạng thái cập nhật: {exc}", "WARN")

    def on_close_window(self):
        if self._closing:
            return
        if self.is_host_opening:
            self.shutdown_now()
            return
        if (self.is_connecting or self._ready_inflight) and not (self.is_player_recording or self.p_counting_down):
            self.shutdown_now()
            return
        if self._stop_confirmation_failed and not self.is_stopping:
            if messagebox.askyesno("BUỘC ĐÓNG ODX DO TOOL QUẢN LÝ", "Chưa xác nhận kết thúc; có thể mất bản quay hiện tại.\n\nBuộc đóng tool và chỉ dừng các tiến trình Odx do tool quản lý?\n\nChọn Không để giữ nguyên và chờ Odx xác nhận."):
                self.shutdown_now()
            return
        if (self.is_stopping or self.is_validating or self.is_updating
                or self.is_connecting or self._ready_inflight):
            messagebox.showinfo("Đang lưu/xử lý", "Hãy chờ thao tác hoàn tất rồi đóng tool.")
            return
        if self.is_player_recording or self.p_counting_down:
            messagebox.showwarning("Máy con đang quay", "Hãy chờ Host dừng và lưu bản quay trước khi đóng tool.")
            return
        if self.is_recording or self.is_counting_down or getattr(self, "capture_state_unknown", False):
            if messagebox.askyesno("Dừng và đóng", "Đang ghi hình. Dừng, lưu dữ liệu rồi đóng tool?"):
                self._closing = True
                self.request_host_stop("close")
            return
        self.shutdown_now()

    def shutdown_now(self):
        if getattr(self, "_shutdown_complete", False):
            return
        self._shutdown_complete = True
        self._closing = True
        self.is_running = False
        self._pending_sync_start_task = None
        self._transition_token += 1
        self._player_connection_generation += 1
        preferences = getattr(self, "window_preferences", None)
        actions = [self.cancel_game_configuration, self.cancel_prepared_host_stop, self.stop_settings_sync, self.cancel_host_room_creation,
                   lambda: self.cancel_player_ready(cancel_connection=True)]
        if preferences is not None:
            actions.insert(0, preferences.close)
        if self.tracker:
            actions.append(self.tracker.stop)
        if self._hook_thread_id:
            actions.append(lambda: ctypes.windll.user32.PostThreadMessageW(self._hook_thread_id, 0x0012, 0, 0))
        if self.overlay:
            actions.append(self.overlay.close)
        for action in actions:
            try:
                action()
            except Exception:
                # One failed callback must not prevent cancelling the others
                # or final process cleanup when the user actually closes Tool.
                pass
        try:
            be.cleanup_all_odx(kill_gui=True, tool_closing=True)
        finally:
            self.root.destroy()

def main():
    from odx_instance import SingleInstance
    instance = SingleInstance()
    try:
        acquired = instance.acquire()
    except OSError as exc:
        root = tk.Tk()
        root.withdraw()
        try:
            messagebox.showerror("Không thể khởi động", f"Không tạo được khóa phiên chạy: {exc}", parent=root)
        finally:
            root.destroy()
        return 1
    if not acquired:
        root = tk.Tk()
        root.withdraw()
        try:
            messagebox.showinfo("Tool đang chạy", "ODX Auto-Pilot đã được mở. Hãy chuyển sang cửa sổ hiện có.", parent=root)
        finally:
            root.destroy()
        return 1
    try:
        be.setup_process_protection()
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        initial_mode = "host" if "--host" in sys.argv else ("player" if "--player" in sys.argv else None)
        root = tk.Tk()
        app = OdxAutoPilotGUI(root, initial_mode=initial_mode)
        root.mainloop()
        return 0
    finally:
        instance.release()

if __name__ == "__main__":
    raise SystemExit(main())

