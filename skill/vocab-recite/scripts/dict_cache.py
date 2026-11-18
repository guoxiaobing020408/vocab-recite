#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""词典例句的本地缓存：查过的词不再重复抓网页。

为什么需要：搭配复核要求「每个词都真的去查」，但每次从零开网页、等超时，是这条流水线上
最慢的一段（31 个词 × 2–3 个站，网络差时能耗掉十几分钟）。词典的例句几乎不变，
抓一次存下来、下次直接引用同样的原文，核对结论一样有据可查。

缓存位置：<skill>/.cache/dict/<source>/<word>.html，默认 90 天过期。

用法：
  dict_cache.py fetch drain barrier mere          # 抓这几个词（并发）
  dict_cache.py from-pending pending.json         # 按待复核清单批量抓
  dict_cache.py suggest drain --phrase "drain away"   # 看缓存里命中的例句
  dict_cache.py enrich pending.json               # 把命中例句填进清单（不替你下结论）
  dict_cache.py stats                             # 缓存了多少词
"""

from __future__ import annotations

import argparse
import concurrent.futures
import html as htmlmod
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
CACHE = SKILL_ROOT / ".cache" / "dict"
TTL_DAYS = 90

SOURCES = {
    "cambridge": "https://dictionary.cambridge.org/dictionary/english/{w}",
    "longman": "https://www.ldoceonline.com/dictionary/{w}",
}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122 Safari/537.36"

TAG = re.compile(r"<[^>]+>")
EXAMPLE_BLOCK = re.compile(
    r'<(?:span|div|li)[^>]*class="[^"]*(?:eg|ex|dexamp|example|def)[^"]*"[^>]*>(.*?)</(?:span|div|li)>',
    re.S | re.I,
)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def cache_path(source: str, word: str) -> Path:
    return CACHE / source / f"{word.lower()}.html"


def fresh(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 500:
        return False
    return (time.time() - path.stat().st_mtime) < TTL_DAYS * 86400


def fetch_one(word: str, source: str, force: bool = False) -> dict:
    path = cache_path(source, word)
    if not force and fresh(path):
        return {"word": word, "source": source, "status": "cached", "bytes": path.stat().st_size}
    url = SOURCES[source].format(w=word.lower())
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"word": word, "source": source, "status": "error", "error": str(exc)[:120]}
    if len(body) < 500:
        return {"word": word, "source": source, "status": "empty", "bytes": len(body)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return {"word": word, "source": source, "status": "fetched", "bytes": len(body)}


def clean(chunk: str) -> str:
    text = TAG.sub(" ", chunk)
    text = htmlmod.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def looks_like_example(text: str) -> bool:
    """词典条目里的释义长句不算例句：它们常以冒号收尾、以 if/someone 开头。"""
    if text.rstrip().endswith(":"):
        return False
    return bool(re.search(r"[.!?]\s*$", text))


def examples(word: str, limit: int = 60) -> list[dict]:
    """从缓存页里挑出含该词的例句，带来源地址。例句在前，整页残句在后。"""
    stem = word.lower().rstrip("s")
    found: list[dict] = []
    seen: set[str] = set()
    for source in SOURCES:
        path = cache_path(source, word)
        if not path.exists():
            continue
        raw = path.read_text(encoding="utf-8", errors="ignore")
        marked = [clean(c) for c in EXAMPLE_BLOCK.findall(raw)]
        loose = [clean(c) for c in SENT_SPLIT.split(clean(raw))]
        for chunk in marked + loose:
            low = chunk.lower()
            if stem not in low or len(chunk) < 12 or len(chunk) > 220:
                continue
            key = re.sub(r"[^a-z]+", "", low)[:60]
            if key in seen:
                continue
            seen.add(key)
            found.append({
                "text": chunk,
                "source": source,
                "url": SOURCES[source].format(w=word.lower()),
                "example": looks_like_example(chunk),
            })
    found.sort(key=lambda item: (not item["example"], len(item["text"])))
    return found[:limit]


def suggest(word: str, phrase: str) -> list[dict]:
    """命中整段用法的候选，最像证据的排前面。

    先找连续出现的（drain away），找不到就退一步找邻近出现的，
    标注 strength=loose —— 邻近只能当线索，不能当证据。"""
    tokens = [t for t in re.findall(r"[A-Za-z']+", phrase.lower())]
    if not tokens:
        return [item for item in examples(word, 12) if item.get("example")][:6]
    parts = [rf"{re.escape(t)}[a-z']{{0,3}}" for t in tokens]
    tight = r"\b" + r"\s+".join(parts) + r"\b"
    hits = [dict(item, strength="tight") for item in examples(word)
            if re.search(tight, item["text"], re.I)]
    if hits:
        return hits[:5]
    if len(tokens) < 2:
        return []
    loose_pat = r"\b" + r"(?:\W+\w+){0,4}?\W+".join(parts) + r"\b"
    loose = [dict(item, strength="loose") for item in examples(word)
             if re.search(loose_pat, item["text"], re.I)]
    return loose[:3]


def load_pending(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def fetch_words(words: list[str], concurrency: int = 8, force: bool = False) -> dict:
    jobs = [(w, s) for w in dict.fromkeys(words) for s in SOURCES]
    report: dict[str, int] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        for res in pool.map(lambda job: fetch_one(job[0], job[1], force), jobs):
            report[res["status"]] = report.get(res["status"], 0) + 1
    return report


def cmd_enrich(pending_path: Path, limit: int = 5) -> int:
    pending = load_pending(pending_path)
    filled = 0
    for item in pending.get("items", []):
        if item.get("evidence"):
            continue
        word = item.get("word") or ""
        phrase = " ".join(item.get("auto_ok") or [])
        cands = suggest(word, re.sub(r"\\s\+", " ", phrase)) if phrase else examples(word, limit)
        item["candidates"] = cands[:limit]
        if cands:
            best = cands[0]
            item["evidence"] = best["text"]
            item["source"] = best["url"]
            item["suggested"] = "ok"
            filled += 1
    pending_path.write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"enriched": filled, "total": len(pending.get("items", [])),
                      "pending": str(pending_path)}, ensure_ascii=False, indent=2))
    print("evidence/source 是从缓存里的词典例句抄的；confirm 仍留空，"
          "看过一眼再填 ok —— 不替你下结论。")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="词典例句本地缓存")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fetch = sub.add_parser("fetch", help="抓取并缓存指定词")
    p_fetch.add_argument("words", nargs="+")
    p_fetch.add_argument("--concurrency", type=int, default=8)
    p_fetch.add_argument("--force", action="store_true")

    p_pending = sub.add_parser("from-pending", help="按待复核清单批量抓")
    p_pending.add_argument("pending", type=Path)
    p_pending.add_argument("--concurrency", type=int, default=8)
    p_pending.add_argument("--force", action="store_true")

    p_sug = sub.add_parser("suggest", help="看某个词命中的例句")
    p_sug.add_argument("word")
    p_sug.add_argument("--phrase", default="")

    p_enrich = sub.add_parser("enrich", help="把命中例句填进待复核清单")
    p_enrich.add_argument("pending", type=Path)
    p_enrich.add_argument("--limit", type=int, default=5)

    sub.add_parser("stats", help="缓存统计")

    args = parser.parse_args()

    if args.cmd == "fetch":
        print(json.dumps(fetch_words(args.words, args.concurrency, args.force),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "from-pending":
        pending = load_pending(args.pending)
        words = [i.get("word") for i in pending.get("items", []) if i.get("word")]
        print(json.dumps(fetch_words(words, args.concurrency, args.force),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "suggest":
        for item in suggest(args.word, args.phrase):
            print(f"[{item['source']}] {item['text']}")
    elif args.cmd == "enrich":
        return cmd_enrich(args.pending, args.limit)
    elif args.cmd == "stats":
        rows = []
        for source in SOURCES:
            files = list((CACHE / source).glob("*.html")) if (CACHE / source).exists() else []
            rows.append({"source": source, "words": len(files),
                         "mb": round(sum(f.stat().st_size for f in files) / 1048576, 1)})
        print(json.dumps({"cache": str(CACHE), "ttl_days": TTL_DAYS, "sources": rows},
                         ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
