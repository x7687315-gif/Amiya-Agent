"""Stage 1 切片 2：静态前缀冻结——system 逐字节稳定，动态内容进 user 前缀。"""
from __future__ import annotations

from datetime import datetime, timedelta

from core.context import ContextAssembler
from core.memory import HashingEmbedder, MemoryManager, SQLiteMemoryStore
from core.persona import load_persona
from core.persona.persona_manager import PersonaManager
from core.prompt_builder import PromptBuilder


def _assembler(freeze: bool, store):
    m = MemoryManager(store, embedder=HashingEmbedder(64),
                      min_vector=0.0, min_keyword=0.0)
    m.remember("fact", "用户在准备考试", importance=8, confidence=4)
    m.reindex()
    p = load_persona()
    return ContextAssembler(prompt_builder=PromptBuilder(p),
                            persona_manager=PersonaManager(p),
                            memory=m, freeze_prefix=freeze)


def test_frozen_system_is_byte_identical_across_time():
    store = SQLiteMemoryStore(":memory:")
    a = _assembler(True, store)
    t1 = datetime(2026, 11, 30, 13, 0)
    c1 = a.assemble("考试准备得怎么样", now=t1)
    c2 = a.assemble("考试准备得怎么样", now=t1 + timedelta(minutes=1))
    assert c1.system_prompt == c2.system_prompt      # 前缀可缓存
    assert "当前时间" not in c1.system_prompt
    assert c1.user_prefix and "当前时间" in c1.user_prefix
    assert c1.user_prefix != c2.user_prefix          # 动态内容确实变了
    store.close()


def test_frozen_keeps_persona_static():
    store = SQLiteMemoryStore(":memory:")
    c = _assembler(True, store).assemble("你好")
    assert "【相关用户记忆】" not in c.system_prompt   # 记忆不在 system
    assert "【相关用户记忆】" in c.user_prefix
    store.close()


def test_unfrozen_keeps_legacy_layout():
    store = SQLiteMemoryStore(":memory:")
    c = _assembler(False, store).assemble("你好")
    assert "当前时间" in c.system_prompt
    assert c.user_prefix == ""
    store.close()
