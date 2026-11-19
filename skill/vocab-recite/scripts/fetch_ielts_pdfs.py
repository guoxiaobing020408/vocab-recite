#!/usr/bin/env python
"""拉取剑雅 PDF（LFS 实体走 media.githubusercontent.com）。

用法:
  python fetch_ielts_pdfs.py [--out DIR] [--only 1,2,3] [--force]
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

REPO = "BaBaLiBoo/IELTS-Resources"
BRANCH = "main"
MEDIA = f"https://media.githubusercontent.com/media/{REPO}/{BRANCH}/"
API = f"https://api.github.com/repos/{REPO}/contents/"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) vocab-recite/2.9"}

ROOTS = [
    "【真题】剑桥雅思真题A类/剑1-20",
    "【真题】剑桥雅思真题A类/剑1-20/剑桥20真题（抢先版）",
    "【真题】剑桥雅思真题A类/剑1-20/《剑19》真题A+G类/剑19完整版PDF（A类+G类）",
]


def api_list(path):
    url = API + urllib.parse.quote(path)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def enumerate_pdfs(extra_roots=()):
    out = []
    for root in list(ROOTS) + list(extra_roots):
        try:
            items = api_list(root)
        except Exception as e:
            print(f"  ! 列目录失败 {root}: {e}", file=sys.stderr)
            continue
        for it in items:
            if it["type"] == "file" and it["name"].lower().endswith(".pdf"):
                out.append(f"{root}/{it['name']}")
    return out


def book_no(name):
    """从文件名识别册号，用于 --only 过滤。"""
    import re
    base = os.path.basename(name)
    m = re.search(r"剑\s*(\d{1,2})", base) or re.search(r"【(\d{1,2})】", base)
    if m:
        return int(m.group(1))
    m = re.search(r"真题集\s*(\d{1,2})", base)
    if m:
        return int(m.group(1))
    m = re.search(r"剑雅真题\s*(\d{1,2})", base)
    return int(m.group(1)) if m else None


def local_name(path):
    """本地文件名：保留册号 + test 号，去掉路径分隔与全角括号。"""
    base = os.path.basename(path)
    for ch in "【】《》（） ":
        base = base.replace(ch, "_" if ch in "【】" else "")
    return base.replace("___", "_").replace("__", "_")


def download_one(path, out_dir, force=False):
    name = local_name(path)
    dest = os.path.join(out_dir, name)
    if os.path.exists(dest) and not force and os.path.getsize(dest) > 1024 * 100:
        return name, os.path.getsize(dest), "skip"
    url = MEDIA + urllib.parse.quote(path)
    tmp = dest + ".part"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    chunk = r.read(1 << 18)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
            size = os.path.getsize(tmp)
            if total and abs(size - total) > 1024:
                raise IOError(f"长度不符 {size}/{total}")
            os.replace(tmp, dest)
            return name, size, "ok"
        except Exception as e:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            if attempt == 2:
                return name, 0, f"fail: {e}"
            time.sleep(2 + attempt * 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        ".cache", "corpus", "raw", "ielts"))
    ap.add_argument("--only", default="", help="只拉这些册号，如 1,2,15")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    pdfs = enumerate_pdfs()
    if args.only:
        keep = {int(x) for x in args.only.split(",") if x.strip()}
        pdfs = [p for p in pdfs if book_no(p) in keep]
    print(f"共 {len(pdfs)} 个 PDF -> {args.out}")

    total = 0
    fails = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(download_one, p, args.out, args.force): p for p in pdfs}
        for i, fut in enumerate(as_completed(futs), 1):
            name, size, st = fut.result()
            if st.startswith("fail"):
                fails.append((name, st))
                print(f"[{i}/{len(pdfs)}] FAIL {name} ({st})")
            else:
                total += size
                print(f"[{i}/{len(pdfs)}] {st:4} {size/1048576:6.1f}MB {name}")
    print(f"--- 完成，累计 {total/1048576:.0f}MB，失败 {len(fails)}")
    for n, s in fails:
        print("   x", n, s)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
