#!/usr/bin/env python3
"""Local mouse and keyboard macro runner.

This tool is intentionally scoped to authorized local desktop automation.
Random delay jitter is only for local timing tolerance, such as waiting for
windows to load or avoiding conflicts from perfectly fixed timing.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


SUPPORTED_ACTIONS = {"move", "click", "press", "hotkey", "write", "wait"}
SUPPORTED_BUTTONS = {"left", "right", "middle"}
KEY_ALIASES = {
    "ctrl_l": "ctrl",
    "ctrl_r": "ctrl",
    "shift_l": "shift",
    "shift_r": "shift",
    "alt_l": "alt",
    "alt_r": "alt",
    "alt_gr": "alt",
    "cmd": "win",
    "cmd_l": "win",
    "cmd_r": "win",
}
DEFAULT_MACRO = {
    "version": 1,
    "description": "Authorized local desktop macro. Edit actions before running.",
    "settings": {
        "interval_seconds": 0.5,
        "jitter_seconds": 0.15,
        "repeat_count": 1,
        "countdown_seconds": 3,
        "safe_stop_key": "esc",
    },
    "actions": [
        {"type": "click", "x": 100, "y": 100, "button": "left"},
        {"type": "write", "text": "hello"},
        {"type": "press", "key": "enter"},
    ],
}


class MacroError(ValueError):
    """Raised when a macro file or action is invalid."""


@dataclass
class StopState:
    requested: bool = False


def load_macro(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise MacroError(f"Macro file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise MacroError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise MacroError("Macro root must be a JSON object.")
    validate_macro(data)
    return data


def save_macro(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def require_number(action: dict[str, Any], name: str, *, minimum: float | None = None) -> float:
    value = action.get(name)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise MacroError(f"Action {action!r} requires numeric '{name}'.")
    if minimum is not None and value < minimum:
        raise MacroError(f"Action {action!r} requires '{name}' >= {minimum}.")
    return float(value)


def require_string(action: dict[str, Any], name: str) -> str:
    value = action.get(name)
    if not isinstance(value, str) or not value:
        raise MacroError(f"Action {action!r} requires non-empty string '{name}'.")
    return value


def validate_macro(data: dict[str, Any]) -> None:
    settings = data.get("settings", {})
    actions = data.get("actions")
    if not isinstance(settings, dict):
        raise MacroError("'settings' must be an object.")
    if not isinstance(actions, list) or not actions:
        raise MacroError("'actions' must be a non-empty list.")

    interval = settings.get("interval_seconds", 0)
    jitter = settings.get("jitter_seconds", 0)
    repeat = settings.get("repeat_count", 1)
    countdown = settings.get("countdown_seconds", 0)
    safe_stop_key = settings.get("safe_stop_key", "esc")

    for name, value in {
        "interval_seconds": interval,
        "jitter_seconds": jitter,
        "countdown_seconds": countdown,
    }.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            raise MacroError(f"settings.{name} must be a number >= 0.")
    if not isinstance(repeat, int) or isinstance(repeat, bool) or repeat < 1:
        raise MacroError("settings.repeat_count must be an integer >= 1.")
    if not isinstance(safe_stop_key, str) or not safe_stop_key:
        raise MacroError("settings.safe_stop_key must be a non-empty string.")

    for index, action in enumerate(actions, start=1):
        if not isinstance(action, dict):
            raise MacroError(f"Action #{index} must be an object.")
        action_type = action.get("type")
        if action_type not in SUPPORTED_ACTIONS:
            raise MacroError(f"Action #{index} has unsupported type: {action_type!r}.")
        if action_type in {"move", "click"}:
            require_number(action, "x")
            require_number(action, "y")
        if action_type == "click":
            button = action.get("button", "left")
            clicks = action.get("clicks", 1)
            if button not in SUPPORTED_BUTTONS:
                raise MacroError(f"Action #{index} has unsupported button: {button!r}.")
            if not isinstance(clicks, int) or isinstance(clicks, bool) or clicks < 1:
                raise MacroError(f"Action #{index} field 'clicks' must be an integer >= 1.")
        if action_type == "move":
            duration = action.get("duration", 0)
            if not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration < 0:
                raise MacroError(f"Action #{index} field 'duration' must be a number >= 0.")
        if action_type == "press":
            require_string(action, "key")
        if action_type == "hotkey":
            keys = action.get("keys")
            if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys):
                raise MacroError(f"Action #{index} field 'keys' must be a non-empty string list.")
        if action_type == "write":
            has_text = isinstance(action.get("text"), str)
            choices = action.get("choices")
            has_choices = isinstance(choices, list) and choices and all(isinstance(x, str) for x in choices)
            if not has_text and not has_choices:
                raise MacroError(f"Action #{index} write action needs 'text' or non-empty 'choices'.")
        if action_type == "wait":
            require_number(action, "seconds", minimum=0)


def random_delay(base: float, jitter: float) -> float:
    if jitter <= 0:
        return base
    return max(0.0, base + random.uniform(-jitter, jitter))


def describe_action(action: dict[str, Any]) -> str:
    action_type = action["type"]
    if action_type == "click":
        return f"click {action.get('button', 'left')} at ({action['x']}, {action['y']})"
    if action_type == "move":
        return f"move to ({action['x']}, {action['y']})"
    if action_type == "press":
        return f"press {action['key']}"
    if action_type == "hotkey":
        return "hotkey " + "+".join(action["keys"])
    if action_type == "write":
        if "choices" in action:
            return f"write random choice from {len(action['choices'])} value(s)"
        return f"write {action['text']!r}"
    if action_type == "wait":
        return f"wait {action['seconds']}s"
    return str(action)


def setup_safe_stop(key_name: str, stop_state: StopState):
    try:
        from pynput import keyboard  # type: ignore
    except ImportError:
        print("Safe-stop hotkey needs pynput. Ctrl+C and pyautogui corner fail-safe remain available.")
        return None

    def on_press(key):
        if key_to_name(key) == key_name.lower():
            stop_state.requested = True
            return False
        return None

    listener = keyboard.Listener(on_press=on_press)
    listener.daemon = True
    listener.start()
    print(f"Safe stop armed: press {key_name!r} to stop playback.")
    return listener


def key_to_name(key: Any) -> str:
    name = getattr(key, "char", None)
    if name:
        return str(name).lower()
    name = getattr(key, "name", None)
    if name:
        value = str(name).lower()
        return KEY_ALIASES.get(value, value)
    raw = str(key)
    value = raw.removeprefix("Key.").lower()
    return KEY_ALIASES.get(value, value)


def execute_action(action: dict[str, Any], pyautogui: Any, *, dry_run: bool) -> None:
    print(" - " + describe_action(action))
    if dry_run:
        return

    action_type = action["type"]
    if action_type == "move":
        pyautogui.moveTo(action["x"], action["y"], duration=action.get("duration", 0))
    elif action_type == "click":
        pyautogui.click(
            x=action["x"],
            y=action["y"],
            clicks=action.get("clicks", 1),
            button=action.get("button", "left"),
        )
    elif action_type == "press":
        pyautogui.press(action["key"])
    elif action_type == "hotkey":
        pyautogui.hotkey(*action["keys"])
    elif action_type == "write":
        text = random.choice(action["choices"]) if "choices" in action else action["text"]
        write_text(pyautogui, text, interval=action.get("key_interval", 0))
    elif action_type == "wait":
        time.sleep(action["seconds"])


def write_text(pyautogui: Any, text: str, *, interval: float = 0) -> None:
    if text.isascii():
        pyautogui.write(text, interval=interval)
        return
    try:
        import pyperclip  # type: ignore
    except ImportError as exc:
        raise MacroError("Unicode text input needs pyperclip. Install with: py -3 -m pip install pyperclip") from exc
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")


def play_macro(path: Path, *, dry_run: bool, override_repeat: int | None) -> None:
    macro = load_macro(path)
    settings = macro["settings"]
    repeat_count = override_repeat if override_repeat is not None else settings.get("repeat_count", 1)
    interval = float(settings.get("interval_seconds", 0))
    jitter = float(settings.get("jitter_seconds", 0))
    countdown = float(settings.get("countdown_seconds", 0))
    safe_stop_key = settings.get("safe_stop_key", "esc")
    stop_state = StopState()
    listener = None
    pyautogui = None

    if not dry_run:
        try:
            import pyautogui  # type: ignore
        except ImportError as exc:
            raise MacroError("Playback needs pyautogui. Install with: py -3 -m pip install pyautogui pynput") from exc
        pyautogui.FAILSAFE = True
        listener = setup_safe_stop(safe_stop_key, stop_state)

    if countdown > 0:
        print(f"Starting in {countdown:g}s. Focus the target local app now.")
        if not dry_run:
            time.sleep(countdown)

    try:
        for run_index in range(1, repeat_count + 1):
            if stop_state.requested:
                break
            print(f"Run {run_index}/{repeat_count}")
            for action_index, action in enumerate(macro["actions"], start=1):
                if stop_state.requested:
                    break
                print(f"Action {action_index}/{len(macro['actions'])}", end="")
                execute_action(action, pyautogui, dry_run=dry_run)
                delay = random_delay(interval, jitter)
                if delay > 0:
                    print(f"   delay {delay:.3f}s")
                    if not dry_run:
                        time.sleep(delay)
    except KeyboardInterrupt:
        stop_state.requested = True
        print("\nPlayback stopped by Ctrl+C.")
    finally:
        if listener is not None:
            listener.stop()

    if stop_state.requested:
        print("Playback stopped safely.")
    else:
        print("Playback finished.")


def append_action(path: Path, action: dict[str, Any]) -> None:
    try:
        macro = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        macro = {"version": 1, "settings": dict(DEFAULT_MACRO["settings"]), "actions": []}
    except json.JSONDecodeError as exc:
        raise MacroError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(macro, dict):
        raise MacroError("Macro root must be a JSON object.")
    if not isinstance(macro.get("settings"), dict):
        macro["settings"] = dict(DEFAULT_MACRO["settings"])
    if "actions" not in macro:
        macro["actions"] = []
    if not isinstance(macro["actions"], list):
        raise MacroError("'actions' must be a list.")
    macro["actions"].append(action)
    validate_macro(macro)
    save_macro(path, macro)
    print(f"Added action: {describe_action(action)}")


def record_macro(path: Path, *, duration: float, record_moves: bool) -> None:
    try:
        from pynput import keyboard, mouse  # type: ignore
    except ImportError as exc:
        raise MacroError("Recording needs pynput. Install with: py -3 -m pip install pynput") from exc

    actions: list[dict[str, Any]] = []
    started = time.monotonic()
    last_move = 0.0

    def elapsed() -> float:
        return time.monotonic() - started

    def maybe_wait() -> None:
        if actions:
            return
        if elapsed() > 0.05:
            actions.append({"type": "wait", "seconds": round(elapsed(), 3)})

    def on_click(x, y, button, pressed):
        if not pressed:
            return
        maybe_wait()
        actions.append({"type": "click", "x": int(x), "y": int(y), "button": str(button).split(".")[-1]})

    def on_move(x, y):
        nonlocal last_move
        if not record_moves:
            return
        now = time.monotonic()
        if now - last_move < 0.25:
            return
        last_move = now
        maybe_wait()
        actions.append({"type": "move", "x": int(x), "y": int(y), "duration": 0})

    def on_press(key):
        name = key_to_name(key)
        if name == "esc":
            return False
        maybe_wait()
        actions.append({"type": "press", "key": name})
        return None

    print(f"Recording for up to {duration:g}s. Press Esc to stop early.")
    mouse_listener = mouse.Listener(on_click=on_click, on_move=on_move)
    keyboard_listener = keyboard.Listener(on_press=on_press)
    mouse_listener.start()
    keyboard_listener.start()
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline and keyboard_listener.running:
        time.sleep(0.05)
    mouse_listener.stop()
    keyboard_listener.stop()

    macro = DEFAULT_MACRO.copy()
    macro["settings"] = dict(DEFAULT_MACRO["settings"])
    macro["actions"] = actions or [{"type": "wait", "seconds": 1}]
    save_macro(path, macro)
    print(f"Recorded {len(macro['actions'])} action(s) to {path}. Review before playback.")


def parse_key_values(items: Iterable[str]) -> list[str]:
    values = [item for item in items if item]
    if not values:
        raise MacroError("At least one choice is required.")
    return values


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Authorized local mouse/keyboard macro tool.")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="Create an editable example macro JSON file.")
    init.add_argument("path", type=Path)

    validate = sub.add_parser("validate", help="Validate a macro JSON file.")
    validate.add_argument("path", type=Path)

    play = sub.add_parser("play", help="Run a macro JSON file.")
    play.add_argument("path", type=Path)
    play.add_argument("--dry-run", action="store_true", help="Print actions without controlling the desktop.")
    play.add_argument("--repeat", type=int, help="Override settings.repeat_count for this run.")

    record = sub.add_parser("record", help="Record mouse clicks and key presses to a macro JSON file.")
    record.add_argument("path", type=Path)
    record.add_argument("--duration", type=float, default=10)
    record.add_argument("--record-moves", action="store_true")

    add_click = sub.add_parser("add-click", help="Append a click action.")
    add_click.add_argument("path", type=Path)
    add_click.add_argument("--x", type=int, required=True)
    add_click.add_argument("--y", type=int, required=True)
    add_click.add_argument("--button", choices=sorted(SUPPORTED_BUTTONS), default="left")

    add_move = sub.add_parser("add-move", help="Append a mouse move action.")
    add_move.add_argument("path", type=Path)
    add_move.add_argument("--x", type=int, required=True)
    add_move.add_argument("--y", type=int, required=True)
    add_move.add_argument("--duration", type=float, default=0)

    add_press = sub.add_parser("add-press", help="Append a key press action.")
    add_press.add_argument("path", type=Path)
    add_press.add_argument("--key", required=True)

    add_hotkey = sub.add_parser("add-hotkey", help="Append a hotkey action.")
    add_hotkey.add_argument("path", type=Path)
    add_hotkey.add_argument("--keys", nargs="+", required=True)

    add_write = sub.add_parser("add-write", help="Append text input.")
    add_write.add_argument("path", type=Path)
    add_write.add_argument("--text")
    add_write.add_argument("--choice", action="append", default=[])

    add_wait = sub.add_parser("add-wait", help="Append a wait action.")
    add_wait.add_argument("path", type=Path)
    add_wait.add_argument("--seconds", type=float, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            save_macro(args.path, DEFAULT_MACRO)
            print(f"Created {args.path}")
        elif args.command == "validate":
            load_macro(args.path)
            print(f"Valid macro: {args.path}")
        elif args.command == "play":
            if args.repeat is not None and args.repeat < 1:
                raise MacroError("--repeat must be >= 1.")
            play_macro(args.path, dry_run=args.dry_run, override_repeat=args.repeat)
        elif args.command == "record":
            if args.duration <= 0:
                raise MacroError("--duration must be > 0.")
            record_macro(args.path, duration=args.duration, record_moves=args.record_moves)
        elif args.command == "add-click":
            append_action(args.path, {"type": "click", "x": args.x, "y": args.y, "button": args.button})
        elif args.command == "add-move":
            append_action(args.path, {"type": "move", "x": args.x, "y": args.y, "duration": args.duration})
        elif args.command == "add-press":
            append_action(args.path, {"type": "press", "key": args.key})
        elif args.command == "add-hotkey":
            append_action(args.path, {"type": "hotkey", "keys": args.keys})
        elif args.command == "add-write":
            if args.choice:
                append_action(args.path, {"type": "write", "choices": parse_key_values(args.choice)})
            elif args.text is not None:
                append_action(args.path, {"type": "write", "text": args.text})
            else:
                raise MacroError("add-write needs --text or one or more --choice values.")
        elif args.command == "add-wait":
            append_action(args.path, {"type": "wait", "seconds": args.seconds})
        else:
            parser.error("unknown command")
    except MacroError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
