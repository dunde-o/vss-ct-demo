"""실제로 적용된 결함에서 기대 판정을 구한다."""


def expected_verdicts(injected, published, paths):
    blocked = {path for drop in injected.get("drop", ()) for path in drop["paths"]}
    return {
        "arrival": "fail" if any(published.get(path, 0) == 0 for path in paths) else "pass",
        "range": "fail" if injected.get("range", 0) >= 1 else "pass",
        "interval": "fail" if any(published.get(path, 0) >= 1 for path in blocked) else "pass",
        "format": "fail" if injected.get("format", 0) >= 1 else "pass",
    }
