#!/usr/bin/env python3
"""把多篇成品汇总成一个入口主页（index.html）。

用法：
    python build_index.py --root <vocab-story 目录或仓库的 materials 目录>
                          [--title "英语单词故事"] [--out <index.html 路径>]

扫描 root 下一级子目录，凡含「*听读页*.html」或 spec.json 的当作一篇：
- 本地 vocab-story/<slug>/ 有 spec.json，标题、背景引入、目标词都从它取；
- 仓库 materials/<slug>/ 只推成品（spec.json 被排除），退回解析「*文字版*.md」头部：
  第一行 `# 标题（中文名）`、第二行 `48 句｜44 个目标词｜双人对话`、
  页尾「词链」收集全部目标词（正文注释行是屈折形式，数量常少于目标词数）。
  目录名没有日期前缀的旧篇，日期取 git 首次提交日；再没有才用文件 mtime。

产物 <root>/index.html：单文件离线主页（无外链、无依赖），按日期倒序列出全部篇目，
每篇给「听读页 / 背诵页 / PDF / 文字版」四个入口，附目标词表与站内搜索。
root/library/生词复习页.html 存在时，页头会多一个直达按钮。

两种布局都认（链接按实际布局生成）：
- 分目录（本地 vocab-story/<日期>-<slug>/）：链接写「<slug>/<原文件名>」；
- 扁平（仓库 materials/ 与 NAS 站点）：成品直接平铺在根目录，命名
  <slug>--listen.html / <slug>--recite.html / <slug>--print.pdf / <slug>--text.md，
  链接只写文件名。没有子目录、没有空格和中文，nginx 只按根目录 ACL 放行即可。
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

SKIP_DIRS = {"library", "__pycache__", "img", "words", "phrases"}
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-")


def esc(value: str) -> str:
    return html.escape(value or "", quote=True)


def href(path: str) -> str:
    return quote(path.replace("\\", "/"), safe="/")


def parse_md(md_path: Path) -> dict:
    """从文字版 Markdown 头部还原元信息（仓库里没有 spec.json 时走这条路）。"""
    text = md_path.read_text(encoding="utf-8", errors="replace")
    info = {"title": "", "cn_title": "", "kind": "", "sentences": 0, "target": [], "intro_en": "", "intro_cn": ""}
    lines = text.splitlines()
    for line in lines[:12]:
        if line.startswith("# "):
            raw = line[2:].strip()
            m = re.match(r"^(.*?)[（(]([^（）()]+)[）)]\s*$", raw)
            if m:
                info["title"], info["cn_title"] = m.group(1).strip(), m.group(2).strip()
            else:
                info["title"] = raw
        elif "｜" in line or "|" in line:
            parts = [p.strip() for p in re.split(r"[｜|]", line) if p.strip()]
            for part in parts:
                m = re.search(r"(\d+)\s*句", part)
                if m:
                    info["sentences"] = int(m.group(1))
                if "目标词" in part or "个词" in part:
                    m2 = re.search(r"(\d+)", part)
                    if m2 and not info["target"]:
                        info["count_hint"] = int(m2.group(1))
                elif any(k in part for k in ("对话", "独白", "叙述", "故事", "书信", "日记")):
                    info["kind"] = part
                elif re.search(r"\d+", part) and ("词" in part) and not info["target"]:
                    m2 = re.search(r"(\d+)", part)
                    info["count_hint"] = int(m2.group(1))

    # 背景段：**背景** 之后、下一个加粗小标题之前的中英文两段
    intro_lines: list[str] = []
    grab = False
    for line in lines:
        s = line.strip()
        if s == "**背景**":
            grab = True
            continue
        if grab:
            if s.startswith("**") and s.endswith("**"):
                break
            if s.startswith(">"):
                if info["intro_cn"]:
                    break
                continue
            if s:
                intro_lines.append(s)
            elif intro_lines:
                break
    if intro_lines:
        info["intro_en"] = intro_lines[0]

    # 目标词优先取页尾「词链」（列的是目标词原形；正文注释行里是 complaints/sowed 这类屈折形式，
    # 逐条抓注释行会比页首写的目标词数少，比如 67 个只抓到 64 行）。没有词链时才退回注释行。
    chain: list[str] = []
    for line in lines:
        if "词链" in line and ("→" in line or "->" in line):
            tail = line.split("：", 1)[-1].split(":", 1)[-1]
            chain = [w.strip(" *") for w in re.split(r"→|->", tail) if w.strip(" *")]
    if chain:
        info["target"] = chain
    else:
        seen: set[str] = set()
        for m in re.finditer(r"^>\s*\*\*([^*\n]+)\*\*\s+(/[^/\n]+/)", text, re.M):
            word = m.group(1).strip()
            key = word.lower()
            if key not in seen:
                seen.add(key)
                info["target"].append(word)
    return info


def git_dates(root: Path) -> dict:
    """仓库里没有日期前缀的旧目录：取它第一次被提交进来的日期（比文件 mtime 准）。"""
    try:
        p = subprocess.run(["git", "-C", str(root), "log", "--diff-filter=A", "--relative",
                            "--format=@@%ad", "--date=short", "--name-only", "--", "."],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    except Exception:
        return {}
    if p.returncode != 0:
        return {}
    dates: dict = {}
    cur = ""
    for line in p.stdout.splitlines():
        if line.startswith("@@"):
            cur = line[2:].strip()
        elif cur and line.strip():
            top = line.strip().split("/")[0]
            if "--" in top:  # 扁平布局：文件名 <slug>--listen.html 等，slug 取 -- 之前
                top = top.split("--", 1)[0]
            dates[top] = cur  # log 由新到旧，后写覆盖先写 → 留下最早那次
    return dates


# 扁平布局的成品后缀 → 内部键；也用于 publish_github.py 的命名
FLAT_FILE_SUFFIXES = (
    ("listen", "--listen.html"),
    ("recite", "--recite.html"),
    ("md", "--text.md"),
    ("pdf", "--print.pdf"),
)


def _fill_story(story: dict, files: dict[str, Path], source_dir: Path | None,
                gdates: dict, root: Path) -> dict:
    """把一篇的标题、统计、目标词、日期补齐。分目录时 source_dir 非空，扁平为 None。"""
    slug = story["slug"]
    for key, path in files.items():
        if path and path.exists():
            story["files"][key] = path.name if source_dir is None else f"{source_dir.name}/{path.name}"
    spec_path = (source_dir / "spec.json") if source_dir is not None else None
    md = files.get("md")

    if spec_path is not None and spec_path.exists():
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        story["title"] = spec.get("title") or slug
        story["cn_title"] = spec.get("cn_title") or ""
        story["sentences"] = len(spec.get("lines") or [])
        story["target"] = [w if isinstance(w, str) else w.get("w", "") for w in (spec.get("target") or [])]
        story["target"] = [w for w in story["target"] if w]
        intro = spec.get("intro") or {}
        if isinstance(intro, dict):
            story["intro_en"] = (intro.get("en") or "").strip()
            story["intro_cn"] = (intro.get("cn") or "").strip()
        speakers = spec.get("speakers") or {}
        n_spk = len(speakers) if isinstance(speakers, dict) else 0
        if n_spk >= 2:
            story["kind"] = f"{n_spk} 人对话"
        elif n_spk == 1:
            story["kind"] = "独白"
        elif (spec.get("subtitle") or ""):
            story["kind"] = "语境故事"
    elif md:
        story.update({k: v for k, v in parse_md(md).items() if v})
        story["kind"] = story.get("kind") or "语境故事"

    m = DATE_RE.match(slug)
    if m:
        story["date"] = m.group(1)
    elif gdates.get(slug):
        story["date"] = gdates[slug]
    else:
        anchor = next((p for p in (files.get("listen"), md, files.get("pdf")) if p and p.exists()), None)
        story["date"] = datetime.fromtimestamp((anchor or root).stat().st_mtime).strftime("%Y-%m-%d")
    if not story["title"]:
        story["title"] = slug
    return story


def _new_story(slug: str) -> dict:
    return {"slug": slug, "title": slug, "cn_title": "", "kind": "", "sentences": 0,
            "target": [], "intro_en": "", "intro_cn": "", "date": "", "files": {}}


def collect(root: Path) -> list[dict]:
    gdates = git_dates(root)
    stories: list[dict] = []
    seen: set[str] = set()

    # 1) 扁平布局：根目录下 <slug>--listen.html / --recite.html / --text.md / --print.pdf
    flat: dict[str, dict[str, Path]] = {}
    for p in sorted(root.iterdir()):
        if not p.is_file():
            continue
        for key, suffix in FLAT_FILE_SUFFIXES:
            if p.name.endswith(suffix) and len(p.name) > len(suffix):
                slug = p.name[:-len(suffix)]
                if slug:
                    flat.setdefault(slug, {})[key] = p
                break
    for slug, files in sorted(flat.items()):
        if "listen" not in files and "md" not in files:
            continue
        story = _fill_story(_new_story(slug), files, None, gdates, root)
        stories.append(story)
        seen.add(slug)

    # 2) 分目录布局（本地 vocab-story/<日期>-<slug>/），已在扁平里出现的 slug 不重复收
    for sub in sorted(root.iterdir()):
        if not sub.is_dir() or sub.name in SKIP_DIRS or sub.name.startswith((".", "_")) or sub.name in seen:
            continue
        listen = next(iter(sorted(sub.glob("*听读页*.html"))), None)
        recite = next(iter(sorted(sub.glob("*背诵页*.html"))), None)
        md = next(iter(sorted(sub.glob("*文字版*.md"))), None)
        pdf = next(iter(sorted(sub.glob("*.pdf"))), None)
        spec_path = sub / "spec.json"
        if not (listen or spec_path):
            continue
        files = {"listen": listen, "recite": recite, "pdf": pdf, "md": md}
        stories.append(_fill_story(_new_story(sub.name), files, sub, gdates, root))

    stories.sort(key=lambda s: (s["date"], s["slug"]), reverse=True)
    return stories


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#faf9f6;--card:#fff;--line:#e6e3dc;--ink:#23211d;--dim:#6f6a61;--hint:#9a948a;
--accent:#0f6e56;--accent-soft:#e1f5ee;--warn-soft:#fcebeb;--mid-soft:#faeeda;--chip:#f1efe8}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);
font-family:-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",system-ui,sans-serif;
line-height:1.6;-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}
.wrap{max-width:1080px;margin:0 auto;padding:clamp(20px,4vw,44px) clamp(14px,4vw,32px) 72px}
.hero{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:6px}
h1{font-size:clamp(22px,3.4vw,30px);font-weight:500;margin:0;letter-spacing:.3px}
.sub{font-size:13px;color:var(--dim);margin:8px 0 0}
.sub b{font-weight:500;color:var(--ink)}
.nav{display:flex;gap:8px;flex-wrap:wrap}
.nav a{font-size:13px;padding:7px 14px;border:1px solid var(--line);border-radius:999px;background:#fff;color:var(--dim)}
.nav a:hover{border-color:var(--accent);color:var(--accent)}
.toolbar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:22px 0 18px}
.toolbar input{flex:1;min-width:200px;padding:11px 14px;font-size:14px;border:1px solid var(--line);
border-radius:10px;background:#fff;color:var(--ink);font-family:inherit;outline:none}
.toolbar input:focus{border-color:var(--accent)}
.count{font-size:12px;color:var(--hint);white-space:nowrap}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr));gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px 22px 20px;
display:flex;flex-direction:column;min-width:0;transition:.15s}
.card:hover{border-color:#d6d1c6;box-shadow:0 2px 14px rgba(35,33,29,.05)}
.card.hide{display:none}
.top{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;color:var(--hint)}
.top .date{font-variant-numeric:tabular-nums}
.top .kind{background:var(--chip);color:var(--dim);padding:2px 9px;border-radius:999px;font-size:11px}
h2{font-size:19px;font-weight:500;margin:10px 0 0;line-height:1.35;overflow-wrap:anywhere}
h2 a{color:var(--ink)}
h2 a:hover{color:var(--accent)}
.cn{font-size:13px;color:var(--dim);margin-top:3px}
.intro{font-size:13px;color:var(--dim);margin:12px 0 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.intro-cn{font-size:12px;color:var(--hint);margin:6px 0 0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.meta{font-size:12px;color:var(--hint);margin-top:14px}
details{margin-top:12px;font-size:12px}
summary{cursor:pointer;color:var(--dim);user-select:none;list-style:none}
summary::-webkit-details-marker{display:none}
summary:hover{color:var(--accent)}
.words{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.words span{font-size:12px;padding:2px 8px;border-radius:6px;background:var(--chip);color:var(--dim);
font-family:"Segoe UI","PingFang SC",system-ui,sans-serif}
.links{display:flex;flex-wrap:wrap;gap:8px;margin-top:auto;padding-top:18px}
.links a,.links span.off{font-size:13px;padding:7px 13px;border-radius:8px;border:1px solid var(--line);
background:#fff;color:var(--dim);white-space:nowrap}
.links a:hover{border-color:var(--accent);color:var(--accent);background:var(--accent-soft)}
.links a.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.links a.primary:hover{background:#0c5a46;color:#fff}
.links span.off{opacity:.45}
.empty{display:none;text-align:center;padding:56px 10px;color:var(--dim);font-size:14px}
.empty.on{display:block}
.empty b{display:block;font-size:16px;color:var(--ink);font-weight:500;margin-bottom:6px}
footer{margin-top:44px;text-align:center;font-size:12px;color:var(--hint)}
@media(max-width:520px){.links a,.links span.off{flex:1;text-align:center;padding:9px 8px}}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div>
      <h1>__TITLE__</h1>
      <p class="sub">共 <b>__N__</b> 篇 · <b>__WORDS__</b> 个目标词__LIB_LINK__</p>
    </div>
    <div class="nav">
      <a href="#list">全部篇目</a>
    </div>
  </div>

  <div class="toolbar">
    <input id="q" type="search" placeholder="搜标题、中文名或目标词…" autocomplete="off">
    <span class="count" id="count"></span>
  </div>

  <section class="grid" id="list">
__CARDS__
  </section>
  <div class="empty" id="empty"><b>没有匹配的篇目</b>换个关键词试试</div>
  <footer>目标词均带音标与例句；听读页内嵌分句音频，支持四档语速与点词查义</footer>
</div>
<script>
(function(){
  var q = document.getElementById('q'), cards = Array.prototype.slice.call(document.querySelectorAll('.card')),
      count = document.getElementById('count'), empty = document.getElementById('empty');
  var total = cards.length;
  function sync(){
    var shown = cards.filter(function(c){ return !c.classList.contains('hide'); }).length;
    count.textContent = shown === total ? total + ' 篇' : '命中 ' + shown + ' / ' + total + ' 篇';
    empty.classList.toggle('on', shown === 0);
  }
  function apply(){
    var k = q.value.trim().toLowerCase();
    cards.forEach(function(c){
      c.classList.toggle('hide', k !== '' && c.dataset.k.indexOf(k) === -1);
    });
    sync();
  }
  q.addEventListener('input', apply);
  sync();
})();
</script>
</body>
</html>
"""


def card_html(s: dict) -> str:
    files = s["files"]
    words = s["target"]
    keys = " ".join([s["title"], s["cn_title"], s["slug"], " ".join(words)]).lower()

    link_parts = []
    if "listen" in files:
        link_parts.append(f'<a class="primary" href="{esc(href(files["listen"]))}">听读页</a>')
    else:
        link_parts.append('<span class="off">听读页</span>')
    for key, label in (("recite", "背诵页"), ("pdf", "PDF"), ("md", "文字版")):
        if key in files:
            link_parts.append(f'<a href="{esc(href(files[key]))}">{label}</a>')
        else:
            link_parts.append(f'<span class="off">{label}</span>')

    word_block = ""
    if words:
        chips = "".join(f"<span>{esc(w)}</span>" for w in words)
        word_block = (f'<details><summary>目标词 {len(words)} 个 · 点击展开</summary>'
                      f'<div class="words">{chips}</div></details>')

    intro_block = ""
    if s["intro_en"]:
        intro_block += f'<p class="intro">{esc(s["intro_en"])}</p>'
    if s["intro_cn"]:
        intro_block += f'<p class="intro-cn">{esc(s["intro_cn"])}</p>'

    meta = []
    if s["sentences"]:
        meta.append(f'{s["sentences"]} 句')
    meta.append(f'{len(words)} 个目标词')
    if s["kind"]:
        meta.append(s["kind"])

    title_attr = f'<a href="{esc(href(files["listen"]))}">{esc(s["title"])}</a>' if "listen" in files else esc(s["title"])
    cn = f'<div class="cn">{esc(s["cn_title"])}</div>' if s["cn_title"] else ""
    kind = f'<span class="kind">{esc(s["kind"])}</span>' if s["kind"] else ""

    return (
        f'<article class="card" data-k="{esc(keys)}">'
        f'<div class="top"><span class="date">{esc(s["date"])}</span>{kind}</div>'
        f'<h2>{title_attr}</h2>{cn}{intro_block}'
        f'<div class="meta">{" · ".join(meta)}</div>'
        f'{word_block}'
        f'<div class="links">{"".join(link_parts)}</div>'
        f'</article>'
    )


def build(root: Path, title: str = "英语单词故事", out: Path | None = None) -> dict:
    """扫描 root 生成 index.html，返回统计信息（供 run_all / publish_github 直接调用）。"""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        return {"ok": False, "error": f"目录不存在：{root}"}

    stories = collect(root)
    out = Path(out).expanduser().resolve() if out else root / "index.html"

    total_words = sum(len(s["target"]) for s in stories)
    lib = root / "library" / "生词复习页.html"
    lib_link = ""
    if lib.exists():
        rel = lib.relative_to(root).as_posix()
        lib_link = f' · <a href="{esc(href(rel))}" style="color:var(--accent)">进生词复习页 →</a>'

    cards = "\n".join(card_html(s) for s in stories)
    body = (HTML.replace("__TITLE__", esc(title))
                .replace("__N__", str(len(stories)))
                .replace("__WORDS__", str(total_words))
                .replace("__LIB_LINK__", lib_link)
                .replace("__CARDS__", cards))
    out.write_text(body, encoding="utf-8")

    return {
        "ok": True, "out": str(out), "stories": len(stories), "words": total_words,
        "missing_listen": [s["slug"] for s in stories if "listen" not in s["files"]],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="把多篇成品汇总成入口主页 index.html")
    ap.add_argument("--root", required=True, help="含多篇成品子目录的根目录（vocab-story 或仓库 materials）")
    ap.add_argument("--title", default="英语单词故事", help="主页标题")
    ap.add_argument("--out", help="输出文件，缺省 <root>/index.html")
    args = ap.parse_args()

    info = build(Path(args.root), args.title, Path(args.out) if args.out else None)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0 if info.get("ok") else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
