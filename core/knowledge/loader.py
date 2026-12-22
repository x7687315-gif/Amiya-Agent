"""Knowledge 语料加载：把 knowledge/*.md 切成可检索的 chunk。

切块策略：以 Markdown 标题（# ~ ######）为边界。一个标题到下一个标题之间的正文
成为一个 chunk；文件开头没有标题的段落归到以"文件名"为标题的 chunk。这样每条知识
都带 (源文件, 标题) 元信息，检索命中时能在提示词里标明出处，也方便人工校订。

本文件**只做纯文本解析**，不触发任何嵌入/网络/存储 IO，保持可单测、可离线。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class KnowledgeChunk:
    """一条知识片段。id 稳定可复现（源文件::序号），便于缓存与去重。"""

    id: str
    source: str  # 文件名，如 amiya_persona.md
    heading: str  # 该片段所属标题（无标题时用文件名）
    text: str  # 标题 + 正文（含标题，便于检索时带上下文）


class KnowledgeCorpus:
    """加载并切分 knowledge 目录（以及可选附加目录）下的全部 Markdown。

    extra_dirs：把项目文档（如 `docs/2x`）也纳入同一语料，用于让助手"读得懂
    这个项目"。**不复制文件**——直接读原目录，文档更新即生效，避免两份内容漂移。
    source 会带上目录名前缀（如 `2x/ARCHITECTURE_2.0.md`）以便区分出处。
    """

    def __init__(self, directory: "str | Path", *, extra_dirs: "tuple | list" = (),
                 extra_files: "tuple | list" = ()) -> None:
        self.directory = Path(directory)
        self.extra_dirs = [Path(d) for d in extra_dirs if str(d).strip()]
        # 单文件（如 README.md）：产品文档常放在仓库根，不属于任何语料目录
        self.extra_files = [Path(f) for f in extra_files if str(f).strip()]
        self.chunks: list[KnowledgeChunk] = self._load()

    def _load(self) -> list[KnowledgeChunk]:
        chunks = self._load_dir(self.directory, prefix="")
        for extra in self.extra_dirs:
            chunks.extend(self._load_dir(extra, prefix=f"{extra.name}/"))
        for path in self.extra_files:
            # 相对路径一律按"语料目录的父目录"解析（不依赖进程 CWD）：
            # knowledge/ → 仓库根 README；测试临时目录 → 无根文档
            if not path.is_absolute():
                path = self.directory.parent / path
            if not path.is_file():
                log.info("知识附加文件不存在（已跳过）：%s", path)
                continue
            try:
                chunks.extend(self._split(path.read_text(encoding="utf-8"), path.name))
            except OSError as e:
                log.warning("知识文件读取失败（已跳过）：%s：%s", path, e)
        return chunks

    def _load_dir(self, directory: Path, *, prefix: str) -> list[KnowledgeChunk]:
        out: list[KnowledgeChunk] = []
        if not directory.is_dir():
            if prefix:  # 附加目录缺失只提示（主目录缺失是正常空库）
                log.info("知识附加目录不存在（已跳过）：%s", directory)
            return out
        for path in sorted(directory.glob("*.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as e:
                # 留痕：文件名拼错/权限问题会让知识库"安静地变空"，必须可排查
                log.warning("知识文件读取失败（已跳过）：%s：%s", path, e)
                continue
            out.extend(self._split(text, f"{prefix}{path.name}"))
        return out

    @staticmethod
    def _split(text: str, source: str) -> list[KnowledgeChunk]:
        lines = text.splitlines()
        out: list[KnowledgeChunk] = []
        cur_heading: str | None = None
        cur_body: list[str] = []
        idx = 0

        def flush() -> None:
            nonlocal cur_heading, cur_body, idx
            body = "\n".join(cur_body).strip()
            if body or cur_heading:
                heading = cur_heading or Path(source).stem
                full = (f"{cur_heading}\n" if cur_heading else "") + body
                out.append(
                    KnowledgeChunk(
                        id=f"{source}::{idx}",
                        source=source,
                        heading=heading,
                        text=full.strip(),
                    )
                )
                idx += 1
            cur_body = []

        for line in lines:
            m = _HEADING.match(line)
            if m:
                flush()
                cur_heading = m.group(2).strip()
            else:
                cur_body.append(line)
        flush()
        return out
