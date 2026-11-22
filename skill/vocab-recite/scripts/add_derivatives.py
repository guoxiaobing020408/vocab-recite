#!/usr/bin/env python3
"""给 spec 词条补 deriv（词族/派生词），供听读页弹卡「派生」栏展示。

数据来源全部零联网、毫秒级，不需要多线程：
1. 本地 word-atlas（.cache/word-atlas.json）的 fam 字段 —— 词光自带的词族；
2. assets/deriv-families.json —— 词光没收录词族的词，人工补充（只收词典可证实的真派生词）；
3. 派生词中文释义：派生词本身在词光里 → 直接取 senses[0].zh；否则查 assets/deriv-glosses.json；
   两处都没有释义的派生词整条丢弃 —— 宁可少一条，也不给没核实的释义。

deriv 会同时挂到词族基词和它的屈折形式上：点 patients 也能看到 patient 的词族
（弹卡的 lemmas() 会把屈折形式归到基词词条，deriv 跟着词条走）。

用法：python add_derivatives.py SPEC [--write]
退出码：0 全部处理完；2 有派生词缺释义被丢弃（看输出决定是否补 glosses）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
ATLAS = SKILL_ROOT / ".cache" / "word-atlas.json"
FAMILIES = SKILL_ROOT / "assets" / "deriv-families.json"
GLOSSES = SKILL_ROOT / "assets" / "deriv-glosses.json"

TOKEN = re.compile(r"[A-Za-z]+")


def load_json(path: Path, fallback):
    if not path.exists():
        return fallback
    return json.loads(path.read_text(encoding="utf-8"))


def lemmas(w: str) -> list[str]:
    """屈折形式 → 可能的基词（与弹卡 JS 的 lemmas() 同一套规则）。"""
    out = [w]
    add = lambda x: x if not x or len(x) <= 1 or x in out else out.append(x)  # noqa: E731
    if w.endswith("ies"):
        add(w[:-3] + "y")
    if w.endswith("es"):
        add(w[:-2])
    if w.endswith("s") and not w.endswith("ss"):
        add(w[:-1])
    if w.endswith("ed"):
        add(w[:-2]); add(w[:-1])
        if re.search(r"(.)\1ed$", w):
            add(w[:-3])
    if w.endswith("ing"):
        add(w[:-3]); add(w[:-3] + "e")
        if re.search(r"(.)\1ing$", w):
            add(w[:-4])
    if w.endswith("ly"):
        add(w[:-2])
    return out


def parse_fam(fam: list) -> list[tuple[str, str]]:
    """词光 fam 形如 ["patience (n.)", ...]；人工词族形如 [["patience", "n."], ...]。"""
    out = []
    for item in fam:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            out.append((str(item[0]).strip().lower(), str(item[1]).strip()))
            continue
        m = re.match(r"^(.+?)\s*\((\w+\.?)\)$", str(item).strip())
        if m:
            out.append((m.group(1).lower(), m.group(2)))
        else:
            out.append((str(item).strip().lower(), ""))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    atlas = {o["w"].lower(): o for o in load_json(ATLAS, [])}
    families = load_json(FAMILIES, {})
    glosses = load_json(GLOSSES, {})

    path = Path(args.spec).expanduser()
    spec = json.loads(path.read_text(encoding="utf-8"))
    table = {w["w"].lower(): w for w in spec["words"]}

    # 词族基词 → 派生词列表
    deriv_map: dict[str, list[dict]] = {}
    dropped: list[str] = []
    bases = set(atlas) | set(families)
    for base in sorted(bases):
        raw = atlas.get(base, {}).get("fam") or families.get(base)
        if not raw:
            continue
        items = []
        for dw, dpos in parse_fam(raw):
            if dw == base:
                continue
            ae = atlas.get(dw)
            cn = (ae.get("senses") or [{}])[0].get("zh") if ae and ae.get("senses") else glosses.get(dw)
            if not cn:
                dropped.append(dw)
                continue
            items.append({"w": dw, "pos": dpos, "cn": cn})
        if items:
            deriv_map[base] = items

    # 挂到词条：本词有词族用本词的；屈折形式归到基词的词族
    attached = 0
    for key, entry in table.items():
        deriv = None
        for cand in lemmas(key):
            if cand in deriv_map:
                deriv = deriv_map[cand]
                break
        if deriv and entry.get("deriv") != deriv:
            entry["deriv"] = deriv
            attached += 1

    if args.write:
        json.dump(spec, path.open("w", encoding="utf-8"), ensure_ascii=False, indent=2)

    have = [k for k, e in table.items() if e.get("deriv")]
    targets = {t.lower() for t in spec.get("target", [])}
    tgt_have = sorted(k for k in targets if any(e for e in [table.get(k)] if e and e.get("deriv")) or any(table.get(c, {}).get("deriv") for c in lemmas(k)))
    print(f"词族基词 {len(deriv_map)} 个（词光 {sum(1 for b in deriv_map if b in atlas)} + 人工补 {sum(1 for b in deriv_map if b not in atlas)}）")
    print(f"词条带词族：{len(have)} / {len(table)}（本次新挂 {attached}）")
    print(f"  目标词已带词族 {len(tgt_have)} / {len(targets)}：" + "、".join(tgt_have))
    if dropped:
        uniq = sorted(set(dropped))
        print(f"丢弃缺释义的派生词 {len(uniq)} 个（补进 assets/deriv-glosses.json 后重跑）")
        print("  " + ", ".join(uniq[:40]) + (f" 等，完整清单见运行日志" if len(uniq) > 40 else ""))
    if args.write:
        print(f"已写回 {path.name}")
    return 2 if dropped else 0


if __name__ == "__main__":
    sys.exit(main())
