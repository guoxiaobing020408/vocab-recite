#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为 spec 的目标词准备词义配图：优先复用本地图片库，其次词光 Word Atlas，
再次 Iconify 免费图标，都没有才留给 ImageGen 补。

图片来源（按成本从低到高，命中即停）：
1. 本地图片库 .cache/image-library/<词>.<扩展名> —— 生成/下载过一次就永久复用，不再联网、不再花钱；
2. 词光 Word Atlas（CC BY 4.0，7298 词插画，512px WebP）—— 零费用，首次下载后入库；
3. Iconify（免费开源图标，SVG）—— 零费用，按 --icon-map 指定或自动搜索，下载后入库；
4. 都未命中：记进 miss，交给 ImageGen 生成（外部补），生成后同样入库。

设计原则：一篇材料里用过的图一律进库，下一篇遇到同一个词直接命中，杜绝重复下载/重复生成。
授权提醒：Word Atlas 图片 CC BY 4.0，署名 "Word Atlas contributors"。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ATLAS_JSON = "https://raw.githubusercontent.com/designfuchen/word-atlas/main/data/word-atlas.json"
ATLAS_IMG = "https://raw.githubusercontent.com/designfuchen/word-atlas/main/public/atlas/img/{id}.webp"
ICONIFY_SEARCH = "https://api.iconify.design/search?query={q}&limit=8"
ICONIFY_JSON = "https://api.iconify.design/{prefix}.json?icons={name}"
UA = {"User-Agent": "Mozilla/5.0 (vocab-recite skill; personal use)"}
DEFAULT_CACHE = Path(__file__).resolve().parent.parent / ".cache"
DEFAULT_LIBRARY = DEFAULT_CACHE / "image-library"
DEFAULT_COLOR = "#1d3a5f"
IMG_EXT = (".webp", ".png", ".jpg", ".jpeg", ".svg", ".gif")


def http_bytes(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def load_index(cache_dir: Path) -> dict[str, str]:
    """返回 {词头小写: 媒体 id}。索引缺失才现下载。"""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / "word-atlas.json"
    if not cache.exists():
        print("下载 word-atlas 索引（约 8MB，仅首次）...", file=sys.stderr)
        cache.write_bytes(http_bytes(ATLAS_JSON, timeout=120))
    return {d["w"].lower(): d["id"] for d in json.loads(cache.read_text(encoding="utf-8"))}


def find_in_library(library: Path, word: str) -> Path | None:
    if not library.exists():
        return None
    for ext in IMG_EXT:
        p = library / f"{word}{ext}"
        if p.exists() and p.stat().st_size > 0:
            return p
    return None


def save_to_library(library: Path, word: str, src: Path) -> Path:
    """把图按词名复制进库（同词不同扩展名先清掉旧的，保证一图一词）。"""
    library.mkdir(parents=True, exist_ok=True)
    for ext in IMG_EXT:
        old = library / f"{word}{ext}"
        if old.exists():
            old.unlink()
    dst = library / f"{word}{src.suffix.lower()}"
    shutil.copy2(src, dst)
    return dst


def iconify_search(word: str) -> str | None:
    try:
        data = json.loads(http_bytes(ICONIFY_SEARCH.format(q=urllib.parse.quote(word)), 20))
    except Exception:  # noqa: BLE001
        return None
    icons = data.get("icons") or []
    for ic in icons:  # 优先图标名精确/单词级命中，避免 ort→token:ort 这类误配
        name = ic.split(":", 1)[-1]
        parts = name.split("-")
        if word == name or word in parts:
            return ic
    return icons[0] if icons else None


def iconify_svg(icon: str, color: str) -> str | None:
    prefix, name = icon.split(":", 1)
    try:
        data = json.loads(http_bytes(ICONIFY_JSON.format(prefix=prefix, name=urllib.parse.quote(name)), 25))
    except Exception:  # noqa: BLE001
        return None
    item = (data.get("icons") or {}).get(name)
    if not item:
        return None
    w = data.get("width", 24)
    h = data.get("height", 24)
    body = item["body"].replace("currentColor", color)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240" '
            f'viewBox="0 0 {w} {h}">{body}</svg>')


def main() -> int:
    parser = argparse.ArgumentParser(description="为 spec 目标词准备配图（本地库优先，其次 Word Atlas、Iconify）")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="成品目录（图片存 out/img/）")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="word-atlas 索引缓存目录")
    parser.add_argument("--library", type=Path, default=DEFAULT_LIBRARY, help="本地图片素材库（跨篇复用）")
    parser.add_argument("--alias", type=Path, default=None, help="借代映射 JSON：{目标词: 借代词}")
    parser.add_argument("--icon-map", type=Path, default=None, help="图标映射 JSON：{目标词: 'prefix:name'}")
    parser.add_argument("--color", default=DEFAULT_COLOR, help="Iconify 图标着色（十六进制）")
    parser.add_argument("--no-iconify", action="store_true", help="禁用 Iconify 图标补漏")
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    target = [t.lower() for t in spec.get("target") or []]
    images = dict(spec.get("images") or {})

    alias = {}
    if args.alias and args.alias.exists():
        alias = {k.lower(): v.lower() for k, v in json.loads(args.alias.read_text(encoding="utf-8")).items()}
    icon_map = {}
    if args.icon_map and args.icon_map.exists():
        icon_map = {k.lower(): v for k, v in json.loads(args.icon_map.read_text(encoding="utf-8")).items()}

    img_dir = args.out / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    library = args.library

    index: dict[str, str] | None = None
    by_source = {"existing": [], "library": [], "atlas": [], "iconify": [], "miss": []}

    def use(word: str, src: Path, source: str) -> None:
        dst = img_dir / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        images[word] = dst.name
        save_to_library(library, word, dst)
        by_source[source].append(word)

    for w in target:
        # 0. spec 里已经指定过、文件也在：直接复用并入库，不浪费已有图
        fname = images.get(w)
        if fname and (img_dir / fname).exists() and (img_dir / fname).stat().st_size > 0:
            save_to_library(library, w, img_dir / fname)
            by_source["existing"].append(w)
            continue

        # 1. 本地图片库
        lib = find_in_library(library, w)
        if lib:
            use(w, lib, "library")
            continue

        # 2. 词光 Word Atlas（含借代）
        if index is None:
            index = load_index(args.cache)
        wid = index.get(alias.get(w, w))
        if wid:
            try:
                raw = http_bytes(ATLAS_IMG.format(id=wid))
            except Exception:  # noqa: BLE001
                raw = b""
            if raw:
                tmp = library / f"{w}.webp"
                library.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(raw)
                use(w, tmp, "atlas")
                continue

        # 3. Iconify 免费图标
        if not args.no_iconify:
            icon = icon_map.get(w) or iconify_search(w)
            if icon:
                svg = iconify_svg(icon, args.color)
                if svg:
                    tmp = library / f"{w}.svg"
                    library.mkdir(parents=True, exist_ok=True)
                    tmp.write_text(svg, encoding="utf-8")
                    use(w, tmp, "iconify")
                    continue

        # 4. 都没有
        by_source["miss"].append(w)

    spec["images"] = images
    args.spec.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "ok": True,
        "total": len(target),
        "covered": len(target) - len(by_source["miss"]),
        "sources": {k: len(v) for k, v in by_source.items()},
        "miss": by_source["miss"],
        "library": str(library),
        "library_files": len(list(library.glob("*"))) if library.exists() else 0,
    }, ensure_ascii=False, indent=2))
    return 0 if not by_source["miss"] else 4


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
