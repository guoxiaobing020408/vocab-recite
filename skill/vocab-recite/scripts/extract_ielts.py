#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把剑桥雅思真题 PDF 抽成干净句子，输出 JSONL 供 build_corpus.py 入库。

为什么单独写：真题册里真正可用的句子只占很小一部分——大量内容是填空题横线、
题号、答题指令、页眉页码。直接整页切句会灌进一堆 `(14) $ .....` 这种垃圾，
证据层一旦有垃圾，"这个说法真的有人这么写"就不可信了。

抽取分三类，价值不同：
  script   听力录音原文（R: / W: 对白）—— 口语语域的最高价值来源
  passage  阅读文章正文 —— 学术书面语域
  其余（题目、选项、指令）一律丢弃

用法：
  python extract_ielts.py --pdf-dir .cache/corpus/raw/ielts --out .cache/corpus/ielts.jsonl
  python extract_ielts.py --report            # 只看每本抽到多少、质量抽样
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = SKILL_ROOT / ".cache" / "corpus" / "raw" / "ielts"
DEFAULT_OUT = SKILL_ROOT / ".cache" / "corpus" / "ielts.jsonl"

# ── 噪声行 ─────────────────────────────────────────────────────────────
PAGE_NO = re.compile(r"^\d{1,3}$")
RULE = re.compile(r"^[-–—_=·.\s]{12,}$")
HEADER = re.compile(
    r"^(?:tapescripts?|audioscripts?|practice test\s*\d+|"
    r"(?:listening|reading|writing|speaking)(?:\s+(?:passage|section|task|test))?\s*\d*|"
    r"section\s*\d|part\s*\d|test\s*\d+|contents|introduction|"
    r"answer key|answer sheet|recording script|track\s*\d+)$",
    re.I,
)
# 说话人图例：`R = Receptionist` / `W: Woman`
LEGEND = re.compile(r"^[A-Z][A-Za-z]?\s*=\s*.{2,40}$")
# 行尾题号标记：`Q1` `Q 12` `Qs 7 and 8` `Example` `Repeat`
QTAIL = re.compile(r"\s*\b(?:Q\s?\d{1,2}|Qs\s*\d{1,2}\s*(?:and|&)\s*\d{1,2}|"
                   r"Example|Repeat)\s*$", re.I)
QINLINE = re.compile(r"\b(?:Q\s?\d{1,2}|Qs\s*\d{1,2}\s*(?:and|&)\s*\d{1,2})\b")
# 说话人标签：`R:` `W:` `Newsreader:` `MAN:` `TUTOR:` `MRS SMITH:` `TC EMPLOYEE:`
# 真题册有两种排版：标签和台词同一行，或标签单独占一行、台词从下一行开始。
# 而且不同批次扫描/排版的字符大小写很乱（vIsITOR / vIs1TOR），所以标签词
# 只按「字母开头、含冒号、最多三个词」来认，不依赖大小写。
SPK_LABEL = r"[A-Za-z][A-Za-z0-9.'\-]{0,18}(?:\s[A-Za-z][A-Za-z0-9.'\-]{0,14}){0,2}"
SPEAKER_ONLY = re.compile(rf"^({SPK_LABEL}):\s*$")
SPEAKER_INLINE = re.compile(rf"^({SPK_LABEL}):\s+(\S.*)$")
SPEAKER = SPEAKER_INLINE        # 兼容旧调用

# 单独成行的题号/示例标记
NOISE_EXACT = re.compile(r"^(?:example|repeat|q\s?\d{1,2}|qs\s*[\d\s&,and]+)$", re.I)

# ── 垃圾句特征 ─────────────────────────────────────────────────────────
DOTS = re.compile(r"\.{2,}|…{2,}|_{4,}")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
URL = re.compile(r"https?://|www\.", re.I)
MOSTLY_CAPS = re.compile(r"^[A-Z0-9 ,.'\"()\-–—:;!?/&%$*+=]+$")

# 题型指令、答题卡、口语考场用语——都不是自然句子，整句丢弃
BAD_PHRASE = re.compile(
    r"(?:write your answers?\b|on your answer sheet|answer (?:key|sheet)s?\b|"
    r"in boxes?\s+\d|choose (?:the|one|two|three|four)\b|"
    r"NO MORE THAN|not more than \w+ (?:words|numbers)|"
    r"complete the (?:notes|table|form|sentences?|summary|flow)|"
    r"label the (?:diagram|map|plan)|"
    r"the examiner\b|INTERVIEWER|"
    r"which (?:section|paragraph) contains|"
    r"reading passage \d|listening (?:test|section) \d|"
    r"you should spend about \d+ minutes|"
    r"give reasons for your answer|"
    r"paragraph [A-Z] (?:has|is)\b|as an example\b|"
    r"write a (?:letter|report|essay)\b|begin your letter\b|"
    r"questions?\s*\d{1,2}\s*[-–]\s*\d{1,2}|"
    r"list of \w+|"
    r"^(?:skim|scan|look at the|read the)\b|"
    r"handles .{5,60} well\.)", re.I)
# 表格被拼成一段的典型特征：连续多个短标签 + 冒号
LABEL_SOUP = re.compile(r"(?:\b[\w' ]{2,28}:\s*){3,}")
# 字符白名单：英文正文常见字符。真题册的 PDF 里夹着字体映射错位的怪符号
# （`sta「ted` `country~.`），这类句子整条丢——留在库里只会让"命中即证据"失真。
ASCII_OK = re.compile(r"^[A-Za-z0-9 \t,.'\"()£%$&+\-–—;:!?/*=]+$")
# 单字母碎词（`w ill` `Uiey w ill`）：乱码页的典型症状
SOLO_LETTER = re.compile(r"\b[a-z]\b")
# 部分册子的文字层把词拦腰截断（`orga nising` `co llect ion`）。这类页面会把
# 大量正常短词也拆成碎片，所以用「短碎片占比」来判断整句不可信。
FRAG = re.compile(r"\b[a-z]{1,4}\b")
COMMON_SHORT = frozenset(
    "a i is it in on at to of or an as be by do go he if me my no so up us we am "
    "the and but for not you all any can had has her his how its may new now one "
    "out own say see she too two use was way who why will with this that they them "
    "then than there their have from been were what when your some more most only "
    "also into over such very well make like time just know take away back even "
    "much must over same tell does made many well were your about after again".split())
# 选项残片：`C share work with their friends.`
OPTION_FRAG = re.compile(r"^[A-H]\s+[a-z]")
# 题号开头：`22 The Dutch development…`
NUM_ITEM = re.compile(r"^\d{1,2}\s+[A-Z]")
# 列表/表格残渣：一句里出现多个「单字母 + 大写词」选项标记
LISTY = re.compile(r"(?:\b[A-H]\s+[A-Z][a-z]+\b.*){2,}")
# 句首粘连的全大写标题：`ADVICE SERVICE Thanks to the support…`
CAPS_TITLE = re.compile(r"^((?:[A-Z][A-Z'&.-]+ ){1,6})(?=[A-Z][a-z])")

# 整个页面是答案/评分表/目录时，跳过
NOISE_PAGE = re.compile(
    r"(?:answer key|band score|band descriptor|speaking test\b.{0,40}band|"
    r"assessment criteria|contents\b.{0,80}\.{3,})", re.I)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"'“'(]?[A-Z0-9])")
ABBREV = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|Prof|etc|e\.g|i\.e|vs|No)\.$", re.I)
TERMINAL = re.compile(r"[.!?][\"'”’)]?$")


def norm(s: str) -> str:
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2013", "-").replace("\u2014", " - ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def clean_line(raw: str) -> str | None:
    """单行清洗，返回 None 表示整行是噪声。"""
    s = raw.strip()
    if not s or len(s) < 2:
        return None
    if PAGE_NO.match(s) or RULE.match(s) or LEGEND.match(s) or NOISE_EXACT.match(s):
        return None
    if HEADER.match(s):
        return None
    s = re.sub(r"^[•·▪\-*]\s*", "", s)      # 项目符号
    s = QTAIL.sub("", s)                      # 尾部的 Q1 / Example
    s = QINLINE.sub("", s)                    # 句中残留的 Q12
    s = re.sub(r"\s{2,}", " ", s).strip()
    if len(s) < 2:
        return None
    return s


def merge_labels(lines: list[str]) -> list[str]:
    """把「标签单独一行」的排版并回台词：标签行 + 下一行内容 → 一行。"""
    out: list[str] = []
    pend = None
    for l in lines:
        if SPEAKER_ONLY.match(l):
            pend = (pend + " " + l) if pend else l
            continue
        if pend:
            out.append(f"{pend.strip()} {l}")
            pend = None
        else:
            out.append(l)
    if pend:
        out.append(pend.strip())
    return out


def is_script_page(text: str) -> bool:
    """说话人标签密度够高就按听力原文处理。"""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    if not lines:
        return False
    spk = sum(1 for l in lines if SPEAKER_ONLY.match(l) or SPEAKER_INLINE.match(l))
    return spk >= max(4, int(len(lines) * 0.08))


def join_paragraphs(lines: list[str], script_mode: bool) -> list[str]:
    """把 PDF 的硬换行拼回段落。

    script：遇到说话人标签就断段（每段 = 一轮发言）
    passage：遇到句末标点就断段
    """
    out: list[str] = []
    buf = ""

    def flush():
        nonlocal buf
        if buf.strip():
            out.append(buf.strip())
        buf = ""

    for s in lines:
        if script_mode and SPEAKER.match(s):
            flush()
            buf = s
            continue
        if not buf:
            buf = s
            continue
        prev_end = TERMINAL.search(buf) and not ABBREV.search(buf)
        if prev_end and not script_mode:
            flush()
            buf = s
        else:
            # 词被断行拆开（`cor ner`）时不要硬插空格
            if buf.endswith("-") and s[:1].islower():
                buf = buf[:-1] + s
            else:
                buf = buf + " " + s
    flush()
    return out


def good_sentence(s: str, lo: int, hi: int) -> bool:
    if not (lo <= len(s) <= hi):
        return False
    if DOTS.search(s) or CJK.search(s) or URL.search(s):
        return False
    if not ASCII_OK.match(s):                     # 字体映射错位的怪字符
        return False
    if len(SOLO_LETTER.findall(s)) >= 2:          # 乱码页词内断裂
        return False
    words = s.split()
    if len(words) < 4:
        return False
    if len(words) >= 8:
        frag = sum(1 for w in words
                   if len(w) <= 4 and w.lower().strip(".,;:!?\"'()") not in COMMON_SHORT
                   and not any(c.isdigit() for c in w))
        if frag / len(words) > 0.35:               # 词被切碎，不是可读句子
            return False
    # 表格/列表被拼成一整段：又长又没有任何停顿
    if len(s) > 110 and "," not in s and ";" not in s and len(words) > 18:
        return False
    if BAD_PHRASE.search(s) or OPTION_FRAG.match(s) or NUM_ITEM.match(s):
        return False
    # 一行里堆了两个以上选项标记，多半是题目/表格被拼成一段
    if len(LISTY.findall(s)) >= 2:
        return False
    if LABEL_SOUP.search(s):
        return False
    if MOSTLY_CAPS.match(s) and len(s) > 18:      # 指令行全大写，不是自然句
        return False
    if sum(c.isalpha() for c in s) < len(s) * 0.62:
        return False
    lower = sum(1 for c in s if c.islower())
    if lower < 8:                                  # 没有小写主体的不是句子
        return False
    if not re.search(r"[a-zA-Z]{3,} [a-zA-Z]{3,}", s):   # 至少两个实词
        return False
    return True


def strip_speaker(s: str) -> str:
    m = SPEAKER_INLINE.match(s)
    if m and len(m.group(2)) > 12:
        return m.group(2)
    return s


def extract_page(text: str, book: int, page: int, stats: dict) -> list[dict]:
    script_mode = is_script_page(text)
    if not script_mode and NOISE_PAGE.search(text):
        stats["noise_page"] = stats.get("noise_page", 0) + 1
        return []
    lines = []
    for raw in text.split("\n"):
        c = clean_line(raw)
        if c:
            lines.append(c)
    if script_mode:
        lines = merge_labels(lines)
    paras = join_paragraphs(lines, script_mode)
    rows = []
    for p in paras:
        body = strip_speaker(p) if script_mode else p
        if not script_mode:
            # 通知/广告类文章常把栏目标题粘在正文前：`ADVICE SERVICE Thanks to…`
            body = CAPS_TITLE.sub("", body)
        for s in SENT_SPLIT.split(body):
            s = norm(s)
            if script_mode:
                s = norm(strip_speaker(s))
            if not good_sentence(s, 18, 300):
                stats["drop"] = stats.get("drop", 0) + 1
                continue
            rows.append({
                "text": s,
                "reg": "spoken" if script_mode else "academic",
                "kind": "script" if script_mode else "passage",
                "book": book,
                "page": page,
            })
    return rows


def book_no(name: str) -> int | None:
    m = re.search(r"_(\d{1,2})_", name) or re.search(r"【(\d{1,2})】", name)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:真题集|剑雅真题)\s*(\d{1,2})", name)
    return int(m.group(1)) if m else None


def pdf_text(path: Path) -> str:
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fitz = None
    if fitz is not None:
        doc = fitz.open(path)
        out = [pg.get_text() for pg in doc]
        doc.close()
        return "\n<<<PAGE>>>\n".join(out)
    import logging
    logging.disable(logging.CRITICAL)
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    return "\n<<<PAGE>>>\n".join((pg.extract_text() or "") for pg in reader.pages)


def main() -> None:
    ap = argparse.ArgumentParser(description="抽取剑雅真题句子")
    ap.add_argument("--pdf-dir", default=str(DEFAULT_DIR))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--report", action="store_true", help="只统计不写文件")
    ap.add_argument("--sample", type=int, default=0, help="打印 N 条抽样")
    args = ap.parse_args()

    root = Path(args.pdf_dir)
    pdfs = sorted(root.glob("*.pdf"))
    if not pdfs:
        print(f"没找到 PDF：{root}", file=sys.stderr)
        sys.exit(2)

    all_rows: list[dict] = []
    seen: set[str] = set()
    print(f"抽取 {len(pdfs)} 个 PDF…\n")
    for p in pdfs:
        book = book_no(p.name) or 0
        stats = {"drop": 0}
        try:
            text = pdf_text(p)
        except Exception as e:
            print(f"  [跳过] {p.name}: {type(e).__name__}: {e}")
            continue
        pages = text.split("\n<<<PAGE>>>\n")
        rows: list[dict] = []
        for i, t in enumerate(pages):
            if len(t.strip()) < 40:
                continue
            rows.extend(extract_page(t, book, i + 1, stats))
        uniq = 0
        for r in rows:
            k = r["text"].lower()
            if k in seen:
                continue
            seen.add(k)
            r["src"] = f"ielts-c{book}" if book else "ielts"
            all_rows.append(r)
            uniq += 1
        sp = sum(1 for r in rows if r["kind"] == "script")
        print(f"  {p.name[:34]:34} 页{len(pages):4}  脚本{sp:5}  正文{len(rows)-sp:5}  去重后{uniq:5}")

    print(f"\n合计 {len(all_rows):,} 句"
          f"（script {sum(1 for r in all_rows if r['kind']=='script'):,} / "
          f"passage {sum(1 for r in all_rows if r['kind']=='passage'):,}）")

    if args.sample:
        import random
        random.seed(7)
        for kind in ("script", "passage"):
            pool = [r for r in all_rows if r["kind"] == kind]
            print(f"\n--- {kind} 抽样 ---")
            for r in random.sample(pool, min(args.sample, len(pool))):
                print(f"  [{r['src']} p{r['page']}] {r['text']}")

    if not args.report:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            for r in all_rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\n已写出 {out}  ({out.stat().st_size/1048576:.1f}MB)")


if __name__ == "__main__":
    main()
