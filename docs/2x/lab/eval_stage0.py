"""Stage 0 评测集校验器：结构、数量、切分与干扰项完整性。

为什么单独一个脚本：评测集是后续所有"提升/不提升"的裁判。裁判本身必须先被校验，
否则调参调的是噪声（报告 §4.3 的要求）。

用法::

    .venv\\Scripts\\python.exe docs\\2x\\lab\\eval_stage0.py
    .venv\\Scripts\\python.exe docs\\2x\\lab\\eval_stage0.py --strict   # 数量不达标也失败
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EVAL = ROOT / "docs" / "2x" / "eval"

PAIRED_MIN, PAIRED_MAX = 40, 60
KNOW_MIN, KNOW_MAX = 50, 80


def _load(name: str) -> list[dict]:
    path = EVAL / name
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise SystemExit(f"{name}:{i} JSON 解析失败：{e}")
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    problems: list[str] = []

    paired = _load("paired_tasks.jsonl")
    know = _load("knowledge_queries.jsonl")

    # ---- 配对任务 ----
    for r in paired:
        for key in ("id", "split", "prompt", "feasible", "acceptance"):
            if key not in r:
                problems.append(f"paired {r.get('id','?')} 缺字段 {key}")
        if r.get("split") not in ("dev", "holdout"):
            problems.append(f"paired {r.get('id')} split 非法")
    ids = [r["id"] for r in paired]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        problems.append(f"paired 重复 id: {dup}")
    fs = Counter(r["feasible"] for r in paired)
    ps = Counter(r["split"] for r in paired)

    # ---- 知识查询 ----
    for r in know:
        for key in ("id", "split", "query", "answerable", "gold_sources"):
            if key not in r:
                problems.append(f"knowledge {r.get('id','?')} 缺字段 {key}")
        if r.get("answerable") and not r.get("gold_sources"):
            problems.append(f"knowledge {r.get('id')} 声称可答但没有 gold")
        if not r.get("answerable") and r.get("gold_sources"):
            problems.append(f"knowledge {r.get('id')} 声称不可答却给了 gold")
    kdup = [k for k, v in Counter(r["id"] for r in know).items() if v > 1]
    if kdup:
        problems.append(f"knowledge 重复 id: {kdup}")
    ks = Counter(r["split"] for r in know)
    ka = Counter(r["answerable"] for r in know)

    # ---- 干扰项 ----
    distractors = sorted((EVAL / "distractors").glob("*.md"))

    print("== 配对任务 ==")
    print(f"  总数 {len(paired)}（要求 {PAIRED_MIN}-{PAIRED_MAX}）")
    print(f"  可行 {fs[True]} / 不可行 {fs[False]}")
    print(f"  切分 {dict(ps)}")
    print("== 知识查询 ==")
    print(f"  总数 {len(know)}（要求 {KNOW_MIN}-{KNOW_MAX}）")
    print(f"  可答 {ka[True]} / 不可答 {ka[False]}")
    print(f"  切分 {dict(ks)}")
    print(f"== 干扰项 {len(distractors)} 个 ==")
    for d in distractors:
        print("  ", d.name)

    if not (PAIRED_MIN <= len(paired) <= PAIRED_MAX):
        problems.append(f"paired 数量越界：{len(paired)}")
    if not (KNOW_MIN <= len(know) <= KNOW_MAX):
        problems.append(f"knowledge 数量越界：{len(know)}")
    for name, c in (("paired", ps), ("knowledge", ks)):
        if set(c) != {"dev", "holdout"}:
            problems.append(f"{name} 缺少 dev 或 holdout 切分")
    if len(distractors) < 3:
        problems.append("干扰项少于 3 个")

    if problems:
        print("\n✗ 问题：")
        for p in problems:
            print("  -", p)
        return 1 if args.strict else 0
    print("\n✓ 评测集结构校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
