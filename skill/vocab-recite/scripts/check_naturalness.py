#!/usr/bin/env python
"""自然度体检：抓「为了塞目标词而写出来的别扭句子」。

搭配复核（check_collocations.py）管的是「词用得对不对」，这个脚本管的是
「句子像不像人话」——语序、Information 结构、从句堆叠、抽象名词成串、
屈折形式是否自然、对话双方是不是真的在说话。

用法：
    python check_naturalness.py spec.json
    python check_naturalness.py spec.json --strict      # 有 error 级问题时退出码 7
    python check_naturalness.py spec.json --json
    python check_naturalness.py spec.json --evidence    # 额外查真实句库佐证（联网）

判定分两类：
    error —— 机械可证的结构问题（超长句、逗号堆叠、连续介词短语、悬垂结构）
    warn  —— 读起来会别扭的倾向（塞词密度、名词化成串、句首重复、零屈折）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOKEN = re.compile(r"[A-Za-z][A-Za-z'-]*")
MARK = re.compile(r"\[\[([^\]]+)\]\]")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")

# 目标词按原形出场时，句子往往是被"拼"出来的：动词不变形、名词不加复数
INFLECT_SUFFIX = ("s", "es", "ed", "d", "ing", "ly", "er", "est", "ies", "ied")

PREPS = {"in", "of", "for", "with", "at", "on", "to", "from", "by", "under", "into", "over", "about", "against", "through"}
DETS = {"the", "a", "an", "his", "her", "their", "our", "my", "its", "your", "every", "each", "no", "some", "any", "this", "that"}
COORD = {"and", "but", "so", "or", "yet", "because", "while", "although", "though", "which", "who", "that", "when", "if", "as"}
NOMINAL = re.compile(r"\b\w{5,}(tion|sion|ment|ance|ence|ity|ness|ship|age)s?\b", re.I)
BE = {"is", "are", "was", "were", "be", "been", "being", "am"}
STOP_SMALL = {"the", "a", "an", "and", "of", "to", "in", "it", "i", "we", "that", "so", "but", "he", "she", "they", "you"}

# 常见「中式 / 生硬」信号，命中就给对应改写建议
SMELL = [
    (re.compile(r"\b(?:there (?:is|are|was|were))\s+\w+\s+(?:who|which)\b", re.I),
     "存在句 + 关系从句", "改成一个具体的人做主语"),
    (re.compile(r"\b(?:make|made|makes)\s+\w+\s+(?:possible|clear|easy)\b", re.I),
     "make + 宾语 + 形容词", "换个真正的高频动词（let / help / show）"),
    (re.compile(r"\b(?:in|with|under)\s+the\s+\w+tion\s+of\b", re.I),
     "抽象名词短语作状语", "改成动词从句，别用「在……的……下」"),
    (re.compile(r"\b(?:one|every)\s+\w+\s*,\s*and\s+(?:we|i|he|she|they|it)\b", re.I),
     "名词短语 + , and + 从句", "拆成两句，或改成「After ..., we ...」"),
    (re.compile(r"\b(?:very|really|quite)\s+(?:much|many)\b", re.I),
     "程度副词堆叠", "只留一个，或换更准的词"),
    (re.compile(r"\b(?:the|a)\s+\w+\s+of\s+the\s+\w+\s+of\s+the\b", re.I),
     "of 链", "拆开，改成两个短句"),
]


def plain(text: str) -> str:
    return MARK.sub(lambda m: m.group(1), text)


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in SENT_SPLIT.split(text.strip()) if p.strip()]
    return parts


def content_words(sentence: str) -> list[str]:
    return [w.lower() for w in TOKEN.findall(sentence) if w.lower() not in STOP_SMALL]


def target_forms(target: list[str], sentence: str) -> dict[str, bool]:
    """每个目标词在这句里出现时有没有屈折（True=有屈折，False=只有原形）。

    一个词在同一句里可能出现多次，只要有一次带屈折就算「自然用过」。
    """
    toks = [t.lower() for t in TOKEN.findall(sentence)]
    out: dict[str, bool] = {}
    for w in target:
        seen = False
        for t in toks:
            if t == w:
                out.setdefault(w, False)
                seen = True
            elif t.startswith(w) and t[len(w):] in INFLECT_SUFFIX:
                out[w] = True
                seen = True
        if not seen:
            out.pop(w, None)
    return out


# 固定搭配里的介词连用是地道说法，不是堆叠
PP_IDIOM = re.compile(
    r"\b(?:in spite of|instead of|because of|in front of|in terms of|as a result of|"
    r"at the (?:disposal|end|start|top|bottom|age|point|same|time) of|"
    r"on top of|in charge of|in favour of|in case of|in place of|by means of|"
    r"on behalf of|in addition to|with regard to|from \w+ to \w+)\b", re.I)


def prep_chain(tokens: list[str], sentence: str) -> bool:
    """一句里三个以上介词短语串起来，中心意思被埋住（固定搭配除外）。"""
    if PP_IDIOM.search(sentence):
        stripped = PP_IDIOM.sub(" ", sentence)
        toks = [t.lower() for t in TOKEN.findall(stripped)]
    else:
        toks = tokens
    run = best = 0
    for t in toks:
        if t in PREPS:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best >= 3


def dangling_tail(sentence: str) -> bool:
    """句尾挂一个非限定短语：..., and I did X, to do Y（悬垂状语）。"""
    return bool(re.search(r",\s*(?:and\s+)?(?:to\s+\w+|having\s+\w+|being\s+\w+)\b[^,]*$", sentence.strip(), re.I))


def adverb_in_np(sentence: str) -> bool:
    """主语里塞进副词：no one still there was ... / everyone also there had ..."""
    return bool(re.search(r"\b(?:no one|nobody|someone|anyone|everyone|everybody)\s+"
                          r"(?:still|also|even|already)\s+(?:there|here)\s+\w+", sentence, re.I))


def passive_hit(tokens: list[str]) -> bool:
    for i in range(len(tokens) - 1):
        if tokens[i] in BE and tokens[i + 1].endswith("ed") and len(tokens[i + 1]) > 4:
            return True
    return False


def scan(spec: dict) -> dict:
    lines = spec.get("lines", [])
    target = [t.lower() for t in (spec.get("target") or [])]
    findings: list[dict] = []
    stats = {"lines": len(lines), "sentences": 0, "words": 0, "questions": 0,
             "target_inflected": 0, "target_base": 0, "avg_sentence": 0.0}

    sentences: list[dict] = []
    for idx, ln in enumerate(lines):
        who = ln.get("who") or ln.get("speaker") or ""
        for si, sent in enumerate(split_sentences(plain(ln.get("en", "")))):
            toks = [t.lower() for t in TOKEN.findall(sent)]
            sentences.append({"line": idx, "who": who, "order": si, "text": sent, "tokens": toks})

    stats["sentences"] = len(sentences)
    stats["words"] = sum(len(s["tokens"]) for s in sentences)
    stats["questions"] = sum(1 for s in sentences if s["text"].rstrip().endswith("?"))
    stats["avg_sentence"] = round(stats["words"] / max(len(sentences), 1), 1)

    for s in sentences:
        sent, toks, n = s["text"], s["tokens"], len(s["tokens"])
        hit_targets = [w for w in target if any(t.startswith(w) and t[len(w):] in ("",) + INFLECT_SUFFIX for t in toks)]

        def add(rule: str, sev: str, msg: str, fix: str):
            findings.append({"rule": rule, "severity": sev, "line": s["line"] + 1,
                             "sentence": sent, "message": msg, "fix": fix})

        # 1. 超长句：对话体一句超过 22 词就开始难读
        if n > 30:
            add("long_sentence", "error", f"{n} 词一句，太长了", "拆成两句，一句只讲一件事")
        elif n > 22:
            add("long_sentence", "warn", f"{n} 词一句，偏长", "拆短，或删掉可有可无的修饰")

        # 2. 塞词：一句里 3 个以上目标词
        if len(hit_targets) >= 3:
            add("target_pile", "warn", f"一句塞了 {len(hit_targets)} 个目标词：{', '.join(hit_targets)}",
                "把其中一个挪到相邻句，保证每句最多 2 个")

        # 3. 逗号堆叠
        commas = sent.count(",") + sent.count(";") + sent.count("—")
        if commas >= 3:
            add("comma_pile", "error" if commas >= 4 else "warn",
                f"{commas} 个逗号/破折号，从句串成一长串", "断句：一个逗号换一个句号")

        # 4. 连续介词短语（固定搭配不计）
        if prep_chain(toks, sent):
            add("prep_chain", "error", "一句里三个介词短语串起来，中心意思被埋住", "把其中一个改成从句或直接删掉")

        # 4b. 悬垂尾短语：..., and I did X, to do Y
        if dangling_tail(sent):
            add("dangling_tail", "error", "句尾挂了个悬垂的非限定短语", "把目的/结果单独说成一句")

        # 4c. 主语里塞副词：no one still there was ...
        if adverb_in_np(sent):
            add("adverb_in_subject", "error", "主语中间插了副词，语序别扭", "副词移到动词旁，或改成从句（the people who stayed）")

        # 5. 名词化成串
        noms = NOMINAL.findall(sent)
        if len(noms) >= 3:
            add("nominal_stack", "warn", f"{len(noms)} 个抽象名词成串", "挑一个改回动词")

        # 6. 中式/生硬信号
        for pat, label, fix in SMELL:
            if pat.search(sent):
                add("stiff_pattern", "warn", f"命中「{label}」", fix)

        # 7. 被动句
        if passive_hit(toks):
            add("passive", "warn", "被动句", "对话里优先用主动句，说清谁做了什么")

        # 8. 目标词屈折情况
        for w, infl in target_forms(target, sent).items():
            if infl:
                stats["target_inflected"] += 1
            else:
                stats["target_base"] += 1

    # 9. 句首重复：连续三句同一个词开头
    openers = [(s["line"], s["tokens"][0] if s["tokens"] else "") for s in sentences]
    for i in range(len(openers) - 2):
        a, b, c = openers[i][1], openers[i + 1][1], openers[i + 2][1]
        if a and a == b == c and a not in ("the", "a", "i"):
            findings.append({"rule": "same_opener", "severity": "warn", "line": openers[i][0] + 1,
                             "sentence": " / ".join(x["text"] for x in sentences[i:i + 3]),
                             "message": f"连续三句都以 “{a}” 开头", "fix": "换个起句方式：时间、地点、人物反应"})

    # 10. 全文零屈折：说明句子是为塞词拼的
    total_t = stats["target_inflected"] + stats["target_base"]
    if total_t and stats["target_base"] / total_t > 0.8:
        findings.append({"rule": "no_inflection", "severity": "warn", "line": 0, "sentence": "",
                         "message": f"{stats['target_base']}/{total_t} 个目标词以原形出场，几乎没有屈折变化",
                         "fix": "至少三分之一改成自然形态（过去式、-ing、复数），否则像生词表造句"})

    # 11. 对话体没有问句
    if len(spec.get("speakers") or {}) >= 2 and stats["questions"] == 0:
        findings.append({"rule": "no_question", "severity": "error", "line": 0, "sentence": "",
                         "message": "双人对话里一个问句都没有", "fix": "至少让一方真的发问，否则不像对话"})

    errors = [f for f in findings if f["severity"] == "error"]
    warns = [f for f in findings if f["severity"] == "warn"]
    score = max(0, 100 - 12 * len(errors) - 4 * len(warns))
    return {"score": score, "errors": len(errors), "warnings": len(warns),
            "stats": stats, "findings": findings}


def tatoeba_count(phrase: str) -> int | None:
    url = "https://tatoeba.org/en/api_v0/search?" + urllib.parse.urlencode(
        {"query": phrase, "from": "eng", "perPage": 1})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 vocab-recite"})
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        return data["paging"]["Sentences"]["count"]
    except Exception:  # noqa: BLE001
        return None


def evidence(spec: dict) -> list[dict]:
    """真实句库佐证：目标词的用法片段在 Tatoeba（百万人写的日常句）里有没有人这么用。"""
    lines = [plain(ln.get("en", "")) for ln in spec.get("lines", [])]
    rows = []
    for w in (spec.get("target") or []):
        low = w.lower()
        frag = ""
        for sent in lines:
            toks = [t.group(0) for t in TOKEN.finditer(sent)]
            lows = [t.lower() for t in toks]
            if low in lows:
                i = lows.index(low)
                frag = " ".join(toks[i:i + 3])
                break
        rows.append({"word": low, "phrase": frag})

    def job(r):
        r["tatoeba"] = tatoeba_count(r["phrase"]) if r["phrase"] else None
        return r

    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(job, rows))


def main() -> int:
    ap = argparse.ArgumentParser(description="自然度体检：句子像不像人话")
    ap.add_argument("spec", type=Path)
    ap.add_argument("--strict", action="store_true", help="有 error 级问题时退出码 7")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--evidence", action="store_true", help="额外查 Tatoeba 真实句库佐证（联网）")
    ap.add_argument("--min-score", type=int, default=70, help="低于这个分数算不通过，默认 70")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    result = scan(spec)
    if args.evidence:
        result["evidence"] = evidence(spec)
        zero = [r["word"] for r in result["evidence"] if r.get("tatoeba") == 0]
        result["evidence_zero"] = zero

    ok = result["errors"] == 0 and result["score"] >= args.min_score
    result["ok"] = ok

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        st = result["stats"]
        print(f"自然度评分：{result['score']}/100  error {result['errors']}  warn {result['warnings']}")
        print(f"句子 {st['sentences']} 句 / {st['words']} 词 / 平均 {st['avg_sentence']} 词一句 / 问句 {st['questions']} 个")
        if result["findings"]:
            print("\n逐条问题：")
            for f in result["findings"]:
                tag = "✗" if f["severity"] == "error" else "!"
                loc = f"第{f['line']}句" if f["line"] else "全文"
                print(f"  {tag} [{f['rule']}] {loc}：{f['message']}")
                if f["sentence"]:
                    print(f"      → {f['sentence']}")
                print(f"      改法：{f['fix']}")
        if args.evidence:
            print("\n真实句库佐证（Tatoeba 命中数，0 只是提示，不算错）：")
            for r in result["evidence"]:
                c = r.get("tatoeba")
                flag = "无佐证" if c == 0 else ("查询失败" if c is None else "有")
                print(f"  {r['word']:12s} {r['phrase']:32s} {c}  ({flag})")
        print("\n结论：" + ("通过，可以生成" if ok else "未通过，按上面逐条改写后重跑"))

    return 0 if ok or not args.strict else 7


if __name__ == "__main__":
    sys.exit(main())
