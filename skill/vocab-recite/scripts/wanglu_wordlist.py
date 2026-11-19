#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""王陆雅思听力语料库：把内置词表抽成 JSON，供「这个词算不算雅思高频」判断。

为什么单独收：剑雅真题给的是**句子**，能证明某个说法真实存在；王陆语料库给的是
**听力高频词/短语表**（5210 条，其中 2313 条是短语），能回答另一个问题——
「这个词值不值得练、雅思听力会不会考」。两者互补，不能互相替代。

注意：它不是句子语料，**不能**当作搭配是否自然的证据。

用法：
  wanglu_wordlist.py --build                 # 从远程仓库抽取到 assets/
  wanglu_wordlist.py 词1 词2 …               # 查这些词是否在表里、属于第几章
  wanglu_wordlist.py --stats
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
OUT = SKILL_ROOT / "assets" / "ielts-listening-words.json"
CACHE = SKILL_ROOT / ".cache" / "corpus" / "raw" / "wanglu.html"
SRC_URL = ("https://raw.githubusercontent.com/PipiTang233/wanglu-dictation-app/"
           "main/%E7%8E%8B%E9%99%86%E8%AF%AD%E6%96%99%E5%BA%93%E5%90%AC%E5%86%99"
           "%E7%BB%83%E4%B9%A0_v5.html")
UA = {"User-Agent": "Mozilla/5.0 vocab-recite/2.9"}

# 章节编号 → 场景说明（王陆语料库的固定编排）
CHAPTER_HINT = {
    "3.2": "住宿场景", "3.3": "住宿/租房补充", "4.2": "校园场景",
    "4.3": "校园/课程", "4.4": "图书馆", "5.2": "出行/交通",
    "5.3": "旅游/活动", "11.1": "学术词汇", "11.2": "学术词汇",
    "11.3": "学术词汇", "11.4": "学术词汇",
}


def fetch_html() -> str:
    if CACHE.exists() and CACHE.stat().st_size > 50000:
        return CACHE.read_text(encoding="utf-8")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    print(f"下载 {SRC_URL[:70]}…")
    req = urllib.request.Request(SRC_URL, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read().decode("utf-8", "replace")
    CACHE.write_text(text, encoding="utf-8")
    return text


def extract_vocab(html: str) -> dict:
    """从 `const VOCAB = {...}` 里按括号配对截取——直接找 `};` 会被字符串里的
    花括号骗到（真出现过：第五千多条时提前截断，JSON 解析失败）。"""
    i = html.find("const VOCAB")
    if i < 0:
        raise ValueError("页面结构变了，找不到 VOCAB")
    s = html.find("{", i)
    depth = 0
    instr = False
    esc = False
    end = None
    for k in range(s, len(html)):
        ch = html[k]
        if instr:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                instr = False
            continue
        if ch == '"':
            instr = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = k + 1
                break
    if end is None:
        raise ValueError("VOCAB 括号不闭合")
    return json.loads(html[s:end])


def build() -> None:
    html = fetch_html()
    vocab = extract_vocab(html)
    items = []
    for chap, arr in vocab.items():
        hint = None
        base = re.match(r"(\d+\.\d+)", chap)
        if base:
            hint = CHAPTER_HINT.get(base.group(1))
        for w in arr:
            word = (w.get("w") or "").strip()
            if not word:
                continue
            items.append({
                "w": word,
                "uk": w.get("p") or "",
                "cn": w.get("m") or "",
                "chap": chap,
                "scene": hint or "",
                "phrase": 1 if " " in word else 0,
            })
    # 同一个词可能在多个章节出现，按首次出现保留，另存章节列表
    merged: dict[str, dict] = {}
    for it in items:
        k = it["w"].lower()
        if k in merged:
            merged[k]["chaps"].append(it["chap"])
        else:
            it["chaps"] = [it["chap"]]
            merged[k] = it
    out = sorted(merged.values(), key=lambda x: x["w"].lower())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "source": "王陆雅思听力语料库（PipiTang233/wanglu-dictation-app）",
        "note": "听力高频词/短语表，用于判断词频与场景；不是句子语料，不可作搭配证据",
        "count": len(out),
        "words": out,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已写出 {OUT}  {len(out):,} 条"
          f"（短语 {sum(1 for x in out if x['phrase']):,}）")


def load() -> dict:
    if not OUT.exists():
        return {}
    return json.loads(OUT.read_text(encoding="utf-8"))


def lookup(words: list[str]) -> int:
    data = load()
    if not data:
        print("还没有词表，先跑 --build", file=sys.stderr)
        return 2
    idx = {x["w"].lower(): x for x in data["words"]}
    for w in words:
        it = idx.get(w.lower())
        if not it:
            print(f"  ✗ {w:22} 不在听力高频表里（不代表不考，只说明不是这本的收录词）")
            continue
        scene = f"  {it['scene']}" if it["scene"] else ""
        print(f"  ✓ {w:22} {it['uk']:22} {it['cn']:10} 第{','.join(it['chaps'])}章{scene}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="王陆雅思听力语料库（词表查询）")
    ap.add_argument("words", nargs="*")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()

    if args.build:
        build()
        return
    if args.stats:
        d = load()
        if not d:
            print("还没有词表")
            return
        print(f"共 {d['count']:,} 条；短语 {sum(1 for x in d['words'] if x['phrase']):,}")
        from collections import Counter
        c = Counter(x["chap"] for x in d["words"])
        for k, v in sorted(c.items()):
            print(f"  第{k:8s}章 {v:5,}")
        return
    if not args.words:
        ap.print_help()
        return
    sys.exit(lookup(args.words))


if __name__ == "__main__":
    main()
