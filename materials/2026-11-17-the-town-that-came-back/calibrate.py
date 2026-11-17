#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""换音色后重新标定四档语速。

先量基准（rate 0% 的纯语音速度），再按目标词/分反推需要的 rate，
最后逐档实测确认落进区间。
"""

import asyncio
import json
from pathlib import Path

import edge_tts

spec = json.loads(Path("spec.json").read_text(encoding="utf-8"))
LINES = [ln["en"].replace("[[", "").replace("]]", "") for ln in spec["lines"]]
WORDS = sum(len(t.split()) for t in LINES)

VOICES = {"male": "en-US-AndrewMultilingualNeural", "female": "en-US-AvaMultilingualNeural"}
TARGETS = [("follow", 120), ("cet4", 132), ("cet6", 148), ("ielts", 158)]


async def dur(text, voice, rate):
    end = 0.0
    async for ch in edge_tts.Communicate(text, voice, rate=rate).stream():
        if ch["type"] == "SentenceBoundary":
            end = max(end, (ch["offset"] + ch["duration"]) / 1e7)
    return end


async def wpm(voice, rate, sem):
    async def one(text):
        async with sem:
            for _ in range(3):
                try:
                    return await dur(text, voice, rate)
                except Exception:
                    await asyncio.sleep(1)
            return 0.0
    secs = await asyncio.gather(*(one(t) for t in LINES))
    total = sum(s for s in secs if s)
    return WORDS / total * 60 if total else 0.0


async def main():
    sem = asyncio.Semaphore(24)
    base = {}
    for gender, voice in VOICES.items():
        b = await wpm(voice, "+0%", sem)
        base[gender] = b
        print(f"{gender} 基准(+0%) = {b:.1f} wpm")

    plan = {}
    for code, target in TARGETS:
        rates = {}
        for gender, voice in VOICES.items():
            r = round((target / base[gender] - 1) * 100)
            for adj in (0, -1, 1, -2, 2, -3, 3):          # 微调直到落进 ±3 词/分
                got = await wpm(voice, f"{r + adj:+d}%", sem)
                if abs(got - target) <= 3:
                    rates[gender] = {"rate": f"{r + adj:+d}%", "wpm": round(got, 1)}
                    break
            else:
                rates[gender] = {"rate": f"{r:+d}%", "wpm": round(got, 1)}
        plan[code] = {"target": target, **rates}
        print(code, plan[code])

    Path("calibration.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n已写入 calibration.json")


asyncio.run(main())
