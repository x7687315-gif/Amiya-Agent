"""离线验证：cross-encoder 能否把"能回答"与"话题接近"分开。

零线上改动。对 dev 集每个查询取 top-8 候选，用 bge-reranker-base 打分，
比较正例最高分与无答案查询最高分的分布。可分才值得上 R2。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from core.knowledge.loader import KnowledgeCorpus
from core.knowledge.retriever import KnowledgeRetriever
from core.memory.embedder import get_embedder

EVAL = ROOT / "docs" / "2x" / "eval"


def load(split="dev"):
    rows = [json.loads(l) for l in (EVAL / "knowledge_queries.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["split"] == split]


def main():
    from sentence_transformers import CrossEncoder

    corpus = KnowledgeCorpus("knowledge", extra_dirs=("docs/2x",))
    retr = KnowledgeRetriever(corpus, get_embedder("auto"), top_k=8, hybrid=False)
    ce = CrossEncoder("BAAI/bge-reranker-base", max_length=512)

    pos, neg = [], []
    for r in load():
        hits = retr.retrieve(r["query"], top_k=8)
        if not hits:
            if not r["answerable"]:
                neg.append(0.0)
            continue
        scores = ce.predict([(r["query"], h.text[:1000]) for h in hits])
        top = float(max(scores))
        (pos if r["answerable"] else neg).append(top)

    def st(xs):
        s = sorted(xs)
        return f"n={len(s)} min={s[0]:.3f} med={s[len(s)//2]:.3f} max={s[-1]:.3f}" if s else "空"

    print("正例 rerank top:", st(pos))
    print("负例 rerank top:", st(neg))
    if pos and neg:
        gap = min(pos) - max(neg)
        print(f"间隔 {gap:+.3f} → {'可分' if gap > 0 else '不可分'}")
        for th in (0.0, 0.1, 0.2, 0.3, 0.5):
            keep = sum(1 for x in pos if x >= th) / len(pos)
            bad = sum(1 for x in neg if x >= th) / len(neg)
            print(f"  阈值 {th:.1f}: 正例保留 {keep:.2f} 负例误收 {bad:.2f}")


if __name__ == "__main__":
    main()
