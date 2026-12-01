"""Stage 3：证据卡 / 状态警示 / RRF / CRAG 有界重查。"""
from __future__ import annotations

import re
from types import SimpleNamespace

from core.crag import GroundingDecision, decide, parse_declaration
from core.evidence import build_cards, needs_warning, render_block, validate_used, warning_block
from core.knowledge.bm25 import rrf_fuse


def _kb(text="闸门阈值见文档", src="IMPL_20.md"):
    return SimpleNamespace(text=text, source=src)


def _mem(content="用户在准备考试", date="2026-11-01"):
    return SimpleNamespace(content=content, created_at=date)


def test_rendered_cards_contain_no_float_scores():
    block = render_block(build_cards([_mem()], [_kb()]))
    assert "EVID-1" in block and "来源:KB" in block
    # 只允许正文自带的小数；不得出现分数后缀（如 "0.873"）
    assert "score" not in block.lower()
    assert not re.search(r"\]\s*\d+\.\d+", block), "卡片尾部不得带分数"


def test_warning_injected_for_degraded_and_empty():
    assert needs_warning("degraded") and needs_warning("no_relevant_results")
    assert needs_warning("low_confidence")   # 精排低分也必须触发警示
    assert not needs_warning("success")
    text = warning_block("degraded")
    assert "严禁靠联想补全" in text and "degraded" in text


def test_rrf_lifts_exact_keyword_hit():
    """向量盲区：doc3 向量排第 5，但关键词排第 1；RRF 后应进前列。"""
    vector_rank = [0, 1, 2, 3, 3]      # doc3 在末位（并列）
    bm25_rank = [3, 0, 1, 2, 3]
    fused = rrf_fuse([vector_rank, bm25_rank])
    top2 = sorted(fused, key=lambda d: -fused[d])[:2]
    assert 3 in top2


def test_used_evidence_must_exist():
    ok, bad = validate_used(["EVID-1", "EVID-9"], ["EVID-1", "EVID-2"])
    assert not ok and bad == ["EVID-9"]


def test_requery_allowed_once_then_exhausted():
    allowed = ["EVID-1"]
    d = GroundingDecision(("EVID-1",), "换个关键词", "requery")
    assert decide(d, allowed, requery_used=0).action == "requery"
    second = decide(d, allowed, requery_used=1)
    assert second.action == "accept" and second.reason == "requery_exhausted"


def test_requery_with_fake_evidence_rejected():
    d = GroundingDecision(("EVID-7",), "再查", "requery")
    assert decide(d, ["EVID-1"], requery_used=0).action == "reject"


def test_parse_declaration_defaults_to_accept():
    d = parse_declaration("我用了 EVID-1")
    assert d.action == "accept" and d.used_ids == ()


def test_evidence_cards_wired_into_assembler(tmp_path):
    from core.context import ContextAssembler
    from core.memory import HashingEmbedder, MemoryManager, SQLiteMemoryStore
    from core.persona import load_persona
    from core.persona.persona_manager import PersonaManager
    from core.prompt_builder import PromptBuilder

    store = SQLiteMemoryStore(str(tmp_path / "ev.db"))
    m = MemoryManager(store, embedder=HashingEmbedder(64), min_vector=0.0, min_keyword=0.0)
    m.remember("fact", "用户在准备考试", importance=8, confidence=4)
    m.reindex()
    p = load_persona()
    on = ContextAssembler(prompt_builder=PromptBuilder(p), persona_manager=PersonaManager(p),
                          memory=m, evidence_cards=True)
    ctx = on.assemble("考试准备得怎么样")
    assert "EVID-1" in ctx.system_prompt and "来源:MEM" in ctx.system_prompt

    off = ContextAssembler(prompt_builder=PromptBuilder(p), persona_manager=PersonaManager(p),
                           memory=m, evidence_cards=False)
    assert "EVID-" not in off.assemble("考试准备得怎么样").system_prompt
    store.close()
