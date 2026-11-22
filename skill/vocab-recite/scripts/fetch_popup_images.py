#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为全篇词条准备词光弹卡缩略图（用户 2026-11-22 要求：页内任何词，词光有插画就弹卡带图）。

与 fetch_images.py 的区别：那个只管目标词、要求人工核验语义；本篇第 3.4 步把范围扩到
**页内出现的每一个词**——词光 Word Atlas 有插画的都下载缩略，没有的不硬配。

流程：
1. 收集 spec.words 全部词头，用 lemmas() 还原基词（与弹卡 JS 同一套规则）；
2. 基词在词光索引（.cache/word-atlas.json，7298 词）里有 id 才取图；
3. 来源优先级：本地图片库（跨篇复用，零联网）→ 词光原图下载 → PIL 缩到 240px webp；
4. 结果写进 spec.images（键为基词）——pack_player 的现有机制会自动经 lemmas
   挂到每个变形词条的 img 字段，前端弹卡原样渲染，无需改前端；
5. 红线：人工核验过的图（spec.images 已有键）绝不覆盖；核验台账判 drop 的词
   （及其基词）绝不配图——那张图当初就是因为语义不符被用户拿掉的。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_images as fi
from add_derivatives import lemmas

THUMB_MAX = 240  # 弹卡显示宽度约 80-96px，240px 视网膜屏足够
THUMB_QUALITY = 72


def shrink_to_webp(raw: bytes, dst: Path) -> bool:
    """词光原图 512px → 缩到 240px webp，弹卡用小图能把体积压掉九成。"""
    from PIL import Image
    import io
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img.thumbnail((THUMB_MAX, THUMB_MAX), Image.LANCZOS)
    img.save(dst, "WEBP", quality=THUMB_QUALITY)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="为全篇词条准备词光弹卡缩略图")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="成品目录（缩略图存 out/img/）")
    parser.add_argument("--cache", type=Path, default=fi.DEFAULT_CACHE)
    parser.add_argument("--library", type=Path, default=fi.DEFAULT_LIBRARY)
    parser.add_argument("--concurrency", type=int, default=16)
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    images: dict[str, str] = dict(spec.get("images") or {})
    img_dir = args.out / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    library = args.library

    # 核验台账的 drop 红线：目标词本身或其基词被判语义不符，一律不配
    dropped: set[str] = set()
    ledger = img_dir / "image-check.json"
    if ledger.exists():
        try:
            entries = json.loads(ledger.read_text(encoding="utf-8")).get("entries") or {}
            dropped = {w.lower() for w, v in entries.items() if (v or {}).get("verdict") == "drop"}
        except (json.JSONDecodeError, OSError):
            dropped = set()

    index = fi.load_index(args.cache)  # {词头: 媒体 id}，缓存缺失会现下载

    covered = {k.lower() for k in images} | dropped
    entries = [item["w"] for item in spec.get("words", [])]
    plans: dict[str, str] = {}   # 基词 -> 要图的词头（entry 里第一个能还原到它的形式）
    skipped_covered = 0
    for w in entries:
        w = w.lower()
        chain = lemmas(w)
        if any(c in covered for c in chain):
            skipped_covered += 1  # 人工图已覆盖 / 判过 drop，不动
            continue
        base = next((c for c in chain if c in index), None)
        if base and base not in plans:
            plans[base] = w

    # 已在成品目录里的直接复用，避免重复下载
    todo: list[str] = []
    reused_local = 0
    for base in plans:
        fname = f"{base}.webp"
        existing = img_dir / fname
        if existing.exists() and existing.stat().st_size > 0:
            images[base] = fname
            reused_local += 1
            continue
        if find_in := fi.find_in_library(library, base):
            shutil.copy2(find_in, existing)
            images[base] = fname
            reused_local += 1
            continue
        todo.append(base)

    # 下载并行，写盘回主线程串行（与 fetch_images 同一约定：安全删除 shim 有文件锁）
    def grab(base: str):
        raw = b""
        try:
            raw = fi.http_bytes(fi.ATLAS_IMG.format(id=index[base]), timeout=40)
        except Exception:  # noqa: BLE001
            pass
        return base, raw

    fetched, failed = 0, []
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        for base, raw in pool.map(grab, todo):
            if not raw:
                failed.append(base)
                continue
            try:
                shrink_to_webp(raw, library / f"{base}.webp")
            except Exception:  # noqa: BLE001
                library.mkdir(parents=True, exist_ok=True)
                (library / f"{base}.webp").write_bytes(raw)  # 缩图失败存原图
            shutil.copy2(library / f"{base}.webp", img_dir / f"{base}.webp")
            images[base] = f"{base}.webp"
            fetched += 1

    spec["images"] = {k: images[k] for k in sorted(images)}
    args.spec.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    (img_dir / fi.MANIFEST_NAME).write_text(
        json.dumps(spec["images"], ensure_ascii=False, indent=2), encoding="utf-8")

    attachable = sum(
        1 for w in entries
        if any(c in images for c in lemmas(w.lower()))
    )
    print(json.dumps({
        "ok": True,
        "词条总数": len(entries),
        "弹卡带图词条": attachable,
        "词光命中基词": len(plans),
        "本轮下载": fetched,
        "本地复用": reused_local,
        "人工图已覆盖跳过": skipped_covered,
        "下载失败": failed,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
