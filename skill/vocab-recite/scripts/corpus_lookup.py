#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在本地语料库里查一个说法：真实句库里有多少人这么说、在什么语域里这么说。

为什么需要：这一步过去只能连网查词典，一个词几十秒；现在是毫秒级，而且能顺手告诉你
「这个说法是口语里常见还是书面里常见」——语域对不上，句子照样算别扭。

用法：
  corpus_lookup.py "proposed a plan"                # 命中数 + 例句
  corpus_lookup.py "at the disposal of" --limit 5
  corpus_lookup.py "reverse the decline" --json     # 给脚本用
  corpus_lookup.py --check pending.json             # 批量查清单里每个词的用法片段
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = SKILL_ROOT / ".cache" / "corpus" / "corpus.sqlite"

WORDLIKE = re.compile(r"[A-Za-z']+")
REG_LABEL = {"spoken": "口语/日常", "written": "书面/说明",
             "exam": "考试语料", "academic": "学术"}


def phrase_query(phrase: str) -> str:
    """把一串词变成 FTS5 的短语查询；丢掉标点，保留撇号。"""
    if not isinstance(phrase, str):
        phrase = " ".join(phrase) if isinstance(phrase, (list, tuple)) else str(phrase)
    toks = WORDLIKE.findall(phrase)
    if not toks:
        return ""
    return '"' + " ".join(toks) + '"'


def connect() -> sqlite3.Connection | None:
    if not DB_PATH.exists():
        return None
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    return con


STOP = {"the", "a", "an", "of", "to", "in", "on", "at", "for", "and", "but", "or",
        "was", "were", "is", "are", "be", "been", "that", "which", "it", "we",
        "i", "you", "he", "she", "they", "our", "my", "his", "her", "their"}


def prefix_query(phrase: str) -> str:
    """单次前缀查询（只对单词有意义；短语里的 `*` 在 FTS5 中会被当字面量）。

    保留给单词级调用；短语级屈折回退用 variant_phrases()。
    """
    if not isinstance(phrase, str):
        phrase = " ".join(phrase) if isinstance(phrase, (list, tuple)) else str(phrase)
    toks = WORDLIKE.findall(phrase)
    if not toks:
        return ""
    return " ".join(t + "*" if len(t) >= 4 and t.lower() not in STOP else t for t in toks)


def term_variants(con: sqlite3.Connection, word: str, limit: int = 3) -> list[str]:
    """同族词形：propose → proposed / proposal / proposing。

    为什么要这样绕：FTS5 的短语查询里 `*` 不生效（`"propose* a plan"` 命中 0），
    而 NEAR 在这个构建里也不可用。所以改成先查词表拿到真实存在的屈折形式，
    再拼精确短语——既保证是「原文照抄」，又不会漏掉 -ed/-ing/-s。
    """
    w = word.lower()
    if len(w) < 4 or w in STOP:
        return []
    pref = w[:max(4, len(w) - 3)]
    hi = pref[:-1] + chr(ord(pref[-1]) + 1)
    try:
        rows = con.execute(
            "SELECT term FROM term WHERE term >= ? AND term < ?"
            " ORDER BY doc DESC LIMIT 80", (pref, hi)).fetchall()
    except sqlite3.OperationalError:
        return []                     # 还没建词表
    need = min(5, len(w) - 1)
    out = []
    for (t,) in rows:
        if t == w:
            continue
        k = 0
        while k < len(t) and k < len(w) and t[k] == w[k]:
            k += 1
        if k >= need:
            out.append(t)
        if len(out) >= limit:
            break
    return out


def variant_phrases(con: sqlite3.Connection, phrase: str,
                    max_combo: int = 24) -> list[str]:
    """原短语的屈折变体组合，用于精确短语查 0 命中后的回退。"""
    toks = WORDLIKE.findall(phrase)
    if not toks:
        return []
    pools = [[t] + term_variants(con, t) for t in toks]
    out: list[str] = []
    def walk(i: int, cur: list[str]) -> None:
        if len(out) >= max_combo:
            return
        if i == len(pools):
            s = " ".join(cur)
            if s.lower() != " ".join(toks).lower():
                out.append(s)
            return
        for opt in pools[i]:
            cur.append(opt)
            walk(i + 1, cur)
            cur.pop()
    walk(0, [])
    return out


def _count(con: sqlite3.Connection, q: str) -> tuple[int, dict, list]:
    hits = con.execute("SELECT COUNT(*) FROM sent WHERE sent MATCH ?", (q,)).fetchone()[0]
    regs = dict(con.execute(
        "SELECT reg, COUNT(*) FROM sent WHERE sent MATCH ? GROUP BY reg"
        " ORDER BY 2 DESC", (q,)
    ))
    return hits, regs, []


def lookup(con: sqlite3.Connection, phrase: str, limit: int = 3,
           allow_prefix: bool = True) -> dict:
    q = phrase_query(phrase)
    out = {"phrase": phrase, "query": q, "hits": 0, "match": "exact",
           "by_register": {}, "samples": [], "ms": 0}
    if not q:
        return out
    t0 = time.perf_counter()
    try:
        hits, regs, _ = _count(con, q)
        used = q
        # 精确短语 0 命中时，用词表里的真实屈折形式再拼一次精确短语。
        # 不直接对用户写法报「库里没有」——`propose a plan` 与 `proposed a plan`
        # 在语料里是同一件事，漏掉会让复核误杀自然表达。
        if hits == 0 and allow_prefix:
            best = None
            for cand in variant_phrases(con, phrase):
                h2, r2, _ = _count(con, phrase_query(cand))
                if h2 and (best is None or h2 > best[0]):
                    best = (h2, r2, cand)
            if best:
                hits, regs, used = best
                out["match"] = f"variant:{used}"
        out["hits"] = hits
        out["by_register"] = regs
        if hits:
            seen = set()
            for text, reg in con.execute(
                "SELECT text, reg FROM sent WHERE sent MATCH ?"
                " ORDER BY length(text) LIMIT 200", (used,)
            ):
                key = text.lower()
                if key in seen:
                    continue
                seen.add(key)
                out["samples"].append({"text": text, "register": reg})
                if len(out["samples"]) >= limit:
                    break
    except sqlite3.OperationalError as e:
        out["error"] = str(e)
    out["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return out


def verdict(hits: int) -> str:
    if hits == 0:
        return "库里没出现（不代表错，只说明这个具体说法少见）"
    if hits < 3:
        return "罕见"
    if hits < 50:
        return "有人用，不算常见"
    if hits < 1000:
        return "常见"
    return "非常常见"


def render(r: dict, limit: int) -> None:
    m = r.get("match", "exact")
    tag = f"（屈折回退到：{m.split(':', 1)[1]}）" if m.startswith("variant:") else ""
    print(f"\n『{r['phrase']}』  {r['hits']:,} 条命中  ({r['ms']}ms){tag}"
          f"  — {verdict(r['hits'])}")
    if r["by_register"]:
        parts = [f"{REG_LABEL.get(k, k)} {v:,}" for k, v in r["by_register"].items()]
        print("  语域：" + " | ".join(parts))
    if r.get("error"):
        print("  查询出错：" + r["error"])
    for s in r["samples"][:limit]:
        print(f"  [{REG_LABEL.get(s['register'], s['register'])}] {s['text']}")




def _same_word(a: str, b: str) -> bool:
    """粗匹配屈折：submerge / submerged / submerging 算同一个词。"""
    a, b = a.lower(), b.lower()
    if a == b:
        return True
    n = min(len(a), len(b))
    return n >= 5 and a[:5] == b[:5] and (a in b or b in a or a[:6] == b[:6])


def candidates_from_sentence(word: str, sentence: str) -> list[str]:
    """从原句里切出几个「目标词 + 邻近词」的候选片段。

    为什么要这样切：`usage_phrase` 是为查词典词条设计的，常切出
    `presumably our old` 这种既不是搭配、也不是短语的残片，拿去查语料必然 0 命中，
    会让人误以为说法有问题。这里改为「前一词+目标词 / 目标词+后一词 / 三词窗口」，
    取命中最高的一组，才是判断搭配的真实口径。
    """
    toks = WORDLIKE.findall(sentence)
    hits_idx = [i for i, t in enumerate(toks) if _same_word(t, word)]
    out: list[str] = []
    for i in hits_idx[:2]:
        w = toks[i]
        prev = next((toks[j] for j in range(i - 1, max(i - 4, -1), -1)
                     if toks[j].lower() not in STOP), None)
        nxt = next((toks[j] for j in range(i + 1, min(i + 4, len(toks)))
                    if toks[j].lower() not in STOP), None)
        if prev:
            out.append(f"{prev} {w}")
        if nxt:
            out.append(f"{w} {nxt}")
        if prev and nxt:
            out.append(f"{prev} {w} {nxt}")
    seen, uniq = set(), []
    for p in out:
        k = p.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


def probe(con: sqlite3.Connection, word: str, sentence: str,
          extra: str | None = None, limit: int = 2) -> dict:
    """给出这个词在本句里的最佳真实用例：命中数最高的一组候选片段。"""
    cands = candidates_from_sentence(word, sentence)
    if extra and extra.strip():
        cands.append(extra.strip())
    if not cands:
        cands = [word]
    scored = []
    for p in cands:
        r = lookup(con, p, limit=limit)
        scored.append({"phrase": p, "hits": r["hits"], "match": r.get("match", "exact"),
                       "by_register": r["by_register"],
                       "samples": r["samples"], "ms": r["ms"]})
    scored.sort(key=lambda x: -x["hits"])
    best = scored[0]
    return {
        "word": word,
        "best": {"phrase": best["phrase"], "hits": best["hits"],
                 "match": best["match"],
                 "by_register": best["by_register"],
                 "verdict": verdict(best["hits"])},
        "samples": best["samples"],
        "candidates": [{"phrase": s["phrase"], "hits": s["hits"],
                        "match": s["match"]} for s in scored],
    }


def check_list(con: sqlite3.Connection, path: str, limit: int) -> int:
    data = json.load(open(path, encoding="utf-8"))
    items = data.get("items", data if isinstance(data, list) else [])
    if not items:
        print("清单里没有可查的项", file=sys.stderr)
        return 2
    print(f"本地语料速查：{len(items)} 个词（零联网）\n")
    t0 = time.perf_counter()
    rows = []
    for it in items:
        word = it.get("word", "")
        phrase = it.get("phrase") if isinstance(it.get("phrase"), str) else None
        r = probe(con, word, it.get("sentence", ""), extra=phrase, limit=1)
        rows.append((word, it.get("sentence", ""), r))
    elapsed = time.perf_counter() - t0
    for word, sent, r in rows:
        b = r["best"]
        mark = "✓" if b["hits"] >= 50 else ("+" if b["hits"] >= 3
                                           else ("?" if b["hits"] else "✗"))
        regs = "/".join(f"{k}:{v:,}" for k, v in b["by_register"].items())
        print(f"  {mark} {word:14s} {b['hits']:>7,}  {b['phrase'][:38]:<38s} {regs}")
    print(f"\n共 {len(rows)} 个词，耗时 {elapsed:.2f}s "
          f"（平均 {elapsed / max(len(rows), 1) * 1000:.0f}ms/词）")
    print("说明：✓≥50 常见；+≥3 可用；?<3 罕见；✗ 库里没有。这四种都不等于「错」——"
          "库里没有的多是正式/书面说法，去第 2 关查词典或雅思语料。")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="本地语料库秒查真实用法")
    ap.add_argument("phrase", nargs="?", help="要查的说法，如 \"proposed a plan\"")
    ap.add_argument("--limit", type=int, default=3, help="每个说法给几条例句")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--check", metavar="JSON", help="批量查 pending.json 里的用法片段")
    args = ap.parse_args()

    con = connect()
    if con is None:
        print("还没有建语料库。先跑：\n  python build_corpus.py build",
              file=sys.stderr)
        sys.exit(4)

    if args.check:
        sys.exit(check_list(con, args.check, args.limit))
    if not args.phrase:
        ap.print_help()
        sys.exit(2)

    r = lookup(con, args.phrase, args.limit)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        render(r, args.limit)
    con.close()


if __name__ == "__main__":
    main()
