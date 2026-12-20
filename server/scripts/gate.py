"""시나리오별 검사 결과를 기대표와 비교하고 마크다운 표를 출력한다."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ("arrival", "range", "interval", "format")
VERDICTS = ("pass", "fail", "na")


def read_verdicts(scenario):
    path = ROOT / "out" / scenario / "report.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        checks = report["checks"]
        if report["scenario"] != scenario or not isinstance(checks, list):
            raise ValueError("시나리오 또는 checks 형식 불일치")
        verdicts = {check["name"]: check["verdict"] for check in checks}
        if len(checks) != len(CHECKS) or verdicts.keys() != set(CHECKS):
            raise ValueError("네 검사 이름이 일치해야 합니다.")
        if any(verdict not in VERDICTS for verdict in verdicts.values()):
            raise ValueError("지원하지 않는 검사 판정")
        return verdicts, report.get("expected_rule")
    except (OSError, ValueError, TypeError, KeyError):
        print(f"{scenario}: 판정 파일이 없거나 형식이 잘못됐습니다.", file=sys.stderr)
        return {}, None


def load_expected():
    return json.loads((ROOT / "expected.json").read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-scenarios", action="store_true", help="기대표 순서대로 시나리오 이름 출력")
    args = parser.parse_args()
    expected = load_expected()
    if not expected:
        # 빈 기대표면 시나리오를 하나도 안 돌리고 통과하게 되므로 막는다.
        sys.exit("expected.json에 시나리오가 없습니다.")
    if args.list_scenarios:
        print("\n".join(expected))
        return 0
    rows = [
        "fail 칸은 일부러 넣은 고장을 검사가 잡아낸 결과다. 모든 줄이 '일치'여야 게이트를 통과한다.",
        "",
        "| 시나리오 | " + " | ".join(CHECKS) + " | 기대 | 일치 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    matched = True
    for scenario, expected_checks in expected.items():
        actual_checks, expected_rule = read_verdicts(scenario)
        rule_checks = expected_rule if isinstance(expected_rule, dict) else {}
        cells = [scenario]
        row_ok = True
        for name in CHECKS:
            actual = actual_checks.get(name, "없음")
            target = expected_checks[name]
            if actual != target:
                row_ok = False
                actual = f"{actual} (기대 {target})"
            if rule_checks.get(name) != target:
                row_ok = False
                print(f"{scenario}/{name}: 기대 규칙 {rule_checks.get(name, '없음')} (기대 {target})",
                      file=sys.stderr)
            cells.append(actual)
        for name in sorted(rule_checks.keys() - expected_checks.keys()):
            row_ok = False
            print(f"{scenario}/{name}: 기대 규칙에만 있는 검사", file=sys.stderr)
        failing = [name for name in CHECKS if expected_checks[name] == "fail"]
        cells.append(" · ".join(failing) + " fail" if failing else "모두 pass")
        cells.append("일치" if row_ok else "불일치")
        matched = matched and row_ok
        rows.append("| " + " | ".join(cells) + " |")
    table = "\n".join(rows)
    print(table)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as stream:
            stream.write(f"{table}\n\n")
    return 0 if matched else 1


if __name__ == "__main__":
    sys.exit(main())
