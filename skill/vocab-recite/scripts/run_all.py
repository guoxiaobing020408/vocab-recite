#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一条命令跑完本地生产：文字版+PDF、可点击听读页（内嵌分句音频）。

整段连读 MP3（跟读/四级/六级/雅思）已按用户要求停用，默认不生成；需要时加 --merge。
出 PDF 要等 Edge 冷启动十几秒，这段时间本来闲着，所以 PDF 与音频并行跑，
之后打包听读页。各步脚本仍可单独调用。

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


def run_inproc(module: str, argv: list[str]) -> tuple[int, str]:
    """在当前进程里直接执行某个脚本的 main，省掉一次 Python 启动。

    这个环境每次启动 Python 都要加载 WorkBuddy 注入的 sitecustomize（约 1.1 秒），
    能就地跑的小步骤就别再开子进程。捕获它的 stdout，保持与子进程一致的报告口径。
    """
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import contextlib
    import importlib
    import io
    mod = importlib.import_module(module)
    old_argv = sys.argv
    sys.argv = [module + ".py", *argv]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = mod.main()
    finally:
        sys.argv = old_argv
    return rc, buf.getvalue()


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
    parser.add_argument("--serial", action="store_true",
                        help="PDF 与音频串行（默认并行；两者抢磁盘 IO 时串行反而更快）")
    parser.add_argument("--merge", action="store_true",
                        help="额外合并整段连读 MP3（跟读/四级/六级/雅思四档）；用户已停用该交付，默认不生成")
    parser.add_argument("--library-root", type=Path, default=None,
                        help="生词库根目录（含多篇成品），默认取 spec 的上级目录")
    args = parser.parse_args()

    spec = args.spec.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    report: dict = {"ok": True, "steps": []}

    # 搭配复核与目标词分布都是纯静态检查，就地在本进程跑（省两次 Python 启动）。
    # 复核不过就没必要再算分布，串行反而省下第二次的开销。
    gate_rc, gate_stdout = run_inproc("check_collocations", [str(spec), "--json", "--strict"])
    if gate_rc == 0:
        bal_rc, bal_stdout = run_inproc("check_balance", [str(spec), "--strict", "--json"])
    else:
        bal_rc, bal_stdout = 0, ""

    # 搭配复核：有假搭配、或有词没做过复核，就地停下，不生成半成品
    try:
        gate_report = json.loads(gate_stdout)
    except json.JSONDecodeError:
        gate_report = None
    if gate_rc != 0:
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
    if bal_rc != 0:
        try:
            info = json.loads(bal_stdout)
        except json.JSONDecodeError:
            info = {}
        print(json.dumps({
            "ok": False,
            "stopped_at": "balance",
            "message": "目标词在说话人之间分布失衡，未生成任何产物。让双方都是亲历者、各自讲自己那部分，提问方的台词里也能放目标词。",
            "problems": info.get("problems") or [bal_stdout[-500:]],
        }, ensure_ascii=False, indent=2))
        return 6
    if bal_stdout.strip().startswith("{"):
        info = json.loads(bal_stdout)
        report["balance"] = {k: info.get(k) for k in ("total", "counts", "shares", "balanced", "ideal")}

    # 自然度：搭配对不代表句子像人话。语序、从句堆叠、悬垂结构能机器判的，先卡住
    nat_rc, nat_stdout = run_inproc("check_naturalness", [str(spec), "--json", "--strict"])
    if nat_rc != 0:
        try:
            nat = json.loads(nat_stdout)
        except json.JSONDecodeError:
            nat = {}
        problems = [f"第{f['line']}句 [{f['rule']}] {f['message']}｜{f['sentence']}｜改法：{f['fix']}"
                    for f in nat.get("findings", []) if f["severity"] == "error"]
        print(json.dumps({
            "ok": False,
            "stopped_at": "naturalness",
            "score": nat.get("score"),
            "message": "自然度没过：句子读起来不像人话，未生成任何产物。按 problems 逐句改写后重跑。",
            "problems": problems or [nat_stdout[-600:]],
        }, ensure_ascii=False, indent=2))
        return 7
    if nat_stdout.strip().startswith("{"):
        nat = json.loads(nat_stdout)
        report["naturalness"] = {k: nat.get(k) for k in ("score", "errors", "warnings", "stats")}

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

    # 默认两路并行：HTML/PDF（build）与音频（audio）。
    # 试过再加一路「真人发音预热」，实测反而全线变慢（build 11→21s、audio 15→33s）：
    # 三路的网络请求挤同一条出口，比串行还差。别再加第三路。
    mark = time.time()
    build = launch("build_material.py", *build_args)
    audio = None if args.serial else launch("make_audio.py", *audio_args)

    collected: dict[str, dict] = {}

    def wait_build() -> None:
        step = finish(build, "build", mark)
        collected["build"] = step
        # build 一结束就先做版式体检，此时 audio 多半还在跑，这 3 秒可以藏进去。
        if not args.pdf or '"pdf_reused": true' in step.get("tail", ""):
            return
        pdfs = sorted(out.glob("*.pdf"), key=lambda p: p.stat().st_mtime)
        if not pdfs:
            return
        lm = time.time()
        collected["layout"] = finish(
            launch("check_layout.py", str(pdfs[-1]), "--spec", str(spec), "--json"),
            "layout", lm)

    def wait_audio(proc: subprocess.Popen, since: float) -> None:
        collected["audio"] = finish(proc, "audio", since)

    if args.serial:
        wait_build()
        wait_audio(launch("make_audio.py", *audio_args), time.time())
    else:
        workers = [threading.Thread(target=wait_build),
                   threading.Thread(target=lambda: wait_audio(audio, mark))]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
    report["steps"] += [collected[k] for k in ("build", "audio") if k in collected]

    # 版式体检：把「排版对不对」交给机器判，别靠人眼翻 PDF。
    # PDF 这次没重新生成（内容逐字相同、复用上次）时，版式必然和上次一致，跳过省几秒。
    pdf_reused = '"pdf_reused": true' in collected["build"].get("tail", "")
    if args.pdf and pdf_reused:
        report["layout_reused"] = True
    elif "layout" in collected:
        step = collected["layout"]
        report["steps"].append(step)
        try:
            info = json.loads(step["tail"])
        except (json.JSONDecodeError, TypeError):
            info = None
        if info:
            report["layout"] = {"pages": info.get("pages"), "limit": info.get("limit"),
                                "problems": info.get("problems") or []}

    # 后处理脚本单跑都在 1.5 秒内，就地在本进程串行跑，
    # 省掉多次 Python 启动（每次含 sitecustomize 约 1.3 秒），比"各自开子进程再并行"更短。
    # 整段连读 MP3（跟读/四级/六级/雅思）用户已停用：分句音频仍内嵌在听读页里，随时能听，
    # 那四档只是重复封装，白白多花几十秒、多推几 MB。需要时加 --merge。
    post_steps = [("pack", "pack_player", [str(spec), "--audio", str(out), "--out", str(out)])]
    if args.merge:
        post_steps.append(("merge", "merge_audio", [str(spec), "--out", str(out)]))
    for step_name, module, argv in post_steps:
        step_mark = time.time()
        rc, out_s = run_inproc(module, argv)
        report["steps"].append({"step": step_name, "returncode": rc,
                                "seconds": round(time.time() - step_mark, 1), "tail": out_s.strip()[-600:]})

    if not args.no_library:
        lib_root = args.library_root or spec.parent.parent
        lib_mark = time.time()
        lib_rc, lib_out = run_inproc("build_library", ["--root", str(lib_root)])
        report["steps"].append({"step": "library", "returncode": lib_rc,
                                "seconds": round(time.time() - lib_mark, 1), "tail": lib_out.strip()[-600:]})
        report["library_dir"] = str((lib_root / "library").resolve())

        # 入口主页：把根目录下所有篇目汇总成 index.html（含本篇），
        # 仓库里的 materials/index.html 由 publish_github 复制后刷新。
        idx_mark = time.time()
        idx_rc, idx_out = run_inproc("build_index", ["--root", str(lib_root)])
        report["steps"].append({"step": "index", "returncode": idx_rc,
                                "seconds": round(time.time() - idx_mark, 1), "tail": idx_out.strip()[-400:]})
        if idx_rc == 0:
            report["index"] = str(lib_root / "index.html")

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
