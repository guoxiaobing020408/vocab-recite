#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次列出 spec 还缺哪些词条，能自动填掉的先填掉。

为什么要有这个脚本：听读页里每个词都要能点开看音标、词性、中文，缺一条那个词就点不动。
实际做稿时最容易漏的不是 24 个目标词，而是句子里的虚词和屈折形（lives、calls、made…），
往往等到出成品才发现，然后返工重出 PDF、重嵌一遍音频。

这里把缺口一次报全，并从本地词典缓存（零联网）把音标和词性填好；
中文释义留空——那是最需要人判断的部分，机器瞎填反而要逐个改。

用法：
    python prefill_entries.py spec.json              只报缺口，附建议音标/词性
    python prefill_entries.py spec.json --write      把能填的并进 spec.json（中文留空待补）
    python prefill_entries.py spec.json --json       机读输出
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPTS.parent
DICT_CACHE = SKILL_ROOT / ".cache" / "dict"

sys.path.insert(0, str(SCRIPTS))
import build_material as bm  # noqa: E402  复用它的 coverage()/lemmas()，避免两套判定

IPA_RE = re.compile(r'<span class="ipa[^"]*"[^>]*>([^<]+)</span>')
# 剑桥主词条的词性带 dpos 类；短语区/习语区的 pos 会混进来（idiom、phrasal verb），不能要
POS_DPOS_RE = re.compile(r'class="pos dpos"[^>]*>([^<]+)<')
POS_ANY_RE = re.compile(r'class="pos"[^>]*>([^<]+)<')
LONG_IPA_RE = re.compile(r'<span class="PronCodes">\s*([^<]*?/[^<]+)</span>')
TAG_RE = re.compile(r"<[^>]+>")
POS_NOISE = {"idiom", "phrasal verb", "phrase", "prefix", "suffix"}

POS_MAP = {
    "noun": "n.", "verb": "v.", "adjective": "adj.", "adverb": "adv.",
    "preposition": "prep.", "pronoun": "pron.", "conjunction": "conj.",
    "determiner": "det.", "number": "num.", "exclamation": "excl.",
    "modal verb": "modal", "auxiliary verb": "aux.", "article": "art.",
    "prefix": "prefix", "suffix": "suffix",
}


def cached_html(word: str) -> tuple[str, str]:
    """从本地词典缓存里取某个词的页面正文，返回 (html, 缓存键)。不联网。"""
    for src in ("cambridge", "longman"):
        folder = DICT_CACHE / src
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob(f"{word}.*")):
            raw = path.read_text(encoding="utf-8", errors="ignore")
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                return raw, f"{src}:{word}"
            for key in ("html", "body", "content", "page"):
                if isinstance(obj.get(key), str) and obj[key].strip():
                    return obj[key], f"{src}:{word}"
    return "", ""


def clean_ipa(raw: str) -> str:
    """音标统一成 /.../：剑桥有的义项只给 ɡləʊ 不带斜杠，PDF 里看着不像音标。"""
    text = html_mod.unescape(TAG_RE.sub("", raw)).strip()
    text = re.sub(r"^[\[\s]+|[\]\s]+$", "", text).strip("/")
    return f"/{text}/" if text else ""


def clean_pos(page: str) -> str:
    """只认主词条的词性，短语区和习语区的 pos 混进来会让标注变成 idiom/phras。"""
    for regex in (POS_DPOS_RE, POS_ANY_RE):
        for hit in regex.finditer(page):
            raw = html_mod.unescape(TAG_RE.sub("", hit.group(1))).strip().lower()
            if raw in POS_NOISE or raw not in POS_MAP:
                continue
            return POS_MAP[raw]
    return ""


IPA_TEXT_RE = re.compile(r"/\s*([^/<>]{2,60}?)\s*/")
IPA_CHARS_RE = re.compile(r"[ˈˌəɪʊɛɔæʌθðʃʒŋɑɒɜː]")


def main_ipa(scope: str) -> str:
    """取主词条段里第一组斜杠音标。

    剑桥把音标拆成好几个 span，甚至把 ə 放在标签外（/ ˈfaɪ.n ə l.i /），
    只取单个 span 会得到半个音标；先摊平成纯文本，再按斜杠成对截取才完整。
    """
    text = re.sub(r"\s+", " ", html_mod.unescape(TAG_RE.sub(" ", scope)))
    for hit in IPA_TEXT_RE.finditer(text):
        # 音节点已经足够分隔，剩下的空格都是标签边界造成的（ˈθɪə.tə r → ˈθɪə.tər）
        raw = hit.group(1).replace(" ", "").strip()
        if len(IPA_CHARS_RE.findall(raw)) >= 2:
            return clean_ipa(raw)
    return ""


def main_entry_slice(page: str, word: str) -> str:
    """截出主词条那一段再取音标。

    词典页顶部和侧栏也有一堆别的词的音标（比如 finally 页面里先出现的是别人的），
    整页正则的第一个命中往往是别人的。从主词条标题往后截一段才靠得住。
    """
    for marker in (f'class="hw dhw">{word}<', f'class="hw dhw"> {word}<',
                   f'class="hw dhw">{word} ', f">{word}</span>"):
        idx = page.find(marker)
        if idx > 0:
            return page[max(0, idx - 400): idx + 6000]
    hit = re.search(r'class="hw dhw"', page)
    if hit:
        return page[hit.start(): hit.start() + 6000]
    return page


def extract(word: str, form: str) -> dict:
    """给一个词形，尽力凑出音标和词性；凑不到就留空，绝不编。"""
    tried = [word]
    base = getattr(bm, "lemmas", None)
    if callable(base):
        for cand in base(word):
            if cand not in tried:
                tried.append(cand)

    for key in tried:
        page, source = cached_html(key)
        if not page:
            continue
        scope = main_entry_slice(page, key)
        return {
            "ph": main_ipa(scope),
            "pos": clean_pos(scope) or clean_pos(page),
            "from": source if key == word else f"{source}（原形 {key}）",
            "lemma": key,
        }
    return {"ph": "", "pos": "", "from": "", "lemma": word}


def main() -> int:
    ap = argparse.ArgumentParser(description="列出并预填缺失词条")
    ap.add_argument("spec", type=Path)
    ap.add_argument("--write", action="store_true", help="把能填的条目并进 spec.json（中文留空）")
    ap.add_argument("--json", action="store_true", help="机读输出")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    missing = bm.coverage(spec)
    table = {item["w"].lower() for item in spec["words"]}

    rows = []
    for word in missing:
        info = extract(word, word)
        rows.append({
            "w": word,
            "ph": info["ph"],
            "pos": info["pos"],
            "cn": "",
            "form": "",
            "note": "",
            "from": info["from"],
        })

    filled = [r for r in rows if r["ph"]]

    if args.write and rows:
        for row in rows:
            if row["w"] in table:
                continue
            spec["words"].append({k: row[k] for k in ("w", "ph", "pos", "cn", "form", "note")})
            table.add(row["w"])
        args.spec.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    report = {
        "spec": str(args.spec),
        "entries": len(spec["words"]),
        "missing": len(rows),
        "prefilled": len(filled),
        "no_ipa": [r["w"] for r in rows if not r["ph"]],
        "rows": rows,
        "written": bool(args.write),
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if not rows else (0 if args.write else 1)

    print(f"词条 {len(spec['words'])-len(rows) if args.write else len(spec['words'])} 条，"
          f"缺口 {len(rows)} 个词形（{len(filled)} 个已自动取到音标）")
    if rows:
        print(f"\n  {'词形':<16s}{'音标':<20s}{'词性':<8s}来源")
        for row in rows:
            src = row["from"] or "（词典缓存里没有，需联网或手填）"
            print(f"  {row['w']:<16s}{row['ph'] or '—':<20s}{row['pos'] or '—':<8s}{src}")
        print("\n中文释义一律留空：那是最需要判断的部分，机器填了还得逐个改。")
        if not args.write:
            print("确认要并进 spec.json 就加 --write，然后集中补 cn 字段。")
        else:
            print("已并进 spec.json，补完 cn 再跑闸口。")
    else:
        print("没有缺口，全篇词形都有词条。")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
