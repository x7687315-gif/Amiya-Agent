"""记忆抽取引擎：把"近 N 轮对话"变成候选记忆并送进人工确认闸门。

为什么需要这一层（设计意图）：
- 聊天记录 ≠ 长期记忆。对话是连续的、含噪声的、夹带临时情绪的；长期记忆
  只该保留"稳定、可复用、对用户有用"的事实。直接从对话里直写正表，会把
  "今天天气不错"固化成"用户喜欢晴天"——这是长期陪伴 Agent 最致命的污染。
- 本引擎是"AI 建议"与"长期记忆正表"之间的一道**过滤层**：它只负责把对话
  抽成候选（ExtractedMemory），并**只经 MemoryExtractor.propose_many 写
  memory_candidate 闸门**，把"是否进长期记忆"的决定权交还给人（Gate）。

三柱隔离保证：
- Memory 柱：唯一写目标，且只写 memory_candidate（绝不经过 upsert_memory/
  remember 直写正表）。
- Knowledge 柱：不读不写（knowledge/*.md 完全不参与）。
- Persona 柱：不读不写（config/persona/*、persona_state 不参与）；抽取用
  独立 system prompt，助手人格绝不泄漏进抽取 LLM。

本文件只依赖 core.memory（ExtractedMemory / MemoryExtractor）——LLMClient 仅作
类型标注，运行期不导入，确保模块的运行时依赖严格收敛在 Memory 柱内。
"""
from __future__ import annotations

import json
import logging
from enum import Enum
from typing import TYPE_CHECKING, Dict, List

from .extractor import ExtractedMemory, MemoryExtractor
from .store import MEMORY_TYPES

if TYPE_CHECKING:  # 仅类型标注，运行期不导入 llm_client（保持依赖收敛在 core.memory）
    from ..llm_client import LLMClient

log = logging.getLogger(__name__)

# 抽取提示词：独立于助手人格。明确"你不是助手本人"，杜绝人格泄漏。
EXTRACTION_SYSTEM_PROMPT = (
    "你是「助手的记忆整理助手」。你的唯一任务是：从最近一段对话里，"
    "抽取出【值得长期记住的、稳定的】信息。你不是助手本人，不要代入她的"
    "语气，也不要和用户对话——只输出结构化结果。\n\n"
    "抽取原则：\n"
    "1. 稳定且可复用的事实才抽：长期偏好、反复出现的习惯、重要目标、"
    "明确的身份/关系事实、已确定的计划。\n"
    "   身份(谁/年级/职业)与目标(想做什么/计划)是不同信息，必须拆成独立候选："
    "身份→fact，目标→goal，严禁合并到一条。\n"
    "2. 区分「一次性」与「持续性」：\n"
    "   - 一次性瞬时信息不要抽：今天天气、刚才某句玩笑、单次吐槽"
    "（如「今天下雨好烦」→ 不抽）。\n"
    "   - 持续性情绪/状态可记为 event 且低权重（如「最近压力特别大」→ "
    "event「近期学习压力较大」，importance 3）——便于后续共情；但绝不可"
    "写成 fact（fact 只承载客观、稳定的特质，禁止把情绪固化成"
    "「长期焦虑/性格焦虑」之类表述）。\n"
    "3. 一条候选只承载一个信息，content 用中性陈述句，忠于原意，不臆造。\n"
    "4. content 省略冗余主语「用户/用户」（上下文已明确是用户）；但 type="
    "relationship（涉及助手或他人）时必须保留明确主语，避免歧义。\n"
    "5. 候选是待人工确认的草稿，confidence 请保守，取 3–4（不要给 5）。\n"
    "6. 不要与已有记忆重复；不输出任何解释、不闲聊、不用 markdown 代码块包裹。\n\n"
    "输出格式（纯 JSON 数组，无其它内容）：\n"
    '[\n'
    '  {"type": "preference|fact|event|goal|relationship",\n'
    '   "content": "稳定的事实陈述（省去冗余主语，relationship 保留主语）",\n'
    '   "importance": 1-10,\n'
    '   "confidence": 1-5,\n'
    '   "reason": "为什么值得记（给人看）"}\n'
    "]\n"
    "无候选时输出 []。"
)

# JSON Output 模式专用后缀：response_format=json_object 要求输出对象而非裸数组，
# 包一层 {"candidates": [...]}；parse_json_array 按首个 '[' 到末个 ']' 提取内层数组，
# 两种形态兼容。旧路径（json_mode=False）不使用本后缀，行为逐字不变。
EXTRACTION_JSON_SUFFIX = (
    "\n\n输出要求（JSON 模式）：只输出一个 JSON 对象，形如 "
    '{"candidates": [ 上述候选数组 ]}；无候选时输出 {"candidates": []}。'
)


def _clamp(value: object, lo: int, hi: int) -> int:
    """把任意值夹到 [lo, hi] 整数；非法输入回退到 lo。"""
    try:
        return max(lo, min(hi, int(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return lo


def parse_json_array(text: str, *, max_candidates: int = 5) -> List[ExtractedMemory]:
    """把 LLM 返回的（可能不干净的）文本解析成候选记忆列表。

    设计意图（稳健解析）：LLM 输出不可信——可能带 ```json 围栏、前后废话、
    字段缺失、类型错。本函数把"脆弱的模型输出"与"后续存储"解耦：任何格式
    异常都降级为"无候选"（返回 []），而非抛错中断对话。

    步骤：
    1. 剥离 ```json 围栏，定位首个 '[' 到末个 ']'；
    2. json.loads；失败 → []；
    3. 逐条校验：type ∈ MEMORY_TYPES？content 非空且 ≤ 200 字？非法整条丢弃；
       合法 → ExtractedMemory(...)，其 __post_init__ 再做最后一道 type 校验；
    4. 截断到 max_candidates 条。
    """
    if not text:
        return []
    # 1. 去围栏、定位数组边界
    stripped = text.strip()
    if stripped.startswith("```"):
        # 去掉首行 ```json / ``` 与结尾 ```
        stripped = stripped.split("\n", 1)[-1] if "\n" in stripped else stripped[3:]
        if stripped.endswith("```"):
            stripped = stripped[:-3].strip()
    start = stripped.find("[")
    end = stripped.rfind("]")
    if start == -1 or end == -1 or end < start:
        return []
    body = stripped[start : end + 1]
    # 2. 解析
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    # 3. 逐条校验 + 4. 截断
    out: List[ExtractedMemory] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        type_ = item.get("type")
        if type_ not in MEMORY_TYPES:
            continue
        content = (item.get("content") or "").strip()
        if not content or len(content) > 200:
            continue
        try:
            out.append(
                ExtractedMemory(
                    type=str(type_),
                    content=content,
                    importance=_clamp(item.get("importance", 3), 1, 10),
                    # 候选是待人工确认的草稿，置信度保守封顶 4（M4.3）：避免界面显得过于笃定
                    confidence=_clamp(item.get("confidence", 3), 1, 4),
                    reason=item.get("reason"),
                )
            )
        except (ValueError, TypeError):
            # ExtractedMemory.__post_init__ 校验失败（理论上上面已拦，双保险）
            continue
        if len(out) >= max_candidates:
            break
    return out


class ExtractionStatus(str, Enum):
    """抽取结果四态：决定书签是否推进（失败不推进，避免记忆永久丢失）。"""

    SUCCESS_WITH_CANDIDATES = "success_with_candidates"
    SUCCESS_NO_CANDIDATES = "success_no_candidates"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_PERMANENT = "failed_permanent"


_RULE_MARKERS = ("以后", "今后", "每次", "总是", "不要再", "一律")


def _is_long_term_rule(item) -> bool:
    """确定性判定：带"以后/每次/总是"等措辞的偏好，属于跨会话规则建议。"""
    return (getattr(item, "type", "") in ("preference", "relationship")
            and any(m in (item.content or "") for m in _RULE_MARKERS))


class ExtractionEngine:
    """把"近 N 轮对话"变成候选记忆并送进闸门。

    设计意图：本类**不持有直写正表能力**——内部只调用 MemoryExtractor.propose_many，
    物理上仍只能落 memory_candidate。依赖方向单向向下：
    ExtractionEngine → MemoryExtractor → MemoryManager.propose → store.memory_candidate。

    为什么不是 memory.upsert_memory(type, content)？
    upsert_memory 是直写正表、跳过人工确认，候选未审核即进可被检索的长期记忆，
    污染召回。引擎只 propose_many，把转正权交还给人。
    """

    def __init__(self, extractor: MemoryExtractor, llm: "LLMClient",
                 *, json_mode: bool = False) -> None:
        self._extractor = extractor  # 写-only seam（Step A 已落地）
        self._llm = llm
        # 批2 可选增强：JSON Output（response_format）强制结构化输出。
        # 默认关=旧 chat() 路径逐字不变；开启需 llm 具备 chat_with_tools。
        self._json_mode = json_mode
        # Tier2：长期行为准则只进候选暂存，绝不直接写正式记忆
        self._proposal_gate = None

    def extract(
        self,
        window: List[Dict[str, str]],
        *,
        max_candidates: int = 5,
    ) -> List[int]:
        """调抽取 LLM → 解析 → propose_many。返回新入队的候选 id 列表。

        任何异常（LLM 调用失败 / 解析失败 / 入库失败）都**静默降级**为返回 []
        ——抽取永远不能崩对话。window 为空也直接返回 []（无可抽内容）。
        """
        status, ids = self.extract_with_status(window, max_candidates=max_candidates)
        return ids

    def extract_with_status(
        self,
        window: List[Dict[str, str]],
        *,
        max_candidates: int = 5,
        source_msg_id: "int | None" = None,
    ):
        """返回 (ExtractionStatus, 候选 id 列表)。

        书签只能在本方法返回 SUCCESS_* 时推进——失败批次必须留待重试，
        否则一次超时就会让那批对话永久无法进入记忆（2026-11-30 审计 P0）。
        """
        if not window:
            return ExtractionStatus.SUCCESS_NO_CANDIDATES, []
        try:
            if self._json_mode and hasattr(self._llm, "chat_with_tools"):
                resp = self._llm.chat_with_tools(
                    EXTRACTION_SYSTEM_PROMPT + EXTRACTION_JSON_SUFFIX,
                    window,
                    temperature=0.0,
                    max_tokens=1024,
                    response_format={"type": "json_object"},
                )
                raw = resp.content or ""
            else:
                raw = self._llm.chat(
                    EXTRACTION_SYSTEM_PROMPT,
                    window,
                    temperature=0.0,
                    max_tokens=1024,
                )
        except Exception as e:  # noqa: BLE001 - 抽取失败绝不崩对话
            # 静默降级但必须留痕：EXTRACT_AUTO 开启后若 API key 失效，
            # 这里是唯一能发现"抽取链路已死"的地方
            log.warning("记忆抽取 LLM 调用失败（本轮返回空候选）：%s", e)
            return ExtractionStatus.FAILED_RETRYABLE, []
        items = parse_json_array(raw, max_candidates=max_candidates)
        if self._proposal_gate is not None and items:
            rest = []
            for it in items:
                if _is_long_term_rule(it):
                    self._proposal_gate.propose(
                        "behavior_rule", it.content, ())
                else:
                    rest.append(it)
            items = rest
        if not items:
            return ExtractionStatus.SUCCESS_NO_CANDIDATES, []
        if source_msg_id:
            # ExtractedMemory 是 frozen dataclass，必须 replace 而不是赋值
            from dataclasses import replace
            items = [
                replace(it, source_msg_id=source_msg_id)
                if getattr(it, "source_msg_id", None) is None else it
                for it in items
            ]
        # 唯一写路径：经 MemoryExtractor → MemoryManager.propose → memory_candidate
        ids = self._extractor.propose_many(items)
        return ExtractionStatus.SUCCESS_WITH_CANDIDATES, ids
