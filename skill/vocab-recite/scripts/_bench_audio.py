#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""音频阶段受控对照测试：固定并发，比较串行与并发的真实耗时。

为什么要这样测：全流程计时里 build 和 audio 是并行的，单次结果波动能到 ±6 秒，
靠"跑一次看总数"根本分不清是并发有效还是噪声。这里把变量压到只剩一个：
同样的 spec、同样的并发数，只改「句子与单词是一起跑还是先后跑」。
"""
from __future__ import annotations

import asyncio
import json
import shutil
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_audio as M

SPEC = Path(sys.argv[1] if len(sys.argv) > 1 else "").expanduser()
ROOT = Path(sys.argv[2] if len(sys.argv) > 2 else ".").expanduser()
CONC = int(sys.argv[3]) if len(sys.argv) > 3 else 48
TRIALS = int(sys.argv[4]) if len(sys.argv) > 4 else 2

PRON = M.SKILL_ROOT / ".cache" / "pron"


def fresh(name: str) -> Path:
    p = ROOT / f"zz-exp-{name}"
    if p.exists():
        shutil.rmtree(p)
    p.mkdir(parents=True)
    if PRON.exists():
        shutil.rmtree(PRON)
    return p


async def only_sentences(spec, levels, out):
    return await M.run_sentences(spec, levels, out, CONC)


async def only_words(spec, out):
    return await M.run_words(spec, out, CONC)


async def serial(spec, levels, out):
    t0 = time.perf_counter()
    await only_sentences(spec, levels, out)
    mid = time.perf_counter()
    await only_words(spec, out)
    return mid - t0, time.perf_counter() - mid


async def together(spec, levels, out):
    return await M.run_all_audio(spec, levels, out, CONC)


def main() -> None:
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    levels = spec.get("levels") or M.DEFAULT_LEVELS
    rows = {"sentences": [], "words": [], "serial": [], "together": []}

    for i in range(TRIALS):
        out = fresh(f"sent{i}")
        t = time.perf_counter()
        asyncio.run(only_sentences(spec, levels, out))
        rows["sentences"].append(time.perf_counter() - t)

        out = fresh(f"word{i}")
        t = time.perf_counter()
        asyncio.run(only_words(spec, out))
        rows["words"].append(time.perf_counter() - t)

        out = fresh(f"ser{i}")
        t = time.perf_counter()
        s, w = asyncio.run(serial(spec, levels, out))
        rows["serial"].append(time.perf_counter() - t)
        if i == 0:
            print(f"  串行拆分：句子 {s:.1f}s + 单词 {w:.1f}s")

        out = fresh(f"tog{i}")
        t = time.perf_counter()
        asyncio.run(together(spec, levels, out))
        rows["together"].append(time.perf_counter() - t)

    print(f"\n并发数 {CONC}，{TRIALS} 轮\n")
    for k, v in rows.items():
        print(f"  {k:10s} 中位 {statistics.median(v):5.1f}s   各轮 {[round(x,1) for x in v]}")


if __name__ == "__main__":
    main()
