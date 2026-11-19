#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本地语料索引压成分卷，供推送到 GitHub 后在其他机器上还原。

为什么分卷：GitHub 普通仓库拒绝单文件 >100MB，而索引整包压完仍有 ~110MB。
分成 90MB 一卷既绕开限制，也让断点续传更可控。

用法：
  pack_corpus.py pack                     # 压缩 + 分卷，产物在 .cache/corpus/dist/
  pack_corpus.py pack --part-mb 80
  pack_corpus.py unpack <dist目录|首个分卷> [--out corpus.sqlite]
  pack_corpus.py info
"""

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import sys
import time
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = SKILL_ROOT / ".cache" / "corpus"
DB_PATH = CORPUS_DIR / "corpus.sqlite"
DIST = CORPUS_DIR / "dist"
MANIFEST = "manifest.json"


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pack(part_mb: int) -> None:
    if not DB_PATH.exists():
        print(f"没有索引：{DB_PATH}", file=sys.stderr)
        sys.exit(2)
    DIST.mkdir(parents=True, exist_ok=True)
    for old in DIST.glob("corpus.sqlite.xz.part*"):
        old.unlink()

    raw = DB_PATH.stat().st_size
    print(f"源索引 {raw / 1048576:.0f}MB，lzma 压缩中（约 10 分钟，请勿中断）…")
    t0 = time.time()
    packed = DIST / "corpus.sqlite.xz"
    comp = lzma.LZMACompressor(preset=6)
    written = 0
    with open(DB_PATH, "rb") as src, open(packed, "wb") as dst:
        while True:
            chunk = src.read(1 << 22)
            if not chunk:
                break
            out = comp.compress(chunk)
            if out:
                dst.write(out)
                written += len(out)
        dst.write(comp.flush())
    size = packed.stat().st_size
    print(f"压缩完成 {size / 1048576:.0f}MB，用时 {time.time() - t0:.0f}s")

    # 分卷
    limit = part_mb * 1048576
    parts = []
    with open(packed, "rb") as f:
        i = 1
        while True:
            b = f.read(limit)
            if not b:
                break
            p = DIST / f"corpus.sqlite.xz.part{i:02d}"
            p.write_bytes(b)
            parts.append({"name": p.name, "size": len(b), "sha256": sha256_file(p)})
            print(f"  {p.name}  {len(b) / 1048576:.1f}MB")
            i += 1
    # 保留 xz 中间件：分卷大小可能事后要调（GitHub 的 base64 上传会放大约 33%，
    # 90MB 一卷会超 blob API 上限），留着就能重切而不用再花十分钟压一遍。
    print(f"  中间件保留在 {packed.name}，重切分卷时可复用")

    man = {
        "format": "lzma-xz+split",
        "source": DB_PATH.name,
        "raw_bytes": raw,
        "packed_bytes": size,
        "part_mb": part_mb,
        "parts": parts,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "restore": "python pack_corpus.py unpack .cache/corpus/dist",
    }
    (DIST / MANIFEST).write_text(json.dumps(man, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    print(f"\n完成：{len(parts)} 卷，合计 {size / 1048576:.0f}MB → {DIST}")


def unpack(src: str, out: str | None) -> None:
    base = Path(src)
    if base.is_file():
        base = base.parent
    man_path = base / MANIFEST
    if not man_path.exists():
        print(f"找不到清单：{man_path}", file=sys.stderr)
        sys.exit(2)
    man = json.loads(man_path.read_text(encoding="utf-8"))
    dest = Path(out) if out else DB_PATH
    dest.parent.mkdir(parents=True, exist_ok=True)

    dec = lzma.LZMADecompressor()
    total = 0
    with open(dest, "wb") as f:
        for i, part in enumerate(man["parts"], 1):
            p = base / part["name"]
            if not p.exists():
                print(f"缺分卷：{p}", file=sys.stderr)
                sys.exit(3)
            if sha256_file(p) != part["sha256"]:
                print(f"分卷校验失败：{p.name}", file=sys.stderr)
                sys.exit(4)
            data = p.read_bytes()
            f.write(dec.decompress(data))
            total += len(data)
            print(f"  [{i}/{len(man['parts'])}] {p.name} ok")
    print(f"还原完成：{dest}  ({dest.stat().st_size / 1048576:.0f}MB)")
    if dest.stat().st_size != man["raw_bytes"]:
        print(f"[警告] 大小与清单不符（{dest.stat().st_size} vs {man['raw_bytes']}）",
              file=sys.stderr)


def info() -> None:
    if not DB_PATH.exists():
        print("没有索引")
        return
    print(f"索引：{DB_PATH}  {DB_PATH.stat().st_size / 1048576:.0f}MB")
    man_path = DIST / MANIFEST
    if man_path.exists():
        man = json.loads(man_path.read_text(encoding="utf-8"))
        print(f"分卷包：{len(man['parts'])} 卷，"
              f"{man['packed_bytes'] / 1048576:.0f}MB，创建于 {man['created']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="语料索引打包/还原")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pk = sub.add_parser("pack")
    pk.add_argument("--part-mb", type=int, default=90)
    up = sub.add_parser("unpack")
    up.add_argument("src", nargs="?", default=str(DIST))
    up.add_argument("--out")
    sub.add_parser("info")
    args = ap.parse_args()

    if args.cmd == "pack":
        pack(args.part_mb)
    elif args.cmd == "unpack":
        unpack(args.src, args.out)
    else:
        info()


if __name__ == "__main__":
    main()
