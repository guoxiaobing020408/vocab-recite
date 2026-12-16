#!/usr/bin/env python3
"""把一篇成品提交并推送到配置好的私有仓库。

令牌不经过本脚本：git 通过全局 credential helper 自行读取。
用法：
    python publish_github.py <成品目录> [--slug SLUG] [--dry-run] [--no-push] [--check]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG_PATH = Path.home() / ".workbuddy" / "vocab-recite" / "github.json"

INTERMEDIATE_SUFFIXES = {".pyc", ".wav", ".mp3", ".m4a", ".flac", ".aac"}
# 产出过程中用到的临时脚本与日志，一律不进仓库
INTERMEDIATE_SUFFIXES_EXTRA = {".py", ".json", ".log", ".txt"}
# 目录名：临时试听、试听对比、分词音频、单词发音等
IGNORED_DIR_PREFIXES = ("audio", "wordaudio", "words", "voice-demo", "tmp", "temp", ".git")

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
    """整段连读 MP3 也当中间产物丢掉。

    用户 2026-11-20 明确：跟读/四级/六级/雅思四档整段 MP3 不再需要交付。
    分句音频本来就内嵌在听读页里，够用了；这四档只是重复封装，占体积。
    """
    return False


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


def fallback_push_via_api(repo: Path, branch: str) -> dict:
    """git 通道被挡时，改走 GitHub 官方 Git Data API 把本地提交补推上去。

    只用 api.github.com，不经过任何第三方中转（私有仓库的令牌绝不能交给镜像站）。
    返回 {"ok": bool, ...}，调用方据此决定是继续报错还是收工。
    """
    script = Path(__file__).resolve().parent / "push_via_api.py"
    if not script.exists():
        return {"ok": False, "reason": "找不到 push_via_api.py"}
    try:
        proc = subprocess.run(
            [sys.executable, str(script), "--repo", str(repo), "--branch", branch],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "API 通道超时（900 秒）"}
    except OSError as exc:
        return {"ok": False, "reason": f"{type(exc).__name__}: {exc}"}
    tail = (proc.stdout or proc.stderr or "").strip()[-600:]
    return {"ok": proc.returncode == 0, "code": proc.returncode, "tail": tail}


AUDIO_LEVELS = {"跟读": "follow", "四级": "cet4", "六级": "cet6", "雅思": "ielts"}


def flat_suffix(name: str) -> str:
    """成品文件名 → 仓库扁平命名后缀（<slug>--listen.html 等）。非成品返回空串。

    仓库 materials/ 与 NAS 站点是单层扁平目录：没有子目录、没有空格和中文，
    nginx 静态托管只依赖根目录的 ACL，不会因为外来子目录丢继承而 403。
    图片、试听稿、test 截图等中间产物一律不收；旧的整段 MP3 若还在则保留为 --audio-<level>.mp3。
    """
    if name.endswith(".html") and "听读页" in name:
        return "--listen.html"
    if name.endswith(".html") and "背诵页" in name:
        return "--recite.html"
    if name.endswith(".md") and "文字版" in name:
        return "--text.md"
    if name.endswith(".pdf"):
        return "--print.pdf"
    for cn, level in AUDIO_LEVELS.items():
        if name.endswith(f"-{cn}.mp3"):
            return f"--audio-{level}.mp3"
    return ""


def copy_materials(src: Path, repo: Path, materials_dir: str, slug: str, overwrite: bool) -> list[Path]:
    """把一篇成品平铺进仓库 materials/ 根目录：<slug>--listen.html、<slug>--recite.html……

    只增删改以 <slug>-- 开头的文件，不碰其他篇；返回写入的扁平文件绝对路径。
    """
    base = (repo / materials_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    repo_root = repo.resolve()
    if base != repo_root and repo_root not in base.parents:
        raise RuntimeError(f"目标路径越界，拒绝写入：{base}")

    mapping: dict[str, Path] = {}
    for dirpath, _dirnames, filenames in os.walk(src):
        for name in filenames:
            suffix = flat_suffix(name)
            if not suffix:
                continue
            key = f"{slug}{suffix}"
            if key in mapping:
                raise RuntimeError(f"成品目录里有多个文件会映射到同一个仓库名 {key}：{mapping[key]} / {name}")
            mapping[key] = Path(dirpath) / name
    if not mapping:
        raise RuntimeError(f"成品目录里没有可推送的文件：{src}")

    existing = sorted(p for p in base.glob(f"{slug}--*") if p.is_file())
    if existing and not overwrite:
        raise PermissionError(
            f"目标已存在：{base / (slug + '--*')}；确需覆盖请加 --overwrite"
        )

    removed = 0
    for old in existing:
        if old.name not in mapping:
            old.unlink()
            removed += 1

    updated = 0
    written: list[Path] = []
    for key, s in sorted(mapping.items()):
        d = base / key
        if (not d.exists()) or d.stat().st_size != s.stat().st_size:
            shutil.copy2(s, d)
            updated += 1
        written.append(d)
    print(f"扁平同步：新增/更新 {updated} 个文件，清理旧文件 {removed} 个", file=sys.stderr)
    return written


def refresh_index(repo: Path, materials_dir: str) -> str:
    """刷新仓库 materials 根目录的入口主页 index.html（篇目增删后重算）。

    返回写入的绝对路径；失败返回空串——主页只是入口，不能拖住成品提交。
    """
    base = (repo / materials_dir).resolve()
    if not base.is_dir():
        return ""
    try:
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import build_index
        info = build_index.build(base)
        return info.get("out", "") if info.get("ok") else ""
    except Exception:  # noqa: BLE001
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="把成品提交并推送到私有仓库")
    ap.add_argument("material_dir", nargs="?", help="成品目录")
    ap.add_argument("--slug", help="仓库内子目录名，缺省取成品目录名")
    ap.add_argument("--config", default=str(CONFIG_PATH), help="配置文件路径")
    ap.add_argument("--message", help="提交信息，缺省自动生成")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不提交不推送")
    ap.add_argument("--no-push", action="store_true", help="只提交到本地，不推送")
    ap.add_argument("--transport", choices=("api", "git"), default="api",
                    help="推送通道，默认 api（官方 Git Data API）；git 只在明确要试主站时用")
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

    if repo.resolve() in src.parents or repo.resolve() == src:
        return fail(EXIT_COPY, "成品目录不能位于仓库内：materials/ 已改为扁平布局，请从生成目录发布", **plan)

    try:
        rel = f"{materials_dir}/{slug}--*"
        if not args.dry_run:
            written = copy_materials(src, repo, materials_dir, slug, args.overwrite)
            plan["pushed_files"] = [p.name for p in written]
        plan["copied_to"] = str((repo / materials_dir).resolve())
    except Exception as exc:  # noqa: BLE001
        return fail(EXIT_COPY, str(exc), **plan)

    plan["relative_path"] = rel

    # 刷新仓库根目录的入口主页：已推的篇目 + 本次这篇，重新生成 materials/index.html 一并提交
    index_path = ""
    if not args.dry_run:
        index_path = refresh_index(repo, materials_dir)
        if index_path:
            plan["index"] = index_path

    try:
        ensure_branch(repo, branch)
        ensure_gitattributes(repo)
    except Exception as exc:  # noqa: BLE001
        return fail(EXIT_COMMIT, str(exc), **plan)

    # 远端已有该分支才先同步，避免空仓库报 "couldn't find remote ref"。
    # 查远端、拉取都要走 github.com，这个环境常被挡（CONNECT 502 / 超时）。
    # 挡了不能就此收手：先本地提交，推送失败再自动走 API 通道——那条路以远端最新
    # 提交为 base 重建差异，不经过 git 传输层，所以拉不动也照样能推上去。
    try:
        has_remote_branch = remote_branch_exists(repo, branch)
    except Exception as exc:  # noqa: BLE001
        has_remote_branch = False
        plan["pull_skipped"] = f"查远端分支失败：{exc}"[:300]

    if has_remote_branch:
        pull = run_git(repo, "pull", "--rebase", "--autostash", "origin", branch)
        if pull.returncode != 0:
            run_git(repo, "rebase", "--abort")  # 收掉可能残留的 rebase 状态，否则 add/commit 会被卡住
            plan["pull_skipped"] = (pull.stderr or pull.stdout).strip()[:300]
    else:
        plan["first_push"] = True

    add_targets = [materials_dir, ".gitattributes"]
    idx_rel = f"{materials_dir}/index.html"
    if index_path and (repo / idx_rel).exists():
        add_targets.append(idx_rel)
    add = run_git(repo, "add", "-A", "--", *add_targets)
    if add.returncode != 0:
        return fail(EXIT_COMMIT, f"git add 失败：{add.stderr.strip()[:200]}", **plan)

    staged = run_git(repo, "diff", "--cached", "--name-only")
    staged_files = [line for line in staged.stdout.splitlines() if line.strip()]
    plan["staged_files"] = len(staged_files)

    if not staged_files:
        # 这次没改内容，但上一次可能留下没推成功的本地提交——不能因为"无变化"就不推了。
        ahead = run_git(repo, "rev-list", "--count", f"refs/remotes/origin/{branch}..HEAD")
        pending = ahead.stdout.strip() if ahead.returncode == 0 else ""
        if not pending or pending == "0":
            plan["message"] = "内容无变化，无需提交"
            print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
            return EXIT_OK
        plan["message"] = f"内容无变化，但有 {pending} 个本地提交还没推上去，继续推送"
        plan["pending_commits"] = pending

    if args.dry_run:
        plan["message"] = plan.get("message") or "dry-run：未提交未推送"
        plan["message"] += "；dry-run 到此为止"
        print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
        return EXIT_OK

    if staged_files:
        commit = run_git(repo, "commit", "-m", commit_message)
        if commit.returncode != 0:
            return fail(EXIT_COMMIT, f"提交失败：{(commit.stderr or commit.stdout).strip()[:250]}", **plan)
    plan["commit"] = run_git(repo, "rev-parse", "--short", "HEAD").stdout.strip()

    if args.no_push:
        plan["message"] = "已提交，未推送（--no-push）"
        print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
        return EXIT_OK

    if args.transport == "api":
        # 默认走官方 Git Data API：github.com:443 长期被掐断，先试 git 只会白等一次超时
        # （用户 2026-11-20 明确要求默认走 API）。失败才回落到 git 通道。
        plan["transport"] = "api"
        via = fallback_push_via_api(repo, branch)
        plan["api"] = via
        if via.get("ok"):
            # 对齐本地跟踪引用，否则下次会误判"还有提交没推"
            run_git(repo, "update-ref", f"refs/remotes/origin/{branch}", "HEAD")
            plan["message"] = "已提交并推送（官方 API 通道）"
            print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
            return EXIT_OK
        plan["api_error"] = str(via.get("tail") or via.get("reason") or "")[:300]
        push = run_git(repo, "push", "-u", "origin", branch, timeout=120)
        if push.returncode == 0:
            plan["transport"] = "git"
            plan["message"] = "API 通道失败，已用 git 通道推送"
            print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
            return EXIT_OK
        plan["push_error"] = (push.stderr or push.stdout).strip()[:400]
        return fail(EXIT_PUSH, "两条通道都没推上去，本地提交已保留", **plan)

    push = run_git(repo, "push", "-u", "origin", branch, timeout=600)
    if push.returncode != 0:
        plan["push_error"] = (push.stderr or push.stdout).strip()[:400]
        # github.com:443 经常被网络掐断（CONNECT 超时）而 api.github.com 可达。
        # 这种时候不该把活丢给人手工兜底：直接换官方 Git Data API 补推，令牌只发 api.github.com。
        plan["fallback"] = fallback_push_via_api(repo, branch)
        if plan["fallback"].get("ok"):
            plan["message"] = "git push 不通，已改走官方 API 通道推送成功"
            print(json.dumps({"ok": True, "code": EXIT_OK, **plan}, ensure_ascii=False, indent=2))
            return EXIT_OK
        plan["message"] = "推送失败：git 与官方 API 两条通道都不通，本地提交已保留"
        return fail(EXIT_PUSH, plan["message"], **plan)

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
