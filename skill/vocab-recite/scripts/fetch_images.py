#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 spec 的目标词从「词光 Word Atlas」开源词库下载现成插画，写回 spec.images。

数据来源：https://github.com/designfuchen/word-atlas
授权：CC BY 4.0（可自由使用、修改、商用，署名 "Word Atlas contributors"）

流程：
1. 首次从 raw.githubusercontent.com 下载 word-atlas.json（约 8MB）到 .cache/ 作索引；
2. 对 spec.target 里每个词，若词库命中，下载 512px WebP 插画到 <out>/img/<id>.webp；
3. 把命中的映射写回 spec.json 的 images 字段（键=词干，值=文件名），供 pack_player.py 内嵌。

未命中的词打印出来，由人工另配公版图或保持文字释义。
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ATLAS_JSON = "https://raw.githubusercontent.com/designfuchen/word-atlas/main/data/word-atlas.json"
IMG_BASE = "https://raw.githubusercontent.com/designfuchen/word-atlas/main/public/atlas/img/{id}.webp"
UA = {"User-Agent": "Mozilla/5.0 (vocab-recite skill; personal use)"}
DEFAULT_CACHE = Path(__file__).resolve().parent.parent / ".cache"


def http_bytes(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def load_index(cache_dir: Path) -> dict[str, str]:
    """返回 {词头小写: 媒体 id}。索引缺失就现下载并缓存。"""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / "word-atlas.json"
    if not cache.exists():
        print("下载 word-atlas 索引（约 8MB，仅首次）...", file=sys.stderr)
        cache.write_bytes(http_bytes(ATLAS_JSON, timeout=120))
    data = json.loads(cache.read_text(encoding="utf-8"))
    return {d["w"].lower(): d["id"] for d in data}


def main() -> int:
    parser = argparse.ArgumentParser(description="从 Word Atlas 词库下载目标词插画")
    parser.add_argument("spec", type=Path, help="spec.json 路径")
    parser.add_argument("--out", type=Path, required=True, help="成品目录（图片存 out/img/）")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="word-atlas.json 索引缓存目录")
    parser.add_argument("--alias", type=Path, default=None, help="借代映射 JSON：{目标词: 借代词}，目标词缺图时用近义词插画替代")
    parser.add_argument("--force", action="store_true", help="已存在的图也重新下载")
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    target = [t.lower() for t in spec.get("target") or []]
    index = load_index(args.cache)

    alias = {}
    if args.alias and args.alias.exists():
        alias = {k.lower(): v.lower() for k, v in json.loads(args.alias.read_text(encoding="utf-8")).items()}

    img_dir = args.out / "img"
    img_dir.mkdir(parents=True, exist_ok=True)

    images = dict(spec.get("images") or {})
    hit, miss, failed = [], [], []
    for w in target:
        lookup = alias.get(w, w)
        wid = index.get(lookup)
        if not wid:
            miss.append(w)
            continue
        fname = f"{wid}.webp"
        dst = img_dir / fname
        if not dst.exists() or args.force:
            try:
                dst.write_bytes(http_bytes(IMG_BASE.format(id=wid)))
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{w}:{exc}")
                continue
        images[w] = fname
        hit.append(w)

    spec["images"] = images
    args.spec.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "ok": True,
        "hit": hit,
        "miss": miss,
        "failed": failed,
        "images": len(images),
    }, ensure_ascii=False, indent=2))
    return 0 if not failed else 3


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
