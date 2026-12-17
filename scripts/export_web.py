"""out/의 테스트 결과를 웹이 읽는 web/public/runs/로 내보낸다."""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
DEST = ROOT / "web" / "public" / "runs"
# (VSS 경로, CAN ID): 화면 레인 순서
SIGNALS = (
    ("Vehicle.Speed", "0x257"),
    ("Vehicle.Cabin.Infotainment.HMI.SpeedUnit", "0x257"),
    ("Vehicle.Powertrain.ElectricMotor.Power", "0x266"),
    ("Vehicle.Powertrain.Transmission.CurrentGear", "0x118"),
    ("Vehicle.Powertrain.Transmission.IsParkLockEngaged", "0x118"),
)
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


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
            "allowed": node.get("allowed"),
        })
    return infos


def mask_addresses(containers):
    """로그의 IPv4 주소를 x.x.x.x로 가린다. 포트는 둔다."""
    for container in containers:
        container["log_tail"] = [IPV4.sub("x.x.x.x", line) for line in container["log_tail"]]
    return containers


def build(out, dest, expected, scenarios):
    """입력을 모두 확인하며 dest에 결과를 만든다."""
    run_path = out / "run.json"
    reports = {}
    for name in expected:
        report_path = out / name / "report.json"
        if not report_path.is_file():
            continue
        reports[name] = read_json(report_path)
        (dest / name).mkdir(parents=True)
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
    return len(reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT, help="읽을 결과 폴더")
    parser.add_argument("--dest", type=Path, default=DEST, help="내보낼 폴더")
    args = parser.parse_args()
    expected = read_json(ROOT / "expected.json")
    scenarios = read_json(ROOT / "scenarios.json")
    if list(scenarios) != list(expected):
        print("scenarios.json과 expected.json의 시나리오 키가 다릅니다.", file=sys.stderr)
        return 1
    # 옆의 임시 폴더에 다 만든 뒤 바꿔 끼워, 중간에 실패해도 기존 데이터가 남는다.
    temp = args.dest.with_name(args.dest.name + ".tmp")
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    try:
        count = build(args.out, temp, expected, scenarios)
    except (OSError, ValueError, KeyError) as error:
        shutil.rmtree(temp, ignore_errors=True)
        print(f"내보내기 실패, 기존 {args.dest.name}는 그대로 둡니다: {error}", file=sys.stderr)
        return 1
    shutil.rmtree(args.dest, ignore_errors=True)
    temp.rename(args.dest)
    print(f"{count}/{len(expected)}개 시나리오 결과를 {args.dest}에 내보냈습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
