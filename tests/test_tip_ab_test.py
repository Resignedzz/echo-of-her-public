"""P2.3 配对对照汇总测试。"""
from src.tools.tip_ab_test import summarize


def _turn(case_id, arm, score, status, tip_ids):
    return {
        "case_id": case_id,
        "expected_skill": "coder",
        "actual_skill": "coder",
        "arm": arm,
        "repeat": 1,
        "sid": f"{case_id}-{arm}",
        "first_sec": 1.0,
        "check_score": score,
        "check_status": status,
        "injected_tip_ids": tip_ids,
    }


def test_summary_computes_paired_delta():
    turns = [
        _turn("c1", "control", 0.6, "pass", []),
        _turn("c1", "treatment", 0.8, "pass", [21]),
        _turn("c2", "control", 0.5, "low", []),
        _turn("c2", "treatment", 0.7, "pass", [21]),
    ]

    report = summarize(turns)

    assert report["by_arm"]["control"]["pass_rate"] == 0.5
    assert report["by_arm"]["treatment"]["pass_rate"] == 1.0
    assert report["by_arm"]["control"]["avg_score"] == 0.55
    assert report["by_arm"]["treatment"]["avg_score"] == 0.75
    assert report["by_skill"]["coder"]["treatment"]["turns"] == 2
    assert [p["score_delta"] for p in report["pairs"]] == [0.2, 0.2]
    assert report["invalid_assignment"] == []


def test_summary_flags_missing_or_unexpected_injection():
    turns = [
        _turn("c1", "control", 0.6, "pass", [21]),
        _turn("c1", "treatment", 0.8, "pass", []),
    ]

    invalid = summarize(turns)["invalid_assignment"]

    assert {row["arm"] for row in invalid} == {"control", "treatment"}


def test_summary_excludes_direct_chat_from_tip_comparison():
    control = _turn("c1", "control", 0.6, "pass", [])
    treatment = _turn("c1", "treatment", 0.8, "pass", [21])
    direct_control = _turn("c2", "control", None, "not_routed", [])
    direct_treatment = _turn("c2", "treatment", None, "not_routed", [])
    direct_control["actual_skill"] = "direct"
    direct_treatment["actual_skill"] = "direct"

    report = summarize([control, treatment, direct_control, direct_treatment])

    assert report["eligible_turns"] == 2
    assert report["by_arm"]["control"]["turns"] == 1
    assert len(report["pairs"]) == 1
    assert len(report["invalid_routing"]) == 2
    assert report["invalid_assignment"] == []
