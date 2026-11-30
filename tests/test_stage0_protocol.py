"""Stage 0 协议纠偏测试：reasoning_content 原样回传、抽取书签不误推进、来源 ID 贯通。"""
from __future__ import annotations

from core.agent import Agent
from core.llm_client import LLMResponse
from core.memory import HashingEmbedder, MemoryManager, SQLiteMemoryStore
from core.memory.extraction_engine import ExtractionStatus
from core.persona import load_persona
from core.runtime.engine import AgentRuntime


class _FakeLLM:
    def __init__(self, reply="好的"):
        self.reply = reply

    def chat(self, *a, **k):
        return self.reply

    def chat_with_tools(self, *a, **k):
        return LLMResponse(content='[{"type":"fact","content":"用户喜欢猫","importance":6,"confidence":4}]')

    def stream_chat(self, *a, **k):
        yield "好"


# ---------------------------------------------------------------- reasoning_content

def test_reasoning_content_is_replayed_verbatim():
    """思考模式必须原样回传；写空串会被服务端判为篡改。"""
    resp = LLMResponse(content="答", reasoning_content="先想一下再答",
                       tool_calls=[])
    msg = AgentRuntime._response_to_message(resp)
    assert msg["reasoning_content"] == "先想一下再答"


def test_reasoning_content_absent_when_none():
    """没有思考内容时不得伪造空串。"""
    resp = LLMResponse(content="答", reasoning_content=None, tool_calls=[])
    assert "reasoning_content" not in AgentRuntime._response_to_message(resp)


# ---------------------------------------------------------------- 抽取书签

class _BoomExtractor:
    def extract_with_status(self, window, *, max_candidates=5, source_msg_id=None):
        return ExtractionStatus.FAILED_RETRYABLE, []


class _OkExtractor:
    def __init__(self):
        self.seen = []

    def extract_with_status(self, window, *, max_candidates=5, source_msg_id=None):
        self.seen.append(source_msg_id)
        return ExtractionStatus.SUCCESS_NO_CANDIDATES, []


def _agent_with(extractor):
    store = SQLiteMemoryStore(":memory:")
    mgr = MemoryManager(store, embedder=HashingEmbedder(64))
    mgr.add_turn("user", "我最近在学全栈开发")
    mgr.add_turn("assistant", "听起来很不错")
    agent = Agent(persona=load_persona(), llm=_FakeLLM(), memory=mgr,
                  extractor=extractor)
    return agent, mgr


def test_failed_extraction_does_not_advance_bookmark():
    agent, mgr = _agent_with(_BoomExtractor())
    agent._run_extraction(5)
    assert int(mgr.state().get("last_extract_msg_id") or 0) == 0
    assert agent._extract_fail_count == 1


def test_three_failures_become_dead_letter():
    agent, mgr = _agent_with(_BoomExtractor())
    for _ in range(3):
        agent._run_extraction(5)
    assert int(mgr.state().get("last_extract_msg_id") or 0) > 0
    assert agent._extract_fail_count == 0


def test_success_advances_and_passes_source_id():
    ext = _OkExtractor()
    agent, mgr = _agent_with(ext)
    agent._run_extraction(5)
    assert int(mgr.state().get("last_extract_msg_id") or 0) > 0
    assert ext.seen and ext.seen[0] and ext.seen[0] > 0
