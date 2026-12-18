"""server/out/ 결과를 저장소 루트의 web/public/runs/로 내보낸다.

출력은 저장소 루트의 web/public/runs/로 고정이다(git이 추적하는 폴더). 그 폴더에 index.json, can.json과
<시나리오>/signals.json, <시나리오>/containers.json, <시나리오>/replay.json 말고 다른 것이
있으면 아무것도 지우지 않고 종료 1로 멈춘다. 임시·백업 폴더는 web/public/ 안에 매번 새 고유 이름으로 만들고,
이번 실행이 만든 것만 지운다. 이전 실행이 남긴 것은 경고만 낸다.
"""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
DEST = ROOT.parent / "web" / "public" / "runs"
# (VSS 경로, CAN ID): 화면 레인 순서
SIGNALS = (
    ("Vehicle.Speed", "0x257"),
    ("Vehicle.Cabin.Infotainment.HMI.SpeedUnit", "0x257"),
    ("Vehicle.Powertrain.ElectricMotor.Power", "0x266"),
    ("Vehicle.Powertrain.Transmission.CurrentGear", "0x118"),
    ("Vehicle.Powertrain.Transmission.IsParkLockEngaged", "0x118"),
)
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
CAN_LIMIT_BYTES = 700_000
REPLAY_LIMIT_BYTES = 300_000
TOTAL_LIMIT_BYTES = 4_000_000


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def relative_time(ts, start):
    return round(ts - start, 3)


def read_replays(out, scenario_names):
    shared_frames = None
    paths = [path for path, _ in SIGNALS]
    path_ids = {path: index for index, path in enumerate(paths)}
    replays = {}
    for name in scenario_names:
        provider = list(read_jsonl(out / name / "provider-trace.jsonl"))
        frame_records = [record for record in provider if record["k"] == "f"]
        frames = [(record["t"], record["id"], record["d"]) for record in frame_records]
        if not frames:
            raise ValueError(f"{name}: 원본 CAN 프레임 기록이 비어 있습니다.")
        if shared_frames is None:
            shared_frames = frames
            reference = name
            start = frames[0][0]
        elif frames != shared_frames:
            raise ValueError(f"{name}: 원본 CAN 프레임 기록이 {reference}과 다릅니다.")

        replay = {
            "start": start,
            "actions": "".join(record["a"] for record in frame_records),
            "paths": paths,
            "sent": [], "sent_bad": [], "received": [], "received_bad": [],
        }
        for record in provider:
            if record["k"] == "p":
                replay["sent"].append([
                    relative_time(record["t"], start), path_ids[record["path"]], record["v"], record["m"],
                ])
            elif record["k"] == "b":
                replay["sent_bad"].append([relative_time(record["t"], start), record["key"], record["raw"]])
        for record in read_jsonl(out / name / "received.jsonl"):
            if record["k"] == "r":
                replay["received"].append([
                    relative_time(record["t"], start), path_ids[record["path"]], record["v"],
                ])
            elif record["k"] == "x":
                after = record["after"]
                replay["received_bad"].append([
                    relative_time(after, start) if after is not None else None,
                    record["key"], record["raw"], record["why"],
                ])
        replays[name] = replay

    can = {
        "start": start,
        "frames": [[relative_time(ts, start), can_id, data] for ts, can_id, data in shared_frames],
    }
    return can, replays


def write_replay_json(path, data, limit):
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > limit:
        raise ValueError(f"{path.name}: {len(encoded):,}바이트로 {limit:,}바이트 제한을 초과했습니다.")
    path.write_bytes(encoded)


def vss_node(tree, path):
    node = tree
    for index, key in enumerate(path.split(".")):
        node = node[key] if index == 0 else node["children"][key]
    return node


def signal_info(tree):
    infos = []
    for path, can_id in SIGNALS:
        node = vss_node(tree, path)
        infos.append({
            "path": path,
            "short": path.rsplit(".", 1)[-1],
            "can_id": can_id,
            "datatype": node["datatype"],
            "unit": node.get("unit"),
            "interval_ms": node["dbc2vss"]["interval_ms"],
        })
    return infos


def mask_addresses(containers):
    """로그의 IPv4 주소를 x.x.x.x로 가린다. 포트는 둔다."""
    for container in containers:
        container["log_tail"] = [IPV4.sub("x.x.x.x", line) for line in container["log_tail"]]
    return containers


def build(out, dest, expected, scenarios, can, replays):
    """입력을 모두 확인하며 dest에 결과를 만든다."""
    write_replay_json(dest / "can.json", can, CAN_LIMIT_BYTES)
    run_path = out / "run.json"
    reports = {}
    for name in expected:
        (dest / name).mkdir()
        write_replay_json(dest / name / "replay.json", replays[name], REPLAY_LIMIT_BYTES)
        report_path = out / name / "report.json"
        if not report_path.is_file():
            continue
        report = read_json(report_path)
        report.pop("injected", None)
        report.pop("expected_rule", None)
        reports[name] = report
        shutil.copyfile(out / name / "signals.json", dest / name / "signals.json")
        containers = mask_addresses(read_json(out / name / "containers.json"))
        (dest / name / "containers.json").write_text(
            json.dumps(containers, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    index = {
        "run": read_json(run_path) if run_path.is_file() else None,
        "scenarios": [{"name": name, **info} for name, info in scenarios.items()],
        "expected": expected,
        "expectations": read_json(ROOT / "expectations.json"),
        "signals": signal_info(read_json(ROOT / "data" / "vss_dbc.json")),
        "reports": reports,
    }
    (dest / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    total = sum(path.stat().st_size for path in dest.rglob("*") if path.is_file())
    if total > TOTAL_LIMIT_BYTES:
        raise ValueError(f"전체 출력이 {total:,}바이트로 {TOTAL_LIMIT_BYTES:,}바이트 제한을 초과했습니다.")
    return len(reports)


ROOT_FILES = {"index.json", "can.json"}
DETAIL_FILES = {"signals.json", "containers.json", "replay.json"}
PREFIX = ".runs-"


def is_export_dir(path, scenario_names):
    """없거나, 이 스크립트가 만든 모양(재귀적으로 위 파일들뿐)이면 True."""
    if path.is_symlink():
        return False
    if not path.exists():
        return True
    if not path.is_dir() or not (path / "index.json").is_file():
        return False
    for child in path.iterdir():
        if child.is_symlink():
            return False
        if child.name in ROOT_FILES and child.is_file():
            continue
        if not (child.is_dir() and child.name in scenario_names):
            return False
        if any(not (f.is_file() and not f.is_symlink() and f.name in DETAIL_FILES) for f in child.iterdir()):
            return False
    return True


def replace_dir(temp, dest):
    """dest를 새 백업 폴더로 옮기고, temp를 dest로 옮기고, 백업을 지운다. 실패하면 되돌린다."""
    if not dest.exists():
        temp.rename(dest)
        return
    backup = Path(tempfile.mkdtemp(dir=dest.parent, prefix=PREFIX + "old-"))
    try:
        dest.rename(backup)  # 이번 실행이 만든 빈 폴더 위로 옮긴다
    except OSError:
        backup.rmdir()
        raise
    try:
        temp.rename(dest)
    except OSError:
        backup.rename(dest)
        raise
    shutil.rmtree(backup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT, help="읽을 결과 폴더")
    args = parser.parse_args()
    expected = read_json(ROOT / "expected.json")
    scenarios = read_json(ROOT / "scenarios.json")
    scripted = {name for name in expected if (ROOT / "drives" / f"{name}.jsonl").is_file()}
    expected = {name: checks for name, checks in expected.items() if name not in scripted}
    scenarios = {name: info for name, info in scenarios.items() if name not in scripted}
    if list(scenarios) != list(expected):
        print("scenarios.json과 expected.json의 시나리오 키가 다릅니다.", file=sys.stderr)
        return 1
    if not is_export_dir(DEST, set(expected)):
        print(f"{DEST}에 이 스크립트가 만들지 않은 내용이 있어 아무것도 지우지 않습니다.", file=sys.stderr)
        return 1
    leftovers = sorted(p.name for p in DEST.parent.glob(PREFIX + "*"))
    if leftovers:
        print(f"경고: 이전 실행이 남긴 폴더는 지우지 않고 둡니다: {', '.join(leftovers)}", file=sys.stderr)
    temp = None
    try:
        can, replays = read_replays(args.out, expected)
        temp = Path(tempfile.mkdtemp(dir=DEST.parent, prefix=PREFIX))
        count = build(args.out, temp, expected, scenarios, can, replays)
        # 입력을 읽는 사이에 다른 파일이 생겼을 수 있어 옮기기 직전에 한 번 더 확인한다.
        if not is_export_dir(DEST, set(expected)):
            raise ValueError(f"{DEST}에 이 스크립트가 만들지 않은 내용이 생겨 아무것도 지우지 않습니다.")
        replace_dir(temp, DEST)
    except (OSError, ValueError, KeyError, TypeError) as error:
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)
        print(f"내보내기 실패, 기존 {DEST.name}는 그대로 둡니다: {error}", file=sys.stderr)
        return 1
    print(f"{count}/{len(expected)}개 시나리오 결과를 {DEST}에 내보냈습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
