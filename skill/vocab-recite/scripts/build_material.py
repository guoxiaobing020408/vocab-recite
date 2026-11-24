#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一份结构化词表变成三件套里的两件：文字版（Markdown）和 A4 背诵页（HTML/PDF）。

输入不是自由文本，而是校验过的 spec.json；写故事由调用方完成，本脚本只做确定性的渲染与校验。
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
from pathlib import Path

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z']*")
MARK_RE = re.compile(r"\[\[([^\]]+)\]\]")
REQUIRED_KEYS = ("title", "speakers", "words", "lines")


def lemmas(word: str) -> list[str]:
    out = [word]
    add = lambda x: out.append(x) if x and len(x) > 1 and x not in out else None
    if word.endswith("ies"):
        add(word[:-3] + "y")
    if word.endswith("es"):
        add(word[:-2])
    if word.endswith("s") and not word.endswith("ss"):
        add(word[:-1])
    if word.endswith("ed"):
        add(word[:-2])
        add(word[:-1])
        if len(word) > 4 and word[-3] == word[-4]:
            add(word[:-3])
    if word.endswith("ing"):
        add(word[:-3])
        add(word[:-3] + "e")
        if len(word) > 5 and word[-4] == word[-5]:
            add(word[:-4])
    if word.endswith("ly"):
        add(word[:-2])
    return out


def plain(line: str) -> str:
    return MARK_RE.sub(lambda m: m.group(1), line)


def coverage(spec: dict) -> list[str]:
    table = {item["w"].lower(): item for item in spec["words"]}
    missing = []
    texts = [plain(line["en"]) for line in spec["lines"]]
    intro = (spec.get("intro") or {}).get("en") or ""
    if intro:
        texts.append(plain(intro))
    for text in texts:
        for token in TOKEN_RE.findall(text):
            key = token.lower()
            if key in table:
                continue
            if any(c in table for c in lemmas(key)):
                continue
            if key not in missing:
                missing.append(key)
    return sorted(missing)


def gloss_of(word: str, table: dict) -> dict | None:
    key = word.lower()
    if key in table:
        return table[key]
    for cand in lemmas(key):
        if cand in table:
            return table[cand]
    return None


def gloss_text(item: dict) -> str:
    pos = (item.get("pos") or "").strip()
    cn = (item.get("cn") or "").strip()
    return f"{pos} {cn}".strip()


def enrich(line: str, table: dict) -> str:
    """把 [[word]] 换成黄色高亮、{{phrase}} 换成虚线下划线，释义另起一行放在句下。"""
    text = html.escape(line)
    text = re.sub(
        r"\{\{([^{}]+)\}\}",
        lambda m: f'<span class="phw">{m.group(1)}</span>',
        text,
    )
    return MARK_RE.sub(
        lambda m: f'<b class="w">{html.escape(m.group(1))}</b>',
        text,
    )


def gloss_row(line: str, table: dict) -> str:
    """句下那行浅橙注释：单词 + 音标 + 词性释义（+ 搭配提示）。"""
    cells = []
    seen = set()
    for word in MARK_RE.findall(line):
        item = gloss_of(word, table)
        if not item or word.lower() in seen:
            continue
        seen.add(word.lower())
        bits = [f'<b>{html.escape(word)}</b>']
        if item.get("ph"):
            bits.append(f'<span class="ph">{html.escape(item["ph"])}</span>')
        bits.append(f'<span class="cn">{html.escape(gloss_text(item))}</span>')
        if item.get("form"):
            bits.append(f'<span class="note">（{html.escape(item["form"])}）</span>')
        if item.get("note"):
            bits.append(f'<span class="note">· {html.escape(item["note"])}</span>')
        cells.append(" ".join(bits))
    return "　".join(cells)


def to_markdown(spec: dict, table: dict) -> str:
    lines = spec["lines"]
    dialogue = len({item["who"] for item in lines}) > 1
    out = [f"# {spec['title']}", ""]
    if spec.get("cn_title"):
        out = [f"# {spec['title']}（{spec['cn_title']}）", ""]
    meta = [f"{len(lines)} 句", f"{len(spec.get('target') or [])} 个目标词"]
    meta.append("双人对话" if dialogue else "单人口述")
    out.append("｜".join(meta))
    out.append("")
    out.append("> 读法：① 读英文，卡住看下面译文；② 第二遍遮住译文，只看词义行；"
               "③ 第三遍全遮住，整段读到顺；④ 只看页尾词链把内容复述一遍。")
    out.append("")

    intro = spec.get("intro") or {}
    if intro.get("en"):
        out.append("**背景**")
        out.append("")
        out.append(intro["en"])
        out.append("")
        if intro.get("cn"):
            out.append(f"> {intro['cn']}")
            out.append("")

    for line in lines:
        if dialogue:
            label = spec["speakers"][line["who"]].get("label") or line["who"]
            out.append(f"**{label}**")
        out.append(MARK_RE.sub(lambda m: f"**{m.group(1)}**", line["en"]))
        out.append("")
        seen = []
        for word in MARK_RE.findall(line["en"]):
            item = gloss_of(word, table)
            if not item:
                continue
            label_word = f"**{word}**"
            extra = item.get("form") or ""
            note = item.get("note") or ""
            bits = [label_word, item.get("ph") or "", gloss_text(item)]
            row = " ".join(x for x in bits if x)
            if extra:
                row += f"（{extra}）"
            if note:
                row += f"　·　{note}"
            if word not in seen:
                out.append(f"> {row}")
                seen.append(word)
        if line.get("cn"):
            out.append(f"> 译文：{line['cn']}")
        out.append("")

    if spec.get("target"):
        out.append("**词链**：" + " → ".join(spec["target"]))
        out.append("")
    return "\n".join(out)


def to_html(spec: dict, table: dict) -> str:
    lines = spec["lines"]
    dialogue = len({item["who"] for item in lines}) > 1
    goal = (spec.get("reading") or {}).get("goal_seconds")
    howto = ("<b>背诵法</b>：① 先读英文，卡住的地方看橙色注释行和灰底译文；② 第二遍遮住译文，只看橙色注释行；"
             "③ 第三遍注释也遮住，靠回忆说出词义，整段读到顺"
             + (f"，目标 <b>{goal} 秒</b>" if goal else "")
             + "；④ 最后只看页尾词链，把内容复述出来。<br><b>原则</b>：译文是扶手，读懂一次就撤——每读一遍，遮掉的中文就多一点。")

    body = []
    for line in lines:
        if dialogue:
            speaker = spec["speakers"][line["who"]]
            tone = "a" if speaker.get("gender") == "female" else "b"
            body.append(f'  <div class="turn"><div class="who {tone}">{html.escape(speaker.get("label") or line["who"])}</div>')
            body.append(f'    <p class="en">{enrich(line["en"], table)}</p>')
            row = gloss_row(line["en"], table)
            if row:
                body.append(f'    <p class="gl">{row}</p>')
            if line.get("cn"):
                body.append(f'    <p class="tr">{html.escape(line["cn"])}</p>')
            body.append("  </div>")
        else:
            body.append(f'  <p class="en">{enrich(line["en"], table)}</p>')
            row = gloss_row(line["en"], table)
            if row:
                body.append(f'  <p class="gl">{row}</p>')
            if line.get("cn"):
                body.append(f'  <p class="tr">{html.escape(line["cn"])}</p>')

    chain = " → ".join(spec.get("target") or [])
    subtitle = spec.get("subtitle") or ""
    meta = f"{len(lines)} 句 · {len(spec.get('target') or [])} 词"

    intro = spec.get("intro") or {}
    scene = ""
    if intro.get("en"):
        scene = f'  <div class="scene"><span class="scene-tag">背景</span><p class="en">{enrich(intro["en"], table)}</p>'
        if intro.get("cn"):
            scene += f'<p class="tr">{html.escape(intro["cn"])}</p>'
        scene += "  </div>\n"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>{html.escape(spec['title'])} · 背诵页</title>
<style>
  @page {{ size: A4; margin: 15mm 15mm 13mm 15mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif; color: #2b2b2b; margin: 0; font-size: 12pt; }}
  .band {{ border-radius: 10px; background: #1d3a5f; color: #fff; padding: 10px 16px; margin-bottom: 9px; }}
  .band h1 {{ margin: 0 0 3px 0; font-size: 15.5pt; }}
  .band .sub {{ font-size: 8.8pt; opacity: .9; }}
  .howto {{ background: #f2f6fb; border: 1px solid #d7e3f2; border-radius: 7px; padding: 8px 12px; font-size: 8.6pt; color: #3c5577; margin-bottom: 9px; line-height: 1.5; }}
  .scene {{ background: #fdf6f3; border-left: 4px solid #d94f34; border-radius: 6px; padding: 7px 12px 6px; margin-bottom: 9px; break-inside: avoid; page-break-inside: avoid; }}
  .scene-tag {{ display: inline-block; font-size: 7.8pt; font-weight: 700; color: #a8442c; background: #fbe3da; border-radius: 8px; padding: 0 7px; margin-bottom: 3px; letter-spacing: .4px; }}
  .scene .en {{ font-size: 10.4pt; line-height: 1.6; margin: 0 0 3px 0; color: #243447; }}
  .scene .tr {{ font-size: 8.6pt; padding: 3px 8px; margin: 0; background: #fff; }}
  .en {{ line-height: 1.72; font-size: 12pt; margin: 0 0 3px 0; text-align: justify; }}
  .en .w {{ background: #ffe27a; border-radius: 3px; padding: 0 4px; font-weight: 700; color: #4a3400; }}
  .en .phw {{ border-bottom: 1.2px dashed #a8501c; padding: 0 2px; }}
  .turn {{ border-left: 3px solid #dbe4ee; padding-left: 10px; margin-bottom: 5px; break-inside: avoid; page-break-inside: avoid; }}
  .who {{ display: inline-block; font-size: 7.9pt; font-weight: 700; letter-spacing: .4px; border-radius: 8px; padding: 0 8px; margin: 2px 0 1px 0; }}
  .who.a {{ background: #fbeee2; color: #a2521f; }}
  .who.b {{ background: #e6eff9; color: #1d3a5f; }}
  .gl {{ background: #fff8ef; border-left: 3px solid #f0c48d; border-radius: 4px; padding: 2px 8px; margin: 0 0 3px 0; font-size: 8.2pt; color: #7b5a3a; line-height: 1.55; break-inside: avoid; page-break-inside: avoid; }}
  .gl b {{ color: #a8501c; }}
  .gl .ph {{ color: #b98a5e; }}
  .gl .note {{ color: #9c8a78; }}
  .tr {{ font-size: 9.1pt; color: #5b6470; background: #fafbfc; border-left: 3px solid #dbe4ee; border-radius: 4px; padding: 4px 9px; margin: 0 0 6px 0; line-height: 1.55; break-inside: avoid; page-break-inside: avoid; }}
  h2 {{ font-size: 10.6pt; color: #1d3a5f; margin: 8px 0 4px 0; border-left: 5px solid #1d3a5f; padding-left: 9px; }}
  ol.plan {{ margin: 3px 0 0 0; padding-left: 19px; font-size: 9pt; line-height: 1.5; }}
  ol.plan li {{ margin-bottom: 2px; }}
  .chain {{ background: #1d3a5f; color: #ffd9b8; border-radius: 8px; padding: 6px 11px; font-size: 8pt; text-align: center; line-height: 1.6; margin-top: 7px; break-inside: avoid; page-break-inside: avoid; }}
  footer {{ margin-top: 6px; font-size: 7.8pt; color: #9ca3af; text-align: center; }}
</style>
</head>
<body>

<div class="band">
  <h1>{html.escape(spec['title'])}{('　' + html.escape(spec['cn_title'])) if spec.get('cn_title') else ''}</h1>
  <div class="sub">{html.escape(subtitle)}　{meta}</div>
</div>

<div class="howto">{howto}</div>

{scene}
{chr(10).join(body)}

<h2>读三遍，就记住了</h2>
<ol class="plan">
  <li><b>第 1 遍（读顺）</b>：看小注把每句读顺，不打断节奏。</li>
  <li><b>第 2 遍（遮注）</b>：卡片挡住橙色注释行，看黄色词回忆词义。</li>
  <li><b>第 3 遍（纯英文）</b>：全部遮住，整段朗读到流畅。</li>
  <li><b>复述</b>：只看下面词链，把内容讲一遍。</li>
</ol>

<div class="chain">{html.escape(chain)}</div>

<footer>{html.escape(meta)}</footer>

</body>
</html>
"""


def print_pdf(browser: str, page: Path, target: Path) -> tuple[bool, str]:
    page = page.resolve()
    target = target.resolve()
    # 复用固定 profile：Edge 首次冷启动要建 profile（十几秒），复用后热启动只需几秒。
    # 放在 .cache 下，不随仓库走；多个材料串行生成时共享同一个 profile 即可。
    profile = Path(__file__).resolve().parent.parent / ".cache" / "edge-profile"
    profile.mkdir(parents=True, exist_ok=True)
    cmd = [browser, "--headless", "--disable-gpu", "--no-pdf-header-footer",
           f"--user-data-dir={profile}",
           "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           f"--print-to-pdf={target}", page.as_uri()]
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if target.exists() and target.stat().st_size > 1000:
        return True, ""
    detail = (done.stderr or b"").decode("utf-8", "ignore").strip()[:200]
    return False, detail or "浏览器未生成 PDF"


def main() -> int:
    parser = argparse.ArgumentParser(description="生成文字版与 A4 背诵页")
    parser.add_argument("spec", type=Path, help="spec.json 路径")
    parser.add_argument("--out", type=Path, required=True, help="输出目录")
    parser.add_argument("--pdf", action="store_true", help="同时导出 PDF")
    parser.add_argument("--browser", default="", help="浏览器可执行文件路径")
    parser.add_argument("--allow-missing", action="store_true", help="缺词条也继续生成")
    args = parser.parse_args()
    args.spec = args.spec.resolve()
    args.out = args.out.resolve()

    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"spec 读取失败：{exc}"}, ensure_ascii=False))
        return 2

    absent = [key for key in REQUIRED_KEYS if not spec.get(key)]
    if absent:
        print(json.dumps({"ok": False, "error": f"spec 缺少字段：{absent}"}, ensure_ascii=False))
        return 2

    missing = coverage(spec)
    if missing and not args.allow_missing:
        print(json.dumps({
            "ok": False,
            "error": "以下单词没有词条，点词会查不到释义",
            "missing": missing,
            "hint": "为每个词补上 ph / pos / cn 后重跑",
        }, ensure_ascii=False))
        return 3

    table = {item["w"].lower(): item for item in spec["words"]}
    if spec.get("target"):
        lost = [w for w in spec["target"] if w.lower() not in table]
        if lost:
            print(json.dumps({"ok": False, "error": "词链里的词没有词条", "missing": lost}, ensure_ascii=False))
            return 3

    args.out.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w\- ]+", "", spec["title"]).strip() or "vocab"
    md_path = args.out / f"{stem}-文字版.md"
    html_path = args.out / f"{stem}-背诵页.html"

    new_md = to_markdown(spec, table)
    new_html = to_html(spec, table)
    old_html = html_path.read_text(encoding="utf-8") if html_path.exists() else None
    old_html_mtime = html_path.stat().st_mtime if html_path.exists() else 0.0

    # 内容没变就不重写：保持 mtime 稳定，否则每次跑都把 HTML 的 mtime 推新，
    # 导致下面 pdf_fresh 判断失效、PDF 每隔一次就被迫重新生成（白白多花二十秒）
    if old_html != new_html:
        html_path.write_text(new_html, encoding="utf-8")
    old_md = md_path.read_text(encoding="utf-8") if md_path.exists() else None
    if old_md != new_md:
        md_path.write_text(new_md, encoding="utf-8")

    result = {
        "ok": True,
        "markdown": str(md_path),
        "html": str(html_path),
        "lines": len(spec["lines"]),
        "words": len(spec["words"]),
        "missing": missing,
    }

    if args.pdf:
        browser = args.browser
        if not browser:
            print(json.dumps({**result, "ok": False, "error": "未提供浏览器路径，PDF 未生成"}, ensure_ascii=False))
            return 4
        pdf_path = args.out / f"{stem}.pdf"
        # 打印页与上次逐字相同、且 PDF 不比那个打印页旧，才复用；
        # 只看网页文本会在"上次写了网页但没出 PDF"时复用到更早的旧 PDF
        pdf_fresh = pdf_path.exists() and pdf_path.stat().st_size > 1000 \
            and pdf_path.stat().st_mtime >= old_html_mtime
        if old_html == new_html and pdf_fresh:
            result["pdf"] = str(pdf_path)
            result["pdf_reused"] = True
        else:
            ok, detail = print_pdf(browser, html_path, pdf_path)
            result["pdf"] = str(pdf_path) if ok else ""
            result["pdf_reused"] = False
            if not ok:
                result["ok"] = False
                result["error"] = f"PDF 导出失败：{detail}"

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 4


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
