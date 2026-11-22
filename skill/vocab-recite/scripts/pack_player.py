#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 spec、整句音频、单词语音打包成一个单文件网页：四档语速 + 男女双声 + 点词查义。

音频以 base64 内嵌，拷到手机、发到聊天工具都能直接打开，不依赖网络。
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z']*")
MARK_RE = re.compile(r"\[\[([^\]]+)\]\]")
DEFAULT_LEVELS = [
    {"code": "follow", "name": "跟读", "pause_ms": 1200, "ref": "练习速度"},
    {"code": "cet4", "name": "四级", "pause_ms": 700, "ref": "四级听力 120-140"},
    {"code": "cet6", "name": "六级", "pause_ms": 500, "ref": "六级听力 140-160"},
    {"code": "ielts", "name": "雅思", "pause_ms": 350, "ref": "雅思真题 150-170"},
]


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


def gloss_of(word: str, table: dict) -> dict | None:
    key = word.lower()
    if key in table:
        return table[key]
    for cand in lemmas(key):
        if cand in table:
            return table[cand]
    return None


PHRASE_RE = re.compile(r"\{\{([^{]+?)\}\}")


def phrase_key(text: str) -> str:
    """短语归一化键：小写、只留字母/撇号、单空格分隔（与弹卡 JS 一致）。"""
    return " ".join(re.findall(r"[a-z']+", text.lower()))


def wrap_line(line: str, table: dict) -> str:
    """[[word]] → 黄色高亮可点词元；{{phrase}} → 固定搭配可点短语；
    其余单词也包成可点词元。"""
    def words(part: str) -> str:
        return TOKEN_RE.sub(
            lambda m: f'<span class="w" data-w="{m.group(0).lower().strip(chr(39))}">{m.group(0)}</span>',
            part)

    def inner(part: str) -> str:
        """普通片段：目标词高亮 + 其余词可点。"""
        out = []
        for k, seg in enumerate(MARK_RE.split(part)):
            if k % 2 == 1:
                word = seg
                item = gloss_of(word, table)
                label = f'<span class="tip">{item["pos"]} {item["cn"]}</span>' if item else ""
                out.append(f'<b><span class="w" data-w="{word.lower()}">{word}</span></b>{label}')
            else:
                out.append(words(seg))
        return "".join(out)

    pieces = []
    for index, part in enumerate(PHRASE_RE.split(line)):
        if index % 2 == 1:
            # 短语内部照常处理目标词标记，整体再包一层可点短语
            pieces.append(f'<span class="phw" data-ph="{phrase_key(part)}">{inner(part)}</span>')
            continue
        pieces.append(inner(part))
    return "".join(pieces)


def plain(line: str) -> str:
    return MARK_RE.sub(lambda m: m.group(1), line)


def _mime_of(fname: str) -> str:
    ext = fname.lower().rsplit(".", 1)[-1] if "." in fname else ""
    return {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
            "webp": "image/webp", "gif": "image/gif",
            "svg": "image/svg+xml"}.get(ext, "image/jpeg")


def _read_b64(path: Path, mime: str) -> str:
    """读文件并转 data URI；文件不存在返回空串。"""
    if not path.exists():
        return ""
    return "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode()


IMG_EXT = (".webp", ".png", ".jpg", ".jpeg", ".svg", ".gif")


def resolve_images(spec: dict, audio_dir: Path) -> tuple[dict, str]:
    """图片清单三级回退：spec.images → img/manifest.json → 按目标词扫 img/ 目录。

    改措辞后重跑生成脚本会把 spec 里整个 images 字段冲掉，图却还在 img/ 里躺着。
    只信 spec 的话就会静默出一份完全没图的成品（2026-11-20 就踩过这个坑），
    所以这里必须能自己把图找回来，并把用了哪一级报给调用方。
    """
    direct = spec.get("images") or {}
    if direct:
        return dict(direct), "spec"

    img_dir = audio_dir / "img"
    manifest = img_dir / "manifest.json"
    if manifest.exists():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                return {str(k).lower(): str(v) for k, v in data.items()}, "manifest"
        except (json.JSONDecodeError, OSError):
            pass

    found: dict[str, str] = {}
    if img_dir.is_dir():
        for path in sorted(img_dir.iterdir()):
            if path.suffix.lower() in IMG_EXT:
                found[path.stem.lower()] = path.name
    return found, "scan" if found else "none"


def build(spec: dict, audio_dir: Path, allow_missing: bool) -> tuple[dict, list]:
    levels = spec.get("levels") or DEFAULT_LEVELS
    wpm_path = audio_dir / "wpm.json"
    wpm = json.loads(wpm_path.read_text(encoding="utf-8")) if wpm_path.exists() else {}
    for level in levels:
        level["wpm"] = wpm.get(level["code"], 0)
        level["pause"] = level.get("pause_ms", 600)

    table = {item["w"].lower(): item for item in spec["words"]}
    images, images_from = resolve_images(spec, audio_dir)

    # 打包的主要耗时是 300+ 个音频/图片逐个读盘 + base64，串行做很慢。
    # 先把要内嵌的文件全列出来，用线程池一次并行读完（IO 与编码都释放 GIL），再组装。
    jobs: dict[tuple, tuple[Path, str]] = {}
    for index, line in enumerate(spec["lines"], start=1):
        for level in levels:
            jobs[("line", index, level["code"])] = (
                audio_dir / f"l{index:02d}_{line['who']}_{level['code']}.mp3", "audio/mpeg")
    for word in table:
        jobs[("word", word)] = (audio_dir / "words" / (word.replace("'", "_") + ".mp3"), "audio/mpeg")
    for it in (spec.get("phrases") or []):
        if isinstance(it, dict) and it.get("ph"):
            slug = phrase_key(it["ph"]).replace(" ", "_")
            jobs[("phrase", slug)] = (audio_dir / "phrases" / f"{slug}.mp3", "audio/mpeg")
    for stem, fname in images.items():
        jobs[("img", stem.lower())] = (audio_dir / "img" / fname, _mime_of(fname))

    keys = list(jobs)
    with ThreadPoolExecutor(max_workers=16) as pool:
        built = dict(zip(keys, pool.map(lambda k: _read_b64(*jobs[k]), keys)))

    missing: list[str] = []
    lines = []
    for index, line in enumerate(spec["lines"], start=1):
        speaker = spec["speakers"][line["who"]]
        item = {
            "who": line["who"],
            "label": speaker.get("label") or line["who"],
            "gender": speaker.get("gender", "male"),
            "en": wrap_line(line["en"], table),
            "cn": line.get("cn", ""),
        }
        for level in levels:
            uri = built.get(("line", index, level["code"]), "")
            item[level["code"]] = uri
            if not uri:
                missing.append(f"l{index:02d}_{line['who']}_{level['code']}.mp3")
        lines.append(item)

    word_audio = {w: built[("word", w)] for w in table if built.get(("word", w))}

    # 固定搭配卡：{键: {ph 原文, cn 中文义, note 搭配方式, audio 整短语读音}}
    phrases: dict = {}
    for it in (spec.get("phrases") or []):
        if not (isinstance(it, dict) and it.get("ph")):
            continue
        key = phrase_key(it["ph"])
        slug = key.replace(" ", "_")
        phrases[key] = {
            "ph": it["ph"],
            "cn": it.get("cn", ""),
            "note": it.get("note", ""),
            "audio": built.get(("phrase", slug), ""),
        }
    phrases = {k: v for k, v in phrases.items() if v["audio"] or v["cn"] or v["note"]}

    # 词义配图：spec.images 是 {词干: 文件名}，内嵌后挂到能还原到该词干的词条上。
    art_uri = {stem.lower(): built.get(("img", stem.lower()), "") for stem in images}
    art_uri = {k: v for k, v in art_uri.items() if v}
    if art_uri:
        for key, item in table.items():
            for cand in lemmas(key):
                if cand in art_uri:
                    item["img"] = art_uri[cand]
                    break
    return {"lines": lines, "levels": levels, "words": table, "wordAudio": word_audio,
            "phrases": phrases,
            "images": {"count": len(art_uri), "from": images_from}}, missing


def html_page(spec: dict, payload: dict) -> str:
    levels = payload["levels"]
    lines = payload["lines"]
    speakers = spec["speakers"]
    counts = {}
    for raw in spec["lines"]:
        counts[raw["who"]] = counts.get(raw["who"], 0) + len(plain(raw["en"]).split())

    cast = "".join(
        f'<span>{speakers[key].get("label") or key} · {counts.get(key, 0)} 词</span>' for key in speakers
    )
    tips = "".join(
        f'<li><b>{lv["name"]}</b>：句间停 {lv.get("pause_ms", 600) / 1000:.2f} 秒，{lv.get("ref", "")}'
        f'{("，实测 " + str(lv["wpm"]) + " 词/分") if lv.get("wpm") else ""}。</li>'
        for lv in levels
    )
    chain = " → ".join(spec.get("target") or [])

    # 背景故事：先说清谁、在哪、为什么，再进对话。里面的词同样可点。
    table = {item["w"].lower(): item for item in spec["words"]}
    intro = spec.get("intro") or {}
    scene = ""
    if intro.get("en"):
        scene = ['<div class="wrap"><div class="scene">',
                 '<span class="scene-tag">背景</span>',
                 f'<p class="en">{wrap_line(intro["en"], table)}</p>']
        if intro.get("cn"):
            scene.append(f'<p class="cn">{html.escape(intro["cn"])}</p>')
        scene.append("</div></div>")
        scene = "\n".join(scene)

    return TEMPLATE.format(
        title=spec["title"],
        subtitle=spec.get("subtitle", ""),
        cast=cast,
        tips=tips,
        chain=chain,
        scene=scene,
        payload=json.dumps(lines, ensure_ascii=False),
        levels=json.dumps(levels, ensure_ascii=False),
        words=json.dumps(payload["words"], ensure_ascii=False),
        word_audio=json.dumps(payload["wordAudio"]),
        phrases=json.dumps(payload.get("phrases") or {}, ensure_ascii=False),
        target=json.dumps(spec.get("target") or [], ensure_ascii=False),
    )


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} · 听读练习</title>
<style>
  * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
  html {{ -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }}
  body {{ margin: 0; padding: 0 0 calc(86px + env(safe-area-inset-bottom, 0px)); font-family: "Microsoft YaHei", "PingFang SC", -apple-system, "Segoe UI", sans-serif; background: #eef2f7; color: #2b2b2b; }}
  .wrap {{ max-width: 840px; margin: 0 auto; padding: 0 14px; }}
  .head {{ background: linear-gradient(135deg, #1d3a5f 0%, #2c5580 100%); color: #fff; padding: 22px 0 18px; }}
  .head h1 {{ margin: 0 0 5px; font-size: 22px; }}
  .head p {{ margin: 0; font-size: 13px; opacity: .88; line-height: 1.6; }}
  .head .cast {{ display: inline-flex; gap: 8px; margin-top: 9px; font-size: 11.5px; flex-wrap: wrap; }}
  .head .cast span {{ background: rgba(255,255,255,.16); border-radius: 12px; padding: 3px 10px; }}
  .bar {{ position: sticky; top: 0; z-index: 20; background: rgba(255,255,255,.97); backdrop-filter: blur(8px); border-bottom: 1px solid #dbe4ee; box-shadow: 0 2px 10px rgba(29,58,95,.06); padding: 9px 0; }}
  .row {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .btn {{ border: 1px solid #c9d7e8; background: #fff; color: #1d3a5f; border-radius: 20px; padding: 7px 15px; font-size: 13px; cursor: pointer; font-family: inherit; }}
  .btn:hover {{ background: #f2f7fd; }}
  .btn.primary {{ background: #d94f34; color: #fff; border-color: #d94f34; font-weight: 700; }}
  .btn.dict {{ border-color: #b8d0c9; color: #146356; }}
  .btn.dict.on {{ background: #146356; color: #fff; border-color: #146356; }}
  .seg {{ display: inline-flex; border: 1px solid #c9d7e8; border-radius: 20px; overflow: hidden; }}
  .seg button {{ border: 0; background: #fff; color: #4a6280; padding: 7px 12px; font-size: 12.5px; cursor: pointer; font-family: inherit; }}
  .seg button + button {{ border-left: 1px solid #dbe4ee; }}
  .seg button.on {{ background: #1d3a5f; color: #fff; }}
  .lab {{ font-size: 12px; color: #7b8ba0; }}
  .scene {{ background: #fff; border-left: 4px solid #d94f34; border-radius: 10px; padding: 12px 15px 11px; margin: 12px 0 0; box-shadow: 0 1px 3px rgba(29,58,95,.06); }}
  .scene-tag {{ display: inline-block; font-size: 10.5px; font-weight: 700; letter-spacing: .5px; color: #a8442c; background: #fdece6; border-radius: 10px; padding: 2px 9px; margin-bottom: 7px; }}
  .scene .en {{ font-size: 15px; line-height: 1.95; margin: 0 0 6px; color: #243447; }}
  .scene .cn {{ font-size: 12.5px; color: #6b7684; line-height: 1.65; margin: 0; padding-left: 9px; border-left: 3px solid #f0ded6; }}
  .levels {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; padding: 12px 0 2px; }}
  .lv {{ background: #fff; border: 2px solid #dbe4ee; border-radius: 11px; padding: 10px 8px; text-align: center; cursor: pointer; transition: .16s; }}
  .lv:hover {{ border-color: #9fbcdd; }}
  .lv.on {{ border-color: #1d3a5f; background: #1d3a5f; color: #fff; box-shadow: 0 4px 14px rgba(29,58,95,.18); }}
  .lv .n {{ font-size: 15px; font-weight: 700; }}
  .lv .w {{ font-size: 12px; margin-top: 3px; opacity: .78; font-variant-numeric: tabular-nums; }}
  .lv .t {{ font-size: 10.5px; margin-top: 4px; opacity: .6; line-height: 1.3; }}
  .lv.on .t {{ opacity: .82; }}
  .note {{ background: #fffbe9; border: 1px solid #f0e0a8; border-radius: 8px; padding: 8px 11px; margin: 10px 0 0; font-size: 11.5px; color: #7a6420; line-height: 1.65; }}
  .turn {{ background: #fff; border-radius: 12px; padding: 13px 15px 11px; margin: 10px 0; border: 2px solid transparent; cursor: pointer; box-shadow: 0 1px 3px rgba(29,58,95,.06); transition: .18s; display: flex; gap: 11px; }}
  .turn:hover {{ box-shadow: 0 3px 12px rgba(29,58,95,.10); }}
  .turn.active {{ border-color: #ffb020; background: #fffdf5; }}
  .play {{ flex: 0 0 40px; height: 40px; border-radius: 50%; border: 0; cursor: pointer; background: #e8eff8; color: #1d3a5f; font-size: 14px; display: flex; align-items: center; justify-content: center; }}
  .turn:hover .play {{ background: #1d3a5f; color: #fff; }}
  .turn.active .play {{ background: #ffb020; color: #fff; }}
  .body-t {{ flex: 1; min-width: 0; }}
  .who {{ display: inline-block; font-size: 11px; font-weight: 700; letter-spacing: .5px; padding: 2px 9px; border-radius: 10px; margin-bottom: 6px; }}
  .who.male {{ background: #e6eff9; color: #1d3a5f; }}
  .who.female {{ background: #fbeee2; color: #a2521f; }}
  .en {{ font-size: 16px; line-height: 2.05; margin: 0 0 6px; overflow-wrap: break-word; word-break: break-word; }}
  .en b {{ background: #ffe27a; color: #4a3400; border-radius: 3px; padding: 1px 3px; font-weight: 700; }}
  .tip {{ font-size: 10.5px; color: #c96a5a; margin: 0 3px 0 1px; }}
  .cn {{ font-size: 12.5px; color: #6b7684; line-height: 1.6; margin: 0; padding-left: 9px; border-left: 3px solid #e3ebf4; }}
  .w {{ cursor: pointer; border-radius: 4px; transition: background .12s, box-shadow .12s; }}
  .phw {{ cursor: pointer; border-bottom: 2px dashed #d98a2b; padding-bottom: 1px; }}
  .phw:hover {{ background: #fff3dd; border-radius: 4px; }}
  .phw.hit {{ background: #ffe1ad; border-radius: 4px; }}
  body.dict-on .w:hover {{ background: #d7e9fc; box-shadow: inset 0 -1px 0 #6f9fd4; }}
  .w.hit {{ background: #bfdcff !important; box-shadow: inset 0 -2px 0 #2c5580 !important; }}
  .pop {{ position: fixed; z-index: 60; width: 306px; max-width: calc(100vw - 20px); max-height: min(72vh, 560px); max-height: min(72dvh, 560px); overflow-y: auto; overscroll-behavior: contain; -webkit-overflow-scrolling: touch; background: #fff; border: 1px solid #dbe4ee; border-radius: 14px; box-shadow: 0 14px 44px rgba(16,36,64,.30); padding: 13px 15px 11px; display: none; left: 0; top: 0; }}
  .pop.show {{ display: block; }}
  .pop .hd {{ display: flex; align-items: center; gap: 6px; }}
  .pop .hw {{ font-size: 20px; font-weight: 800; color: #1d3a5f; letter-spacing: .2px; word-break: break-all; }}
  .pop .tag {{ font-size: 10px; background: #ffe27a; color: #6b4e00; border-radius: 4px; padding: 1px 5px; font-weight: 700; }}
  .pop .spk {{ margin-left: auto; flex: 0 0 30px; height: 30px; border: 0; border-radius: 50%; background: #eef3fa; color: #1d3a5f; cursor: pointer; font-size: 14px; }}
  .pop .spk:hover {{ background: #1d3a5f; color: #fff; }}
  .pop .x {{ flex: 0 0 24px; height: 24px; border: 0; background: transparent; color: #b6c2d1; font-size: 17px; cursor: pointer; }}
  .pop .ph {{ font-size: 12.5px; color: #7b8ba0; margin-top: 4px; font-family: "Segoe UI", Arial, sans-serif; }}
  .pop .mean {{ font-size: 14.5px; color: #243447; line-height: 1.65; margin-top: 8px; }}
  .pop .art {{ position: relative; float: right; width: clamp(4.5rem, 34%, 6.5rem); min-height: 4.5rem; aspect-ratio: 1 / 1; margin: 3px 0 9px 12px; border-radius: 10px; overflow: hidden; background: #f4f7fb; border: 1px solid #e6edf5; cursor: zoom-in; }}
  .pop .art img {{ display: block; width: 100%; height: 100%; object-fit: cover; }}
  .pop .art::after {{ content: "⤢"; position: absolute; right: 4px; bottom: 4px; background: rgba(29,58,95,.6); color: #fff; font-size: 10px; line-height: 1; padding: 3px 5px; border-radius: 5px; }}
  .pop .sub, .pop .form, .pop .hist {{ clear: both; }}
  /* 看大图走独立灯箱：卡片里只留缩略图，图不把词义挤走 */
  .lite {{ position: fixed; inset: 0; z-index: 80; background: rgba(8,16,28,.92); display: none; align-items: center; justify-content: center; }}
  .lite.show {{ display: flex; }}
  .lite img {{ max-width: 92vw; max-height: 86vh; max-height: 86dvh; object-fit: contain; border-radius: 10px; }}
  .lite .lite-x {{ position: absolute; top: calc(10px + env(safe-area-inset-top, 0px)); right: calc(10px + env(safe-area-inset-right, 0px)); width: 44px; height: 44px; border: 0; border-radius: 50%; background: rgba(255,255,255,.18); color: #fff; font-size: 22px; line-height: 1; cursor: pointer; }}
  .pop .pos {{ display: inline-block; font-size: 11px; background: #e6eff9; color: #1d3a5f; border-radius: 4px; padding: 1px 6px; margin-right: 7px; vertical-align: 1px; font-weight: 700; }}
  .pop .sub {{ font-size: 11.8px; color: #7a6420; background: #fffbe9; border: 1px solid #f0e0a8; border-radius: 7px; padding: 6px 9px; margin-top: 9px; line-height: 1.65; }}
  .pop .deriv {{ font-size: 11.8px; color: #2d5a8e; background: #eef4fb; border: 1px solid #cdddf2; border-radius: 7px; padding: 6px 9px; margin-top: 9px; line-height: 1.75; }}
  .pop .deriv b {{ color: #1d3a5f; }}
  .pop .deriv i {{ font-style: normal; color: #6f8db2; font-size: 10.5px; margin: 0 3px 0 2px; }}
  .pop .deriv .sep {{ color: #b6c8de; margin: 0 5px; }}
  .pop .form {{ font-size: 11.5px; color: #8b98a8; margin-top: 7px; }}
  .pop .hist {{ font-size: 11px; color: #95a3b4; margin-top: 9px; border-top: 1px dashed #e3ebf4; padding-top: 7px; line-height: 1.9; }}
  .pop .hist em {{ font-style: normal; color: #4a6280; cursor: pointer; background: #f1f6fb; border-radius: 4px; padding: 1px 5px; margin: 0 2px; }}
  .pop .hist em:hover {{ background: #dceafc; }}
  .tips {{ background: #fff; border-radius: 12px; padding: 15px 17px; margin: 16px 0 0; box-shadow: 0 1px 3px rgba(29,58,95,.06); }}
  .tips h2 {{ font-size: 14px; color: #1d3a5f; margin: 0 0 9px; }}
  .tips ol {{ margin: 0; padding-left: 19px; font-size: 12.8px; line-height: 1.9; color: #3f4a57; }}
  .tips b {{ color: #1d3a5f; }}
  .chain {{ margin-top: 11px; background: #1d3a5f; color: #ffd9b8; border-radius: 8px; padding: 9px 11px; font-size: 11.3px; text-align: center; line-height: 2; }}
  .now {{ position: fixed; bottom: 0; left: 0; right: 0; z-index: 30; background: #1d3a5f; color: #fff; padding: 9px calc(15px + env(safe-area-inset-right, 0px)) calc(9px + env(safe-area-inset-bottom, 0px)) calc(15px + env(safe-area-inset-left, 0px)); font-size: 12.5px; display: flex; align-items: center; gap: 9px; box-shadow: 0 -2px 14px rgba(29,58,95,.20); }}
  .now .dot {{ width: 8px; height: 8px; border-radius: 50%; background: #ffb020; flex: 0 0 8px; }}
  .now .txt {{ flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; opacity: .95; }}
  .now button {{ background: rgba(255,255,255,.15); color: #fff; border: 0; border-radius: 14px; padding: 5px 11px; font-size: 12px; cursor: pointer; font-family: inherit; }}
  .btn, .seg button, .lv, .turn, .w, .pop .spk, .pop .x {{ touch-action: manipulation; }}
  /* 平板及以下：略收边距 */
  @media (max-width: 900px) {{
    .wrap {{ padding: 0 12px; }}
    .head {{ padding: 18px 0 15px; }}
  }}
  /* 手机：控件紧凑、弹窗改底部抽屉 */
  @media (max-width: 620px) {{
    body {{ padding-bottom: calc(92px + env(safe-area-inset-bottom, 0px)); }}
    .head h1 {{ font-size: 18px; }}
    .head p {{ font-size: 12.5px; }}
    .bar {{ padding: 7px 0; }}
    .row {{ gap: 6px; }}
    .btn {{ padding: 8px 12px; font-size: 12.5px; }}
    .seg button {{ padding: 8px 10px; font-size: 12px; }}
    .levels {{ grid-template-columns: repeat(2, 1fr); gap: 7px; }}
    .turn {{ padding: 11px 12px 9px; gap: 9px; }}
    .en {{ font-size: 15px; line-height: 2.1; }}
    .pop {{ left: 8px !important; right: 8px; top: auto !important; bottom: calc(64px + env(safe-area-inset-bottom, 0px)); width: auto; max-width: none; max-height: min(70vh, 560px); border-radius: 16px; }}
    .pop .art {{ margin: 2px 0 7px 10px; }}
  }}
  /* 小屏手机（iPhone SE 一类） */
  @media (max-width: 400px) {{
    .wrap {{ padding: 0 10px; }}
    .head h1 {{ font-size: 17px; }}
    .en {{ font-size: 14.5px; line-height: 2.05; }}
  }}
  /* 触摸设备：热区放大到能点准，去掉鼠标悬停的粘滞高亮 */
  @media (pointer: coarse) {{
    .btn {{ padding: 10px 15px; }}
    .seg button {{ padding: 10px 12px; }}
    .play {{ flex-basis: 44px; height: 44px; }}
    .pop .spk {{ flex-basis: 34px; height: 34px; }}
    .pop .x {{ flex-basis: 30px; height: 30px; }}
    .btn:hover {{ background: #fff; }}
    .lv:hover {{ border-color: #dbe4ee; }}
    .turn:hover {{ box-shadow: 0 1px 3px rgba(29,58,95,.06); }}
    .turn:hover .play {{ background: #e8eff8; color: #1d3a5f; }}
  }}
  /* 宽屏桌面：内容仍居中，只把行距放宽一点 */
  @media (min-width: 1100px) {{
    .wrap {{ max-width: 900px; }}
    .en {{ font-size: 16.5px; }}
  }}
</style>
</head>
<body class="dict-on">

<div class="head">
  <div class="wrap">
    <h1>{title}</h1>
    <p>{subtitle}</p>
    <div class="cast">{cast}<span>点任意单词查释义</span></div>
  </div>
</div>

<div class="bar">
  <div class="wrap">
    <div class="row">
      <button class="btn primary" id="playAll">▶ 全文连播</button>
      <button class="btn" id="stopAll">■ 停止</button>
      <button class="btn dict on" id="dictBtn">🔍 点词查义：开</button>
      <span class="lab" style="margin-left:auto">声部</span>
      <div class="seg" id="whoSeg"></div>
      <span class="lab">单句</span>
      <div class="seg" id="loopSeg">
        <button data-l="1" class="on">1×</button>
        <button data-l="2">2×</button>
        <button data-l="3">3×</button>
      </div>
    </div>
  </div>
</div>

{scene}

<div class="wrap">
  <div class="levels" id="levels"></div>
  <div class="note">标注的是<b>纯语音速度</b>（不含句间停顿）。考试音频几乎不留停顿，同样词/分下听着更赶；这里保留完整停顿，实际听感比数字从容。</div>
</div>

<div class="wrap" id="list"></div>

<div class="wrap">
  <div class="tips">
    <h2>四档怎么用</h2>
    <ol>{tips}</ol>
    <div class="chain">{chain}</div>
  </div>
</div>

<div class="pop" id="pop">
  <div class="hd">
    <span class="hw" id="popHw"></span>
    <span class="tag" id="popTag" style="display:none">目标词</span>
    <button class="spk" id="popSpk" title="朗读这个词">🔊</button>
    <button class="x" id="popX" title="关闭">×</button>
  </div>
  <div class="art" id="popArt" style="display:none"><img id="popArtImg" alt="词义示意图"></div>
  <div class="ph" id="popPh"></div>
  <div class="mean" id="popMean"></div>
  <div class="sub" id="popSub" style="display:none"></div>
  <div class="deriv" id="popDeriv" style="display:none"></div>
  <div class="form" id="popForm"></div>
  <div class="hist" id="popHist" style="display:none"></div>
</div>

<div class="lite" id="lite" role="dialog" aria-modal="true" aria-label="词义图">
  <button class="lite-x" id="liteX" aria-label="关闭">×</button>
  <img id="liteImg" alt="词义示意图">
</div>

<div class="now">
  <span class="dot"></span>
  <span class="txt" id="nowTxt">选一个档位，再点任意一句</span>
  <button id="prevBtn">上一句</button>
  <button id="nextBtn">下一句</button>
</div>

<script>
const LINES = {payload};
const LEVELS = {levels};
const DICT = {words};
const WAU = {word_audio};
const PHR = {phrases};
let curPhrase = null;
const TARGET = new Set({target});

/* 音频播放层：先用 <audio> + Blob URL，播不出来自动切 Web Audio 解码 */
const AP = {{
  mode: 'tag',
  urls: new Map(),
  bufs: new Map(),
  ctx: null,
  tag: new Audio(),
  node: null,
  timer: 0,
  token: 0,

  bytes(uri) {{
    const bin = atob(uri.slice(uri.indexOf(',') + 1));
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }},

  mime(uri) {{
    return uri.slice(5, uri.indexOf(',')).split(';')[0] || 'audio/mpeg';
  }},

  srcOf(uri) {{
    if (!uri || uri.indexOf('data:') !== 0) return uri || '';
    if (this.urls.has(uri)) return this.urls.get(uri);
    let url = uri;
    try {{
      url = URL.createObjectURL(new Blob([this.bytes(uri)], {{ type: this.mime(uri) }}));
    }} catch (e) {{}}
    this.urls.set(uri, url);
    return url;
  }},

  unlock() {{
    const AC = window.AudioContext || window.webkitAudioContext;
    if (this.ctx) {{
      if (this.ctx.state === 'suspended') this.ctx.resume();
      return;
    }}
    if (!AC) return;
    try {{
      this.ctx = new AC();
      if (this.ctx.state === 'suspended') this.ctx.resume();
    }} catch (e) {{}}
  }},

  stop() {{
    this.token++;
    clearTimeout(this.timer);
    if (this.node) {{ try {{ this.node.onended = null; this.node.stop(0); }} catch (e) {{}} this.node = null; }}
    try {{ this.tag.pause(); }} catch (e) {{}}
  }},

  viaWebAudio(uri, done, fail) {{
    const my = this.token;
    this.unlock();
    if (!this.ctx) {{ fail && fail(); return; }}
    const load = () => {{
      const hit = this.bufs.get(uri);
      if (hit) return hit;
      return new Promise((res, rej) => {{
        let ab;
        try {{ ab = this.bytes(uri).buffer; }} catch (e) {{ rej(e); return; }}
        const p = this.ctx.decodeAudioData(ab, res, rej);
        if (p && p.then) p.then(res, rej);
      }}).then(buf => {{
        this.bufs.set(uri, buf);
        if (this.bufs.size > 6) this.bufs.delete(this.bufs.keys().next().value);
        return buf;
      }});
    }};
    Promise.resolve(load()).then(buf => {{
      if (my !== this.token) return;
      const node = this.ctx.createBufferSource();
      node.buffer = buf;
      node.connect(this.ctx.destination);
      node.onended = () => {{ if (my === this.token && done) done(); }};
      node.start(0);
      this.node = node;
    }}).catch(() => {{ if (my === this.token && fail) fail(); }});
  }},

  play(uri, done, fail) {{
    this.stop();
    const my = this.token;
    if (!uri) {{ fail && fail(); return; }}
    if (this.mode === 'wa') {{ this.viaWebAudio(uri, done, fail); return; }}

    const el = this.tag;
    const giveUp = (why) => {{
      if (my !== this.token) return;
      clearTimeout(this.timer);
      try {{ el.pause(); }} catch (e) {{}}
      if (why === 'not-allowed') {{ fail && fail(); return; }}
      this.mode = 'wa';
      this.viaWebAudio(uri, done, fail);
    }};

    el.onplaying = () => {{ if (my === this.token) clearTimeout(this.timer); }};
    el.onended = () => {{ if (my === this.token && done) done(); }};
    el.onerror = () => giveUp('error');
    el.src = this.srcOf(uri);
    const p = el.play();
    if (p && p.catch) {{
      p.catch(e => giveUp(e && e.name === 'NotAllowedError' ? 'not-allowed' : 'reject'));
    }}
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {{
      if (my !== this.token) return;
      if (!el.currentTime) giveUp('silent');
    }}, 1500);
  }}
}};

/* iOS 只认用户手势里创建的音频上下文，第一次点击就建好它 */
document.addEventListener('click', function () {{ AP.unlock(); }}, true);

let lv = LEVELS[1] || LEVELS[0];
let whoFilter = 'all';
let loopN = 1;
let queue = [];
let qi = 0;
let playingAll = false;
let curIndex = -1;
let loopLeft = 1;
let playToken = 0;
let dictOn = true;
let curWordEl = null;
let history = [];

const listEl = document.getElementById('list');
const nowTxt = document.getElementById('nowTxt');
const lvEl = document.getElementById('levels');
const pop = document.getElementById('pop');
const popHw = document.getElementById('popHw');
const popTag = document.getElementById('popTag');
const popPh = document.getElementById('popPh');
const popMean = document.getElementById('popMean');
const popSub = document.getElementById('popSub');
const popDeriv = document.getElementById('popDeriv');
const popForm = document.getElementById('popForm');
const popHist = document.getElementById('popHist');
const popArt = document.getElementById('popArt');
const popArtImg = document.getElementById('popArtImg');

LEVELS.forEach((L, k) => {{
  const d = document.createElement('div');
  d.className = 'lv' + ((LEVELS[1] ? k === 1 : k === 0) ? ' on' : '');
  d.innerHTML = `<div class="n">${{L.name}}</div><div class="w">${{L.wpm}} 词/分</div><div class="t">${{L.ref || ''}}</div>`;
  d.addEventListener('click', () => setLevel(k));
  lvEl.appendChild(d);
}});

function setLevel(k) {{
  lv = LEVELS[k];
  [...lvEl.children].forEach((x, i) => x.classList.toggle('on', i === k));
  refreshNow();
  if (playingAll) playAll();
  else if (curIndex >= 0) {{ playToken++; startAudio(curIndex, playToken, false); }}
}}

function refreshNow() {{
  nowTxt.textContent = `${{lv.name}}档 · 语音 ${{lv.wpm}} 词/分 · 句间停 ${{(lv.pause / 1000).toFixed(2)}} 秒`;
}}

const whoKeys = [...new Set(LINES.map(l => l.who))];
const whoSeg = document.getElementById('whoSeg');
const allBtn = document.createElement('button');
allBtn.dataset.w = 'all';
allBtn.textContent = '全部';
allBtn.className = 'on';
whoSeg.appendChild(allBtn);
whoKeys.forEach(k => {{
  const b = document.createElement('button');
  b.dataset.w = k;
  const hit = LINES.find(l => l.who === k);
  b.textContent = hit ? hit.label.split(' · ')[0] : k;
  whoSeg.appendChild(b);
}});

LINES.forEach((l, i) => {{
  const d = document.createElement('div');
  d.className = 'turn';
  d.innerHTML = `<button class="play">▶</button>
    <div class="body-t">
      <span class="who ${{l.gender}}">${{l.label}}</span>
      <p class="en">${{l.en}}</p>
      <p class="cn">${{l.cn}}</p>
    </div>`;
  d.addEventListener('click', () => {{ if (playingAll) stopAll(); playOne(i); }});
  listEl.appendChild(d);
}});

const cards = () => Array.from(listEl.children);

function gapBetween(a, b) {{
  return LINES[a].who === LINES[b].who ? lv.pause : Math.round(lv.pause * 1.6);
}}

function markActive(i) {{
  cards().forEach((c, k) => c.classList.toggle('active', k === i));
  if (i >= 0) {{
    const c = cards()[i];
    const r = c.getBoundingClientRect();
    if (r.top < 130 || r.bottom > window.innerHeight - 60) c.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
    nowTxt.textContent = LINES[i].label.split(' · ')[0] + '：' + LINES[i].en.replace(/<[^>]+>/g, '');
  }}
}}

function playOne(i) {{
  playToken++;
  curIndex = i; loopLeft = loopN;
  markActive(i);
  startAudio(i, playToken, false);
}}

function startAudio(i, my, cont) {{
  if (!LINES[i][lv.code]) {{ nowTxt.textContent = '这一句缺少该档位音频'; return; }}
  AP.play(LINES[i][lv.code], () => {{
    if (my !== playToken) return;
    loopLeft--;
    if (loopLeft > 0) {{ startAudio(i, my, cont); return; }}
    if (cont) advance(my);
  }}, () => {{
    if (my !== playToken) return;
    nowTxt.textContent = '⚠️ 这一句播不出来，点一下页面再试';
  }});
}}

function buildQueue() {{
  queue = [];
  LINES.forEach((l, i) => {{ if (whoFilter === 'all' || l.who === whoFilter) queue.push(i); }});
  qi = 0;
}}

function advance(my) {{
  if (my !== playToken) return;
  const cur = queue[qi];
  if (qi + 1 >= queue.length) {{ playingAll = false; syncBtn(); markActive(-1); nowTxt.textContent = '整段听完 ✔ 换个档位再试一遍'; return; }}
  const nxt = queue[qi + 1];
  setTimeout(() => {{
    if (my !== playToken) return;
    qi++;
    curIndex = nxt;
    markActive(nxt);
    loopLeft = 1;
    startAudio(nxt, my, true);
  }}, gapBetween(cur, nxt));
}}

function playAll() {{
  playToken++;
  buildQueue();
  playingAll = true; syncBtn();
  curIndex = queue[0];
  markActive(curIndex);
  loopLeft = 1;
  startAudio(curIndex, playToken, true);
}}

function stopAll() {{
  playToken++;
  playingAll = false; syncBtn();
  AP.stop();
  markActive(-1);
  nowTxt.textContent = '已停止';
}}

function syncBtn() {{
  document.getElementById('playAll').textContent = playingAll ? '⏸ 暂停' : '▶ 全文连播';
}}

document.getElementById('playAll').addEventListener('click', () => playingAll ? stopAll() : playAll());
document.getElementById('stopAll').addEventListener('click', stopAll);

whoSeg.addEventListener('click', e => {{
  const b = e.target.closest('button'); if (!b) return;
  whoFilter = b.dataset.w;
  [...e.currentTarget.children].forEach(x => x.classList.toggle('on', x === b));
  if (playingAll) playAll();
}});

document.getElementById('loopSeg').addEventListener('click', e => {{
  const b = e.target.closest('button'); if (!b) return;
  loopN = parseInt(b.dataset.l, 10);
  [...e.currentTarget.children].forEach(x => x.classList.toggle('on', x === b));
}});

function step(dir) {{
  playToken++;
  const from = curIndex >= 0 ? curIndex : (dir > 0 ? -1 : LINES.length);
  let idx = -1;
  for (let k = from + dir; k >= 0 && k < LINES.length; k += dir) {{
    if (whoFilter === 'all' || LINES[k].who === whoFilter) {{ idx = k; break; }}
  }}
  playOne(idx >= 0 ? idx : (curIndex >= 0 ? curIndex : 0));
}}
document.getElementById('prevBtn').addEventListener('click', () => step(-1));
document.getElementById('nextBtn').addEventListener('click', () => step(1));

document.addEventListener('keydown', e => {{
  if (e.code === 'Escape') {{ hidePop(); return; }}
  if (e.target && /INPUT|TEXTAREA/.test(e.target.tagName)) return;
  if (e.code === 'Space') {{ e.preventDefault(); playingAll ? stopAll() : playAll(); }}
  if (e.code === 'ArrowRight') step(1);
  if (e.code === 'ArrowLeft') step(-1);
}});

function lemmas(w) {{
  const out = [w];
  const add = x => {{ if (x && x.length > 1 && out.indexOf(x) < 0) out.push(x); }};
  if (/ies$/.test(w)) add(w.slice(0, -3) + 'y');
  if (/es$/.test(w)) add(w.slice(0, -2));
  if (/s$/.test(w) && !/ss$/.test(w)) add(w.slice(0, -1));
  if (/ed$/.test(w)) {{ add(w.slice(0, -2)); add(w.slice(0, -1)); if (/(.)\\1ed$/.test(w)) add(w.slice(0, -3)); }}
  if (/ing$/.test(w)) {{ add(w.slice(0, -3)); add(w.slice(0, -3) + 'e'); if (/(.)\\1ing$/.test(w)) add(w.slice(0, -4)); }}
  if (/ly$/.test(w)) add(w.slice(0, -2));
  return out;
}}

function lookup(w) {{
  for (const c of lemmas(w)) if (DICT[c]) return {{ key: c, e: DICT[c] }};
  return null;
}}

function openWord(el) {{
  const w = el.dataset.w;
  const found = lookup(w);
  curWordEl = el;
  curPhrase = null;
  document.querySelectorAll('.w.hit, .phw.hit').forEach(x => x.classList.remove('hit'));
  el.classList.add('hit');

  if (!found) {{
    popHw.textContent = w;
    popTag.style.display = 'none';
    popPh.textContent = '';
    popMean.innerHTML = '<span style="color:#a0aab6">这个词条暂未收录</span>';
    popSub.style.display = 'none';
    popDeriv.style.display = 'none';
    popForm.textContent = '';
    popArt.style.display = 'none';
  }} else {{
    const e = found.e;
    popHw.textContent = w;
    popTag.style.display = TARGET.has(found.key) ? 'inline-block' : 'none';
    popPh.textContent = e.ph || '';
    let mean = e.pos ? `<span class="pos">${{e.pos}}</span>` : '';
    mean += e.cn || '';
    popMean.innerHTML = mean;
    if (e.img) {{ popArt.style.display = 'block'; popArtImg.src = e.img; }}
    else popArt.style.display = 'none';
    popForm.textContent = e.form ? `词形：${{e.form}}` : '';
    if (e.note) {{ popSub.style.display = 'block'; popSub.innerHTML = `<b>用法</b>　${{e.note}}`; }}
    else popSub.style.display = 'none';
    if (e.deriv && e.deriv.length) {{ popDeriv.style.display = 'block'; popDeriv.innerHTML = '<b>派生</b>　' + e.deriv.map(d => `<b>${{d.w}}</b><i>${{d.pos || ''}}</i>${{d.cn || ''}}`).join('<span class="sep">·</span>'); }}
    else popDeriv.style.display = 'none';
    if (history[0] !== found.key) {{ history.unshift(found.key); history = history.slice(0, 6); }}
  }}

  if (history.length > 1) {{
    popHist.style.display = 'block';
    popHist.innerHTML = '查过：' + history.map(k => `<em data-k="${{k}}">${{k}}</em>`).join('');
  }} else popHist.style.display = 'none';

  pop.classList.add('show');
  place(el);
}}

function openPhrase(el) {{
  const key = el.dataset.ph;
  const p = PHR[key];
  curPhrase = key;
  document.querySelectorAll('.w.hit, .phw.hit').forEach(x => x.classList.remove('hit'));
  el.classList.add('hit');
  popHw.textContent = el.textContent;
  popTag.style.display = 'none';
  popPh.textContent = '';
  popMean.innerHTML = '<span class="pos">搭配</span>' + (p && p.cn ? p.cn : '');
  if (p && p.note) {{ popSub.style.display = 'block'; popSub.innerHTML = `<b>搭配</b>　${{p.note}}`; }}
  else popSub.style.display = 'none';
  popDeriv.style.display = 'none';
  popForm.textContent = '';
  popArt.style.display = 'none';
  popHist.style.display = 'none';
  pop.classList.add('show');
  place(el);
}}

function place(el) {{
  if (window.innerWidth <= 620) {{ pop.style.left = pop.style.top = ''; return; }}
  const r = el.getBoundingClientRect();
  const w = pop.offsetWidth, h = pop.offsetHeight;
  let left = r.left + r.width / 2 - w / 2;
  left = Math.max(10, Math.min(left, window.innerWidth - w - 10));
  let top = r.bottom + 8;
  if (top + h > window.innerHeight - 66) top = r.top - h - 8;
  if (top < 10) top = 10;
  pop.style.left = left + 'px';
  pop.style.top = top + 'px';
}}

function hidePop() {{
  pop.classList.remove('show');
  document.querySelectorAll('.w.hit, .phw.hit').forEach(x => x.classList.remove('hit'));
  curWordEl = null;
  curPhrase = null;
}}

function speak(w) {{
  const found = lookup(w);
  const key = found ? found.key : w;
  const src = WAU[key] || WAU[w];
  if (src) {{
    if (playingAll) {{ playingAll = false; syncBtn(); markActive(-1); }}
    AP.play(src, null, null);
    return;
  }}
  if (window.speechSynthesis) {{
    const u = new SpeechSynthesisUtterance(w);
    u.lang = 'en-US';
    u.rate = 0.9;
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  }}
}}

document.addEventListener('click', e => {{
  const pEl = e.target.closest('.phw');
  if (pEl) {{ e.stopPropagation(); e.preventDefault(); openPhrase(pEl); return; }}
  const wEl = e.target.closest('.w');
  if (wEl && dictOn) {{ e.stopPropagation(); e.preventDefault(); openWord(wEl); return; }}
  if (e.target.closest('.lite')) return;
  if (!e.target.closest('.pop')) hidePop();
}}, true);

document.getElementById('popX').addEventListener('click', hidePop);
// 卡片里只放缩略图，点开走灯箱看大图（Esc / 点遮罩 / 右上 × 都能关）
const lite = document.getElementById('lite');
const liteImg = document.getElementById('liteImg');
function closeLite() {{ lite.classList.remove('show'); }}
popArt.addEventListener('click', e => {{
  if (popArt.style.display === 'none' || !popArtImg.src) return;
  e.stopPropagation();
  liteImg.src = popArtImg.src;
  lite.classList.add('show');
}});
lite.addEventListener('click', e => {{ if (e.target === lite) closeLite(); }});
document.getElementById('liteX').addEventListener('click', closeLite);
document.addEventListener('keydown', e => {{
  if (e.key === 'Escape') {{ closeLite(); hidePop(); }}
}});
document.getElementById('popSpk').addEventListener('click', () => {{
  if (curPhrase && PHR[curPhrase] && PHR[curPhrase].audio) {{ AP.play(PHR[curPhrase].audio, null, null); return; }}
  const w = popHw.textContent; if (w) speak(w);
}});
popHist.addEventListener('click', e => {{
  const t = e.target.closest('em'); if (!t) return;
  const el = document.querySelector(`.w[data-w="${{t.dataset.k}}"]`);
  if (el) openWord(el);
}});

const dictBtn = document.getElementById('dictBtn');
dictBtn.addEventListener('click', () => {{
  dictOn = !dictOn;
  document.body.classList.toggle('dict-on', dictOn);
  dictBtn.classList.toggle('on', dictOn);
  dictBtn.textContent = dictOn ? '🔍 点词查义：开' : '🔍 点词查义：关';
  if (!dictOn) hidePop();
  nowTxt.textContent = dictOn ? '点任意英文单词即可查释义' : '点词查义已关闭，点句子照常播放';
}});

window.addEventListener('scroll', () => {{ if (curWordEl && pop.classList.contains('show')) place(curWordEl); }}, {{ passive: true }});
window.addEventListener('resize', () => {{ if (curWordEl && pop.classList.contains('show')) place(curWordEl); }});

refreshNow();
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="打包单文件听读网页")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--audio", type=Path, required=True, help="音频目录")
    parser.add_argument("--out", type=Path, required=True, help="输出目录")
    parser.add_argument("--allow-missing", action="store_true", help="缺音频也生成，播放时跳过")
    args = parser.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    payload, missing = build(spec, args.audio, args.allow_missing)

    if missing and not args.allow_missing:
        print(json.dumps({
            "ok": False,
            "error": "句子音频不完整，请先运行 make_audio.py",
            "missing_count": len(missing),
            "missing_sample": missing[:6],
        }, ensure_ascii=False))
        return 5

    args.out.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w\- ]+", "", spec["title"]).strip() or "vocab"
    page = args.out / f"{stem}-听读页.html"
    page.write_text(html_page(spec, payload), encoding="utf-8")

    print(json.dumps({
        "ok": True,
        "html": str(page),
        "size_mb": round(page.stat().st_size / 1024 / 1024, 2),
        "lines": len(payload["lines"]),
        "words": len(payload["words"]),
        "word_audio": len(payload["wordAudio"]),
        "images": (payload.get("images") or {}).get("count", 0),
        "images_from": (payload.get("images") or {}).get("from", "none"),
        "missing_audio": len(missing),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
