"""받은 신호와 종료 표식으로 네 검사를 순수 함수에서 판정한다."""
# 처음·중간·끝의 시각 차이는 초 단위 소수점 여섯 자리로 반올림한 뒤 허용치와 비교한다.

from collections import Counter
import math

CHECK_NAMES = ("arrival", "range", "interval", "format")
TYPE_LIMITS = {"int8": (-128, 127), "int16": (-32768, 32767)}
TIMEOUT_REASON = "종료 표식 없음(수신 타임아웃)"
INVALID_JSON = object()


def is_finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def format_error(key, payload, definitions):
    if payload is INVALID_JSON:
        return "JSON 파싱 오류"
    if not isinstance(payload, dict):
        return "JSON 객체 아님"
    missing = {"path", "value", "ts"} - payload.keys()
    if missing:
        return f"누락 키 {', '.join(sorted(missing))}"
    path = payload["path"]
    if not isinstance(path, str) or key != path.replace(".", "/"):
        return "Zenoh 키와 path 불일치"
    if path not in definitions:
        return "정의에 없는 경로"
    if not is_finite_number(payload["ts"]):
        return "ts 형식 오류"
    return ""


def _group_samples(messages, definitions):
    signals = {path: [] for path in definitions}
    malformed = []
    for key, payload in messages:
        reason = format_error(key, payload, definitions)
        if reason:
            malformed.append((key, reason))
            continue
        signals[payload["path"]].append([payload["ts"], payload["value"]])
    for samples in signals.values():
        samples.sort(key=lambda sample: sample[0])
    return signals, malformed


def _value_reason(value, definition, project_range):
    datatype = definition["datatype"]
    if datatype in TYPE_LIMITS:
        lower, upper = TYPE_LIMITS[datatype]
        valid = type(value) is int and lower <= value <= upper
    elif datatype == "float":
        valid = is_finite_number(value)
    elif datatype == "boolean":
        valid = type(value) is bool
    elif datatype == "string":
        valid = isinstance(value, str)
    else:
        raise ValueError(f"지원하지 않는 datatype: {datatype}")
    if not valid:
        return f"{value!r} 값이 {datatype} 타입 범위를 벗어남"
    if "allowed" in definition and value not in definition["allowed"]:
        return f"{value!r} 값이 VSS allowed 목록에 없음"

    bounds = definition if "min" in definition or "max" in definition else project_range
    if ("min" in bounds and value < bounds["min"]) or ("max" in bounds and value > bounds["max"]):
        return f"{value!r} 값이 범위 {bounds.get('min')}~{bounds.get('max')} 밖"
    return ""


def _check(name, failures, reason=""):
    return {
        "name": name,
        "verdict": "fail" if failures or reason else "pass",
        "reason": reason or "; ".join(f"{path} {detail}" for path, detail in failures.items()),
        "failed_signals": list(failures),
    }


def judge(messages, end, definitions, project_ranges):
    signals, malformed = _group_samples(messages, definitions)
    return _judge_samples(signals, malformed, end, definitions, project_ranges)


def build_report(scenario, messages, end, definitions, project_ranges):
    signals, malformed = _group_samples(messages, definitions)
    marker = end or {}
    published = marker.get("published", {})
    received = {path: len(samples) for path, samples in signals.items()}
    report = {
        "scenario": scenario,
        "published": published,
        "received": received,
        "malformed": len(malformed),
        "first_ts": marker.get("first_ts"),
        "last_ts": marker.get("last_ts"),
        "checks": _judge_samples(signals, malformed, end, definitions, project_ranges),
    }
    return report, signals


def _judge_samples(signals, malformed, end, definitions, project_ranges):
    if end is None or not any(signals[path] for path in definitions):
        reason = TIMEOUT_REASON if end is None else "받은 신호 표본 없음"
        return [
            {"name": name, "verdict": "na", "reason": reason, "failed_signals": []}
            for name in CHECK_NAMES
        ]

    first_ts = end.get("first_ts")
    origin = first_ts if first_ts is not None else min(
        samples[0][0] for samples in signals.values() if samples
    )
    published = end.get("published", {})
    arrival_failures = {}
    range_failures = {}
    interval_failures = {}
    for path, definition in definitions.items():
        samples = signals[path]
        sent = published.get(path, 0)
        if len(samples) < sent:
            arrival_failures[path] = f"보냄 {sent}, 받음 {len(samples)}"
        elif not samples:
            arrival_failures[path] = "표본 없음"
        if not samples:
            continue

        for _, value in samples:
            reason = _value_reason(value, definition, project_ranges.get(path, {}))
            if reason:
                range_failures[path] = reason
                break

        limit = 3 * definition["dbc2vss"]["interval_ms"] / 1000
        max_gap = max(
            (round(right[0] - left[0], 6) for left, right in zip(samples, samples[1:])),
            default=0,
        )
        head_gap = round(samples[0][0] - first_ts, 6) if first_ts is not None else 0
        tail_gap = round(end["last_ts"] - samples[-1][0], 6)
        if head_gap > limit:
            interval_failures[path] = f"첫 표본 {head_gap:.6g}초 늦음, 기준 {limit:.6g}초 초과"
        elif tail_gap > limit:
            last_offset = samples[-1][0] - origin
            interval_failures[path] = (
                f"마지막 표본 {last_offset:.1f}초, 종료보다 {tail_gap:.1f}초 이르게 끊김"
            )
        elif max_gap > limit:
            interval_failures[path] = (
                f"최대 간격 {max_gap:.6g}초, 기준 {limit:.6g}초 초과"
            )

    invalid_paths = {key.replace("/", "."): "" for key, _ in malformed}
    format_reason = ""
    if malformed:
        reasons = Counter(reason for _, reason in malformed)
        summary = ", ".join(f"{reason} {count}개" for reason, count in reasons.items())
        format_reason = f"형식 오류 메시지 {len(malformed)}개 ({summary})"
    return [
        _check("arrival", arrival_failures),
        _check("range", range_failures),
        _check("interval", interval_failures),
        _check("format", invalid_paths, format_reason),
    ]
