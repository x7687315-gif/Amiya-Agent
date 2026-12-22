"""Stage 1 切片 2：静态前缀冻结——system 逐字节稳定，动态内容进 user 前缀。"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta

import requests

from core.agent import Agent
from core.application import build_runtime_stack
from core.llm_client import DeepSeekLLMClient
from core.context import AssembledContext, ContextAssembler
from core.knowledge.manager import KnowledgeManager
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


# ---------------------------------------------------------------------------
# Stage C（2026-12-12）：对话 / 任务交替请求时的字节稳定性
#
# 上面三组用例守的是 ContextAssembler 这一层。这里往下走到真正发出去的请求体：
# 快路径（Agent.reply → stream_chat）与任务路径（begin_task → Runtime → chat_with_tools）
# 交替发起时，两者共用的静态前缀必须是同一串字节；任务路径的 tools 声明每次也必须是
# 同一串字节。请求体用 requests 自己的序列化（PreparedRequest.prepare）得到，不手拼。
#
# 边界：这里验证的是**客户端发出的字节**。服务端如何把 tools 渲染进提示词、跨模式的
# 前缀缓存是否命中，离线测不了（外联 0 次），不做断言。
# ---------------------------------------------------------------------------

_SSE_LINES = [
    'data: {"choices":[{"delta":{"content":"好"}}]}',
    "data: [DONE]",
]


class _FakeResp:
    status_code = 200
    text = ""
    headers: dict = {}

    def __init__(self, *, stream: bool) -> None:
        self._stream = stream

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_lines(self, decode_unicode=True):
        return iter(_SSE_LINES)

    def json(self):
        return {"choices": [{"message": {"content": "好"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}}


class _FakeTransport:
    """替身传输层：记下每次请求的 payload，按是否流式返回流式 / 非流式响应。"""

    def __init__(self) -> None:
        self.payloads: list = []        # [(是否流式, payload), ...]，按发出顺序

    def post(self, url, *, json=None, headers=None, **kwargs):
        stream = bool(kwargs.get("stream"))
        self.payloads.append((stream, json))
        return _FakeResp(stream=stream)


def _wire_body(payload: dict) -> bytes:
    """requests 实际会发出的请求体字节（只序列化，不建连接）。"""
    prepared = requests.Request("POST", "http://offline/v1/chat/completions", json=payload)
    return prepared.prepare().body


def _static_head(payload: dict) -> bytes:
    """请求体里到 system 消息结束为止的字节：两条路径共用的静态前缀。"""
    system_msg = payload["messages"][0]
    assert system_msg["role"] == "system"
    head = ('{"model": ' + json.dumps(payload["model"]) + ', "messages": ['
            + json.dumps(system_msg) + ", ")
    return head.encode("utf-8")


def test_static_prefix_is_the_same_bytes_across_alternating_chat_and_task(monkeypatch):
    transport = _FakeTransport()
    monkeypatch.setattr(requests, "post", transport.post)

    store = SQLiteMemoryStore(":memory:")
    mem = MemoryManager(store, embedder=HashingEmbedder(64),
                        min_vector=0.0, min_keyword=0.0)
    mem.remember("fact", "用户在准备考试", importance=8, confidence=4)
    mem.reindex()
    # 与组合根一致：聊天走关思考的客户端，任务走 Agent Profile 的客户端（模型名默认相同）
    chat_llm = DeepSeekLLMClient(api_key="k", base_url="http://x/v1",
                                 thinking={"type": "disabled"})
    task_llm = DeepSeekLLMClient(api_key="k", base_url="http://x/v1",
                                 thinking={"type": "enabled"}, reasoning_effort="high")
    agent = Agent(persona=load_persona(), llm=chat_llm, memory=mem, prefix_freeze=True)
    stack = build_runtime_stack(llm=task_llm, store=store, max_steps=8,
                                max_timeout_s=120, max_total_tokens=0)

    for round_no in range(2):
        "".join(agent.reply(f"聊天第{round_no}轮"))
        # 两轮之间新记住一件事：动态内容确实在变，静态前缀不该跟着变
        mem.remember("fact", f"第{round_no}轮之后新记住的事", importance=9, confidence=5)
        mem.reindex()
        ctx = agent.begin_task(f"任务第{round_no}轮")
        stack.runtime.run(ctx, session_id="s1", tools=stack.registry.schemas())
    store.close()

    chat = [p for stream, p in transport.payloads if stream]
    task = [p for stream, p in transport.payloads if not stream]
    assert [stream for stream, _ in transport.payloads] == [True, False, True, False]
    assert len(chat) == 2 and len(task) == 2

    # 1. 四次请求（两种模式交替）的静态前缀是同一串字节，且确实是请求体的开头
    heads = {_static_head(p) for p in chat + task}
    assert len(heads) == 1, "对话 / 任务交替时静态前缀的字节不一致"
    for _, p in transport.payloads:
        assert _wire_body(p).startswith(_static_head(p))
    systems = {p["messages"][0]["content"] for p in chat + task}
    assert len(systems) == 1
    system = systems.pop()
    assert "当前时间" not in system and "相关用户记忆" not in system   # 动态内容不在 system

    # 2. 快路径：动态块只进本轮最后一条 user 消息；两轮内容不同，前缀却没变
    for p in chat:
        assert "tools" not in p
        assert "当前时间" in p["messages"][-1]["content"]
    assert chat[0]["messages"][-1]["content"] != chat[1]["messages"][-1]["content"]

    # 3. 任务路径：tools 声明每次都是同一串字节，原样嵌在请求体里；动态块和快路径一样，
    #    只落在最后一条 user 消息里（N15）
    tools_bytes = {json.dumps(p["tools"]) for p in task}
    assert len(tools_bytes) == 1
    declaration = next(iter(tools_bytes)).encode("utf-8")
    for round_no, p in enumerate(task):
        assert p["tools"] == stack.registry.schemas()
        assert p["tool_choice"] == "auto"
        assert declaration in _wire_body(p)
        last = p["messages"][-1]
        assert last["role"] == "user"
        assert last["content"].startswith(_BLOCK_HEAD)
        assert last["content"].endswith(f"任务第{round_no}轮")
        # 历史里的旧提问不带上一轮的动态块（过期的时间 / 记忆不该被反复带出去）
        assert not any(_BLOCK_HEAD in m["content"] for m in p["messages"][:-1])


# ---------------------------------------------------------------------------
# Stage C.5 / N15（2026-12-12）：任务 / 联网路径也要带上动态上下文
#
# 前缀冻结把时间 / 情绪 / 记忆 / 知识挪进了 ctx.user_prefix。对话路径（Agent.reply）会把它拼到
# 最后一条 user 消息前；任务与联网共用的 Agent.begin_task 过去从来不拼——检索照常执行，结果
# 却没有送到模型面前。下面的用例守三件事：两条路径给模型的内容一致；begin_task 的三个
# 返回点都带上；动态块只进本轮请求、不写回历史。
# ---------------------------------------------------------------------------

_BLOCK_HEAD = "【本轮上下文｜非人格设定，仅本轮有效】"
_FACT = "用户在准备十二月的注册考试"
_QUESTION = "考试准备得怎么样"


def _freeze_clock(monkeypatch):
    """冻结 ContextAssembler 取的时钟：动态块里的【当前时间】按分钟变化，不冻结没法逐字比较。"""
    import core.context as context_mod

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 12, 14, 30)

    monkeypatch.setattr(context_mod, "datetime", _Frozen)


class _StubLLM:
    """记录快路径发给模型的消息窗口；回复内容无所谓。"""

    def __init__(self) -> None:
        self.last_window: list = []

    def stream_chat(self, system, history):
        self.last_window = list(history)
        yield "好"


def _frozen_agent(**kw):
    """记忆里有一条事实、前缀冻结开启的 Agent；返回 (store, agent, llm)。"""
    store = SQLiteMemoryStore(":memory:")
    mem = MemoryManager(store, embedder=HashingEmbedder(64),
                        min_vector=0.0, min_keyword=0.0)
    mem.remember("fact", _FACT, importance=9, confidence=5)
    mem.reindex()
    llm = _StubLLM()
    agent = Agent(persona=load_persona(), llm=llm, memory=mem, prefix_freeze=True, **kw)
    return store, agent, llm


def test_begin_task_puts_the_dynamic_block_in_the_last_user_message(tmp_path, monkeypatch):
    """默认配置下，任务路径发给模型的消息里要有时间 / 情绪 / 记忆 / 知识，且只落在最后一条 user 消息。"""
    _freeze_clock(monkeypatch)
    kdir = tmp_path / "kb"
    kdir.mkdir()
    (kdir / "amiya.md").write_text("# 源石技艺\n助手能操控源石技艺进行攻击。", encoding="utf-8")
    embedder = HashingEmbedder(dim=128)
    store = SQLiteMemoryStore(":memory:")
    mem = MemoryManager(store, embedder=embedder, min_vector=0.0, min_keyword=0.0)
    mem.remember("fact", _FACT, importance=9, confidence=5)
    mem.reindex()
    question = "源石技艺和注册考试准备得怎么样"      # 同时命中记忆与知识
    agent = Agent(persona=load_persona(), llm=_StubLLM(), memory=mem,
                  knowledge=KnowledgeManager(kdir, embedder, top_k=3), prefix_freeze=True)

    ctx = agent.begin_task(question)
    store.close()

    assert ctx.user_prefix.startswith(_BLOCK_HEAD)        # 组装层确实产出了动态块
    assert ctx.messages[-1]["role"] == "user"
    content = ctx.messages[-1]["content"]
    assert content.startswith(_BLOCK_HEAD)                # 拼在最后一条 user 消息的最前面
    assert content.endswith(question)                     # 用户原话原样跟在后面
    for part in ("【当前时间】", "【当前情绪】", "【相关用户记忆】", "【角色知识】"):
        assert part in content, part
    for part in (_BLOCK_HEAD, "【当前时间】", "【相关用户记忆】", "【角色知识】"):
        assert part not in ctx.system_prompt, part        # 静态 system 前缀不被污染


def test_task_and_chat_paths_send_the_same_last_user_message(monkeypatch):
    """同一份输入，两条路径发给模型的最后一条 user 消息逐字相同。"""
    _freeze_clock(monkeypatch)
    store, chat_agent, chat_llm = _frozen_agent()
    "".join(chat_agent.reply(_QUESTION))
    store.close()
    store, task_agent, _ = _frozen_agent()
    ctx = task_agent.begin_task(_QUESTION)
    store.close()

    assert ctx.messages[-1] == chat_llm.last_window[-1]


def test_dynamic_block_is_only_for_this_request_and_never_written_back(monkeypatch):
    _freeze_clock(monkeypatch)
    store, agent, _ = _frozen_agent()
    first = agent.begin_task("第一问：考试准备得怎么样")
    second = agent.begin_task("第二问：今天复习哪一门")
    store.close()

    # 历史里的旧提问不带过期的动态块
    assert second.messages[0] == {"role": "user", "content": "第一问：考试准备得怎么样"}
    assert second.messages[-1]["content"].startswith(_BLOCK_HEAD)
    assert second.messages[-1]["content"].endswith("第二问：今天复习哪一门")
    assert first.messages[-1]["content"].endswith("第一问：考试准备得怎么样")


def test_crag_requery_path_also_carries_the_dynamic_block(monkeypatch):
    """begin_task 的 CRAG 重查分支是另一个返回点，同样要带上。"""
    _freeze_clock(monkeypatch)
    monkeypatch.setattr("core.crag.should_requery", lambda statuses: True)
    monkeypatch.setattr("core.crag.rewrite_query", lambda text: "改写后的查询")
    store, agent, _ = _frozen_agent(crag_requery=True)
    ctx = agent.begin_task(_QUESTION)
    store.close()

    assert ctx.metadata["crag_requeried"] is True          # 确实走的是重查分支
    assert ctx.messages[-1]["content"].startswith(_BLOCK_HEAD)
    assert ctx.messages[-1]["content"].endswith(_QUESTION)


def test_hyde_fusion_path_also_carries_the_dynamic_block(monkeypatch):
    """HyDE 融合分支是第三个返回点，同样要带上。"""
    _freeze_clock(monkeypatch)
    monkeypatch.setattr("core.crag.should_requery", lambda statuses: True)
    monkeypatch.setattr("core.hyde.generate_hypothesis", lambda llm, query, **kw: "假设答案")
    store, agent, _ = _frozen_agent(crag_requery=True, hyde_requery=True)
    ctx = agent.begin_task(_QUESTION)
    store.close()

    assert ctx.metadata["hyde_used"] is True
    assert ctx.messages[-1]["content"].startswith(_BLOCK_HEAD)


def test_begin_task_survives_a_window_without_the_new_user_message(monkeypatch):
    """边界：内容为空的消息不进窗口，此时窗口可能为空、或以 assistant 结尾——不能崩。

    与 reply 同一规则：拼到**最后一条 user 消息**上，而不是硬塞给 assistant。
    """
    _freeze_clock(monkeypatch)
    store, agent, _ = _frozen_agent()
    empty = agent.begin_task("")                           # 窗口为空
    "".join(agent.reply("第一问"))                          # 历史：user + assistant
    tail_is_assistant = agent.begin_task("")               # 新提问为空，窗口以 assistant 结尾
    store.close()

    assert empty.messages == []
    assert [m["role"] for m in tail_is_assistant.messages] == ["user", "assistant"]
    assert tail_is_assistant.messages[0]["content"].startswith(_BLOCK_HEAD)


def test_user_prefix_helper_leaves_windows_without_a_user_message_alone():
    prefix_ctx = replace(AssembledContext(system_prompt="s"), user_prefix="前缀")
    assert Agent._with_user_prefix([], prefix_ctx) == []
    assistant_only = [{"role": "assistant", "content": "x"}]
    assert Agent._with_user_prefix(assistant_only, prefix_ctx) == assistant_only
    # 不改调用方传进来的窗口
    window = [{"role": "user", "content": "问"}]
    out = Agent._with_user_prefix(window, prefix_ctx)
    assert out[0]["content"] == "前缀问" and window[0]["content"] == "问"


def test_research_request_carries_the_dynamic_block(monkeypatch):
    """联网路径端到端：ResearchRunner → begin_task → chat_with_server_tools。"""
    from core.application.research import ResearchRunner
    from core.llm_client import LLMResponse

    class _ServerToolsLLM:
        def __init__(self):
            self.messages = None

        def chat_with_server_tools(self, system, messages, *, tools, **kw):
            self.messages = messages
            return LLMResponse(content="今天晴。", finish_reason="stop")

    _freeze_clock(monkeypatch)
    store, agent, _ = _frozen_agent()
    llm = _ServerToolsLLM()
    runner = ResearchRunner(agent=agent, llm=llm,
                            tools=[{"type": "deepseek_web_search"}])
    result = runner.run(_QUESTION)
    store.close()

    assert result.ok
    last = llm.messages[-1]
    assert last["role"] == "user" and last["content"].startswith(_BLOCK_HEAD)
    assert "【相关用户记忆】" in last["content"]


# 护栏（修复前后都应通过）：前缀冻结关闭时动态内容在 system 里，user 消息保持原样。
def test_unfrozen_begin_task_still_sends_the_plain_user_message():
    store = SQLiteMemoryStore(":memory:")
    agent = Agent(persona=load_persona(), llm=_StubLLM(), prefix_freeze=False)
    ctx = agent.begin_task(_QUESTION)
    store.close()

    assert ctx.user_prefix == ""
    assert ctx.messages == [{"role": "user", "content": _QUESTION}]
    assert "当前时间" in ctx.system_prompt
