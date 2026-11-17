#!/usr/bin/env python3
"""把一篇成品提交并推送到配置好的私有仓库。

令牌不经过本脚本：git 通过全局 credential helper 自行读取。
用法：
    python publish_github.py <成品目录> [--slug SLUG] [--dry-run] [--no-push] [--check]
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG_PATH = Path.home() / ".workbuddy" / "vocab-recite" / "github.json"

INTERMEDIATE_SUFFIXES = {".pyc", ".wav", ".mp3", ".m4a", ".flac", ".aac"}
# 产出过程中用到的临时脚本与日志，一律不进仓库
INTERMEDIATE_SUFFIXES_EXTRA = {".py", ".json", ".log", ".txt"}
# 目录名：临时试听、试听对比、分词音频等
IGNORED_DIR_PREFIXES = ("audio", "wordaudio", "voice-demo", "tmp", "temp", ".git")

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_REPO = 3
EXIT_COPY = 4
EXIT_COMMIT = 5
EXIT_PUSH = 6


def fail(code: int, message: str, **extra) -> int:
    print(json.dumps({"ok": False, "code": code, "message": message, **extra},
                     ensure_ascii=False, indent=2))
    return code


def run_git(repo: Path, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def load_config(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("配置文件不是 JSON 对象")
    return data


def resolve_repo_path(raw: str) -> Path:
    p = Path(raw).expanduser()
    return p if p.is_absolute() else (Path.home() / p)


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.strip().lower())
    return s.strip("-") or "material"


def ensure_repo(cfg: dict) -> tuple[Path, dict]:
    """返回 (仓库路径, 状态)。不存在时按 repo_url 克隆。"""
    repo = resolve_repo_path(cfg.get("repo_path") or "WorkBuddy/vocab-recite-repo")
    info: dict = {"repo_path": str(repo)}

    if repo.is_dir() and (repo / ".git").is_dir():
        info["cloned"] = False
        return repo, info

    if repo.exists() and not (repo / ".git").is_dir():
        raise RuntimeError(f"路径已存在但不是 git 仓库：{repo}")

    url = (cfg.get("repo_url") or "").strip()
    if not url:
        raise RuntimeError("配置缺少 repo_url")

    repo.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["git", "clone", url, str(repo)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"克隆失败：{(proc.stderr or proc.stdout).strip()[:300]}")
    info["cloned"] = True
    return repo, info


def remote_branch_exists(repo: Path, branch: str) -> bool:
    """远端是否已有该分支。空仓库返回 False，跳过 pull。"""
    proc = run_git(repo, "ls-remote", "--heads", "origin", branch)
    if proc.returncode != 0:
        raise RuntimeError(f"远端不可访问：{(proc.stderr or proc.stdout).strip()[:200]}")
    return bool(proc.stdout.strip())


def ensure_branch(repo: Path, branch: str) -> None:
    """把当前分支名对齐到目标分支，避免 push 时 refspec 不存在。"""
    current = run_git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if current == branch:
        return
    proc = run_git(repo, "checkout", "-B", branch)
    if proc.returncode != 0:
        raise RuntimeError(f"切换到分支 {branch} 失败：{(proc.stderr or proc.stdout).strip()[:200]}")


def ensure_gitattributes(repo: Path) -> None:
    """禁止 git 对成品做换行转换，保证远端与本地字节一致。"""
    path = repo / ".gitattributes"
    rule = "* -text\n"
    if path.is_file():
        existing = path.read_text(encoding="utf-8", errors="replace")
        if "* -text" in existing:
            return
        if existing and not existing.endswith("\n"):
            existing += "\n"
        path.write_text(existing + rule, encoding="utf-8")
        return
    path.write_text(rule, encoding="utf-8")


MERGED_LEVEL_LABELS = {"跟读", "四级", "六级", "雅思"}


def _is_merged_audio(name: str) -> bool:
    """整档连读 MP3 是成品，随材料一起进仓库；分句与单词音频是中间产物。"""
    path = Path(name)
    return path.suffix.lower() == ".mp3" and path.stem.rsplit("-", 1)[-1] in MERGED_LEVEL_LABELS


def _ignore_intermediates(dirpath: str, names: list[str]) -> set[str]:
    """跳过中间产物：spec/wpm、分句分词音频、临时脚本、缓存。只让成品进仓库。"""
    ignored: set[str] = set()
    for name in names:
        full = Path(dirpath) / name
        if name in {"spec.json", "wpm.json", ".audio_manifest.json", "__pycache__"}:
            ignored.add(name)
        elif full.is_dir() and any(name.startswith(p) or name == p for p in IGNORED_DIR_PREFIXES):
            ignored.add(name)
        elif name.endswith(".py") or (full.suffix.lower() in INTERMEDIATE_SUFFIXES_EXTRA and not name.startswith("readme")):
            # 目录里除了成品不该出现脚本和 json 台账；spec.json 已在上面的白名单里另行处理
            ignored.add(name)
        elif full.suffix.lower() in INTERMEDIATE_SUFFIXES and not _is_merged_audio(name):
            ignored.add(name)
    return ignored


def copy_materials(src: Path, repo: Path, materials_dir: str, slug: str, overwrite: bool) -> Path:
    base = (repo / materials_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    dest = (base / slug).resolve()

    # 只允许删除 materials_dir 下、与 slug 同名的目录
    if dest == base or base not in dest.parents:
        raise RuntimeError(f"目标路径越界，拒绝写入：{dest}")
    if dest.exists() and not overwrite:
        raise PermissionError(
            f"目标已存在：{dest}；确需覆盖请加 --overwrite"
        )
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=_ignore_intermediates)

    kept = sorted(p.name for p in dest.rglob("*") if p.is_file())
    if not kept:
        raise RuntimeError(f"成品目录里没有可推送的文件：{src}")
    return dest


def copied_files(dest: Path) -> list[str]:
    return sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())


def main() -> int:
    ap = argparse.ArgumentParser(description="把成品提交并推送到私有仓库")
    ap.add_argument("material_dir", nargs="?", help="成品目录")
    ap.add_argument("--slug", help="仓库内子目录名，缺省取成品目录名")
    ap.add_argument("--config", default=str(CONFIG_PATH), help="配置文件路径")
    ap.add_argument("--message", help="提交信息，缺省自动生成")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不提交不推送")
    ap.add_argument("--no-push", action="store_true", help="只提交到本地，不推送")
    ap.add_argument("--overwrite", action="store_true", help="仓库内已有同名目录时允许覆盖删除")
    ap.add_argument("--check", action="store_true", help="只检查配置与仓库")
    args = ap.parse_args()

    cfg_path = Path(args.config).expanduser()
    try:
        cfg = load_config(cfg_path)
    except FileNotFoundError:
        return fail(EXIT_CONFIG, f"未找到配置文件：{cfg_path}",
                    hint="配置 repo_url 后重试；未配置时跳过推送，交付照常完成")
    except Exception as exc:  # noqa: BLE001
        return fail(EXIT_CONFIG, f"配置文件无法解析：{exc}")

    if not cfg.get("enabled", True):
        return fail(EXIT_CONFIG, "推送已在配置中禁用（enabled=false）", skipped=True)

    materials_dir = cfg.get("materials_dir") or "materials"
    branch = cfg.get("branch") or "main"

    try:
        repo, info = ensure_repo(cfg)
    except Exception as exc:  # noqa: BLE001
        return fail(EXIT_REPO, str(exc))

    if args.check:
        proc = run_git(repo, "ls-remote", "--heads", "origin", branch)
        reachable = proc.returncode == 0
        print(json.dumps({
            "ok": reachable, "code": EXIT_OK if reachable else EXIT_REPO,
            "message": "仓库可访问" if reachable else "远端不可访问或凭据无效",
            "repo_path": str(repo), "branch": branch, **info,
        }, ensure_ascii=False, indent=2))
        return EXIT_OK if reachable else EXIT_REPO

    if not args.material_dir:
        return fail(EXIT_COPY, "缺少成品目录参数")
    src = Path(args.material_dir).expanduser().resolve()
    if not src.is_dir():
        return fail(EXIT_COPY, f"成品目录不存在：{src}")

    slug = args.slug or slugify(src.name)
    commit_message = args.message or f"materials: add {slug}"

    plan = {"repo_path": str(repo), "slug": slug, "branch": branch,
            "materials_dir": materials_dir, "source": str(src), **info}

    # 成品目录本身就在仓库内：原地提交
    in_place = repo.resolve() in src.parents or repo.resolve() == src

    try:
        if in_place:
            target = src
            rel = target.relative_to(repo.resolve()).as_posix()
        else:
            rel = f"{materials_dir}/{slug}"
            target = repo / rel
            if not args.dry_run:
                target = copy_materials(src, repo, materials_dir, slug, args.overwrite)
                plan["pushed_files"] = copied_files(target)
            plan["copied_to"] = str(target)
    except Exception as exc:  # noqa: BLE001
        return fail(EXIT_COPY, str(exc), **plan)

    plan["relative_path"] = rel

    try:
        ensure_branch(repo, branch)
        ensure_gitattributes(repo)
    except Exception as exc:  # noqa: BLE001
        return fail(EXIT_COMMIT, str(exc), **plan)

    # 远端已有该分支才先同步，避免空仓库报 "couldn't find remote ref"
    try:
        has_remote_branch = remote_branch_exists(repo, branch)
    except Exception as exc:  # noqa: BLE001
        return fail(EXIT_PUSH, str(exc), **plan)

    if has_remote_branch:
        pull = run_git(repo, "pull", "--rebase", "--autostash", "origin", branch)
        if pull.returncode != 0:
            plan["pull_error"] = (pull.stderr or pull.stdout).strip()[:300]
            return fail(EXIT_PUSH, "远端同步失败（可能有冲突），未做任何推送", **plan)
    else:
        plan["first_push"] = True

    add = run_git(repo, "add", "-A", "--", rel, ".gitattributes")
    if add.returncode != 0:
        return fail(EXIT_COMMIT, f"git add 失败：{add.stderr.strip()[:200]}", **plan)

    staged = run_git(repo, "diff", "--cached", "--name-only")
    staged_files = [line for line in staged.stdout.splitlines() if line.strip()]
    plan["staged_files"] = len(staged_files)

    if not staged_files:
        plan["message"] = "内容无变化，无需提交"
        print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
        return EXIT_OK

    if args.dry_run:
        plan["message"] = "dry-run：未提交未推送"
        print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
        return EXIT_OK

    commit = run_git(repo, "commit", "-m", commit_message)
    if commit.returncode != 0:
        return fail(EXIT_COMMIT, f"提交失败：{(commit.stderr or commit.stdout).strip()[:250]}", **plan)
    plan["commit"] = run_git(repo, "rev-parse", "--short", "HEAD").stdout.strip()

    if args.no_push:
        plan["message"] = "已提交，未推送（--no-push）"
        print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
        return EXIT_OK

    push = run_git(repo, "push", "-u", "origin", branch, timeout=600)
    if push.returncode != 0:
        plan["push_error"] = (push.stderr or push.stdout).strip()[:400]
        return fail(EXIT_PUSH, "推送失败，本地提交已保留", **plan)

    plan["message"] = "已提交并推送"
    print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
    return EXIT_OK


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.TimeoutExpired as exc:
        sys.exit(fail(EXIT_PUSH, f"git 操作超时：{exc}"))
    except KeyboardInterrupt:
        sys.exit(130)
