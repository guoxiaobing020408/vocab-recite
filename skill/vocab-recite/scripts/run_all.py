#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一条命令跑完本地生产：文字版+PDF、四档音频、可点击听读页、四档连读 MP3。

出 PDF 要等 Edge 冷启动十几秒，这段时间本来闲着，所以 PDF 与音频并行跑，
之后依次打包网页、拼连读音频。各步脚本仍可单独调用。

只生产本地文件，不推送仓库。推送是单独一步，见 SKILL.md 第 7 步。
生成前先跑搭配复核（--strict），没过就停，不产出半成品。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent

BROWSER_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/microsoft-edge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
]


def detect_browser() -> str:
    """按常见安装位置找一个 Chromium 内核浏览器，供 print-to-pdf 用。"""
    for name in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    for path in BROWSER_CANDIDATES:
        if os.path.exists(path):
            return path
    return ""


def launch(script: str, *args: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(SCRIPTS / script), *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
    )


def finish(proc: subprocess.Popen, label: str, since: float) -> dict:
    out, err = proc.communicate()
    return {"step": label, "returncode": proc.returncode, "seconds": round(time.time() - since, 1),
            "tail": (out or err or "").strip()[-600:]}


def main() -> int:
    parser = argparse.ArgumentParser(description="一条命令生成文字版、PDF、音频与听读页")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pdf", action="store_true", help="同时生成 A4 背诵页 PDF")
    parser.add_argument("--browser", default="", help="浏览器可执行文件，留空自动探测")
    parser.add_argument("--no-words", action="store_true", help="跳过单词发音音频")
    parser.add_argument("--concurrency", type=int, default=32, help="音频并发数，默认 32（实测吞吐拐点）")
    parser.add_argument("--no-library", action="store_true", help="不重建跨篇生词库与复习页")
    parser.add_argument("--library-root", type=Path, default=None,
                        help="生词库根目录（含多篇成品），默认取 spec 的上级目录")
    args = parser.parse_args()

    spec = args.spec.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    report: dict = {"ok": True, "steps": []}

    # 搭配复核与目标词分布是两个互不依赖的纯静态检查，并行跑，省一个来回
    gate_proc = launch("check_collocations.py", str(spec), "--json", "--strict")
    bal_proc = launch("check_balance.py", str(spec), "--strict", "--json")
    gate_stdout, _ = gate_proc.communicate()
    bal_stdout, bal_stderr = bal_proc.communicate()

    # 搭配复核：有假搭配、或有词没做过复核，就地停下，不生成半成品
    try:
        gate_report = json.loads(gate_stdout)
    except json.JSONDecodeError:
        gate_report = None
    if gate_proc.returncode != 0:
        results = (gate_report or {}).get("results", [])
        fails = [f"{r['word']}：{r['why']}｜应落在 {r.get('slot', '')}"
                 for r in results if r["verdict"] == "fail"]
        unverified = [f"{r['word']}：还没有复核结论" for r in results
                      if r["verdict"] != "fail" and not r.get("ledger")]
        print(json.dumps({
            "ok": False,
            "stopped_at": "collocation",
            "message": "搭配复核没过，未生成任何产物。先 --pending 导出清单、逐条联网核对、--record 回写，再重跑。",
            "problems": fails + unverified or [gate_stdout[-600:]],
        }, ensure_ascii=False, indent=2))
        return 4
    if gate_report:
        report["collocation"] = gate_report.get("summary", {})
        reviews = [r["word"] for r in gate_report.get("results", []) if r["verdict"] == "review"]
        if reviews:
            report["collocation_review"] = reviews

    # 目标词分布：全堆在一方等于一半没学，先卡住
    if bal_proc.returncode != 0:
        try:
            info = json.loads(bal_stdout)
        except json.JSONDecodeError:
            info = {}
        print(json.dumps({
            "ok": False,
            "stopped_at": "balance",
            "message": "目标词在说话人之间分布失衡，未生成任何产物。让双方都是亲历者、各自讲自己那部分，提问方的台词里也能放目标词。",
            "problems": info.get("problems") or [bal_stdout[-500:], bal_stderr[-300:]],
        }, ensure_ascii=False, indent=2))
        return 6
    if bal_stdout.strip().startswith("{"):
        info = json.loads(bal_stdout)
        report["balance"] = {k: info.get(k) for k in ("total", "counts", "shares", "balanced", "ideal")}

    build_args = [str(spec), "--out", str(out)]
    if args.pdf:
        build_args.append("--pdf")
        if not args.browser:
            args.browser = detect_browser()
    if args.browser:
        build_args += ["--browser", args.browser]

    audio_args = [str(spec), "--out", str(out), "--concurrency", str(args.concurrency)]
    if args.no_words:
        audio_args.append("--no-words")

    # PDF 的等待时间与音频的联网时间互相重叠
    mark = time.time()
    build = launch("build_material.py", *build_args)
    audio = launch("make_audio.py", *audio_args)

    # 两路各自记录自己真正完成的时刻，否则后等的那个会显示成前一个的耗时
    collected: dict[str, dict] = {}
    waiters = [
        threading.Thread(target=lambda: collected.__setitem__("build", finish(build, "build", mark))),
        threading.Thread(target=lambda: collected.__setitem__("audio", finish(audio, "audio", mark))),
    ]
    for worker in waiters:
        worker.start()
    for worker in waiters:
        worker.join()
    report["steps"] += [collected["build"], collected["audio"]]

    # 版式体检：把「排版对不对」交给机器判，别靠人眼翻 PDF。
    # PDF 这次没重新生成（内容逐字相同、复用上次）时，版式必然和上次一致，跳过省几秒。
    pdf_reused = '"pdf_reused": true' in collected["build"].get("tail", "")
    if args.pdf and pdf_reused:
        report["layout_reused"] = True
    elif args.pdf:
        pdfs = sorted(out.glob("*.pdf"), key=lambda p: p.stat().st_mtime)
        if pdfs:
            mark = time.time()
            layout = launch("check_layout.py", str(pdfs[-1]), "--spec", str(spec), "--json")
            step = finish(layout, "layout", mark)
            report["steps"].append(step)
            try:
                info = json.loads(step["tail"])
            except (json.JSONDecodeError, TypeError):
                info = None
            if info:
                report["layout"] = {"pages": info.get("pages"), "limit": info.get("limit"),
                                    "problems": info.get("problems") or []}

    mark = time.time()
    pack = launch("pack_player.py", str(spec), "--audio", str(out), "--out", str(out))
    # 每档拼一整段 MP3，给不支持脚本的环境（iPad、车机、U 盘）兜底。
    # 打包网页与拼接音频互不依赖，并行跑省掉一半等待。
    merge = launch("merge_audio.py", str(spec), "--out", str(out))

    collected = {}
    waiters = [
        threading.Thread(target=lambda: collected.__setitem__("pack", finish(pack, "pack", mark))),
        threading.Thread(target=lambda: collected.__setitem__("merge", finish(merge, "merge", mark))),
    ]
    for worker in waiters:
        worker.start()
    for worker in waiters:
        worker.join()
    report["steps"] += [collected["pack"], collected["merge"]]

    # 跨篇生词库：单篇学完就散，词库负责把词叫回来复习
    if not args.no_library:
        root = args.library_root or spec.parent.parent
        mark = time.time()
        library = launch("build_library.py", "--root", str(root))
        report["steps"].append(finish(library, "library", mark))
        report["library_dir"] = str((root / "library").resolve())

    for step in report["steps"]:
        if step["returncode"] != 0:
            report["ok"] = False
            report.setdefault("failed_steps", []).append(step["step"])

    report["out"] = str(out)
    report["seconds"] = round(time.time() - started, 1)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    problems = (report.get("layout") or {}).get("problems") or []
    if problems:
        print("版式有硬伤（不阻断生成，但交付前必须改）：")
        for item in problems:
            print("  -", item)
    if not report["ok"]:
        print(json.dumps({"hint": "按 failed_steps 单独重跑对应脚本；已生成的音频会跳过，不会重合成",
                          "retry": "make_audio.py / build_material.py 都可重复执行"}, ensure_ascii=False))
    return 0 if report["ok"] else 5


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
