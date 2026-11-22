#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 spec 生成两类音频：整句（多档语速、按角色分音色）和单词（供网页点词发音）。

句子音频只做减速或原速，不做加速；快慢差异主要由播放器的句间停顿承担。
实测语速写入 wpm.json，供网页显示真实数字。

合成走并发（默认 8 路），已合成的音频按「文本+音色+语速」签名缓存，
改一句重跑时只补那一句。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent


def mp3_seconds(path: Path) -> float:
    """真人音时长估算（按帧累加）。词典音多为 CBR，误差在 20ms 内。"""
    try:
        import fetch_pronunciation as fp
        return fp.mp3_seconds(path)
    except Exception:
        return 0.8          # 拿不到就当一句话的默认时长，不影响拼接

# edge_tts 延迟导入：全命中缓存（改一句之外的重跑）时根本不合成，而 import 它要约 4 秒，
# 不该每次重跑都白花。真正要合成时由 _load_tts() 按需加载。
edge_tts = None


def _load_tts():
    global edge_tts
    if edge_tts is None:
        import edge_tts as mod
        edge_tts = mod
    return edge_tts


def _tts_available() -> bool:
    """只探测包是否装了，不真正 import（find_spec 很快）。"""
    from importlib.util import find_spec
    try:
        return find_spec("edge_tts") is not None
    except (ImportError, ValueError):
        return False

RETRIES = 3
# 实测：8→2.7 段/秒、16→6.2、24→8.8、32→13.7、48→12.9、64→5.4（限流）
# 32 是吞吐拐点，再往上反而变慢，所以定在这里。
CONCURRENCY = 32
MANIFEST = ".audio_manifest.json"
DEFAULT_LEVELS = [
    {"code": "follow", "name": "跟读", "pause_ms": 1200, "ref": "练习速度", "rate": {"male": -21, "female": -18}},
    {"code": "cet4", "name": "四级", "pause_ms": 700, "ref": "四级听力 120-140", "rate": {"male": -13, "female": -9}},
    {"code": "cet6", "name": "六级", "pause_ms": 500, "ref": "六级听力 140-160", "rate": {"male": -7, "female": -2}},
    {"code": "ielts", "name": "雅思", "pause_ms": 350, "ref": "雅思真题 150-170", "rate": {"male": -3, "female": 0}},
]


def pct(value: int) -> str:
    return f"{value:+d}%"


def plain(text: str) -> str:
    return text.replace("[[", "").replace("]]", "")


def sig_of(text: str, voice: str, rate: str) -> str:
    """文本、音色、语速任一变化都要重合成，用签名判断而不是时间戳。"""
    return hashlib.sha1(f"{text}\x00{voice}\x00{rate}".encode("utf-8")).hexdigest()[:16]


def load_manifest(out: Path) -> dict:
    path = out / MANIFEST
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
    return {}


def save_manifest(out: Path, data: dict) -> None:
    (out / MANIFEST).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def cached(target: Path, manifest: dict, sig: str, key: str | None = None) -> float | None:
    entry = manifest.get(key or target.name)
    if not entry or entry.get("sig") != sig:
        return None
    if not target.exists() or target.stat().st_size <= 1000:
        return None
    seconds = entry.get("sec")
    return float(seconds) if isinstance(seconds, (int, float)) and seconds > 0 else None


async def render(text: str, voice: str, rate: str, path: Path) -> float:
    """返回该段语音时长（秒），失败返回 0。"""
    tts = _load_tts()
    for attempt in range(RETRIES):
        try:
            end, chunks = 0.0, []
            async for chunk in tts.Communicate(text, voice, rate=rate).stream():
                if chunk["type"] == "audio":
                    chunks.append(chunk["data"])
                elif chunk["type"] == "SentenceBoundary":
                    end = max(end, (chunk["offset"] + chunk["duration"]) / 1e7)
            if chunks and end > 0:
                path.write_bytes(b"".join(chunks))
                return end
        except Exception:
            await asyncio.sleep(1.5)
    return 0.0


async def run_sentences(spec: dict, levels: list, out: Path, concurrency: int,
                        manifest: dict | None = None) -> tuple[dict, list]:
    owns_manifest = manifest is None
    if owns_manifest:
        manifest = load_manifest(out)
    semaphore = asyncio.Semaphore(concurrency)
    failed: list[str] = []
    jobs = []

    for level in levels:
        for index, line in enumerate(spec["lines"], start=1):
            speaker = spec["speakers"][line["who"]]
            gender = speaker.get("gender", "male")
            rate = pct(level["rate"].get(gender, level["rate"].get("male", 0)))
            text = plain(line["en"])
            target = out / f"l{index:02d}_{line['who']}_{level['code']}.mp3"
            jobs.append({
                "code": level["code"], "target": target, "text": text,
                "voice": speaker["voice"], "rate": rate,
                "words": len(text.split()), "sig": sig_of(text, speaker["voice"], rate),
            })

    async def worker(job: dict) -> None:
        target = job["target"]
        async with semaphore:
            seconds = cached(target, manifest, job["sig"])
            if seconds is None:
                seconds = await render(job["text"], job["voice"], job["rate"], target)
                if seconds > 0:
                    manifest[target.name] = {"sig": job["sig"], "sec": round(seconds, 3)}
                else:
                    failed.append(target.name)
                    return
        job["seconds"] = seconds

    await asyncio.gather(*(worker(job) for job in jobs))

    # 失败的多数是瞬时抖动，整批跑完再补一轮，省得让人再手动跑一次
    if failed:
        names = set(failed)
        failed.clear()
        await asyncio.gather(*(worker(job) for job in jobs if job["target"].name in names))

    wpm: dict[str, float] = {}
    for level in levels:
        group = [j for j in jobs if j["code"] == level["code"] and j.get("seconds")]
        words = sum(j["words"] for j in group)
        seconds = sum(j["seconds"] for j in group)
        wpm[level["code"]] = round(words / seconds * 60, 1) if seconds else 0

    if owns_manifest:
        save_manifest(out, manifest)
    return wpm, failed


def real_pron(word: str) -> Path | None:
    """生词卡的真人读音（有道词典音库，由 fetch_pronunciation.py 预抓）。

    单词优先用真人音：合成音读单字时常把重音拉平，词典音更适合听音记词。
    整句/短语不在这里处理——词典没有句子音频，仍走 TTS。
    """
    base = SKILL_ROOT / ".cache" / "pron"
    if not base.exists():
        return None
    for accent in ("uk", "us"):
        p = base / f"{word.replace(chr(39), '_')}_{accent}.mp3"
        if p.exists() and p.stat().st_size > 2000:
            return p
    return None


def _install_real(src: Path, target: Path) -> float:
    """把真人音放进产物目录并返回时长（在线程池里跑，别占事件循环）。"""
    shutil.copyfile(src, target)
    return mp3_seconds(src)


async def _resolve_real(word: str) -> Path | None:
    """本地缓存没有就当场抓一次（同步 IO 丢到线程池，别卡住事件循环）。"""
    src = real_pron(word)
    if src is not None:
        return src
    try:
        import fetch_pronunciation as fp
    except ImportError:
        return None
    loop = asyncio.get_event_loop()
    try:
        hit = await loop.run_in_executor(None, fp.fetch_one, word, "uk")
    except Exception:
        return None
    return Path(hit["path"]) if hit else None

def phrase_items(spec: dict) -> list[dict]:
    """spec.phrases：句子里的固定搭配（如 pushing back），每项 {ph, cn, note}。"""
    items = spec.get("phrases") or []
    out = []
    for it in items:
        if isinstance(it, dict) and it.get("ph"):
            out.append(it)
    return out


def phrase_slug(text: str) -> str:
    import re as _re
    return _re.sub(r"[^a-z']+", "_", text.lower()).strip("_")


async def run_phrases(spec: dict, out: Path, concurrency: int,
                      manifest: dict | None = None) -> list:
    """固定搭配的整短语读音：词典没有搭配音，走 TTS（dict_voice，英音）。"""
    phrases = phrase_items(spec)
    if not phrases:
        return []
    owns = manifest is None
    if owns:
        manifest = load_manifest(out)
    pdir = out / "phrases"
    pdir.mkdir(parents=True, exist_ok=True)
    voice = spec.get("dict_voice") or "en-US-AvaMultilingualNeural"
    rate = "-8%"
    semaphore = asyncio.Semaphore(concurrency)
    failed: list[str] = []

    async def worker(item: dict) -> None:
        key = phrase_slug(item["ph"])
        target = pdir / f"{key}.mp3"
        pkey = "phrases/" + target.name
        async with semaphore:
            sig = sig_of(item["ph"], voice, rate)
            if cached(target, manifest, sig, pkey) is not None:
                return
            seconds = await render(item["ph"], voice, rate, target)
            if seconds > 0:
                manifest[pkey] = {"sig": sig, "sec": round(seconds, 3)}
            else:
                failed.append(item["ph"])

    await asyncio.gather(*(worker(it) for it in phrases))
    if owns:
        save_manifest(out, manifest)
    return failed


async def run_words(spec: dict, out: Path, concurrency: int,
                    manifest: dict | None = None) -> list:
    owns_manifest = manifest is None
    if owns_manifest:
        manifest = load_manifest(out)
    # 单独跑 --mode words 时不会经过 run_all_audio，这里也得把线程池调够，
    # 否则 271 个真人音抓取会挤在默认的 12 个线程里排队。
    from concurrent.futures import ThreadPoolExecutor
    asyncio.get_event_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=max(16, concurrency)))
    words_dir = out / "words"
    words_dir.mkdir(parents=True, exist_ok=True)
    voice = spec.get("dict_voice") or "en-US-AvaMultilingualNeural"
    rate = "-8%"
    semaphore = asyncio.Semaphore(concurrency)
    failed: list[str] = []
    real_hits = 0

    async def worker(word: str) -> None:
        nonlocal real_hits
        target = words_dir / (word.replace("'", "_") + ".mp3")
        key = "words/" + target.name
        async with semaphore:
            src = await _resolve_real(word)
            if src is not None:
                rsig = "dict:" + src.name
                if cached(target, manifest, rsig, key) is None:
                    # 复制和时长解析都是同步 IO，直接在协程里做会把整个事件循环
                    # 堵住——同批的 TTS 请求全跟着停，实测让 audio 从 12s 拖到 21s。
                    sec = await asyncio.get_event_loop().run_in_executor(
                        None, _install_real, src, target)
                    manifest[key] = {"sig": rsig, "sec": sec}
                real_hits += 1
                return
            sig = sig_of(word, voice, rate)
            if cached(target, manifest, sig, key) is not None:
                return
            seconds = await render(word, voice, rate, target)
            if seconds > 0:
                manifest[key] = {"sig": sig, "sec": round(seconds, 3)}
            else:
                failed.append(word)

    await asyncio.gather(*(worker(item["w"]) for item in spec["words"]))

    if failed:
        words = list(failed)
        failed.clear()
        await asyncio.gather(*(worker(w) for w in words))
    if owns_manifest:
        save_manifest(out, manifest)
    if real_hits:
        print(f"  单词音频：{real_hits} 个用真人音，其余合成音")
    return failed


async def run_all_audio(spec: dict, levels: list, out: Path,
                        concurrency: int) -> tuple[dict, list]:
    """句子×档位与单词发音跑在同一个事件循环里。

    以前是两次 asyncio.run 串行，单词那 270 多个真人音抓取要排在整批句子合成之后。
    两件事互不依赖，并起来能省掉一个循环的启动开销和一整段时间。
    manifest 由这里统一加载/保存，两个子任务共用，避免互相覆盖缓存记录。
    """
    manifest = load_manifest(out)
    # 真人音抓取是纯网络 IO，默认线程池只有 cpu+4 个线程（本机 12 个），
    # 而信号量允许 32 并发——池子太小会让 271 个词排成 23 轮。
    from concurrent.futures import ThreadPoolExecutor
    asyncio.get_event_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=max(16, concurrency)))
    wpm: dict = {}
    bad_s: list = []
    bad_w: list = []

    async def do_sentences():
        nonlocal wpm, bad_s
        wpm, bad_s = await run_sentences(spec, levels, out, concurrency, manifest)

    async def do_words():
        nonlocal bad_w
        bad_w = await run_words(spec, out, concurrency, manifest)

    bad_p: list = []
    async def do_phrases():
        nonlocal bad_p
        bad_p = await run_phrases(spec, out, concurrency, manifest)

    await asyncio.gather(do_sentences(), do_words(), do_phrases())
    save_manifest(out, manifest)
    return wpm, bad_s + bad_w + bad_p


def _all_cached(spec: dict, levels: list, out: Path) -> bool:
    """句子音频与单词音频是否全部命中缓存。命中就不必进 asyncio 调度，省几秒。"""
    manifest = load_manifest(out)
    for level in levels:
        for index, line in enumerate(spec["lines"], start=1):
            speaker = spec["speakers"][line["who"]]
            gender = speaker.get("gender", "male")
            rate = pct(level["rate"].get(gender, level["rate"].get("male", 0)))
            target = out / f"l{index:02d}_{line['who']}_{level['code']}.mp3"
            if cached(target, manifest, sig_of(plain(line["en"]), speaker["voice"], rate)) is None:
                return False
    voice = spec.get("dict_voice") or "en-US-AvaMultilingualNeural"
    for item in spec["words"]:
        w = item["w"]
        name = w.replace("'", "_") + ".mp3"
        target = out / "words" / name
        key = "words/" + name
        if cached(target, manifest, sig_of(w, voice, "-8%"), key) is not None:
            continue
        # 真人音是另一套签名（dict:<文件名>），不认它的话，有真人音的词每次都
        # 判定为「未缓存」，热跑就永远走不到快速路径。
        src = real_pron(w)
        if src is None or cached(target, manifest, "dict:" + src.name, key) is None:
            return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="生成句子与单词音频")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="音频输出目录")
    parser.add_argument("--mode", choices=("all", "sentences", "words"), default="all")
    parser.add_argument("--concurrency", type=int, default=CONCURRENCY, help=f"并发请求数，默认 {CONCURRENCY}")
    parser.add_argument("--no-words", action="store_true", help="跳过单词音频")
    args = parser.parse_args()

    if not _tts_available():
        print(json.dumps({"ok": False, "error": "未安装 edge-tts，请先运行环境检查并按提示安装"}, ensure_ascii=False))
        return 2

    concurrency = args.concurrency if args.concurrency > 0 else CONCURRENCY

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    levels = spec.get("levels") or DEFAULT_LEVELS
    args.out.mkdir(parents=True, exist_ok=True)

    result = {"ok": True, "levels": [l["code"] for l in levels]}
    failed: list[str] = []

    # 全命中快速路径：音频 + wpm.json 都在、签名都没变，直接复用，不进 asyncio（省几秒）
    if args.mode == "all" and not args.no_words:
        wpm_path = args.out / "wpm.json"
        if wpm_path.exists() and _all_cached(spec, levels, args.out):
            result["wpm"] = json.loads(wpm_path.read_text(encoding="utf-8"))
            result["reused"] = True
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

    if args.mode == "all" and not args.no_words:
        # 句子和单词一次跑完：两者互不依赖，串行等于白等一整段
        wpm, bad = asyncio.run(run_all_audio(spec, levels, args.out, concurrency))
        (args.out / "wpm.json").write_text(json.dumps(wpm, ensure_ascii=False, indent=2), encoding="utf-8")
        result["wpm"] = wpm
        failed += bad
    elif args.mode in ("all", "sentences"):
        wpm, bad = asyncio.run(run_sentences(spec, levels, args.out, concurrency))
        (args.out / "wpm.json").write_text(json.dumps(wpm, ensure_ascii=False, indent=2), encoding="utf-8")
        result["wpm"] = wpm
        failed += bad

    if args.mode == "words":
        failed += [f"word:{w}" for w in asyncio.run(run_words(spec, args.out, concurrency))]

    if failed:
        result["ok"] = False
        result["failed"] = failed
        result["error"] = "部分音频生成失败，联网后重跑即可补齐（已成功的会跳过）"

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 5


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
