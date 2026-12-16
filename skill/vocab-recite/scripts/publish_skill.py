#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把技能本体同步到私有仓库的 skill/<name>/ 目录。

仓库里两条线互不干扰：
  materials/   每次生成的成品，由 publish_github.py 管
  skill/       技能本体，由本脚本管

同步时机是"改完技能之后"，不是每次出材料都跑。日常生成故事不会碰 skill/。

退出码：
  0 已同步；或本地内容与仓库一致、无提交
  2 配置缺失或已在配置中禁用
  3 仓库不可用
  4 源目录不合法（不是技能包）
  6 已本地提交，但推送失败
"""

from __future__ import annotations

import argparse
import filecmp
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from publish_github import (  # noqa: E402  同包函数，复用配置读取与 git 调用
    CONFIG_PATH,
    ensure_repo,
    fallback_push_via_api,
    load_config,
    run_git,
)

EXIT_CONFIG = 2
EXIT_REPO = 3
EXIT_SOURCE = 4
EXIT_PUSH = 6

# 编译缓存和系统垃圾不进仓库
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "__pycache", ".DS_Store", "Thumbs.db", ".cache")


def fail(code: int, message: str, **extra) -> int:
    print(json.dumps({"ok": False, "error": message, **extra}, ensure_ascii=False, indent=2))
    return code


def read_front_matter(skill_dir: Path) -> dict:
    """从 SKILL.md 的头几行取 name 与 version，用于目录名和提交信息。"""
    path = skill_dir / "SKILL.md"
    if not path.is_file():
        raise ValueError(f"不是技能包，缺 SKILL.md：{skill_dir}")
    meta: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines()[1:20]:
        if line.strip() == "---":
            break
        if ":" in line:
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip('"').strip("'")
    if not meta.get("name"):
        raise ValueError("SKILL.md 缺少 name 字段")
    return meta


def sync_tree(src: Path, dest: Path) -> int:
    """增量同步技能包到仓库，返回同步的文件数。只动 skill/<name>，不碰别的技能。

    不整目录清空重建：这个环境的删除走安全垫片，一次删 ≥50 个文件会被拦下，
    整目录 rmtree 曾把仓库里的技能删掉一半。这里只做「复制新增/变化的、
    删除源里已不存在的」，单次删除量等于真正下线的文件数，远低于阈值。
    """
    def ignored(rel: Path) -> bool:
        return any(part in {"__pycache__", ".cache", ".DS_Store", "Thumbs.db"} or part.endswith(".pyc")
                   for part in rel.parts)

    src_files = {p.relative_to(src): p for p in src.rglob("*") if p.is_file() and not ignored(p.relative_to(src))}
    dest.mkdir(parents=True, exist_ok=True)

    for p in list(dest.rglob("*")):
        if p.is_file() and p.relative_to(dest) not in src_files:
            p.unlink()
    for d in sorted((x for x in dest.rglob("*") if x.is_dir()), key=lambda x: len(x.parts), reverse=True):
        try:
            d.rmdir()  # 只删得掉空目录
        except OSError:
            pass

    for rel, s in sorted(src_files.items()):
        d = dest / rel
        if not d.exists() or not filecmp.cmp(s, d, shallow=False):
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
    return len(src_files)


def main() -> int:
    parser = argparse.ArgumentParser(description="把技能本体同步到私有仓库")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="技能包目录，默认取本脚本所在包")
    parser.add_argument("--config", default=str(CONFIG_PATH), help="配置文件路径")
    parser.add_argument("--dry-run", action="store_true", help="只打印将要同步的目录，不动文件")
    parser.add_argument("--no-push", action="store_true", help="只提交到本地，不推送")
    args = parser.parse_args()

    src = args.source.expanduser().resolve()
    cfg_path = Path(args.config).expanduser()
    if not cfg_path.is_file():
        return fail(EXIT_CONFIG, f"未找到推送配置：{cfg_path}", hint="先按 references/github-publish.md 配置仓库")
    try:
        cfg = load_config(cfg_path)
    except Exception as exc:  # noqa: BLE001  配置解析错误一律按配置不可用处理
        return fail(EXIT_CONFIG, f"配置无法解析：{exc}")
    if not cfg.get("enabled", True):
        return fail(EXIT_CONFIG, "推送已在配置中禁用（enabled=false）", skipped=True)

    try:
        meta = read_front_matter(src)
    except (OSError, ValueError) as exc:
        return fail(EXIT_SOURCE, str(exc))

    name = meta["name"]
    version = meta.get("version", "")
    branch = cfg.get("branch") or "main"

    if args.dry_run:
        print(json.dumps({"dry_run": True, "source": str(src), "name": name, "version": version,
                          "target": f"skill/{name}"}, ensure_ascii=False, indent=2))
        return 0

    try:
        repo, info = ensure_repo(cfg)
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        return fail(EXIT_REPO, str(exc))

    dest = repo / "skill" / name
    files = sync_tree(src, dest)

    add = run_git(repo, "add", "--", f"skill/{name}")
    if add.returncode != 0:
        return fail(EXIT_REPO, f"git add 失败：{(add.stderr or '').strip()[:300]}")

    staged = run_git(repo, "diff", "--cached", "--name-only")
    if not staged.stdout.strip():
        print(json.dumps({"ok": True, "unchanged": True, "name": name, "version": version,
                          "files": files, "message": "仓库里的技能本体已经是最新，无需提交"},
                         ensure_ascii=False, indent=2))
        return 0

    commit = run_git(repo, "commit", "-m", f"skill: {name} {version}".strip())
    if commit.returncode != 0:
        return fail(EXIT_REPO, f"提交失败：{(commit.stderr or commit.stdout).strip()[:300]}")

    result = {"ok": True, "name": name, "version": version, "files": files,
              "target": f"skill/{name}", "committed": True, "cloned": info.get("cloned", False)}
    if args.no_push:
        result["pushed"] = False
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    # 默认走官方 Git Data API（用户 2026-11-20 要求）：github.com:443 长期被掐断，
    # 先试 git 只会白等一次超时。API 不通才回落到 git 通道。
    via = fallback_push_via_api(repo, branch)
    result["transport"] = "api"
    if via.get("ok"):
        # 对齐本地跟踪引用，否则下次会误判"还有提交没推"
        run_git(repo, "update-ref", f"refs/remotes/origin/{branch}", "HEAD")
        result["pushed"] = True
    else:
        result["api_error"] = str(via.get("tail") or via.get("reason") or "")[:300]
        push = run_git(repo, "push", "origin", branch, timeout=120)
        result["transport"] = "git"
        result["pushed"] = push.returncode == 0
    if not result["pushed"]:
        result["ok"] = False
        result["error"] = ("两条通道都没推上去，本地提交已保留："
                           f"{result.get('api_error', '')[:200]}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return EXIT_PUSH

    head = run_git(repo, "rev-parse", "--short", "HEAD")
    result["commit"] = head.stdout.strip()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
