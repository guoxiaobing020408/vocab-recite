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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ATLAS_JSON = "https://raw.githubusercontent.com/designfuchen/word-atlas/main/data/word-atlas.json"
ATLAS_IMG = "https://raw.githubusercontent.com/designfuchen/word-atlas/main/public/atlas/img/{id}.webp"
ICONIFY_SEARCH = "https://api.iconify.design/search?query={q}&limit=8"
# 免费可商用的彩色图集：openmoji(CC BY-SA 4.0)、fluent-emoji-flat(MIT)、twemoji(CC-BY 4.0)、noto(Apache/OFL)
# 自带 fill 颜色，不会被 currentColor 染成单色，视觉上比线稿更接近插画
EMOJI_SETS = ("openmoji", "fluent-emoji-flat", "twemoji", "noto")
ICONIFY_SEARCH_EMOJI = ("https://api.iconify.design/search?query={q}&limit=8&prefixes="
                        + ",".join(EMOJI_SETS))
ICONIFY_JSON = "https://api.iconify.design/{prefix}.json?icons={name}"
UA = {"User-Agent": "Mozilla/5.0 (vocab-recite skill; personal use)"}
DEFAULT_CACHE = Path(__file__).resolve().parent.parent / ".cache"
DEFAULT_LIBRARY = DEFAULT_CACHE / "image-library"
DEFAULT_COLOR = "#1d3a5f"
IMG_EXT = (".webp", ".png", ".jpg", ".jpeg", ".svg", ".gif")
MANIFEST_NAME = "manifest.json"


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
    """把图按词名收进库。已在库且大小一致就直接跳过。

    这个环境的删除走回收站（safe-delete shim），每次 unlink 约 1 秒；
    反复「删旧再复制」会把几十个词的入库拖成几十秒，所以能跳就跳。"""
    ext = src.suffix.lower()
    dst = library / f"{word}{ext}"
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        return dst
    library.mkdir(parents=True, exist_ok=True)
    for other in IMG_EXT:  # 同词只保留一个扩展名
        if other == ext:
            continue
        old = library / f"{word}{other}"
        if old.exists():
            old.unlink()
    if src.resolve() != dst.resolve():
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


def emoji_search(word: str) -> str | None:
    """在免费彩色 emoji 集里找一张：“中间/中级”这类词 emoji 也没有，找不到就不猜。

    词光的插画是照它自己的例句画的，跟本篇句子不一定对得上（2026-11-20 用户指出）；
    扩大来源比改图划算——这些集合同样免费用、可商用，且是彩色。
    只在名字与词完全一致（或连字符换空格后一致）时采用，避免拿近似词冒充。
    """
    try:
        data = json.loads(http_bytes(ICONIFY_SEARCH_EMOJI.format(q=urllib.parse.quote(word)), 20))
    except Exception:  # noqa: BLE001
        return None
    for full in data.get("icons") or []:
        _, _, name = full.partition(":")
        if name == word or name.replace("-", " ") == word:
            return full
    return None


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

    # 核验台账里判了 drop 的词不再配图：否则每跑一次 fetch 都会把不合适的那张挂回来
    dropped: set[str] = set()
    ledger_path = img_dir / "image-check.json"
    if ledger_path.exists():
        try:
            entries = json.loads(ledger_path.read_text(encoding="utf-8")).get("entries") or {}
            dropped = {w.lower() for w, v in entries.items() if (v or {}).get("verdict") == "drop"}
        except (json.JSONDecodeError, OSError):
            dropped = set()
    for w in dropped:
        images.pop(w, None)

    by_source = {"existing": [], "library": [], "atlas": [], "iconify": [], "miss": [], "skip": []}
    # word-atlas 索引主线程加载一次（首次可能要下 8MB），各词共享只读
    index = load_index(args.cache)

    def prepare(w: str) -> tuple[str, str, object]:
        """只取数据、不碰文件系统：返回 (词, 来源, 数据)。

        existing/library 返回已有文件名或路径；atlas 返回 webp 字节；iconify 返回 svg 文本；
        miss 返回 None。并发只做网络 IO，写盘回主线程串行——
        这个环境的安全删除 shim 用文件锁，多线程同时删/写会 lock timeout。
        """
        fname = images.get(w)
        if fname and (img_dir / fname).exists() and (img_dir / fname).stat().st_size > 0:
            return w, "existing", fname
        # 人工在 --icon-map 里指定的图标优先于自动匹配：那是已经看过对照图后的语义决定，
        # 不能被词光的自动命中盖回去（2026-11-20 intermediate 被配成手工坊插画就是这么漏的）
        forced = icon_map.get(w)
        if forced:
            svg = iconify_svg(forced, args.color)
            if svg:
                return w, "iconify", svg
        lib = find_in_library(library, w)
        if lib:
            return w, "library", lib
        wid = index.get(alias.get(w, w))
        if wid:
            try:
                raw = http_bytes(ATLAS_IMG.format(id=wid))
            except Exception:  # noqa: BLE001
                raw = b""
            if raw:
                return w, "atlas", raw
        if not args.no_iconify:
            icon = icon_map.get(w) or emoji_search(w) or iconify_search(w)
            if icon:
                svg = iconify_svg(icon, args.color)
                if svg:
                    return w, "iconify", svg
        return w, "miss", None

    # 取数（联网）并行，三十多个词串行要几十秒、并行后几秒；写盘与入库回主线程串行
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(prepare, target))

    for w, source, data in results:
        if w in dropped:
            by_source["skip"].append(w)
            continue
        by_source[source].append(w)
        if source == "existing":
            save_to_library(library, w, img_dir / str(data))
            images[w] = str(data)
        elif source == "library":
            dst = img_dir / Path(data).name
            if not dst.exists():
                shutil.copy2(data, dst)
            save_to_library(library, w, dst)
            images[w] = dst.name
        elif source == "atlas":
            library.mkdir(parents=True, exist_ok=True)
            tmp = library / f"{w}.webp"
            tmp.write_bytes(data)
            shutil.copy2(tmp, img_dir / tmp.name)
            images[w] = tmp.name
        elif source == "iconify":
            library.mkdir(parents=True, exist_ok=True)
            tmp = library / f"{w}.svg"
            tmp.write_text(data, encoding="utf-8")
            shutil.copy2(tmp, img_dir / tmp.name)
            images[w] = tmp.name

    spec["images"] = images
    args.spec.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    # 同一份清单再存进 img/：spec 一旦被重建（改措辞重跑生成脚本）就会丢掉 images 字段，
    # 图还在盘上但没人认得它们。有这份清单，打包时能自己找回来。
    (img_dir / MANIFEST_NAME).write_text(
        json.dumps(images, ensure_ascii=False, indent=2), encoding="utf-8")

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
