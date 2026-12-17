"""받은 신호와 종료 표식으로 네 검사를 순수 함수에서 판정한다."""

import math

CHECK_NAMES = ("arrival", "range", "interval", "format")
TYPE_LIMITS = {"int8": (-128, 127), "int16": (-32768, 32767)}
TIMEOUT_REASON = "종료 표식 없음(60초 타임아웃)"


def is_finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def valid_sample(key, payload):
    return (
        isinstance(payload, dict)
        and {"path", "value", "ts"} <= payload.keys()
        and isinstance(payload["path"], str)
        and key == payload["path"].replace(".", "/")
        and is_finite_number(payload["ts"])
    )


def group_samples(messages, definitions):
    signals = {path: [] for path in definitions}
    for key, payload in messages:
        if valid_sample(key, payload):
            signals.setdefault(payload["path"], []).append([payload["ts"], payload["value"]])
    for samples in signals.values():
        samples.sort(key=lambda sample: sample[0])
    return signals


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
    if end is None or not messages:
        reason = TIMEOUT_REASON if end is None else "받은 신호 메시지 없음"
        return [
            {"name": name, "verdict": "na", "reason": reason, "failed_signals": []}
            for name in CHECK_NAMES
        ]

    signals = group_samples(messages, definitions)
    first_ts = min((samples[0][0] for samples in signals.values() if samples), default=0)
    arrival_failures = {}
    range_failures = {}
    interval_failures = {}
    for path, definition in definitions.items():
        samples = signals[path]
        if not samples:
            arrival_failures[path] = "표본 없음"
            interval_failures[path] = "간격을 확인할 표본 없음"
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
        tail_gap = round(end["last_ts"] - samples[-1][0], 6)
        if tail_gap > limit:
            last_offset = samples[-1][0] - first_ts
            interval_failures[path] = (
                f"마지막 표본 {last_offset:.1f}초, 종료보다 {tail_gap:.1f}초 이르게 끊김"
            )
        elif max_gap > limit:
            interval_failures[path] = (
                f"최대 간격 {max_gap:.6g}초, 기준 {limit:.6g}초 초과"
            )

    invalid_keys = dict.fromkeys(key for key, payload in messages if not valid_sample(key, payload))
    invalid_paths = {key.replace("/", "."): "" for key in invalid_keys}
    format_reason = ""
    if invalid_keys:
        format_reason = f"형식이 잘못된 메시지 키: {', '.join(invalid_keys)}"
    return [
        _check("arrival", arrival_failures),
        _check("range", range_failures),
        _check("interval", interval_failures),
        _check("format", invalid_paths, format_reason),
    ]
