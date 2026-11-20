#!/usr/bin/env python3
"""git push 被网络挡住时的备用通道：走 GitHub 官方 Git Data API 提交。

不经过 git-receive-pack，只与 api.github.com 通信。令牌只发往 api.github.com，
不经过任何第三方中转。

用法：
    python push_via_api.py                          # 把本地未推的提交推到配置的分支
    python push_via_api.py --dry-run                # 只算要传什么，不写远端
    python push_via_api.py --branch _test           # 推到另一条分支（不存在则创建）
    python push_via_api.py --keep-local             # 成功后不改动本地 HEAD

退出码：0 成功或无需推送；2 配置/令牌问题；3 api.github.com 不可达；
        4 本地无可推内容；5 上传内容失败；6 建树/提交/移动分支失败。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

CONFIG_PATH = Path.home() / ".workbuddy" / "vocab-recite" / "github.json"
TOKEN_PATH = Path.home() / ".workbuddy" / "vocab-recite" / ".token"
API_ROOT = "https://api.github.com"

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_UNREACHABLE = 3
EXIT_NOTHING = 4
EXIT_UPLOAD = 5
EXIT_WRITE = 6


def emit(payload: dict, code: int) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return code


def run_git(repo: Path, *args: str, binary: bool = False, timeout: int = 180):
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=not binary,
        encoding=None if binary else "utf-8",
        errors=None if binary else "replace",
        timeout=timeout,
    )


def load_config(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("配置文件不是 JSON 对象")
    return data


def read_token(cfg: dict) -> str:
    """令牌优先取环境变量，其次取凭据文件。两者都没有才报配置问题。"""
    env = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if env:
        return env
    raw = cfg.get("token_path") or str(TOKEN_PATH)
    path = Path(raw).expanduser()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    token = path.read_text(encoding="utf-8").strip().splitlines()[0].strip()
    if not token:
        raise ValueError(f"令牌文件为空：{path}")
    return token


def parse_repo_slug(url: str) -> str:
    """从 clone 地址取出 owner/repo。"""
    text = url.strip()
    for prefix in ("https://", "http://", "git://"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.startswith("git@"):
        text = text.split(":", 1)[-1]
    if text.endswith(".git"):
        text = text[:-4]
    parts = [p for p in text.split("/") if p]
    if len(parts) < 3:
        raise ValueError(f"无法从地址解析 owner/repo：{url}")
    return f"{parts[-2]}/{parts[-1]}"


class Api:
    def __init__(self, token: str, slug: str, timeout: int = 180):
        self.token = token
        self.slug = slug
        self.timeout = timeout

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        url = path if path.startswith("http") else f"{API_ROOT}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "vocab-recite-api-channel")
        if data:
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}

    def repo_path(self, suffix: str = "") -> str:
        return f"/repos/{self.slug}{suffix}"


def remote_head(api: Api, branch: str) -> str | None:
    try:
        ref = api.call("GET", api.repo_path(f"/git/ref/heads/{branch}"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return (ref.get("object") or {}).get("sha")


def local_object_exists(repo: Path, sha: str) -> bool:
    return run_git(repo, "cat-file", "-e", sha).returncode == 0


def unpushed_commits(repo: Path, base: str) -> list[dict]:
    """列出 base..HEAD 之间的提交，最早的在前。"""
    proc = run_git(repo, "log", "--reverse", "--format=%H%x1f%s", f"{base}..HEAD")
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[:300])
    out: list[dict] = []
    for line in proc.stdout.splitlines():
        if "\x1f" not in line:
            continue
        sha, subject = line.split("\x1f", 1)
        out.append({"sha": sha.strip(), "subject": subject.strip()})
    return out


def changed_paths(repo: Path, base: str) -> list[tuple[str, str]]:
    """base..HEAD 的变更，返回 [(状态, 路径)]。状态取 A/M/D。"""
    proc = run_git(repo, "diff", "--name-status", "-z", "--no-renames", base, "HEAD", binary=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stdout or b"").decode("utf-8", "replace")[:300])
    raw = (proc.stdout or b"").decode("utf-8", "replace")
    tokens = [t for t in raw.split("\x00") if t]
    pairs: list[tuple[str, str]] = []
    i = 0
    while i + 1 < len(tokens):
        status = tokens[i][:1].upper()
        path = tokens[i + 1]
        pairs.append((status if status in {"A", "M", "D"} else "M", path))
        i += 2
    return pairs


def blob_entry(repo: Path, path: str) -> dict:
    """取单个文件的 mode 与内容，供上传与建树用。"""
    proc = run_git(repo, "ls-tree", "HEAD", "--", path)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(f"取 mode 失败：{path}")
    head = proc.stdout.split("\t", 1)[0].split()
    mode, kind, sha = head[0], head[1], head[2]
    if kind != "blob":
        raise RuntimeError(f"暂不支持非文件条目：{path}（{kind}）")
    content = run_git(repo, "cat-file", "blob", sha, binary=True)
    if content.returncode != 0:
        raise RuntimeError(f"读取内容失败：{path}")
    return {"path": path, "mode": mode, "sha": sha, "data": content.stdout}


def remote_tree_map(api: Api, tree_sha: str) -> dict:
    """远端某棵目录树的全量清单：path -> (mode, blob sha)。"""
    tree = api.call("GET", api.repo_path(f"/git/trees/{tree_sha}?recursive=1"))
    if tree.get("truncated"):
        raise RuntimeError("远端目录树过大被 API 截断，这条降级路径不适用，等网络恢复走 git push")
    out: dict[str, tuple[str, str]] = {}
    for node in tree.get("tree") or []:
        if node.get("type") == "blob":
            out[node["path"]] = (node.get("mode") or "100644", node["sha"])
    return out


def local_tree_map(repo: Path) -> dict:
    """本地 HEAD 的全量清单：path -> (mode, blob sha)。"""
    proc = run_git(repo, "ls-tree", "-r", "-z", "HEAD")
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[:300])
    out: dict[str, tuple[str, str]] = {}
    for chunk in (proc.stdout or "").split("\x00"):
        if not chunk.strip():
            continue
        meta, path = chunk.split("\t", 1)
        mode, kind, sha = meta.split()
        if kind == "blob":
            out[path] = (mode, sha)
    return out


def push_by_tree_diff(api: Api, repo: Path, branch: str, base: str,
                      message: str | None, dry_run: bool, keep_local: bool) -> int:
    """本地没有远端基准提交时（git 传输出不通、又 fetch 不下来）的降级路径。

    不碰本地历史：拿远端这棵树的文件清单和本地 HEAD 逐文件比 blob sha，
    只把真正变了的传上去，再以远端基准为父建一个新提交。
    主站被挡时这是唯一走得通的路，不能因为"缺 base"就整个放弃。
    """
    try:
        base_commit = api.call("GET", api.repo_path(f"/git/commits/{base}"))
        base_tree = (base_commit.get("tree") or {}).get("sha")
        if not base_tree:
            return emit({"ok": False, "code": EXIT_WRITE, "message": "基准提交里没有目录树"}, EXIT_WRITE)
        remote = remote_tree_map(api, base_tree)
        local = local_tree_map(repo)
    except RuntimeError as exc:
        return emit({"ok": False, "code": EXIT_WRITE, "message": str(exc)}, EXIT_WRITE)
    except urllib.error.HTTPError as exc:
        return emit({"ok": False, "code": EXIT_WRITE, "message": f"读取远端目录树失败：{exc.code}"}, EXIT_WRITE)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return emit({"ok": False, "code": EXIT_UNREACHABLE, "message": f"读取远端目录树中断：{exc}"}, EXIT_UNREACHABLE)

    added = sorted(p for p, (_, sha) in local.items() if remote.get(p, ("", ""))[1] != sha)
    removed = sorted(p for p in remote if p not in local)
    plan = {"slug": api.slug, "branch": branch, "base": base,
            "mode": "tree-diff（本地无基准提交，按文件 sha 直接比对）",
            "files_to_upload": added, "files_to_delete": removed, "repo_path": str(repo)}

    if not added and not removed:
        plan["message"] = "远端与本地内容完全一致，无需推送"
        return emit({"ok": True, "code": EXIT_OK, **plan}, EXIT_OK)
    if dry_run:
        plan["message"] = "dry-run：未上传、未建提交、未动远端"
        return emit({"ok": True, "code": EXIT_OK, **plan}, EXIT_OK)

    entries: list[dict] = []
    for path in added:
        mode, sha = local[path]
        content = run_git(repo, "cat-file", "blob", sha, binary=True)
        if content.returncode != 0:
            return emit({"ok": False, "code": EXIT_UPLOAD, "file": path,
                         "message": "读取本地内容失败", **plan}, EXIT_UPLOAD)
        payload = base64.b64encode(content.stdout).decode("ascii")
        try:
            blob = api.call("POST", api.repo_path("/git/blobs"),
                            {"content": payload, "encoding": "base64"})
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            return emit({"ok": False, "code": EXIT_UPLOAD, "file": path,
                         "message": f"上传失败：{exc.code}", "detail": detail, **plan}, EXIT_UPLOAD)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return emit({"ok": False, "code": EXIT_UNREACHABLE, "file": path,
                         "message": f"上传中断：{exc}", **plan}, EXIT_UNREACHABLE)
        entries.append({"path": path, "mode": mode, "type": "blob", "sha": blob["sha"]})

    for path in removed:
        entries.append({"path": path, "mode": remote[path][0], "type": "blob", "sha": None})

    try:
        tree = api.call("POST", api.repo_path("/git/trees"),
                        {"base_tree": base_tree, "tree": entries})
        commit = api.call("POST", api.repo_path("/git/commits"), {
            "message": message or "materials: 经 API 通道推送（tree-diff 模式）",
            "tree": tree["sha"],
            "parents": [base],
        })
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        return emit({"ok": False, "code": EXIT_WRITE, "message": f"建树或建提交失败：{exc.code}",
                     "detail": detail, **plan}, EXIT_WRITE)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return emit({"ok": False, "code": EXIT_UNREACHABLE, "message": f"建树或建提交中断：{exc}", **plan}, EXIT_UNREACHABLE)

    new_sha = commit["sha"]
    plan["remote_commit"] = new_sha[:10]
    try:
        api.call("PATCH", api.repo_path(f"/git/refs/heads/{branch}"),
                 {"sha": new_sha, "force": False})
        plan["ref_action"] = "moved"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        return emit({"ok": False, "code": EXIT_WRITE, "message": f"移动分支失败：{exc.code}",
                     "detail": detail, **plan}, EXIT_WRITE)

    if not keep_local:
        moved = run_git(repo, "update-ref", f"refs/remotes/origin/{branch}", new_sha)
        plan["local_note"] = ("已更新 origin 跟踪指针，本地 HEAD 未动"
                              "（历史等下次网络恢复 pull 时收敛）"
                              if moved.returncode == 0 else "更新 origin 指针失败，不影响远端")
    plan["message"] = "已通过 API 通道推送（tree-diff 模式）"
    return emit({"ok": True, "code": EXIT_OK, **plan}, EXIT_OK)


def build_commit_message(commits: list[dict], override: str | None) -> str:
    if override:
        return override
    if len(commits) == 1:
        return commits[0]["subject"]
    lines = [commits[-1]["subject"], "",
             f"经 API 通道推送，包含 {len(commits)} 个本地提交：", ""]
    lines += [f"- {c['subject']}" for c in commits]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="走 GitHub 官方 API 把本地提交推上去（git push 不通时用）")
    ap.add_argument("--config", default=str(CONFIG_PATH), help="配置文件路径")
    ap.add_argument("--repo", help="本地仓库路径，缺省取配置里的 repo_path")
    ap.add_argument("--branch", help="目标分支，缺省取配置里的 branch")
    ap.add_argument("--base", help="基准提交，缺省用远端同名分支的最新提交")
    ap.add_argument("--message", help="覆盖提交信息")
    ap.add_argument("--dry-run", action="store_true", help="只算变更清单，不写远端")
    ap.add_argument("--keep-local", action="store_true", help="成功后不改动本地 HEAD")
    ap.add_argument("--timeout", type=int, default=180, help="单次 API 请求超时秒数")
    args = ap.parse_args()

    cfg_path = Path(args.config).expanduser()
    try:
        cfg = load_config(cfg_path)
    except FileNotFoundError:
        return emit({"ok": False, "code": EXIT_CONFIG, "message": f"未找到配置文件：{cfg_path}"}, EXIT_CONFIG)
    except Exception as exc:  # noqa: BLE001
        return emit({"ok": False, "code": EXIT_CONFIG, "message": f"配置无法解析：{exc}"}, EXIT_CONFIG)

    try:
        token = read_token(cfg)
    except FileNotFoundError as exc:
        return emit({"ok": False, "code": EXIT_CONFIG,
                     "message": f"未找到令牌文件：{exc}",
                     "hint": "配置 GITHUB_TOKEN 环境变量，或写入凭据文件后重试"}, EXIT_CONFIG)
    except Exception as exc:  # noqa: BLE001
        return emit({"ok": False, "code": EXIT_CONFIG, "message": f"令牌不可用：{exc}"}, EXIT_CONFIG)

    try:
        slug = parse_repo_slug(cfg.get("repo_url") or "")
    except Exception as exc:  # noqa: BLE001
        return emit({"ok": False, "code": EXIT_CONFIG, "message": str(exc)}, EXIT_CONFIG)

    repo_raw = args.repo or cfg.get("repo_path") or "WorkBuddy/vocab-recite-repo"
    repo = Path(repo_raw).expanduser()
    if not repo.is_absolute():
        repo = Path.home() / repo
    if not (repo / ".git").is_dir():
        return emit({"ok": False, "code": EXIT_CONFIG, "message": f"不是 git 仓库：{repo}"}, EXIT_CONFIG)

    branch = args.branch or cfg.get("branch") or "main"
    api = Api(token, slug, timeout=args.timeout)

    # 1. api.github.com 是否可达且令牌有效
    try:
        info = api.call("GET", api.repo_path())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        code = EXIT_CONFIG if exc.code in (401, 403, 404) else EXIT_UNREACHABLE
        return emit({"ok": False, "code": code, "slug": slug,
                     "message": f"API 返回 {exc.code}，说明地址可达但权限或仓库名有问题",
                     "detail": detail}, code)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return emit({"ok": False, "code": EXIT_UNREACHABLE, "slug": slug,
                     "message": "api.github.com 不可达，这条路也走不通，等网络恢复再试",
                     "detail": str(exc)[:300]}, EXIT_UNREACHABLE)

    if not info.get("private", False):
        print(json.dumps({"warning": "目标仓库不是私有仓库，请确认这是你要推的地方",
                          "slug": slug}, ensure_ascii=False))

    # 2. 基准提交与待推内容
    try:
        base = args.base or remote_head(api, branch)
    except urllib.error.HTTPError as exc:
        return emit({"ok": False, "code": EXIT_WRITE, "message": f"读取远端分支失败：{exc.code}"}, EXIT_WRITE)

    if not base:
        return emit({"ok": False, "code": EXIT_NOTHING,
                     "message": f"远端没有分支 {branch}，API 通道不负责建首条历史，请先用 git push",
                     "slug": slug}, EXIT_NOTHING)

    # 基准可能是短 sha，API 只认完整 sha，先让 git 展开
    resolved = run_git(repo, "rev-parse", "--verify", f"{base}^{{commit}}")
    if resolved.returncode == 0 and resolved.stdout.strip():
        base = resolved.stdout.strip()

    if not local_object_exists(repo, base):
        fetch = run_git(repo, "fetch", "origin", branch)
        if fetch.returncode != 0 or not local_object_exists(repo, base):
            # git 传输出不通、本地又没这个基准提交：不清零，改用「远端树 vs 本地树」直接比对。
            # 这条通道存在的意义就是主站被挡时也能推，所以不能卡在"缺 base"上。
            return push_by_tree_diff(api, repo, branch, base, args.message,
                                     args.dry_run, args.keep_local)

    try:
        commits = unpushed_commits(repo, base)
        changes = changed_paths(repo, base)
    except Exception as exc:  # noqa: BLE001
        return emit({"ok": False, "code": EXIT_NOTHING, "message": str(exc)}, EXIT_NOTHING)

    if not commits or not changes:
        return emit({"ok": True, "code": EXIT_OK, "slug": slug, "branch": branch,
                     "base": base, "message": "本地没有待推送内容"}, EXIT_OK)

    added = [p for s, p in changes if s in {"A", "M"}]
    removed = [p for s, p in changes if s == "D"]
    plan = {
        "slug": slug, "branch": branch, "base": base,
        "commits": [c["subject"] for c in commits],
        "files_to_upload": added, "files_to_delete": removed,
        "repo_path": str(repo),
    }

    if args.dry_run:
        plan["message"] = "dry-run：未上传、未建提交、未动远端"
        return emit({"ok": True, "code": EXIT_OK, **plan}, EXIT_OK)

    # 3. 上传文件内容
    entries: list[dict] = []
    for path in added:
        try:
            item = blob_entry(repo, path)
        except Exception as exc:  # noqa: BLE001
            return emit({"ok": False, "code": EXIT_UPLOAD, "message": str(exc), **plan}, EXIT_UPLOAD)
        payload = base64.b64encode(item["data"]).decode("ascii")
        try:
            blob = api.call("POST", api.repo_path("/git/blobs"),
                            {"content": payload, "encoding": "base64"})
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            return emit({"ok": False, "code": EXIT_UPLOAD, "file": path,
                         "message": f"上传失败：{exc.code}", "detail": detail, **plan}, EXIT_UPLOAD)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return emit({"ok": False, "code": EXIT_UNREACHABLE, "file": path,
                         "message": f"上传中断：{exc}", **plan}, EXIT_UNREACHABLE)
        entries.append({"path": item["path"], "mode": item["mode"], "type": "blob", "sha": blob["sha"]})

    for path in removed:
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})

    # 4. 组目录树、建提交
    try:
        base_commit = api.call("GET", api.repo_path(f"/git/commits/{base}"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        return emit({"ok": False, "code": EXIT_WRITE, "base": base,
                     "message": f"取基准提交失败：{exc.code}（确认基准 sha 完整且在这个仓库里）",
                     "detail": detail, **plan}, EXIT_WRITE)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return emit({"ok": False, "code": EXIT_UNREACHABLE, "base": base,
                     "message": f"取基准提交中断：{exc}", **plan}, EXIT_UNREACHABLE)

    base_tree = (base_commit.get("tree") or {}).get("sha")
    if not base_tree:
        return emit({"ok": False, "code": EXIT_WRITE, "message": "基准提交里没有目录树", **plan}, EXIT_WRITE)

    try:
        tree = api.call("POST", api.repo_path("/git/trees"),
                        {"base_tree": base_tree, "tree": entries})
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        return emit({"ok": False, "code": EXIT_WRITE, "message": f"建目录树失败：{exc.code}",
                     "detail": detail, **plan}, EXIT_WRITE)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return emit({"ok": False, "code": EXIT_UNREACHABLE, "message": f"建目录树中断：{exc}", **plan}, EXIT_UNREACHABLE)

    try:
        commit = api.call("POST", api.repo_path("/git/commits"), {
            "message": build_commit_message(commits, args.message),
            "tree": tree["sha"],
            "parents": [base],
        })
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        return emit({"ok": False, "code": EXIT_WRITE, "message": f"建提交失败：{exc.code}",
                     "detail": detail, **plan}, EXIT_WRITE)

    new_sha = commit["sha"]
    plan["remote_commit"] = new_sha[:10]

    # 5. 移动或新建分支指针。远端已有该分支用 PATCH，没有用 POST。
    try:
        api.call("PATCH", api.repo_path(f"/git/refs/heads/{branch}"),
                 {"sha": new_sha, "force": False})
        plan["ref_action"] = "moved"
    except urllib.error.HTTPError as exc:
        if exc.code not in (404, 422):
            detail = exc.read().decode("utf-8", "replace")[:300]
            return emit({"ok": False, "code": EXIT_WRITE, "message": f"移动分支失败：{exc.code}",
                         "detail": detail, **plan}, EXIT_WRITE)
        try:
            api.call("POST", api.repo_path("/git/refs"),
                     {"ref": f"refs/heads/{branch}", "sha": new_sha})
            plan["ref_action"] = "created"
        except urllib.error.HTTPError as exc2:
            detail = exc2.read().decode("utf-8", "replace")[:300]
            return emit({"ok": False, "code": EXIT_WRITE, "message": f"新建分支失败：{exc2.code}",
                         "detail": detail, **plan}, EXIT_WRITE)

    # 6. 让本地与远端对齐：fetch 后用 mixed 重置，工作树一个字节都不动
    plan["local_reset"] = None
    if not args.keep_local:
        fetch = run_git(repo, "fetch", "origin", branch)
        if fetch.returncode == 0:
            reset = run_git(repo, "reset", "--mixed", f"origin/{branch}")
            plan["local_reset"] = "ok" if reset.returncode == 0 else (reset.stderr or reset.stdout).strip()[:200]
        else:
            plan["local_reset"] = "fetch 失败，本地指针未动"

    plan["message"] = "已通过 API 通道推送"
    return emit({"ok": True, "code": EXIT_OK, **plan}, EXIT_OK)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
