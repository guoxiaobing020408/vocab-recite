#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""背诵页 PDF 版式体检：把「排版好不好」变成可执行判据。

原来 SKILL.md 里写的是「确认单页或两页内」，31 词 20 句必然三页，这条判据没法执行，
只能靠人眼看。这里改成机器能判的四件事：

  1. 页数上限 = ceil(句数 / 7) + 1（每页至少放 7 句，否则说明版式浪费）
  2. 每页（末页除外）都以句末标点收尾，不允许一句被腰斩到下一页
  3. 每页（首页除外）都从角色标签或段落小标题开头，不允许只剩半截译文
  4. 每页字符数不低于 300，避免出现只有页脚的孤页

用法：
  check_layout.py PDF [--spec spec.json] [--strict] [--json]
退出码：0 通过；3 有硬伤（--strict 时才算失败）；4 文件读不了。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

TAIL_OK = "。！？.!?\"”')）"
LABEL = re.compile(r"^[A-Z][A-Za-z]{2,}\s*·|^读三遍|^词链|^[a-z]+ → ")
# 页眉页脚这类装饰性文字，抽出来的坐标不可靠（画在带翻转矩阵的图层里），判首末行时先剔掉
META = re.compile(r"句\s*·\s*\d+\s*词|排不出去水的小巷|背诵法|点词查义|读三遍")
MIN_CHARS = 300
LINES_PER_PAGE = 7


def load_pages(pdf: Path) -> list[str]:
    """按坐标把碎片拼成视觉行：PDF 抽文本的顺序不等于肉眼看到的顺序，
    页眉页脚常常被抽到最后，只看字符串尾巴会误判。"""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    pages = []
    for page in reader.pages:
        frags: list[tuple[float, float, str]] = []

        def visitor(text, cm, tm, font_dict, font_size, bucket=frags):
            if not (text and text.strip()):
                return
            # 真实页面坐标 = 文本矩阵再乘当前变换矩阵；直接取 tm 会被翻转矩阵骗到
            y = cm[1] * tm[4] + cm[3] * tm[5] + cm[5]
            x = cm[0] * tm[4] + cm[2] * tm[5] + cm[4]
            bucket.append((y, x, text.strip()))

        page.extract_text(visitor_text=visitor)
        frags.sort(key=lambda f: (-f[0], f[1]))
        rows: list[list] = []
        for y, x, chunk in frags:
            if rows and abs(rows[-1][0] - y) <= 2.0:
                rows[-1][1].append((x, chunk))
            else:
                rows.append([y, [(x, chunk)]])
        lines = [" ".join(chunk for _, chunk in sorted(items)) for _, items in rows]
        pages.append("\n".join(lines))
    return pages


def line_count(spec_path: Path | None) -> int | None:
    if not spec_path or not spec_path.exists():
        return None
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return len(spec.get("lines") or []) or None


def check(pdf: Path, spec_path: Path | None) -> dict:
    pages = load_pages(pdf)
    n_lines = line_count(spec_path)
    limit = math.ceil(n_lines / LINES_PER_PAGE) + 1 if n_lines else 4
    problems: list[str] = []
    notes: list[str] = []

    if len(pages) > limit:
        problems.append(f"共 {len(pages)} 页，超过上限 {limit} 页（{n_lines or '?'} 句 ÷ {LINES_PER_PAGE} + 1）")

    for index, text in enumerate(pages):
        no = index + 1
        body = text.strip()
        rows = [ln for ln in body.splitlines() if ln.strip() and not META.search(ln)]
        if len(body) < MIN_CHARS:
            problems.append(f"第 {no} 页只有 {len(body)} 字符，像孤页")
        tail = rows[-1] if rows else ""
        head = rows[0] if rows else ""
        if no < len(pages) and tail and tail[-1] not in TAIL_OK:
            problems.append(f"第 {no} 页末尾「{tail[-24:]}」不是句末，句子被截断到了下一页")
        if no > 1 and head and not LABEL.search(head):
            problems.append(f"第 {no} 页从「{head[:24]}」开始，不是角色标签或小标题，回合被切开")
        notes.append(f"第 {no} 页 {len(body)} 字符，末行「{tail[-18:]}」")

    return {
        "ok": not problems,
        "pdf": str(pdf),
        "pages": len(pages),
        "limit": limit,
        "lines": n_lines,
        "problems": problems,
        "notes": notes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="背诵页 PDF 版式体检")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--spec", type=Path, help="用来算页数上限的 spec.json")
    parser.add_argument("--strict", action="store_true", help="有硬伤时退出码 3")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if not args.pdf.exists():
        print(json.dumps({"ok": False, "error": f"找不到 {args.pdf}"}, ensure_ascii=False))
        return 4

    result = check(args.pdf, args.spec)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{result['pages']} 页（上限 {result['limit']} 页，{result['lines'] or '?'} 句）")
        for note in result["notes"]:
            print("  ·", note)
        if result["problems"]:
            print("\n硬伤：")
            for item in result["problems"]:
                print("  -", item)
        else:
            print("\n版式通过：回合没被切断，也没有孤页 ✔")

    if args.strict and result["problems"]:
        return 3
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
