"""결함별 기대 규칙과 기존 기록 재생 기대표를 검사한다."""

import json
from pathlib import Path

import pytest

from expect import expected_verdicts
from mapping import SIGNAL_PATHS

SPEED, POWER, GEAR, PARK, UNIT = SIGNAL_PATHS
BASE_COUNTS = dict(zip(SIGNAL_PATHS, (539, 570, 570, 570, 539), strict=True))
BASE_FACTS = {"drop": [], "gear_n": [], "range": 0, "format": 0, "missing": [], "noise": False}
SPEED_DROP = {"id": 599, "from": 30.0, "to": 59.99, "paths": [SPEED, UNIT]}
POWER_DROP = {"id": 614, "from": 40.0, "to": 59.99, "paths": [POWER]}
FILE_EXPECTED = Path(__file__).resolve().with_name("expected.json")
if not FILE_EXPECTED.is_file():
    FILE_EXPECTED = FILE_EXPECTED.parent.parent / "expected.json"


@pytest.mark.parametrize(("facts", "counts", "failed"), [
    ({"range": 1}, {}, {"range"}),
    ({"format": 1}, {}, {"format"}),
    ({"drop": [SPEED_DROP]}, {}, {"interval"}),
    ({"gear_n": [{"from": 12.0, "to": 13.5}]}, {GEAR: 0}, {"arrival", "interval"}),
    ({"gear_n": [{"from": 12.0, "to": 13.5}]}, {GEAR: 0, PARK: 0}, {"arrival"}),
    ({"missing": [GEAR]}, {GEAR: 0}, {"arrival"}),
    ({"noise": True}, {}, set()),
    ({}, {}, set()),
])
def test_fault_rules(facts, counts, failed):
    verdicts = expected_verdicts({**BASE_FACTS, **facts}, BASE_COUNTS | counts, SIGNAL_PATHS)
    assert verdicts == {
        name: "fail" if name in failed else "pass"
        for name in ("arrival", "range", "interval", "format")
    }


@pytest.mark.parametrize(("scenario", "facts", "counts"), [
    ("normal", {}, {}),
    ("drop", {"drop": [SPEED_DROP]}, {SPEED: 270, UNIT: 270}),
    ("out_of_range", {"range": 9}, {}),
    ("missing", {"missing": [GEAR]}, {GEAR: 0}),
    ("bad_format", {"format": 5}, {}),
    ("noise", {"noise": True}, {}),
    ("noise_heavy", {"range": 31}, {}),
    ("combined", {"drop": [POWER_DROP], "range": 9, "format": 5}, {POWER: 381}),
])
def test_file_scenarios_match_expected(scenario, facts, counts):
    table = json.loads(FILE_EXPECTED.read_text())
    assert expected_verdicts({**BASE_FACTS, **facts}, BASE_COUNTS | counts, SIGNAL_PATHS) == table[scenario]


def test_no_publications_cannot_fail_interval():
    verdicts = expected_verdicts(
        {**BASE_FACTS, "drop": [SPEED_DROP], "gear_n": [{"from": 0.0, "to": 1.0}]},
        dict.fromkeys(SIGNAL_PATHS, 0),
        SIGNAL_PATHS,
    )
    assert verdicts == {"arrival": "fail", "range": "pass", "interval": "pass", "format": "pass"}
