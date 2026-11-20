#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""搭配体检：目标词必须落在真实存在的搭配上，且必须有复核结论。

判定三档：
  命中假搭配 -> 硬伤，必须改写（退出码 3，阻断生成）
  有复核结论 -> 放行（白名单命中，或台账里已核对过同一用法）
  都没有     -> 待复核，导出清单去查词典（退出码 0；加 --strict 时退出码 4）

白名单 assets/collocations.json 是通用搭配库；assets/verify-log.json 是复核台账，
记录每个词每次被真实核对过的用法、依据和来源。台账只接受带 evidence 和 source 的
结论——没有依据就记不进去，覆盖率上不去，--strict 过不了，产物就生成不出来。

用法：
  check_collocations.py SPEC                          体检
  check_collocations.py SPEC --auto                   先让本地语料自己判，剩下的才导出清单
  check_collocations.py SPEC --pending pending.json  把待复核的词导出成清单
  check_collocations.py SPEC --record pending.json    把填好的结论写进台账
  check_collocations.py SPEC --strict                 交付前定稿：0 待复核 + 全覆盖

--auto 是本机 345 万句语料库能给出真实原句时的自动入账：命中够多、语域又对得上，
就把那句原文当 evidence、把语域和检索片段写进 source，直接落台账，不再占用人工。
捞不到原句的（多是正式书面说法）才留在清单里，交给人去查词典或雅思语料。

规则说明见 references/collocation-rules.md，复核方法见 references/collocation-verify.md。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote_plus

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = SKILL_ROOT / "assets" / "collocations.json"
DEFAULT_LEDGER = SKILL_ROOT / "assets" / "verify-log.json"

MARK = re.compile(r"\[\[(.+?)\]\]")
TOKEN = re.compile(r"[A-Za-z][A-Za-z'’-]*")

# 台账结论的有效期。语言在变，太老的结论要重新核。
LEDGER_TTL_DAYS = 540


def load_json(path: Path, fallback: dict) -> dict:
    if not path.exists():
        return fallback
    return json.loads(path.read_text(encoding="utf-8"))


def plain(en: str) -> str:
    """去掉 [[ ]] 标记，留下干净句子。"""
    return MARK.sub(r"\1", en)


def target_words(spec: dict) -> list[str]:
    targets = spec.get("target") or []
    out: list[str] = []
    for item in targets:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            out.append(item.get("w") or item.get("word") or "")
    return [w for w in out if w]


def sentence_for(word: str, lines: list[str]) -> str:
    """优先取标了 [[word]] 的那句；没有标记就取第一个含该词整词的句子。"""
    marked = [ln for ln in lines if MARK.search(ln) and word.lower() in
              [m.group(1).lower() for m in MARK.finditer(ln)]]
    if marked:
        return plain(marked[0])
    pattern = re.compile(rf"\b{re.escape(word)}\w*", re.IGNORECASE)
    for ln in lines:
        if pattern.search(plain(ln)):
            return plain(ln)
    return ""


def candidates(word: str) -> list[str]:
    """目标词常以屈折形式出现在词表里（crashed / bored / condensed），按原形再查一次。"""
    out = [word]
    for suffix in ("ed", "d", "ing", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            stem = word[: -len(suffix)]
            out += [stem, stem + "e"]
    return list(dict.fromkeys(out))


def find_entry(word: str, data: dict) -> dict | None:
    for cand in candidates(word.lower()):
        if cand in data["words"]:
            return data["words"][cand]
    return None


def usage_phrase(word: str, sentence: str) -> list[str]:
    """从原句里截出「目标词 + 紧随其后的词」，作为这次核对的用法单元。

    台账按用法单元记录，不是按词记录：同一个词换成另一种搭法，结论不能沿用。
    只在一句内取词——一行里常有两句，跨句拼出来的短语既不是搭配也复不上。
    """
    low = word.lower()
    hit = None
    for tok in TOKEN.finditer(sentence):
        tl = tok.group(0).lower()
        if tl == low or (tl.startswith(low) and len(tl) <= len(low) + 4):
            hit = tok
            break
    if hit is None:
        return []
    tail = sentence[hit.start():]
    stop = re.search(r"[.!?;:,\"”)]", tail)
    window = tail[:stop.start()] if stop else tail
    toks = [t.group(0) for t in TOKEN.finditer(window)][:3]
    if len(toks) < 2:
        # 目标词贴着句末时，关键信息多在它前面（to lean / in disorder）
        prev = [t.group(0) for t in TOKEN.finditer(sentence[:hit.start()])][-1:]
        toks = prev + toks
    return toks


def phrase_regex(tokens: list[str]) -> str:
    return r"\s+".join(re.escape(t) for t in tokens)


def query_links(word: str, tokens: list[str]) -> dict:
    """复核要查什么，直接给成可点的地址，省掉人工拼 URL 的功夫。

    cambridge/oxford/longman/collins 是 A 级词典；ludwig/mwsent/ielts/bing 是 B 级真实语料
    （Ludwig 收 NYT/Guardian/Economist 原句、MW 的 Recent Examples 收当日报刊、
    精确短语 + ielts 检索剑桥雅思真题与官方范文）；skell/ngram/tatoeba 是 C 级语料库。
    A 级查不到不等于错——去 B、C 级抄到原句一样算通过。
    """
    w = quote_plus(word.lower())
    phrase_txt = " ".join(tokens).lower() or word.lower()
    phrase = quote_plus(phrase_txt)
    slug = "+".join(phrase_txt.split())
    exact = quote_plus(f'"{phrase_txt}"')
    return {
        "cambridge": f"https://dictionary.cambridge.org/dictionary/english/{w}",
        "oxford": f"https://www.oxfordlearnersdictionaries.com/definition/english/{w}",
        "longman": f"https://www.ldoceonline.com/dictionary/{w}",
        "collins": f"https://www.collinsdictionary.com/dictionary/english/{w}",
        "ludwig": f"https://ludwig.guru/s/{slug}",
        "mwsent": f"https://www.merriam-webster.com/sentences/{w}",
        "ielts": f"https://www.bing.com/search?q={exact}+ielts",
        "bing": f"https://www.bing.com/search?q={exact}",
        "skell": f"https://skell.sketchengine.eu/#result?f=conc&q={phrase}&l=en",
        "ngram": (f"https://books.google.com/ngrams/graph?content={phrase}"
                  f"&year_start=1990&year_end=2019&corpus=en-2019&smoothing=3"),
        "tatoeba": f"https://tatoeba.org/en/sentences/search?query={phrase}&from=eng",
    }


def ledger_lookup(word: str, sentence: str, ledger: dict, today: dt.date) -> tuple | None:
    """台账里有没有这个词、这个用法的结论。返回 (status, entry, expired)。"""
    cands = {c.lower() for c in candidates(word.lower())}
    for entry in ledger.get("entries", []):
        if (entry.get("word") or "").lower() not in cands:
            continue
        status = entry.get("status")
        pats = entry.get("ok" if status == "confirmed" else "bad") or []
        for pat in pats:
            try:
                hit = re.search(pat, sentence, re.IGNORECASE)
            except re.error:
                continue
            if not hit:
                continue
            expired = True
            try:
                age = (today - dt.date.fromisoformat(str(entry.get("date"))[:10])).days
                expired = age > LEDGER_TTL_DAYS
            except ValueError:
                expired = True
            return status, entry, expired
    return None


def check(spec: dict, data: dict, ledger: dict, today: dt.date) -> dict:
    lines = [ln.get("en", "") for ln in spec.get("lines", [])]
    results = []
    for word in target_words(spec):
        entry = find_entry(word, data)
        sentence = sentence_for(word, lines)
        slot = (entry or {}).get("slot", "")
        base = {"word": word, "sentence": sentence, "slot": slot}

        # 假搭配优先：白名单和台账，任一判定为假就是假
        bad_hit = None
        if entry:
            for pat in entry.get("bad", []):
                m = re.search(pat, sentence, re.IGNORECASE) if sentence else None
                if m:
                    bad_hit = m.group(0)
                    break
        if bad_hit is None and sentence:
            from_ledger = ledger_lookup(word, sentence, ledger, today)
            if from_ledger and from_ledger[0] == "rejected" and not from_ledger[2]:
                bad_hit = (from_ledger[1].get("bad") or ["（台账）"])[0]
        if bad_hit:
            results.append({**base, "verdict": "fail", "why": f"命中假搭配：{bad_hit}",
                            "ledger": False})
            continue

        if not sentence:
            results.append({**base, "verdict": "review", "why": "spec 里找不到这个词的句子",
                            "ledger": False})
            continue

        # 台账里已核对过同一用法的，直接复用结论，不重复查
        from_ledger = ledger_lookup(word, sentence, ledger, today)
        if from_ledger and from_ledger[0] == "confirmed":
            _, led, expired = from_ledger
            if expired:
                results.append({**base, "verdict": "review", "ledger": False,
                                "why": f"台账结论已过期（{led.get('date')}），需重新核对"})
            else:
                results.append({**base, "verdict": "pass", "ledger": True,
                                "why": f"台账已复核：{led.get('source', '')}"})
            continue

        ok_hit = None
        if entry:
            for pat in entry.get("ok", []):
                m = re.search(pat, sentence, re.IGNORECASE)
                if m:
                    ok_hit = m.group(0)
                    break
        if ok_hit:
            # 白名单命中只能说明"这种写法存在"，还需本人核对过才有结论
            results.append({**base, "verdict": "pass", "ledger": False,
                            "why": "白名单命中可查证搭配，尚未做本人复核"})
        else:
            results.append({**base, "verdict": "review", "ledger": False,
                            "why": "白名单未收录这种用法，需联网核对"})
    return {"results": results}


def cached_candidates(word: str, tokens: list[str]) -> list[dict]:
    """本地词典缓存里命中这种用法的例句，省掉逐条开网页的时间。

    缓存只是把「查过的网页」留下来，例句原文仍来自词典；没缓存就返回空，
    复核该开网页还是得开网页。"""
    if not tokens:
        return []
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import dict_cache  # noqa: WPS433  同目录脚本，按需导入
    except Exception:
        return []
    try:
        hits = dict_cache.suggest(word, " ".join(tokens))
    except Exception:
        return []
    return [{"text": h["text"], "source": h["source"], "url": h["url"],
             "strength": h.get("strength", "tight")} for h in hits[:3]]


def corpus_hits(word: str, sentence: str, tokens: list[str], limit: int = 2) -> dict:
    """本地语料库速查：几毫秒给出「这个说法在真实句库里出现多少次、什么语域」。

    这是复核里最快也最不带偏见的一步，所以放在最前面。库里没有不等于错——
    它只是个频次参考，最终仍按 @references/collocation-verify.md 的三级证据判定。
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import corpus_lookup  # noqa: WPS433  同目录脚本，按需导入
        con = corpus_lookup.connect()
        if con is None:
            return {"available": False, "reason": "未建库（build_corpus.py build）"}
        r = corpus_lookup.probe(con, word, sentence,
                                extra=" ".join(tokens) if tokens else None,
                                limit=limit)
        con.close()
        r["available"] = True
        return r
    except Exception as e:
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}


def build_pending(report: dict, spec_path: Path) -> dict:
    """待复核清单：只列还没有本人结论的词，附上查询地址和待填字段。"""
    from concurrent.futures import ThreadPoolExecutor

    todo = [r for r in report["results"]
            if not (r["ledger"] and r["verdict"] == "pass") and r["verdict"] != "fail"]
    tokens_list = [usage_phrase(r["word"], r["sentence"]) for r in todo]
    # 候选例句要解析每个词的本地词典页，按词并行，词多时不再逐个串行累加
    with ThreadPoolExecutor(max_workers=8) as pool:
        cands = list(pool.map(lambda rt: cached_candidates(rt[0], rt[1]),
                              zip([r["word"] for r in todo], tokens_list)))
    items = []
    for r, tokens, cand in zip(todo, tokens_list, cands):
        items.append({
            "word": r["word"],
            "sentence": r["sentence"],
            "slot": r.get("slot", ""),
            "why": r["why"],
            "phrase": " ".join(tokens),
            "queries": query_links(r["word"], tokens),
            "auto_ok": [phrase_regex(tokens)] if tokens else [],
            "candidates": cand,
            "corpus": corpus_hits(r["word"], r["sentence"], tokens),
            "confirm": "",
            "evidence": "",
            "source": "",
            "ok": [],
            "bad": [],
        })
    have_corpus = any(i["corpus"].get("available") for i in items)
    return {
        "spec": str(spec_path),
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "how_to": (
            ("先看 corpus.best：本地真实语料库给出的最佳片段命中数（零联网、毫秒级），"
             "corpus.candidates 里是它试过的几组片段。hits≥3 说明这个说法确实有人用，"
             "把 corpus.samples 里一句抄进 evidence、source 写 'local corpus（Tatoeba/本地语料）' 即可；"
             "by_register 还能告诉你它偏口语还是偏书面，语域对不上就换说法。"
             if have_corpus else "（本地语料库未建，可跑 build_corpus.py build 提速）")
            + "再看 candidates：本地词典缓存已命中的例句，strength=tight 的直接抄进 evidence。"
            + "都没命中也不代表错——打开 queries 里的 ielts / bing 抄一条真实原句"
              "（剑桥雅思真题、官方范文、报刊）同样算通过。只有本地语料、B 级检索、"
              "skell / tatoeba / ngram 全都查空，才判假改写。"
            + "确认可用填 confirm=ok，evidence 抄原句原文、source 填地址"
              "（B 级要写清哪本书哪一节）；不行就填 confirm=bad 并改写句子。"
              "填完用 --record 回写台账。"),
        "items": items,
    }


def spec_registers(spec: dict) -> set[str]:
    """这篇该用什么语域的原句：两人以上说话就是对白，只认口语句；否则看 spec 自己标的。"""
    speakers = spec.get("speakers")
    if isinstance(speakers, (dict, list)) and len(speakers) >= 2:
        return {"spoken"}
    roles = {str(ln.get("who") or ln.get("speaker") or "").strip() for ln in spec.get("lines", [])}
    roles.discard("")
    if len(roles) >= 2:
        return {"spoken"}
    reg = str(spec.get("register") or "").strip().lower()
    if reg in ("spoken", "written", "academic"):
        return {reg}
    return {"spoken", "written", "academic"}


def inflected_in(text: str, word: str) -> bool:
    """原句里是否真的出现了这个词（允许常见屈折形）。

    语料检索会做屈折归一，assemble 会连带捞出 assembly、variable 会捞出 variations——
    那不是这个词的用法。入账前必须逐字核对，不能拿近形词的原句充当依据。
    """
    stem = re.escape(word.lower().strip())
    return bool(re.search(rf"\b{stem}(?:s|es|ed|d|ing|ly|ies|ier|iest|er|est)?\b",
                          (text or "").lower()))


def autoconfirm(queue: dict, spec: dict, min_hits: int = 1, min_words: int = 4) -> tuple[list, list]:
    """本地语料已经给出真实原句的，直接判 ok 入账；剩下的才留给人。

    判据对齐 collocation-verify.md 的 C 级证据：同句型在语料里命中 >= min_hits，
    样例的语域与本篇一致（对白就不能拿书面范文顶）、长度够一句话、且句子里真的
    出现目标词本身（挡住屈折归一带来的近形词）。
    evidence 抄语料原文、source 写语域＋命中数＋检索片段，台账里能回溯到具体那句话。
    """
    want = spec_registers(spec)
    auto, left = [], []
    for item in queue.get("items", []):
        word = item.get("word", "")
        corpus = item.get("corpus") or {}
        best = corpus.get("best") or {}
        hits = int(best.get("hits") or 0)
        samples = [s for s in (corpus.get("samples") or [])
                   if str(s.get("register") or "").lower() in want
                   and len((s.get("text") or "").split()) >= min_words
                   and inflected_in(s.get("text", ""), word)]
        text = " ".join((samples[0].get("text") or "").split()) if samples else ""
        if hits >= min_hits and text:
            item["confirm"] = "ok"
            item["evidence"] = text
            item["source"] = (f"local corpus（{samples[0].get('register', '')}，"
                              f"{hits} 条命中）· 检索 {best.get('phrase', '')}")
            auto.append(word)
        else:
            left.append(word)
    return auto, left


def record(pending_path: Path, ledger_path: Path, today: dt.date) -> int:
    pending = json.loads(pending_path.read_text(encoding="utf-8"))
    ledger = load_json(ledger_path, {"version": 1, "entries": []})
    entries = ledger.setdefault("entries", [])
    written, skipped, rejected = 0, [], []

    for item in pending.get("items", []):
        word = (item.get("word") or "").strip()
        confirm = (item.get("confirm") or "").strip().lower()
        if confirm not in ("ok", "bad"):
            skipped.append(word or "（无词）")
            continue
        evidence = (item.get("evidence") or "").strip()
        source = (item.get("source") or "").strip()
        if not evidence or not source:
            # 没有依据和来源的"我觉得可以"不算复核，不许进台账
            rejected.append(f"{word}（缺 evidence 或 source）")
            continue
        status = "confirmed" if confirm == "ok" else "rejected"
        ok_pats = item.get("ok") or (item.get("auto_ok") or []) if status == "confirmed" else []
        bad_pats = item.get("bad") or (item.get("auto_ok") or []) if status == "rejected" else []
        if not ok_pats and not bad_pats:
            rejected.append(f"{word}（没有可判定的用法片段）")
            continue
        entry = {
            "word": word.lower(),
            "status": status,
            "ok": list(ok_pats or []),
            "bad": list(bad_pats or []),
            "evidence": evidence,
            "source": source,
            "sentence": item.get("sentence", ""),
            "date": today.isoformat(),
        }
        same = next((e for e in entries
                     if (e.get("word") or "").lower() == entry["word"]
                     and e.get("sentence") == entry["sentence"]), None)
        if same:
            same.update(entry)
        else:
            entries.append(entry)
        written += 1

    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"written": written, "not_filled": skipped, "refused": rejected,
                      "ledger": str(ledger_path), "entries": len(entries)},
                     ensure_ascii=False, indent=2))
    if rejected:
        print("有结论被拒收：复核必须有词典例句和来源地址，凭印象填的记不进台账。")
    if written:
        print("台账已更新，重跑一次体检看覆盖率。")
    return 0 if written or not rejected else 2


def main() -> int:
    parser = argparse.ArgumentParser(description="目标词搭配体检与复核台账")
    parser.add_argument("spec", type=Path, nargs="?", help="稿件 spec.json；--record 时可省略")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="搭配白名单")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER, help="复核台账")
    parser.add_argument("--strict", action="store_true",
                        help="交付前定稿：0 待复核，且每个目标词都有复核结论")
    parser.add_argument("--auto", action="store_true",
                        help="先用本地语料自动判：命中够多且语域对得上的直接入账，只把剩下几条导出清单")
    parser.add_argument("--pending", type=Path, help="把待复核的词导出成清单，逐条联网核对")
    parser.add_argument("--record", type=Path, help="把填好的清单回写台账")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()

    today = dt.date.today()

    if args.record:
        return record(args.record, args.ledger, today)
    if not args.spec:
        parser.error("需要 spec.json（--record 时除外）")

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    data = load_json(args.data, {"words": {}})
    ledger = load_json(args.ledger, {"version": 1, "entries": []})
    report = check(spec, data, ledger, today)

    auto_confirmed, auto_left = [], []
    if args.auto:
        queue = build_pending(report, args.spec)
        auto_confirmed, auto_left = autoconfirm(queue, spec)
        if auto_confirmed:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir) / "auto-pending.json"
                tmp.write_text(json.dumps(queue, ensure_ascii=False), encoding="utf-8")
                # record 会往 stdout 打一段 JSON，这里静音，免得混进体检结果
                with contextlib.redirect_stdout(io.StringIO()):
                    record(tmp, args.ledger, today)
            ledger = load_json(args.ledger, {"version": 1, "entries": []})
            report = check(spec, data, ledger, today)
        report["auto"] = {"confirmed": auto_confirmed, "left": auto_left}

    fails = [r for r in report["results"] if r["verdict"] == "fail"]
    reviews = [r for r in report["results"] if r["verdict"] == "review"]
    passed = [r for r in report["results"] if r["verdict"] == "pass"]
    covered = [r for r in passed if r["ledger"]]
    uncovered = [r for r in report["results"] if not r["ledger"] and r["verdict"] != "fail"]

    report.update({
        "spec": str(args.spec),
        "summary": {"total": len(report["results"]), "pass": len(passed), "review": len(reviews),
                    "fail": len(fails), "verified": len(covered), "unverified": len(uncovered)},
        "ok": not fails and (not (reviews or uncovered) if args.strict else True),
    })

    if args.pending:
        queue = build_pending(report, args.spec)
        args.pending.parent.mkdir(parents=True, exist_ok=True)
        args.pending.write_text(json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")
        report["pending"] = {"path": str(args.pending), "items": len(queue["items"])}

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if auto_confirmed:
            print(f"本地语料自动入账 {len(auto_confirmed)}/{len(auto_confirmed) + len(auto_left)} 条："
                  f"{', '.join(auto_confirmed)}")
        if auto_left:
            print(f"语料捞不到原句、留给人工的 {len(auto_left)} 条：{', '.join(auto_left)}")
            print("  （这类多是正式书面说法，按 B 级证据查词典或雅思语料，别当它错）")
        for r in fails:
            print(f"[硬伤] {r['word']}: {r['why']}")
            print(f"       正确搭配：{r.get('slot', '')}")
            print(f"       原句：{r['sentence']}")
        for r in reviews:
            print(f"[待复核] {r['word']}: {r['why']}")
            if r.get("slot"):
                print(f"       应落在：{r['slot']}")
            print(f"       原句：{r['sentence']}")
        pending = [r for r in uncovered if r["verdict"] == "pass"]
        for r in pending:
            print(f"[待复核] {r['word']}: 白名单命中，但还没有本人复核结论")
            print(f"       原句：{r['sentence']}")
        print(json.dumps(report["summary"], ensure_ascii=False))
        total = report["summary"]["total"]
        print(f"已复核 {len(covered)}/{total} 个目标词")
        if fails:
            print("有硬伤，改完这些句子再生成。")
        elif reviews or pending:
            print("先用 --pending 导出清单，逐条联网核对后 --record 回写，再复跑到清零。")
        else:
            print("每个目标词都有真实搭配依据和复核结论。")
        if args.pending:
            print(f"待复核清单已写到 {args.pending}")

    if fails:
        return 3
    if args.strict and (reviews or uncovered):
        return 4
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
