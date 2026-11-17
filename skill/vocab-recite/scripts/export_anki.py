#!/usr/bin/env python3
"""把一篇 spec 导成 Anki 可导入的 CSV（基础卡 + 完形卡）。

用法：
    python export_anki.py spec.json [--out DIR] [--title 名称]

产物：
    <title>-Anki-基础卡.csv   正面=单词，背面=音标/词性/释义/例句/译文/提示
    <title>-Anki-完形卡.csv   正面=挖空句（{{c1::word}}），背面=完整句+译文+释义
导入：Anki → 文件 → 导入 → 选 CSV → 基础卡字段映射到「基础」卡型，
      完形卡需要先建一个含 Cloze 字段的「完形」卡型，再映射。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

MARK = re.compile(r"\[\[([^\]]+)\]\]")


def plain(text: str) -> str:
    return MARK.sub(lambda m: m.group(1), text)


def cloze(text: str, word: str) -> str:
    """把目标词的那一处标记换成 Anki 挖空语法，其余标记只去掉括号。"""
    pattern = re.compile(r"\[\[" + re.escape(word) + r"\]\]", re.IGNORECASE)
    if not pattern.search(text):
        return plain(text)
    return pattern.sub("{{c1::" + word + "}}", text, count=1)


def sentence_for(spec: dict, word: str) -> tuple[str, str]:
    pattern = re.compile(r"\[\[" + re.escape(word) + r"\]\]", re.IGNORECASE)
    for line in spec["lines"]:
        if pattern.search(line["en"]):
            return line["en"], line.get("cn", "")
    return "", ""


def build_rows(spec: dict, cloze_mode: bool) -> list[list[str]]:
    table = {w["w"].lower(): w for w in spec["words"]}
    rows: list[list[str]] = []
    for word in spec["target"]:
        entry = table.get(word.lower(), {})
        raw, cn = sentence_for(spec, word)
        example = cloze(raw, word) if cloze_mode else plain(raw)
        rows.append([
            word,
            entry.get("ph", ""),
            entry.get("pos", ""),
            entry.get("cn", ""),
            example,
            cn,
            entry.get("note", ""),
            entry.get("form", ""),
            spec.get("title", ""),
        ])
    return rows


HEADERS = ["单词", "音标", "词性", "释义", "例句", "例句译文", "用法提示", "词形", "出处"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("spec", type=Path)
    parser.add_argument("--out", type=Path, default=None, help="输出目录，默认 spec 所在目录")
    parser.add_argument("--title", default=None, help="文件名前缀，默认用 spec 的 title")
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    out = args.out or args.spec.parent
    out.mkdir(parents=True, exist_ok=True)
    title = args.title or spec.get("title", args.spec.parent.name)

    made = []
    for mode, suffix in ((False, "基础卡"), (True, "完形卡")):
        path = out / f"{title}-Anki-{suffix}.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(HEADERS)
            writer.writerows(build_rows(spec, mode))
        made.append(path)

    missing = [w for w in spec["target"] if not sentence_for(spec, w)[0]]
    for path in made:
        print(f"写出 {path.name}（{len(spec['target'])} 词）")
    if missing:
        print("⚠ 这些目标词在正文里找不到标记句：", ", ".join(missing))
    print("导入方式：Anki → 文件 → 导入 → CSV；完形卡需先建含 Cloze 字段的卡型。")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
