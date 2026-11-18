#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一档的所有分句音频按顺序拼成一整段 MP3，句间插入真实停顿。

用途：给不支持 JavaScript 或打不开网页播放器的场景兜底——iPad、手环、车机、
车载 U 盘等，直接点这个 MP3 就能听，配合背诵页 PDF 使用。控制台输出 JSON。

停顿与网页播放器保持同一套参数：句间取 `levels[].pause_ms`，换人时乘 1.6。

拼接口径：edge-tts 输出是 MPEG2 Layer III 恒定码率、无 ID3 标签，帧边界固定，
因此可直接按帧拼接。静音段用「沿用原帧头 + 清零负载」构造，解码即为静音。
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# 比特率表（kbps），索引取自帧头第 3 字节高 4 位
BITRATES = {
    (1, 1): [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],  # MPEG1 LayerI
    (1, 2): [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],      # MPEG1 LayerII
    (1, 3): [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],       # MPEG1 LayerIII
    (2, 1): [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256],      # MPEG2 LayerI
    (2, 2): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],           # MPEG2 LayerII/III
    (2, 3): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
}
SAMPLE_RATES = {1: [44100, 48000, 32000], 2: [22050, 24000, 16000], 25: [11025, 12000, 8000]}
SAMPLES_PER_FRAME = {1: {1: 384, 2: 1152, 3: 1152}, 2: {1: 384, 2: 1152, 3: 576}, 25: {1: 384, 2: 1152, 3: 576}}


def parse_frame_header(data: bytes) -> dict:
    """解析首帧帧头，得出帧长、每帧时长与可用于构造静音的帧头。"""
    if data[:3] == b"ID3":  # 去掉 ID3v2 标签
        size = ((data[6] & 0x7F) << 21) | ((data[7] & 0x7F) << 14) | ((data[8] & 0x7F) << 7) | (data[9] & 0x7F)
        data = data[10 + size:]

    if not (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        raise ValueError("首字节不是 MPEG 帧同步，文件可能不是 MP3 或带前导标签")

    ver_bits = (data[1] >> 3) & 0b11
    ver = {3: 1, 2: 2, 0: 25}.get(ver_bits)
    layer = {1: 3, 2: 2, 3: 1}.get((data[1] >> 1) & 0b11)
    if ver is None or layer is None:
        raise ValueError("无法识别的 MPEG 版本或层")

    br_index = (data[2] >> 4) & 0b1111
    sr_index = (data[2] >> 2) & 0b11
    table_ver = 1 if ver == 1 else 2
    bitrate = BITRATES[(table_ver, layer)][br_index] * 1000
    sample_rate = SAMPLE_RATES[ver][sr_index]
    if not bitrate:
        raise ValueError("帧头里是自由码率，无法拼接")

    # 静音帧一律不带 padding，帧长按无 padding 计算
    if layer == 1:
        frame_len = 12 * bitrate // sample_rate * 4
    elif ver == 1:
        frame_len = 144 * bitrate // sample_rate
    else:
        frame_len = 72 * bitrate // sample_rate

    samples = SAMPLES_PER_FRAME[ver][layer]
    header = bytearray(data[:4])
    header[2] &= ~0x02
    return {
        "frame_seconds": samples / sample_rate,
        "silent_frame": bytes(header) + bytes(frame_len - 4),
        "bitrate_kbps": bitrate // 1000,
        "sample_rate": sample_rate,
    }


def silence(fmt: dict, seconds: float) -> bytes:
    frames = max(1, round(seconds / fmt["frame_seconds"]))
    return fmt["silent_frame"] * frames


def line_file(out: Path, index: int, line: dict, level_code: str) -> Path:
    return out / f"l{index:02d}_{line['who']}_{level_code}.mp3"


def build_level(spec: dict, level: dict, out: Path, fmt: dict) -> dict:
    lines = spec["lines"]
    pause = level.get("pause_ms", 600) / 1000
    buf = bytearray()
    missing: list[str] = []

    for i, line in enumerate(lines):
        path = line_file(out, i + 1, line, level["code"])
        if not path.exists():
            missing.append(path.name)
            continue
        buf += path.read_bytes()
        if i < len(lines) - 1:
            gap = pause * (1.6 if line["who"] != lines[i + 1]["who"] else 1)
            buf += silence(fmt, gap)

    if missing:
        return {"level": level["code"], "ok": False, "missing": missing}

    name = f"{spec['title']}-{level['name']}.mp3"
    target = out / name
    target.write_bytes(bytes(buf))
    return {
        "level": level["code"],
        "name": level["name"],
        "file": name,
        "bytes": len(buf),
        "seconds": round(len(buf) / (fmt["bitrate_kbps"] * 1000 / 8), 1),
        "ok": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="把分句音频拼成整档连读 MP3")
    parser.add_argument("spec", type=Path, help="spec.json")
    parser.add_argument("--out", type=Path, required=True, help="音频所在目录，也是产物目录")
    parser.add_argument("--levels", default="", help="只拼指定档位，逗号分隔，如 follow,cet4；默认全部")
    args = parser.parse_args()

    spec = json.loads(args.spec.resolve().read_text(encoding="utf-8"))
    out = args.out.resolve()
    wanted = {x.strip() for x in args.levels.split(",") if x.strip()}
    levels = [lv for lv in spec["levels"] if not wanted or lv["code"] in wanted]

    probe = None
    for lv in levels:
        for i, line in enumerate(spec["lines"], start=1):
            candidate = line_file(out, i, line, lv["code"])
            if candidate.exists():
                probe = candidate
                break
        if probe:
            break
    if probe is None:
        print(json.dumps({"ok": False, "error": "没有找到任何分句音频，先跑 make_audio.py"}, ensure_ascii=False))
        return 3

    try:
        fmt = parse_frame_header(probe.read_bytes())
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": f"解析 {probe.name} 帧头失败：{exc}"}, ensure_ascii=False))
        return 3

    # 各档拼接彼此独立（都只读分句音频、各写各的整档文件），并行拼，档多时明显更快
    with ThreadPoolExecutor(max_workers=len(levels) or 1) as pool:
        results = list(pool.map(lambda lv: build_level(spec, lv, out, fmt), levels))
    failed = [r for r in results if not r["ok"]]
    payload = {
        "ok": not failed,
        "format": {"bitrate_kbps": fmt["bitrate_kbps"], "sample_rate": fmt["sample_rate"],
                   "frame_ms": round(fmt["frame_seconds"] * 1000, 1)},
        "files": results,
    }
    if failed:
        payload["error"] = "部分档位缺分句音频，先补跑 make_audio.py"
        payload["missing"] = {r["level"]: r["missing"] for r in failed}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if not failed else 3


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
