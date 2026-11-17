#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查目标词在说话人之间的分布是否均衡。

背景：用户 2026-11-17 反馈过一篇 58 词的材料，56 个目标词全在女声里，
提问的男声只有 2 个词 —— 问答形式在，但一半的学习价值没了。

判定：双人及以上对话里，任一说话人承载的目标词占比必须落在 [35%, 65%]，
理想 [45%, 55%]。超出即退出码 3，改完再生成。单人叙述不适用本检查。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MARK_RE = re.compile(r"\[\[([^\]]+)\]\]")
LOW, HIGH = 35.0, 65.0
IDEAL_LOW, IDEAL_HIGH = 45.0, 55.0


def plain(text: str) -> str:
    return MARK_RE.sub(lambda m: m.group(1), text)


def analyse(spec: dict) -> dict:
    lines = spec.get("lines") or []
    speakers = spec.get("speakers") or {}
    counts = {key: 0 for key in speakers}
    per_speaker_words: dict[str, list[str]] = {key: [] for key in speakers}
    total = 0
    for line in lines:
        who = line.get("who")
        for word in MARK_RE.findall(line.get("en", "")):
            counts[who] = counts.get(who, 0) + 1
            per_speaker_words.setdefault(who, []).append(word.lower())
            total += 1

    shares = {k: (v / total * 100 if total else 0.0) for k, v in counts.items()}
    problems = []
    if len(speakers) >= 2 and total:
        for key, share in shares.items():
            if share < LOW or share > HIGH:
                label = speakers[key].get("label", key)
                problems.append(
                    f"{label} 只承载 {counts[key]}/{total} 个目标词（{share:.1f}%），"
                    f"应在 {LOW:.0f}%–{HIGH:.0f}% 之间"
                )
    return {
        "total": total,
        "counts": counts,
        "shares": {k: round(v, 1) for k, v in shares.items()},
        "words": per_speaker_words,
        "problems": problems,
        "balanced": not problems,
        "ideal": all(IDEAL_LOW <= s <= IDEAL_HIGH for s in shares.values()) if shares else True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="检查目标词在说话人之间的分布")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--strict", action="store_true", help="分布失衡即退出码 3（生成前闸口用）")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    result = analyse(spec)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        speakers = spec.get("speakers") or {}
        print(f"目标词总数：{result['total']}")
        for key, count in result["counts"].items():
            label = speakers.get(key, {}).get("label", key)
            print(f"  {label:<26}{count:>3} 个  {result['shares'][key]:>5.1f}%")
        if result["problems"]:
            print("\n失衡：")
            for item in result["problems"]:
                print("  -", item)
            print("\n改法：让双方都是亲历者，各自讲自己那部分；提问方的台词里也能放目标词。")
        else:
            print("\n分布均衡 ✔" + ("" if result["ideal"] else "（可再向 45%–55% 靠）"))

    if args.strict and not result["balanced"]:
        return 3
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
