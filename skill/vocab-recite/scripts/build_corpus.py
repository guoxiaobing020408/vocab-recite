#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地真实语料库：一次建好，之后每次生成都能秒级回答「这个说法真的有人这么写/说吗」。

为什么需要：搭配复核要求每个目标词都落到真实用法上，但过去只能逐词联网查词典。
词典的例句量很小（一个词三四条），一个自然但冷门的说法常常查不到，于是被误判成错。
把这些句子换成「本地可秒查的百万级真实语料」，既提速，也减少误杀。

语料只收**可公开分发/免费下载**的源，全部离线保存在 <skill>/.cache/corpus/。
商业出版物（如剑桥雅思真题册）不在自动下载范围内——版权作品请自行合法获取后
用 `add-pdfs` 指向自己的文件目录，索引只留在本机，不会进入任何推送。

用法：
  build_corpus.py build --sources tatoeba,simplewiki       # 一次性建库（可只选一个）
  build_corpus.py add-pdfs "D:/books/ielts" --tag ielts     # 把自己的合法 PDF 加进索引
  build_corpus.py stats                                     # 库里有多少句、各来源多少
"""

from __future__ import annotations

import argparse
import bz2
import gzip
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = SKILL_ROOT / ".cache" / "corpus"
RAW_DIR = CORPUS_DIR / "raw"
DB_PATH = CORPUS_DIR / "corpus.sqlite"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122 Safari/537.36")

# 只收这些公开源。每条都写明许可，交付时可以如实交代语料从哪来。
SOURCES = {
    "tatoeba": {
        "url": "https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences.tsv.bz2",
        "file": "eng_sentences.tsv.bz2",
        "register": "spoken",
        "license": "CC-BY 2.0 FR (Tatoeba)",
        "note": "190 万条日常句，母语者/学习者贡献，register=spoken",
    },
    "simplewiki": {
        "url": "https://dumps.wikimedia.org/simplewiki/latest/"
               "simplewiki-latest-pages-articles.xml.bz2",
        "file": "simplewiki-latest-pages-articles.xml.bz2",
        "register": "written",
        "license": "CC BY-SA 4.0 (Wikipedia)",
        "note": "简明英语维基，register=written，偏说明文",
    },
}

# 句子清洗：只要纯英文，丢掉带网址、表格残渣、非拉丁字符的行。
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
URL = re.compile(r"https?://|www\.", re.I)
LATIN_OK = re.compile(r"^[A-Za-z0-9 ,.'\"“”\-–—;:!?()/%$&+*=…]+$")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"“'A-Z0-9])")
WIKI_TAG = re.compile(r"<[^>]+>")
WIKI_REF = re.compile(r"<ref[^>]*>.*?</ref>|<ref[^/]*/>", re.S | re.I)
WIKI_COMMENT = re.compile(r"<!--.*?-->", re.S)


def norm(text: str) -> str:
    """压平空白、统一引号，避免同一句因排版差异被当成两条。"""
    t = text.replace("\u2019", "'").replace("\u2018", "'")
    t = t.replace("\u201c", '"').replace("\u201d", '"')
    t = re.sub(r"\s+", " ", t).strip()
    return t


def keep(sent: str, lo: int, hi: int) -> bool:
    """一条句子能不能进库：长度、词数、字符集三道筛。"""
    if not (lo <= len(sent) <= hi):
        return False
    if CJK.search(sent) or URL.search(sent):
        return False
    if not LATIN_OK.match(sent):
        return False
    if sent.count(" ") + 1 < 4:          # 少于 4 个词的片段没有校验价值
        return False
    if sum(c.isalpha() for c in sent) < len(sent) * 0.6:
        return False
    return True


def open_db(fresh: bool = False) -> sqlite3.Connection:
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    if fresh and DB_PATH.exists():
        DB_PATH.unlink()
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=OFF")
    # 精确分词，不做词干化。为什么不 word-stemming：porter 会把 absolute/absolutely、
    # propose/proposal 归成同一个词，查 `absolute faith` 会混进 `had absolutely` 这种
    # 假命中——证据层一旦有假阳性，"有人这么写"就不可信了。屈折形式改由查询端用
    # 前缀回退处理（propos* a plan），召回和准确度都能保住。
    con.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS sent USING fts5("
        "text, reg UNINDEXED, src UNINDEXED, "
        "tokenize=\"unicode61 remove_diacritics 2\")"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS meta("
        "key TEXT PRIMARY KEY, val TEXT)"
    )
    # 词表：把 FTS5 的 vocabulary 物化成普通表，查「propos* 有哪些屈折形式」
    # 才能走主键范围扫描（毫秒级）。直接对 fts5vocab 做 LIKE 是全表扫，三秒起。
    con.execute(
        "CREATE TABLE IF NOT EXISTS term("
        "term TEXT PRIMARY KEY, doc INTEGER)"
    )
    return con


def sync_terms(con: sqlite3.Connection) -> int:
    """重建词表（每次批量入库后跑一次）。"""
    con.execute("DROP TABLE IF EXISTS temp.vocab")
    # 三参数形式：库名、FTS 表名、类型（row 给词频）
    con.execute("CREATE VIRTUAL TABLE temp.vocab USING fts5vocab(main, sent, 'row')")
    con.execute("DELETE FROM term")
    con.execute("INSERT INTO term(term, doc) SELECT term, doc FROM temp.vocab")
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM term").fetchone()[0]
    print(f"  [词表] {n:,} 个词形")
    return n


def download(name: str, max_bytes: int = 0) -> Path:
    cfg = SOURCES[name]
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dest = RAW_DIR / cfg["file"]
    if dest.exists() and dest.stat().st_size > 1024:
        print(f"  [跳过下载] {dest.name} 已存在 "
              f"({dest.stat().st_size / 1048576:.1f}MB)")
        return dest
    print(f"  [下载] {cfg['url']}" + (f"（只取前 {max_bytes / 1048576:.0f}MB）"
                                       if max_bytes else ""))
    headers = {"User-Agent": UA}
    if max_bytes:
        headers["Range"] = f"bytes=0-{max_bytes - 1}"
    req = urllib.request.Request(cfg["url"], headers=headers)
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if max_bytes and done >= max_bytes:
                break
            if total and done % (8 << 20) < (1 << 20):
                pct = done * 100 // total
                print(f"    {pct:3d}%  {done / 1048576:.0f}/{total / 1048576:.0f}MB",
                      flush=True)
    print(f"  [完成] {dest.name} {dest.stat().st_size / 1048576:.1f}MB "
          f"{time.time() - t0:.0f}s")
    return dest


def iter_tatoeba(path: Path):
    """TSV: id \\t lang \\t text。"""
    with bz2.open(path, "rt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3:
                yield parts[2]


def iter_simplewiki(path: Path):
    """不引入 XML 解析器，直接从 <text> 里抽纯文字——dump 结构非常稳定。"""
    with bz2.open(path, "rt", encoding="utf-8", errors="ignore") as f:
        buf = ""
        for chunk in iter(lambda: f.read(1 << 20), ""):
            buf += chunk
            while True:
                lo = buf.find("<text")
                if lo < 0:
                    buf = buf[-200:]
                    break
                start = buf.find(">", lo)
                end = buf.find("</text>", start)
                if end < 0:
                    buf = buf[lo:]
                    break
                body = buf[lo:end]
                buf = buf[end + 7:]
                body = body[body.find(">") + 1:]
                body = WIKI_COMMENT.sub(" ", body)
                body = WIKI_REF.sub(" ", body)
                # 丢掉模板、表格、标题标记，只留散文
                body = re.sub(r"\{\{[^{}]*\}\}", " ", body)
                body = re.sub(r"\{\|[^|]*\|\}", " ", body)
                body = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", body)
                body = re.sub(r"'{2,}", "", body)
                body = re.sub(r"^=+.*?=+$", " ", body, flags=re.M)
                body = WIKI_TAG.sub(" ", body)
                body = re.sub(r"^\s*\*.*$", " ", body, flags=re.M)
                yield body


def insert_stream(con: sqlite3.Connection, pairs, tag: str,
                  lo: int, hi: int, cap: int | None,
                  seen: set) -> int:
    batch, added, scanned = [], 0, 0
    t0 = time.time()
    try:
        for raw in pairs:
            scanned += 1
            for s in SENT_SPLIT.split(raw):
                s = norm(s)
                if not keep(s, lo, hi):
                    continue
                h = hashlib.blake2b(s.lower().encode(), digest_size=8).digest()
                if h in seen:
                    continue
                seen.add(h)
                batch.append((s, SOURCES[tag]["register"], tag))
                added += 1
            if len(batch) >= 5000:
                con.executemany("INSERT INTO sent(text,reg,src) VALUES(?,?,?)", batch)
                batch.clear()
                con.commit()
                if added % 200000 < 5000:
                    print(f"    {added:>8,} 句  ({time.time() - t0:.0f}s)", flush=True)
            if cap and added >= cap:
                break
    except (EOFError, OSError) as e:
        # 只下了前段（bz2 按块压缩，截断后前段仍可解压），读到断点就此打住
        print(f"  [提示] 压缩流提前结束（{type(e).__name__}），已入 {added:,} 句")
    if batch:
        con.executemany("INSERT INTO sent(text,reg,src) VALUES(?,?,?)", batch)
        con.commit()
    print(f"  [入库] {tag}: {added:,} 句（扫描 {scanned:,} 行，{time.time() - t0:.0f}s）")
    return added


def build(sources: list[str], caps: dict, fresh: bool,
          max_mb: dict | None = None) -> None:
    max_mb = max_mb or {}
    con = open_db(fresh=fresh)
    if fresh:
        seen: set = set()
    else:
        # 重建时沿用已有句子的指纹，避免重复入库
        print("  [去重] 读取已有句子指纹…")
        seen = {hashlib.blake2b(t.lower().encode(), digest_size=8).digest()
                for (t,) in con.execute("SELECT text FROM sent")}
        print(f"  [去重] 已有 {len(seen):,} 条")
    total = 0
    for name in sources:
        if name not in SOURCES:
            print(f"  [跳过] 未知源 {name}", file=sys.stderr)
            continue
        print(f"\n=== {name}  ({SOURCES[name]['license']}) ===")
        path = download(name, int(max_mb.get(name, 0) * 1048576))
        if name == "tatoeba":
            pairs = iter_tatoeba(path)
            total += insert_stream(con, pairs, name, 20, 200, caps.get(name), seen)
        else:
            pairs = iter_simplewiki(path)
            total += insert_stream(con, pairs, name, 40, 240, caps.get(name), seen)
    con.execute("INSERT OR REPLACE INTO meta VALUES('built_at', ?)",
                (time.strftime("%Y-%m-%d %H:%M:%S"),))
    con.execute("INSERT OR REPLACE INTO meta VALUES('licenses', ?)",
                (json.dumps({k: SOURCES[k]["license"] for k in sources}),))
    con.commit()
    con.execute("INSERT INTO sent(sent) VALUES('optimize')")
    con.commit()
    print(f"\n本次入库 {total:,} 句；库文件 {DB_PATH.stat().st_size / 1048576:.0f}MB")
    stats(con)
    con.close()


def _pdf_text(path: Path) -> str:
    """抽 PDF 文字：优先 PyMuPDF，没装则退回 pypdf。扫描件（无文字层）会返回空。"""
    try:
        import fitz  # PyMuPDF，版面还原更好
        doc = fitz.open(path)
        text = "\n".join(page.get_text() for page in doc)
        doc.close()
        return text
    except ImportError:
        pass
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def add_pdfs(folder: str, tag: str, register: str) -> None:
    """索引自己合法持有的 PDF（如自购的雅思真题册）。只留本机，不进推送。"""
    root = Path(folder)
    if not root.exists():
        print(f"目录不存在：{root}", file=sys.stderr)
        sys.exit(2)
    con = open_db()
    seen = {hashlib.blake2b(t.lower().encode(), digest_size=8).digest()
            for (t,) in con.execute("SELECT text FROM sent")}
    pdfs = sorted(root.rglob("*.pdf"))
    print(f"发现 {len(pdfs)} 个 PDF，开始抽取…")
    total = 0
    empty = []
    for p in pdfs:
        try:
            text = _pdf_text(p)
        except Exception as e:
            print(f"  [跳过] {p.name}: {type(e).__name__}")
            continue
        if len(text.strip()) < 200:
            empty.append(p.name)      # 扫描件没有文字层，必须先 OCR
            continue
        batch = []
        n = 0
        for s in SENT_SPLIT.split(norm(text)):
            s = norm(s)
            if not keep(s, 20, 240):
                continue
            h = hashlib.blake2b(s.lower().encode(), digest_size=8).digest()
            if h in seen:
                continue
            seen.add(h)
            batch.append((s, register, tag))
            n += 1
        if batch:
            con.executemany("INSERT INTO sent(text,reg,src) VALUES(?,?,?)", batch)
            con.commit()
            total += n
            print(f"  {p.name}: +{n} 句")
    if empty:
        print(f"\n[注意] {len(empty)} 个文件几乎没有文字层（多为扫描件），需先 OCR：")
        for n in empty[:8]:
            print("   -", n)
        if len(empty) > 8:
            print(f"   … 另有 {len(empty) - 8} 个")
    con.execute("INSERT INTO sent(sent) VALUES('optimize')")
    con.commit()
    print(f"\n合计新增 {total:,} 句（来源标记 {tag}）")
    stats(con)
    con.close()


def add_jsonl(path: str) -> None:
    """把 extract_ielts.py 之类的抽取结果（JSONL: text/reg/src）灌进索引。"""
    src_path = Path(path)
    if not src_path.exists():
        print(f"文件不存在：{src_path}", file=sys.stderr)
        sys.exit(2)
    con = open_db()
    print("  [去重] 读已有指纹…")
    seen = {hashlib.blake2b(t.lower().encode(), digest_size=8).digest()
            for (t,) in con.execute("SELECT text FROM sent")}
    print(f"  [去重] 已有 {len(seen):,} 条")
    batch, added, skipped = [], 0, 0
    with open(src_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            t = norm(r.get("text", ""))
            if not keep(t, 18, 300):
                skipped += 1
                continue
            h = hashlib.blake2b(t.lower().encode(), digest_size=8).digest()
            if h in seen:
                skipped += 1
                continue
            seen.add(h)
            batch.append((t, r.get("reg", "exam"), r.get("src", "local-jsonl")))
            added += 1
            if len(batch) >= 5000:
                con.executemany("INSERT INTO sent(text,reg,src) VALUES(?,?,?)", batch)
                batch.clear()
                con.commit()
    if batch:
        con.executemany("INSERT INTO sent(text,reg,src) VALUES(?,?,?)", batch)
        con.commit()
    con.execute("INSERT INTO sent(sent) VALUES('optimize')")
    con.commit()
    sync_terms(con)
    print(f"\n新增 {added:,} 句（跳过 {skipped:,}）")
    stats(con)
    con.close()


def stats(con: sqlite3.Connection | None = None) -> None:
    own = con is None
    if own:
        if not DB_PATH.exists():
            print("还没有建库，先跑 build")
            return
        con = open_db()
    print("\n=== 语料库现状 ===")
    rows = con.execute(
        "SELECT src, reg, COUNT(*) FROM sent GROUP BY src, reg ORDER BY 3 DESC"
    ).fetchall()
    total = 0
    for src, reg, n in rows:
        total += n
        print(f"  {src:12s} {reg:8s} {n:>10,} 句")
    print(f"  {'合计':12s} {'':8s} {total:>10,} 句")
    print(f"  库文件：{DB_PATH}  ({DB_PATH.stat().st_size / 1048576:.0f}MB)")
    for k, v in con.execute("SELECT key, val FROM meta"):
        print(f"  {k}: {v}")
    if own:
        con.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="建本地真实语料库（离线秒查）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="下载并建库")
    b.add_argument("--sources", default="tatoeba,simplewiki",
                   help="逗号分隔：tatoeba,simplewiki（默认两个都建）")
    b.add_argument("--cap-tatoeba", type=int, default=0, help="最多入库句数，0=不封顶")
    b.add_argument("--cap-simplewiki", type=int, default=1500000)
    b.add_argument("--mb-simplewiki", type=int, default=120,
                   help="simplewiki 只下前 N MB（默认 120，网络慢时够用）")
    b.add_argument("--mb-tatoeba", type=int, default=0, help="0=整包")
    b.add_argument("--keep", action="store_true", help="保留原有句子，追加建库")

    a = sub.add_parser("add-pdfs", help="索引自己合法持有的 PDF 目录")
    a.add_argument("folder")
    a.add_argument("--tag", default="local-pdf", help="来源标记，如 ielts")
    a.add_argument("--register", default="exam",
                   choices=["exam", "spoken", "written", "academic"])

    sub.add_parser("stats", help="看库里有什么")

    j = sub.add_parser("add-jsonl", help="把抽取好的 JSONL 灌进索引")
    j.add_argument("path")

    sub.add_parser("sync-terms", help="重建词表（改过索引后跑）")

    args = ap.parse_args()

    if args.cmd == "build":
        names = [s.strip() for s in args.sources.split(",") if s.strip()]
        caps = {"tatoeba": args.cap_tatoeba or None,
                "simplewiki": args.cap_simplewiki or None}
        max_mb = {"simplewiki": args.mb_simplewiki, "tatoeba": args.mb_tatoeba}
        build(names, caps, fresh=not args.keep, max_mb=max_mb)
    elif args.cmd == "add-pdfs":
        add_pdfs(args.folder, args.tag, args.register)
    elif args.cmd == "add-jsonl":
        add_jsonl(args.path)
    elif args.cmd == "sync-terms":
        con = open_db()
        sync_terms(con)
        con.close()
    else:
        stats()


if __name__ == "__main__":
    main()
