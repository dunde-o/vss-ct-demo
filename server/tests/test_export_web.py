"""실행 간 CAN 입력이 다르면 기존 웹 결과를 보존하는지 검사한다."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ExportWebTest(unittest.TestCase):
    def test_mismatched_frames_leave_existing_export_untouched(self):
        workspace_out = ROOT / "out"
        workspace_out.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workspace_out) as directory:
            root = Path(directory) / "server"
            (root / "scripts").mkdir(parents=True)
            script = root / "scripts" / "export_web.py"
            shutil.copyfile(ROOT / "scripts" / script.name, script)
            for name in ("expected.json", "scenarios.json"):
                shutil.copyfile(ROOT / name, root / name)

            scenarios = json.loads((root / "expected.json").read_text(encoding="utf-8"))
            frames = [
                {"k": "f", "t": 1000.0, "id": 0x257, "d": "03E9564822010000", "a": "s"},
                {"k": "f", "t": 1000.1, "id": 0x266, "d": "0100032203009401", "a": "i"},
            ]
            for scenario in scenarios:
                run = root / "out" / scenario
                run.mkdir(parents=True)
                ordered = frames[::-1] if scenario == "combined" else frames
                (run / "provider-trace.jsonl").write_text(
                    "".join(json.dumps(frame) + "\n" for frame in ordered), encoding="utf-8"
                )
                (run / "received.jsonl").touch()

            destination = root.parent / "web" / "public" / "runs"
            original = {
                "index.json": b'{"old":true}\n',
                "can.json": b'{"frames":[]}\n',
                "normal/replay.json": b'{"actions":"s"}\n',
            }
            for name, contents in original.items():
                path = destination / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(contents)

            result = subprocess.run([sys.executable, str(script)], capture_output=True, encoding="utf-8")

            self.assertEqual(result.returncode, 1)
            self.assertIn("combined: 원본 CAN 프레임 기록이 normal과 다릅니다.", result.stderr)
            self.assertEqual(
                {str(path.relative_to(destination)): path.read_bytes() for path in destination.rglob("*") if path.is_file()},
                original,
            )
            self.assertEqual(list(destination.parent.iterdir()), [destination])
