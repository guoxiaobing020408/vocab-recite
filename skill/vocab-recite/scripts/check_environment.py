#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读环境检查：Python 版本、浏览器、语音库、网络。

不安装软件、不修改配置、不登录、不输出任何凭据。
输出一份 JSON 状态，供调用方决定是否降级。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import shutil
import socket
import sys
from pathlib import Path

MIN_PY = (3, 10)
TTS_HOST = ("speech.platform.bing.com", 443)

BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/microsoft-edge",
    "/usr/bin/microsoft-edge-stable",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)
BROWSER_NAMES = ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser")


def find_browser() -> str:
    for candidate in BROWSERS:
        if Path(candidate).is_file():
            return candidate
    for name in BROWSER_NAMES:
        hit = shutil.which(name)
        if hit:
            return hit
    return ""


def has_edge_tts() -> bool:
    try:
        return importlib.util.find_spec("edge_tts") is not None
    except (ImportError, ValueError):
        return False


def network_ok(timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection(TTS_HOST, timeout=timeout):
            return True
    except OSError:
        return False


def corpus_stat() -> dict:
    """本地语料库概况：总句数与各语域句数。库不存在时返回空字典。"""
    db = Path(__file__).resolve().parent.parent / ".cache" / "corpus" / "corpus.sqlite"
    if not db.is_file():
        return {}
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT reg, COUNT(*) FROM sent GROUP BY reg").fetchall()
        finally:
            con.close()
    except Exception:
        return {}
    by_reg = {(row[0] or "unknown"): int(row[1]) for row in rows}
    total = sum(by_reg.values())
    return {"total": total, "by_reg": by_reg} if total else {}


def main() -> int:
    parser = argparse.ArgumentParser(description="只读检查运行环境")
    parser.add_argument("--no-network", action="store_true", help="跳过联网探测")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()

    checks = []

    py_ok = sys.version_info >= MIN_PY
    checks.append({
        "id": "python",
        "ok": py_ok,
        "required": True,
        "detail": platform.python_version(),
        "capability": "全部功能",
    })

    browser = find_browser()
    checks.append({
        "id": "browser",
        "ok": bool(browser),
        "required": False,
        "detail": browser or "未找到 Edge 或 Chrome",
        "capability": "PDF 导出",
    })

    tts = has_edge_tts()
    checks.append({
        "id": "edge-tts",
        "ok": tts,
        "required": False,
        "detail": "已安装" if tts else "未安装 edge-tts",
        "capability": "句子与单词音频",
    })

    # 配图核验要用 Pillow 拼对照图；缺它时 fetch_images 仍能跑，但核对环节做不了
    pil = importlib.util.find_spec("PIL") is not None
    checks.append({
        "id": "pillow",
        "ok": pil,
        "required": False,
        "detail": "已安装" if pil else "未安装 Pillow",
        "capability": "配图对照图（语义核验）",
    })

    net = True if args.no_network else network_ok()
    checks.append({
        "id": "network",
        "ok": net,
        "required": False,
        "detail": "跳过探测" if args.no_network else ("可连通" if net else "无法连接语音服务"),
        "capability": "句子与单词音频",
    })

    # 本地语料库：只影响复核速度，不影响能否交付，所以不参与 status 判定
    corpus = corpus_stat()
    checks.append({
        "id": "corpus",
        "ok": bool(corpus),
        "required": False,
        "detail": (f"{corpus['total']:,} 句（"
                   + "/".join(f"{k}:{v:,}" for k, v in corpus["by_reg"].items()) + "）"
                   if corpus else "未建本地语料库（只影响复核速度）"),
        "capability": "搭配复核本地秒查",
    })

    STATUS_IDS = {"python", "browser", "edge-tts", "pillow", "network"}
    missing_required = [c["id"] for c in checks if c["required"] and not c["ok"]]
    missing_optional = [c["id"] for c in checks
                        if not c["required"] and not c["ok"] and c["id"] in STATUS_IDS]

    if missing_required:
        status = "needs_setup"
    elif not missing_optional:
        status = "ready"
    else:
        status = "partial"

    actions = []
    for item in missing_optional:
        if item == "browser":
            actions.append("安装 Microsoft Edge 或 Google Chrome 后重跑；否则只交付文字版与打印用页面")
        elif item == "edge-tts":
            actions.append("安装语音库：python -m pip install edge-tts；未安装时网页改用浏览器自带语音")
        elif item == "pillow":
            actions.append("安装 Pillow（配图核验要用，走官方源，清华镜像常常缺包）："
                           "python -m pip install pillow --index-url https://pypi.org/simple")
        elif item == "network":
            actions.append("联网后重跑；离线时网页只保留句子音频以外的功能，或用浏览器自带语音代替")
    if missing_required:
        actions.append("升级到 Python 3.10 及以上后重跑")
    if not corpus:
        actions.append("（可选）建本地语料库让搭配复核不再联网："
                       "python <skill>/scripts/build_corpus.py build")

    result = {
        "status": status,
        "python": platform.python_version(),
        "checks": checks,
        "browser_path": browser,
        "corpus": corpus or {"total": 0, "by_reg": {}},
        "missing_required": missing_required,
        "missing_optional": missing_optional,
        "actions": actions,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not args.json:
        print("\n状态：" + {"ready": "全部就绪", "partial": "部分功能降级", "needs_setup": "缺少必需组件"}[status],
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
