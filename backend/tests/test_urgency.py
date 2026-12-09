"""Urgency scoring: model probabilities -> 0-100 score and level."""

import pytest

from app.services import urgency


def test_certain_glioma_is_critical():
    score, level = urgency.score({"glioma": 1.0, "meningioma": 0.0, "pituitary": 0.0, "notumor": 0.0})
    assert score == 100.0
    assert level == "critical"


def test_worked_example_from_readme():
    # 0.10*100 + 0.78*60 + 0.07*50 + 0.05*5 = 60.55 -> 60.6 (high)
    score, level = urgency.score({"glioma": 0.10, "meningioma": 0.78, "pituitary": 0.07, "notumor": 0.05})
    assert score == pytest.approx(60.6, abs=0.05)
    assert level == "high"


def test_certain_no_tumor_is_low():
    score, level = urgency.score({"glioma": 0.0, "meningioma": 0.0, "pituitary": 0.0, "notumor": 1.0})
    assert score == 5.0
    assert level == "low"


def test_glioma_always_outranks_no_tumor():
    glioma, _ = urgency.score({"glioma": 0.9, "meningioma": 0.05, "pituitary": 0.0, "notumor": 0.05})
    no_tumor, _ = urgency.score({"glioma": 0.05, "meningioma": 0.0, "pituitary": 0.0, "notumor": 0.95})
    assert glioma > no_tumor


def test_uncertain_result_gets_bumped_up():
    confident, _ = urgency.score({"glioma": 0.0, "meningioma": 0.0, "pituitary": 0.0, "notumor": 1.0})
    unsure, _ = urgency.score({"glioma": 0.0, "meningioma": 0.0, "pituitary": 0.45, "notumor": 0.55})
    # 0.45*50 + 0.55*5 = 25.25, +15 because top confidence 0.55 < 0.60
    assert unsure == pytest.approx(40.2, abs=0.1)
    assert unsure > confident


def test_score_never_exceeds_100():
    score, _ = urgency.score({"glioma": 0.55, "meningioma": 0.45, "pituitary": 0.0, "notumor": 0.0})
    assert score <= 100.0


@pytest.mark.parametrize("value,expected", [(80, "critical"), (75, "critical"), (74.9, "high"),
                                            (50, "high"), (25, "medium"), (24.9, "low"), (0, "low")])
def test_level_boundaries(value, expected):
    assert urgency.level(value) == expected
