"""L4/L5：引用标注与结构校验。"""
from __future__ import annotations

from core.grounding import citation_coverage, extract_citations, is_refusal, verify_grounding


def test_extract_and_verify_valid():
    ans = "闸门是 0.50 / 0.20[IMPLE_20_train.md::3]。"
    ok, bad = verify_grounding(ans, {"IMPLE_20_train.md::3"})
    assert ok and bad == []
    assert extract_citations(ans) == ["IMPLE_20_train.md::3"]


def test_invalid_citation_detected():
    ok, bad = verify_grounding("结论见 [made_up.md::9]", {"real.md::1"})
    assert not ok and bad == ["made_up.md::9"]


def test_refusal_marker():
    assert is_refusal("资料里没有这部分内容")
    assert not is_refusal("闸门阈值是 0.50")


def test_coverage():
    ans = "第一句有依据[a::1]。第二句话完全没有引用依据在这里。"
    assert 0 < citation_coverage(ans) < 1


def test_three_state_classify():
    from core.grounding import GroundingState, classify
    assert classify("资料里没有", ["a::1"])[0] is GroundingState.REFUSED
    assert classify("据现有资料，部分不确定[a::1]", ["a::1"])[0] is GroundingState.PARTIAL
    assert classify("阈值是 0.5[a::1]", ["a::1"])[0] is GroundingState.ANSWERED
    assert classify("见 [ghost::9]", ["a::1"])[0] is GroundingState.UNSUPPORTED
