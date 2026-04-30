#!/usr/bin/env python3
"""Simple Logitech-style Tkinter launcher for the local macro runner."""

from __future__ import annotations

import contextlib
import io
import json
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path
from tkinter import IntVar, StringVar, Tk, Toplevel, filedialog, messagebox, simpledialog, ttk

import macro_runner


APP_TITLE = "本地宏录制器"
EMPTY_MACRO = {
    "version": 1,
    "description": "Authorized local desktop macro.",
    "settings": {
        "interval_seconds": 0.5,
        "jitter_seconds": 0.15,
        "repeat_count": 1,
        "countdown_seconds": 3,
        "safe_stop_key": "esc",
    },
    "actions": [],
}


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def bundled_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", app_root()))


def default_macro_path() -> Path:
    candidates = [
        app_root() / "macros" / "my_macro.json",
        app_root() / "macros" / "example_macro.json",
        bundled_root() / "macros" / "example_macro.json",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return app_root() / "macros" / "my_macro.json"


def clone_empty_macro() -> dict:
    return json.loads(json.dumps(EMPTY_MACRO, ensure_ascii=False))


def load_editable_macro(path: Path) -> dict:
    if not path.exists():
        data = clone_empty_macro()
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise macro_runner.MacroError("Macro root must be a JSON object.")
    if not isinstance(data.get("settings"), dict):
        data["settings"] = dict(EMPTY_MACRO["settings"])
    for key, value in EMPTY_MACRO["settings"].items():
        data["settings"].setdefault(key, value)
    if "actions" not in data:
        data["actions"] = []
    if not isinstance(data["actions"], list):
        raise macro_runner.MacroError("'actions' must be a list.")
    return data


def action_kind(action: dict) -> str:
    action_type = action.get("type")
    if action_type == "click":
        button = {"left": "左键", "middle": "中键", "right": "右键"}.get(action.get("button"), action.get("button", "左键"))
        return f"{button}点击"
    if action_type == "move":
        return "移动鼠标"
    if action_type == "press":
        return "按键"
    if action_type == "hotkey":
        return "组合键"
    if action_type == "write":
        return "输入文本"
    if action_type == "wait":
        return "等待"
    return str(action_type or "未知")


def action_detail(action: dict) -> str:
    action_type = action.get("type")
    if action_type == "click":
        return f"X={action.get('x')}, Y={action.get('y')}"
    if action_type == "move":
        return f"X={action.get('x')}, Y={action.get('y')}"
    if action_type == "press":
        return str(action.get("key", ""))
    if action_type == "hotkey":
        return "+".join(action.get("keys", []))
    if action_type == "write":
        if "choices" in action:
            return f"随机文本 {len(action.get('choices', []))} 项"
        text = str(action.get("text", ""))
        return text if len(text) <= 36 else text[:36] + "..."
    if action_type == "wait":
        return f"{action.get('seconds')} 秒"
    return macro_runner.describe_action(action)


class LiveRecorder:
    def __init__(self, write_log, ignore_click) -> None:
        self.write_log = write_log
        self.ignore_click = ignore_click
        self.actions: list[dict] = []
        self.mouse_listener = None
        self.keyboard_listener = None
        self.last_event_at = 0.0
        self.running = False

    def start(self) -> None:
        if self.running:
            return
        try:
            from pynput import keyboard, mouse  # type: ignore
        except ImportError as exc:
            raise macro_runner.MacroError("录制需要 pynput，请重新运行打包脚本或安装依赖。") from exc

        self.actions = []
        self.running = True
        self.last_event_at = time.monotonic()

        def record_wait() -> None:
            now = time.monotonic()
            delay = round(now - self.last_event_at, 3)
            if delay >= 0.05:
                self.actions.append({"type": "wait", "seconds": delay})
            self.last_event_at = now

        def on_click(x, y, button, pressed):
            if not pressed or not self.running:
                return
            if self.ignore_click(int(x), int(y)):
                return
            record_wait()
            action = {"type": "click", "x": int(x), "y": int(y), "button": str(button).split(".")[-1]}
            self.actions.append(action)
            self.write_log("录制：" + macro_runner.describe_action(action))

        def on_press(key):
            if not self.running:
                return False
            name = macro_runner.key_to_name(key)
            record_wait()
            action = {"type": "press", "key": name}
            self.actions.append(action)
            self.write_log("录制：" + macro_runner.describe_action(action))
            return None

        self.mouse_listener = mouse.Listener(on_click=on_click)
        self.keyboard_listener = keyboard.Listener(on_press=on_press)
        self.mouse_listener.start()
        self.keyboard_listener.start()

    def stop(self) -> list[dict]:
        if not self.running:
            return []
        self.running = False
        if self.mouse_listener is not None:
            self.mouse_listener.stop()
        if self.keyboard_listener is not None:
            self.keyboard_listener.stop()
        return list(self.actions)


class KeyCapture:
    def __init__(self, on_key, on_hotkey, on_error) -> None:
        self.on_key = on_key
        self.on_hotkey = on_hotkey
        self.on_error = on_error
        self.listener = None
        self.running = False
        self.mode = "key"
        self.pressed: set[str] = set()
        self.ordered: list[str] = []

    def start_key(self) -> None:
        self.start("key")

    def start_hotkey(self) -> None:
        self.start("hotkey")

    def start(self, mode: str) -> None:
        if self.running:
            return
        try:
            from pynput import keyboard  # type: ignore
        except ImportError as exc:
            self.on_error("录入按键或组合键需要 pynput，请重新运行打包脚本或安装依赖。")
            return

        self.running = True
        self.mode = mode
        self.pressed = set()
        self.ordered = []

        def on_press(key):
            name = macro_runner.key_to_name(key)
            if self.mode == "key":
                self.running = False
                self.on_key(name)
                return False
            if name not in self.pressed and name not in self.ordered:
                self.ordered.append(name)
            self.pressed.add(name)
            return None

        def on_release(key):
            if self.mode != "hotkey":
                return None
            name = macro_runner.key_to_name(key)
            self.pressed.discard(name)
            if self.ordered and not self.pressed:
                self.running = False
                self.on_hotkey(list(self.ordered))
                return False
            return None

        self.listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self.listener.daemon = True
        self.listener.start()

    def stop(self) -> None:
        self.running = False
        if self.listener is not None:
            self.listener.stop()


class RecordingStopWindow:
    def __init__(self, root: Tk, on_stop) -> None:
        self.window = Toplevel(root)
        self.window.title("录制中")
        self.window.geometry("220x112+0+0")
        self.window.resizable(False, False)
        self.window.attributes("-topmost", True)
        self.window.overrideredirect(True)
        self.window.protocol("WM_DELETE_WINDOW", on_stop)
        self.drag_x = 0
        self.drag_y = 0

        frame = ttk.Frame(self.window, padding=10, style="Floating.TFrame")
        frame.pack(fill="both", expand=True)
        label = ttk.Label(frame, text="正在录制", anchor="center", style="Floating.TLabel")
        label.pack(fill="x", pady=(0, 6))
        ttk.Button(frame, text="停止录制", command=on_stop, style="Stop.TButton").pack(fill="x", ipady=8)

        for widget in (self.window, frame, label):
            widget.bind("<ButtonPress-1>", self.begin_drag)
            widget.bind("<B1-Motion>", self.drag)

    def begin_drag(self, event) -> None:
        self.drag_x = event.x_root - self.window.winfo_x()
        self.drag_y = event.y_root - self.window.winfo_y()

    def drag(self, event) -> None:
        x = max(0, event.x_root - self.drag_x)
        y = max(0, event.y_root - self.drag_y)
        self.window.geometry(f"+{x}+{y}")

    def contains(self, x: int, y: int) -> bool:
        if not self.exists():
            return False
        left = self.window.winfo_rootx()
        top = self.window.winfo_rooty()
        right = left + self.window.winfo_width()
        bottom = top + self.window.winfo_height()
        return left <= x <= right and top <= y <= bottom

    def exists(self) -> bool:
        try:
            return bool(self.window.winfo_exists())
        except Exception:
            return False

    def close(self) -> None:
        if self.exists():
            self.window.destroy()


class MacroLauncher:
    def __init__(self, root: Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("980x660")
        self.root.minsize(880, 580)

        self.macro_path = StringVar(value=str(default_macro_path()))
        self.status = StringVar(value="就绪")
        self.repeat_count = IntVar(value=1)
        self.interval_seconds = StringVar(value="0.5")
        self.jitter_seconds = StringVar(value="0.15")
        self.countdown_seconds = StringVar(value="3")
        self.safe_stop_key = StringVar(value="esc")
        self.queue: queue.Queue[str] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.recorder = LiveRecorder(self.enqueue, self.is_point_inside_launcher)
        self.key_capture = KeyCapture(self.on_key_captured, self.on_hotkey_captured, self.on_key_capture_error)
        self.stop_window: RecordingStopWindow | None = None

        self.build_ui()
        self.load_macro_into_ui()
        self.root.after(100, self.drain_queue)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def build_ui(self) -> None:
        self.apply_style()

        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)

        title = ttk.Frame(outer)
        title.grid(row=0, column=0, sticky="ew")
        title.columnconfigure(0, weight=1)
        ttk.Label(title, text="本地宏录制器", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(title, textvariable=self.status, style="Status.TLabel").grid(row=0, column=1, sticky="e")

        toolbar = ttk.Frame(outer)
        toolbar.grid(row=1, column=0, sticky="ew", pady=(14, 12))
        for index in range(6):
            toolbar.columnconfigure(index, weight=1)
        ttk.Button(toolbar, text="新建宏", style="Main.TButton", command=self.new_macro).grid(row=0, column=0, padx=4, sticky="ew")
        ttk.Button(toolbar, text="加载文件", style="Main.TButton", command=self.choose_macro).grid(row=0, column=1, padx=4, sticky="ew")
        ttk.Button(toolbar, text="开始录制", style="Record.TButton", command=self.start_recording).grid(row=0, column=2, padx=4, sticky="ew")
        ttk.Button(toolbar, text="播放", style="Play.TButton", command=lambda: self.play(dry_run=False)).grid(row=0, column=3, padx=4, sticky="ew")
        ttk.Button(toolbar, text="预演", style="Main.TButton", command=lambda: self.play(dry_run=True)).grid(row=0, column=4, padx=4, sticky="ew")
        ttk.Button(toolbar, text="保存", style="Main.TButton", command=self.save_settings).grid(row=0, column=5, padx=4, sticky="ew")

        body = ttk.Frame(outer)
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        list_frame = ttk.LabelFrame(body, text="宏动作")
        list_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        self.action_tree = ttk.Treeview(list_frame, columns=("kind", "detail"), show="headings", selectmode="browse")
        self.action_tree.heading("kind", text="动作")
        self.action_tree.heading("detail", text="内容")
        self.action_tree.column("kind", width=160, anchor="w", stretch=False)
        self.action_tree.column("detail", width=440, anchor="w", stretch=True)
        self.action_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.action_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.action_tree.configure(yscrollcommand=scrollbar.set)

        list_buttons = ttk.Frame(list_frame)
        list_buttons.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        for index in range(4):
            list_buttons.columnconfigure(index, weight=1)
        ttk.Button(list_buttons, text="上移", command=lambda: self.move_selected(-1)).grid(row=0, column=0, padx=3, sticky="ew")
        ttk.Button(list_buttons, text="下移", command=lambda: self.move_selected(1)).grid(row=0, column=1, padx=3, sticky="ew")
        ttk.Button(list_buttons, text="删除", command=self.delete_selected).grid(row=0, column=2, padx=3, sticky="ew")
        ttk.Button(list_buttons, text="清空", command=self.clear_actions).grid(row=0, column=3, padx=3, sticky="ew")

        side = ttk.Frame(body)
        side.grid(row=0, column=1, sticky="nsew")
        side.columnconfigure(0, weight=1)

        add_box = ttk.LabelFrame(side, text="添加步骤")
        add_box.grid(row=0, column=0, sticky="ew")
        for index in range(2):
            add_box.columnconfigure(index, weight=1)
        ttk.Button(add_box, text="按键", command=self.add_key).grid(row=0, column=0, columnspan=2, padx=6, pady=(8, 4), sticky="ew")
        ttk.Button(add_box, text="组合键", command=self.add_hotkey).grid(row=1, column=0, columnspan=2, padx=6, pady=4, sticky="ew")
        ttk.Button(add_box, text="输入文本", command=self.add_text).grid(row=2, column=0, padx=6, pady=4, sticky="ew")
        ttk.Button(add_box, text="等待", command=self.add_wait).grid(row=2, column=1, padx=6, pady=4, sticky="ew")

        settings = ttk.LabelFrame(side, text="高级设置")
        settings.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        settings.columnconfigure(1, weight=1)
        self.add_setting_row(settings, 0, "重复次数", self.repeat_count)
        self.add_setting_row(settings, 1, "动作间隔", self.interval_seconds)
        self.add_setting_row(settings, 2, "随机抖动", self.jitter_seconds)
        self.add_setting_row(settings, 3, "开始倒计时", self.countdown_seconds)
        self.add_setting_row(settings, 4, "停止键", self.safe_stop_key)

        file_box = ttk.LabelFrame(side, text="文件")
        file_box.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        file_box.columnconfigure(0, weight=1)
        ttk.Entry(file_box, textvariable=self.macro_path).grid(row=0, column=0, columnspan=2, padx=6, pady=(8, 4), sticky="ew")
        ttk.Button(file_box, text="加载文件", command=self.choose_macro).grid(row=1, column=0, padx=6, pady=4, sticky="ew")
        ttk.Button(file_box, text="保存文件", command=self.save_settings).grid(row=1, column=1, padx=6, pady=4, sticky="ew")
        ttk.Button(file_box, text="另存为", command=self.save_as).grid(row=2, column=0, padx=6, pady=4, sticky="ew")
        ttk.Button(file_box, text="打开JSON", command=self.open_macro_file).grid(row=2, column=1, padx=6, pady=4, sticky="ew")
        ttk.Button(file_box, text="校验", command=self.validate_macro).grid(row=3, column=0, padx=6, pady=(4, 8), sticky="ew")
        ttk.Button(file_box, text="说明", command=self.open_docs).grid(row=3, column=1, padx=6, pady=(4, 8), sticky="ew")

        log_box = ttk.LabelFrame(outer, text="状态日志")
        log_box.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        log_box.columnconfigure(0, weight=1)
        self.log = ttk.Treeview(log_box, columns=("message",), show="headings", height=4)
        self.log.heading("message", text="消息")
        self.log.column("message", anchor="w")
        self.log.grid(row=0, column=0, sticky="ew")
        ttk.Button(log_box, text="清空日志", command=lambda: self.log.delete(*self.log.get_children())).grid(row=0, column=1, padx=(8, 0), sticky="ns")

    def apply_style(self) -> None:
        style = ttk.Style()
        with contextlib.suppress(Exception):
            style.theme_use("clam")
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 18, "bold"))
        style.configure("Status.TLabel", font=("Microsoft YaHei UI", 10), foreground="#2f5d50")
        style.configure("Main.TButton", padding=(10, 8), font=("Microsoft YaHei UI", 10))
        style.configure("Record.TButton", padding=(10, 8), font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Play.TButton", padding=(10, 8), font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Floating.TFrame", background="#f5f5f2")
        style.configure("Floating.TLabel", background="#f5f5f2", font=("Microsoft YaHei UI", 12, "bold"))
        style.configure("Stop.TButton", padding=(10, 10), font=("Microsoft YaHei UI", 12, "bold"))

    def add_setting_row(self, parent, row: int, label: str, variable) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, padx=6, pady=4, sticky="w")
        ttk.Entry(parent, textvariable=variable, width=10).grid(row=row, column=1, padx=6, pady=4, sticky="ew")

    def load_macro_into_ui(self) -> None:
        path = Path(self.macro_path.get())
        try:
            data = load_editable_macro(path)
        except Exception as exc:
            self.set_status(f"加载失败：{exc}")
            data = clone_empty_macro()
        settings = data["settings"]
        self.repeat_count.set(int(settings.get("repeat_count", 1)))
        self.interval_seconds.set(str(settings.get("interval_seconds", 0.5)))
        self.jitter_seconds.set(str(settings.get("jitter_seconds", 0.15)))
        self.countdown_seconds.set(str(settings.get("countdown_seconds", 3)))
        self.safe_stop_key.set(str(settings.get("safe_stop_key", "esc")))
        self.refresh_action_list(data.get("actions", []))

    def current_macro(self) -> dict:
        path = Path(self.macro_path.get())
        data = load_editable_macro(path)
        data["settings"]["repeat_count"] = max(1, int(self.repeat_count.get()))
        data["settings"]["interval_seconds"] = self.parse_float(self.interval_seconds.get(), "动作间隔")
        data["settings"]["jitter_seconds"] = self.parse_float(self.jitter_seconds.get(), "随机抖动")
        data["settings"]["countdown_seconds"] = self.parse_float(self.countdown_seconds.get(), "开始倒计时")
        data["settings"]["safe_stop_key"] = self.safe_stop_key.get().strip() or "esc"
        return data

    def save_current_macro(self) -> dict:
        data = self.current_macro()
        macro_runner.save_macro(Path(self.macro_path.get()), data)
        self.refresh_action_list(data["actions"])
        return data

    def refresh_action_list(self, actions: list[dict]) -> None:
        self.action_tree.delete(*self.action_tree.get_children())
        for index, action in enumerate(actions, start=1):
            self.action_tree.insert("", "end", iid=str(index - 1), values=(f"{index}. {action_kind(action)}", action_detail(action)))
        self.set_status(f"{len(actions)} 个动作")

    def parse_float(self, value: str, label: str) -> float:
        try:
            number = float(value)
        except ValueError as exc:
            raise macro_runner.MacroError(f"{label}必须是数字。") from exc
        if number < 0:
            raise macro_runner.MacroError(f"{label}不能小于 0。")
        return number

    def selected_index(self) -> int | None:
        selected = self.action_tree.selection()
        if not selected:
            return None
        return int(selected[0])

    def choose_macro(self) -> None:
        path = filedialog.askopenfilename(
            title="选择动作 JSON",
            initialdir=str(app_root()),
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if path:
            self.macro_path.set(path)
            self.load_macro_into_ui()

    def new_macro(self) -> None:
        path = filedialog.asksaveasfilename(
            title="新建宏",
            initialdir=str(app_root() / "macros"),
            initialfile="my_macro.json",
            defaultextension=".json",
            filetypes=[("JSON files", "*.json")],
        )
        if not path:
            return
        macro_runner.save_macro(Path(path), clone_empty_macro())
        self.macro_path.set(path)
        self.load_macro_into_ui()
        self.write_log("已新建宏")

    def save_as(self) -> None:
        path = filedialog.asksaveasfilename(
            title="另存为",
            initialdir=str(Path(self.macro_path.get()).parent),
            defaultextension=".json",
            filetypes=[("JSON files", "*.json")],
        )
        if not path:
            return
        data = self.current_macro()
        macro_runner.save_macro(Path(path), data)
        self.macro_path.set(path)
        self.write_log("已另存为新宏")

    def save_settings(self) -> None:
        try:
            self.save_current_macro()
            self.write_log("已保存")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))

    def open_macro_file(self) -> None:
        path = Path(self.macro_path.get())
        if not path.exists():
            self.save_current_macro()
        os.startfile(path)

    def open_docs(self) -> None:
        candidates = [app_root() / "docs" / "local-macro-runner.md", bundled_root() / "docs" / "local-macro-runner.md"]
        for path in candidates:
            if path.exists():
                os.startfile(path)
                return
        messagebox.showinfo(APP_TITLE, "说明文件在 docs\\local-macro-runner.md")

    def validate_macro(self) -> None:
        try:
            data = self.save_current_macro()
            macro_runner.validate_macro(data)
            self.write_log("校验通过")
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            self.write_log("校验失败")

    def play(self, *, dry_run: bool) -> None:
        try:
            self.save_current_macro()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        label = "预演" if dry_run else "播放"
        self.run_worker(label, lambda: macro_runner.play_macro(Path(self.macro_path.get()), dry_run=dry_run, override_repeat=None))

    def start_recording(self) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showwarning(APP_TITLE, "播放或预演正在执行，请稍后。")
            return
        if self.recorder.running:
            self.write_log("正在录制")
            return
        self.key_capture.stop()
        try:
            self.stop_window = RecordingStopWindow(self.root, self.stop_recording)
            self.recorder.start()
        except Exception as exc:
            self.close_stop_window()
            messagebox.showerror(APP_TITLE, str(exc))
            return
        self.set_status("录制中")
        self.write_log("开始录制。用左上角小窗停止录制。")
        self.root.withdraw()

    def stop_recording(self) -> None:
        was_running = self.recorder.running
        actions = self.recorder.stop()
        self.close_stop_window()
        self.root.deiconify()
        self.root.lift()
        if not was_running:
            self.set_status("就绪")
            return
        if not actions:
            self.write_log("没有录到动作")
            self.set_status("就绪")
            return
        try:
            data = self.current_macro()
            data["actions"] = actions
            macro_runner.validate_macro(data)
            macro_runner.save_macro(Path(self.macro_path.get()), data)
            self.refresh_action_list(actions)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        self.write_log(f"录制完成：{len(actions)} 个动作")

    def add_key(self) -> None:
        if self.key_capture.running:
            self.write_log("正在等待按键")
            return
        self.write_log("请直接按下要录入的键")
        self.key_capture.start_key()

    def on_key_captured(self, key: str) -> None:
        self.root.after(0, lambda: self.append_action({"type": "press", "key": key}))

    def on_hotkey_captured(self, keys: list[str]) -> None:
        def append() -> None:
            if len(keys) == 1:
                self.append_action({"type": "press", "key": keys[0]})
            else:
                self.append_action({"type": "hotkey", "keys": keys})

        self.root.after(0, append)

    def on_key_capture_error(self, message: str) -> None:
        self.root.after(0, lambda: messagebox.showerror(APP_TITLE, message))

    def add_hotkey(self) -> None:
        if self.key_capture.running:
            self.write_log("正在等待按键")
            return
        self.write_log("请按住组合键，全部松开后自动录入")
        self.key_capture.start_hotkey()

    def add_text(self) -> None:
        value = simpledialog.askstring(APP_TITLE, "输入要写入的文本：", parent=self.root)
        if value:
            self.append_action({"type": "write", "text": value})

    def add_wait(self) -> None:
        value = simpledialog.askfloat(APP_TITLE, "等待多少秒：", parent=self.root, minvalue=0)
        if value is not None:
            self.append_action({"type": "wait", "seconds": float(value)})

    def append_action(self, action: dict) -> None:
        try:
            data = self.current_macro()
            data["actions"].append(action)
            macro_runner.validate_macro(data)
            macro_runner.save_macro(Path(self.macro_path.get()), data)
            self.refresh_action_list(data["actions"])
            self.write_log("已添加：" + macro_runner.describe_action(action))
        except Exception as exc:
            messagebox.showerror(APP_TITLE, str(exc))

    def delete_selected(self) -> None:
        index = self.selected_index()
        if index is None:
            return
        data = self.current_macro()
        if 0 <= index < len(data["actions"]):
            removed = data["actions"].pop(index)
            macro_runner.save_macro(Path(self.macro_path.get()), data)
            self.refresh_action_list(data["actions"])
            self.write_log("已删除：" + macro_runner.describe_action(removed))

    def move_selected(self, direction: int) -> None:
        index = self.selected_index()
        if index is None:
            return
        data = self.current_macro()
        new_index = index + direction
        if not 0 <= new_index < len(data["actions"]):
            return
        data["actions"][index], data["actions"][new_index] = data["actions"][new_index], data["actions"][index]
        macro_runner.save_macro(Path(self.macro_path.get()), data)
        self.refresh_action_list(data["actions"])
        self.action_tree.selection_set(str(new_index))

    def clear_actions(self) -> None:
        if not messagebox.askyesno(APP_TITLE, "确定清空全部动作吗？"):
            return
        data = self.current_macro()
        data["actions"] = []
        macro_runner.save_macro(Path(self.macro_path.get()), data)
        self.refresh_action_list([])
        self.write_log("已清空动作")

    def run_worker(self, label: str, func) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showwarning(APP_TITLE, "已有任务正在运行。")
            return

        def target() -> None:
            self.enqueue(f"{label}开始")
            output = io.StringIO()
            try:
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    func()
                for line in output.getvalue().splitlines():
                    if line.strip():
                        self.enqueue(line.strip())
                self.enqueue(f"{label}完成")
            except Exception:
                for line in output.getvalue().splitlines():
                    if line.strip():
                        self.enqueue(line.strip())
                self.enqueue(traceback.format_exc().splitlines()[-1])
                self.enqueue(f"{label}失败")

        self.worker = threading.Thread(target=target, daemon=True)
        self.worker.start()

    def enqueue(self, text: str) -> None:
        self.queue.put(text)

    def drain_queue(self) -> None:
        while True:
            try:
                text = self.queue.get_nowait()
            except queue.Empty:
                break
            self.write_log(text)
        self.root.after(100, self.drain_queue)

    def write_log(self, text: str) -> None:
        self.log.insert("", "end", values=(text,))
        children = self.log.get_children()
        if children:
            self.log.see(children[-1])
        self.set_status(text if len(text) <= 36 else text[:36] + "...")

    def set_status(self, text: str) -> None:
        self.status.set(text)

    def is_point_inside_launcher(self, x: int, y: int) -> bool:
        if self.stop_window is not None and self.stop_window.contains(x, y):
            return True
        if not self.root.winfo_viewable():
            return False
        left = self.root.winfo_rootx()
        top = self.root.winfo_rooty()
        right = left + self.root.winfo_width()
        bottom = top + self.root.winfo_height()
        return left <= x <= right and top <= y <= bottom

    def close_stop_window(self) -> None:
        if self.stop_window is not None:
            self.stop_window.close()
            self.stop_window = None

    def on_close(self) -> None:
        self.recorder.stop()
        self.key_capture.stop()
        self.close_stop_window()
        self.root.destroy()


def main() -> int:
    root = Tk()
    MacroLauncher(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
