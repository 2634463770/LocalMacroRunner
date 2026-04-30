import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "macro_runner.py"


spec = importlib.util.spec_from_file_location("macro_runner", SCRIPT)
macro_runner = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules["macro_runner"] = macro_runner
spec.loader.exec_module(macro_runner)


class MacroRunnerTests(unittest.TestCase):
    def test_example_macro_validates(self):
        macro_runner.load_macro(ROOT / "macros" / "example_macro.json")

    def test_jitter_never_negative(self):
        for _ in range(100):
            self.assertGreaterEqual(macro_runner.random_delay(0.1, 1.0), 0.0)

    def test_invalid_repeat_count_is_rejected(self):
        data = json.loads((ROOT / "macros" / "example_macro.json").read_text(encoding="utf-8"))
        data["settings"]["repeat_count"] = 0
        with self.assertRaises(macro_runner.MacroError):
            macro_runner.validate_macro(data)

    def test_modifier_keys_are_normalized_for_playback(self):
        key = type("Key", (), {"char": None, "name": "ctrl_l"})()
        self.assertEqual(macro_runner.key_to_name(key), "ctrl")

    def test_dry_run_does_not_need_desktop_dependencies(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "play", str(ROOT / "macros" / "example_macro.json"), "--dry-run"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Run 1/1", result.stdout)

    def test_add_write_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "macro.json"
            subprocess.run([sys.executable, str(SCRIPT), "init", str(path)], check=True, capture_output=True, text=True)
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "add-write",
                    str(path),
                    "--choice",
                    "A",
                    "--choice",
                    "B",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["actions"][-1], {"type": "write", "choices": ["A", "B"]})


if __name__ == "__main__":
    unittest.main()
