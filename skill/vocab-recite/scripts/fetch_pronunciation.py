#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真人单词发音：从有道词典音库抓单词读音，缓存到本地，供生词卡使用。

为什么不用整段 TTS：合成音读单词时，重音和弱读常被拉平；词典音是母语者实录，
更适合「听音记词」。但词典音只有**单词**，没有整句——短语和对话仍走 Edge TTS。

为什么不走 dictionaryapi.dev：那个接口返回的音频地址长期 404（王陆听写 App 里的
「词典发音」也因此在网页上一直回退到合成音）。有道这条链路实测稳定。

用法：
  fetch_pronunciation.py --spec spec.json          # 为材料里的每个词取音
  fetch_pronunciation.py accommodation schedule    # 单独取几个词
  fetch_pronunciation.py --stats
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
CACHE = SKILL_ROOT / ".cache" / "pron"
INDEX = SKILL_ROOT / ".cache" / "pron" / "index.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122"}
ACCENTS = {"uk": 1, "us": 2}
URL = "https://dict.youdao.com/dictvoice?audio={}&type={}"

# MP3 帧长表（mpeg1 layer3 常用码率），用于估算时长
_BITRATES = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_SR = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def mp3_seconds(path: Path) -> float:
    """按帧累加估算时长。词典音多为 CBR，这样算和实际差不到 20ms。"""
    data = path.read_bytes()
    i, total, n = 0, 0.0, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF or (data[i + 1] & 0xE0) != 0xE0:
            i += 1
            continue
        ver = (data[i + 1] >> 3) & 0x03
        br = _BITRATES[(data[i + 2] >> 4) & 0x0F]
        sr_idx = (data[i + 2] >> 2) & 0x03
        if ver == 1 or br == 0 or sr_idx == 3:
            i += 1
            continue
        sr = _SR.get(ver, [44100])[sr_idx]
        spf = 1152 if ver == 3 else 576
        total += spf / sr
        i += int(144 * br * 1000 / sr) or 1
    return round(total, 3)


def load_index() -> dict:
    if INDEX.exists():
        try:
            return json.loads(INDEX.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {}


def save_index(idx: dict) -> None:
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


def fetch_one(word: str, accent: str = "uk", force: bool = False) -> dict | None:
    """取一个词的真人读音，返回 {path, sec} 或 None。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    safe = word.replace("'", "_").replace("/", "_").strip()
    target = CACHE / f"{safe}_{accent}.mp3"
    if target.exists() and target.stat().st_size > 2000 and not force:
        return {"path": str(target), "sec": mp3_seconds(target)}
    url = URL.format(urllib.parse.quote(word), ACCENTS[accent])
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=20) as r:
                blob = r.read()
            # 有道对不认识的词会返回极短的静音/错误包，按体积挡掉
            if len(blob) < 2000:
                return None
            # 原子落盘：run_all 里预热进程和合成进程可能同时抓同一个词，
            # 直接 write_bytes 会让两边交错写同一个文件，产出坏 mp3。
            tmp = target.with_suffix(".mp3.part")
            tmp.write_bytes(blob)
            os.replace(tmp, target)
            return {"path": str(target), "sec": mp3_seconds(target)}
        except Exception:
            if attempt == 1:
                return None
            time.sleep(0.6)
    return None


def run_words(words: list[str], accent: str, force: bool) -> dict:
    idx = load_index()
    ok, fail = [], []
    for w in words:
        if not w or " " in w:          # 短语没有词典音，交给 TTS
            continue
        hit = fetch_one(w, accent, force)
        if hit:
            idx[f"{w.lower()}|{accent}"] = {"path": Path(hit["path"]).name,
                                            "sec": hit["sec"]}
            ok.append(w)
        else:
            fail.append(w)
    save_index(idx)
    print(f"真人发音：{len(ok)} 命中 / {len(fail)} 缺失"
          f"（缺失的走合成音）")
    if fail:
        print("  缺：" + " ".join(fail[:20]) + ("…" if len(fail) > 20 else ""))
    return {"ok": ok, "fail": fail}


def main() -> None:
    ap = argparse.ArgumentParser(description="抓真人单词发音（有道词典音库）")
    ap.add_argument("words", nargs="*")
    ap.add_argument("--spec", help="从 spec.json 里取所有目标词")
    ap.add_argument("--accent", default="uk", choices=list(ACCENTS))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.stats:
        idx = load_index()
        files = list(CACHE.glob("*.mp3")) if CACHE.exists() else []
        total = sum(f.stat().st_size for f in files) / 1048576
        print(f"缓存 {len(files)} 个音频，{total:.1f}MB")
        return

    words = list(args.words)
    if args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        words += [w["w"] for w in spec.get("words", []) if w.get("w")]
    if not words:
        ap.print_help()
        sys.exit(2)
    res = run_words(words, args.accent, args.force)
    if args.json:
        print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
