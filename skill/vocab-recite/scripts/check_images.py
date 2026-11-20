#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""配图语义核验：先把图和释义排成对照图过目，再决定这张图挂不挂。

自动配图只按"词名"匹配，图里画的到底是什么没人看。2026-11-20 用户发现
`intermediate`（中间的、中级的）被配成手工坊插画——词光索引里该词确实指向那张图，
但画面和词义毫无关系，比没有图更糟。所以配图后必须过目核验：

  1. 跑一遍生成对照图 `img/_check.png`（n 张并排，每格写词 + 中文释义）；
  2. 逐格看图，对每个词给结论：ok / replace（换图）/ drop（干脆不挂）；
  3. `--apply` 按结论把 drop 的词从 spec.images 移除，重跑打包；
  4. `--strict` 在交付前卡口：每个挂着的图都必须有 ok 结论。

台账存在 `img/image-check.json`（跟着成品目录走，换机器也能续上）。

  python check_images.py SPEC
  python check_images.py SPEC --set hell=ok --set intermediate=drop
  python check_images.py SPEC --apply
  python check_images.py SPEC --strict
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    print(json.dumps({"ok": False, "error": "缺少 Pillow，无法生成对照图"}, ensure_ascii=False))
    raise SystemExit(2)

LEDGER_NAME = "image-check.json"
SHEET_NAME = "_check.png"
CELL_W, CELL_H = 240, 296
IMG_BOX = 236
VERDICTS = ("ok", "replace", "drop")

FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhl.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def load_font(size: int):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_thumb(path: Path, box: int) -> Image.Image | None:
    """读图并缩进方框；SVG 这类栅格化不了的返回 None（格子里写文字占位）。"""
    try:
        im = Image.open(path).convert("RGBA")
    except Exception:  # noqa: BLE001
        return None
    im.thumbnail((box, box))
    canvas = Image.new("RGB", (box, box), "#f4f7fb")
    canvas.paste(im, ((box - im.width) // 2, (box - im.height) // 2), im if im.mode == "RGBA" else None)
    return canvas


def build_sheet(spec: dict, out_dir: Path) -> tuple[Path, list[str]]:
    images = spec.get("images") or {}
    table = {item["w"].lower(): item for item in spec.get("words") or []}
    words = sorted(images)
    if not words:
        raise SystemExit(json.dumps({"ok": False, "error": "spec 里没有 images，先跑 fetch_images.py"}, ensure_ascii=False))

    cols = min(4, len(words))
    rows = (len(words) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * CELL_W, rows * CELL_H), "white")
    draw = ImageDraw.Draw(sheet)
    f_word = load_font(15)
    f_cn = load_font(13)
    f_idx = load_font(12)

    for n, word in enumerate(words):
        x = (n % cols) * CELL_W
        y = (n // cols) * CELL_H
        draw.rectangle([x, y, x + CELL_W - 1, y + CELL_H - 1], outline="#dbe4ee")
        thumb = render_thumb(out_dir / "img" / str(images[word]), IMG_BOX)
        if thumb:
            sheet.paste(thumb, (x + 2, y + 2))
        else:
            draw.rectangle([x + 2, y + 2, x + CELL_W - 3, y + IMG_BOX + 1], fill="#eef2f7")
            draw.text((x + 70, y + IMG_BOX // 2), "(SVG 图标)", font=f_cn, fill="#7b8ba0")
        item = table.get(word.lower()) or {}
        cn = (item.get("cn") or "")[:16]
        draw.text((x + 6, y + IMG_BOX + 8), f"{word}", font=f_word, fill="#1d3a5f")
        draw.text((x + 6, y + IMG_BOX + 28), f"{item.get('pos', '')} {cn}".strip(), font=f_cn, fill="#5b6470")
        draw.text((x + CELL_W - 30, y + 6), f"#{n + 1}", font=f_idx, fill="#9ca3af")

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "img" / SHEET_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)
    return path, words


def load_ledger(path: Path) -> dict:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("entries"), dict):
                return data
        except json.JSONDecodeError:
            pass
    return {"version": 1, "entries": {}}


def main() -> int:
    ap = argparse.ArgumentParser(description="配图语义核验")
    ap.add_argument("spec", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="成品目录（默认 spec 所在目录）")
    ap.add_argument("--set", action="append", default=[], metavar="词=结论",
                    help="记录结论：ok / replace / drop，可重复")
    ap.add_argument("--apply", action="store_true", help="按台账把 drop 的词从 spec.images 移除")
    ap.add_argument("--strict", action="store_true", help="交付卡口：每个挂着的图都要有 ok 结论")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out_dir = args.out or args.spec.resolve().parent
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    images = spec.get("images") or {}
    ledger_path = out_dir / "img" / LEDGER_NAME
    ledger = load_ledger(ledger_path)
    entries = ledger["entries"]

    today = dt.date.today().isoformat()
    for pair in args.set:
        if "=" not in pair:
            print(f"忽略无法解析的参数：{pair}", file=sys.stderr)
            continue
        word, verdict = pair.split("=", 1)
        word, verdict = word.strip().lower(), verdict.strip().lower()
        if verdict not in VERDICTS:
            print(f"结论只能是 {'/'.join(VERDICTS)}：{pair}", file=sys.stderr)
            return 2
        entries[word] = {"verdict": verdict, "date": today}

    applied = []
    if args.apply:
        for word, info in list(entries.items()):
            if info.get("verdict") == "drop" and word in images:
                images.pop(word)
                applied.append(word)
        if applied:
            spec["images"] = images
            args.spec.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.set or args.apply:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    missing = [w for w in sorted(images) if (entries.get(w) or {}).get("verdict") not in ("ok", "replace")]
    dropped = [w for w in sorted(entries) if entries[w].get("verdict") == "drop"]
    sheet, words = build_sheet(spec, out_dir) if images else (None, [])

    report = {
        "ok": not (args.strict and missing),
        "sheet": str(sheet) if sheet else "",
        "attached": len(images),
        "checked_ok": sum(1 for w in images if (entries.get(w) or {}).get("verdict") == "ok"),
        "pending": missing,
        "dropped": dropped,
        "applied": applied,
        "ledger": str(ledger_path),
    }

    if args.strict and missing:
        report["error"] = f"这些词的图还没核验过，不许交付：{', '.join(missing[:8])}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 3

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if sheet:
            print(f"\n逐格看这张对照图：{sheet}\n词与释义标在每格下方；不贴的词记 drop，"
                  f"例如 --set intermediate=drop", file=sys.stderr)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
