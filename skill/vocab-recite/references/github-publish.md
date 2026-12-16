# 推送到 GitHub

每篇成品生成后，默认把这套材料提交并推送到用户的**私有仓库**，作为云端备份与版本历史。推送是交付的收尾动作：**失败不影响交付**，只如实说明原因。

## 先明确一件事

私有仓库里的网页**打不开**。GitHub 的 raw 链接对私有仓库要求登录态，所以推送上去的 HTML 不是"能发给别人点开听的链接"，而是备份。用户想听，仍然走本地文件（发微信、拷手机）。

因此本环节只负责存档，不要向用户暗示"推上去就能在线听"。若用户明确要在线可听的链接，那是另一个需求（公开仓库或静态托管），需要用户单独决定。

## 配置

配置文件：`~/.workbuddy/vocab-recite/github.json`，位于仓库之外，不进版本控制。**用户配过一次就长期有效，不要再询问仓库地址或令牌。**

```json
{
  "repo_url": "https://github.com/<owner>/<repo>.git",
  "branch": "main",
  "materials_dir": "materials",
  "repo_path": "WorkBuddy/vocab-recite-repo",
  "enabled": true
}
```

| 字段 | 说明 |
|---|---|
| `repo_url` | 私有仓库地址，必须已存在（脚本不会建仓库） |
| `branch` | 推送分支，默认 `main`；远端还没有该分支时按首推处理 |
| `materials_dir` | 仓库内存放成品的目录，默认 `materials` |
| `repo_path` | 本地克隆位置，相对家目录；不存在时脚本自动克隆 |
| `enabled` | 设 `false` 时整环节跳过，不报错 |

配置缺失或 `enabled` 为 `false`：跳过推送，交付时一句话说明"未配置仓库，本次只交本地文件"。

仓库不存在时（退出码 3），二选一：

- 引导用户在网页上新建一个私有仓库，建好重跑；
- 用户的令牌是经典令牌且带 `repo` 权限时，可由 agent 调 `POST /user/repos` 建私有仓库，再重跑。

## 凭据

令牌存放在 `~/.workbuddy/vocab-recite/.token`，git 通过 credential helper 从 `~/.workbuddy/vocab-recite/.git-credentials` 取用。脚本本身**不读取、不打印、不传递**令牌，日志里也不要出现令牌原文。

两种令牌的差别：

| 类型 | 前缀 | 建仓库 | 推送到已存在仓库 |
|---|---|---|---|
| 经典令牌 | `ghp_` | 可以（需 `repo` 权限） | 可以 |
| 细粒度令牌 | `github_pat_` | 不可以 | 可以（Contents: Read and write） |

细粒度令牌权限配法：Repository access 选 Only select repositories → 仅勾目标仓库；Repository permissions 只给 Contents: Read and write，其余全 No access。

令牌与仓库地址写上即成永久配置，后续不再询问。全局 git 已设置 `credential.https://github.com.helper=store --file=<上述 .git-credentials>`、`user.name`、`user.email`，换机器才需要重配。

## 目录约定

```
<materials_dir>/
  2026-11-11-the-town-that-bounced-back/
    The Town That Bounced Back-听读页.html
    The Town That Bounced Back-背诵页.pdf
    The Town That Bounced Back-文字版.md
```

目录名 = `生成日期-slug`。slug 由英文标题转小写、空格换连字符得到，只保留字母数字与连字符。

同一篇再次生成时进入**同名目录并覆盖**，历史由 git 提交记录承担，不另建 `-v2` 目录。

覆盖会删除旧目录，因此必须显式传 `--overwrite`。不加该参数时脚本拒绝执行并返回退出码 4，不删任何文件。删除范围被限定在 `materials_dir/<slug>` 之内，路径越界直接拒绝。

脚本会在仓库根写一条 `.gitattributes`（`* -text`），阻止 git 对 HTML/PDF 做换行转换。没有这条，Windows 上的 `core.autocrlf` 会把成品按行改写字节，备份就跟本地不完全一致了。


## 执行

```bash
python <skill目录>/scripts/publish_github.py <成品目录> --slug morning-interview
```

| 参数 | 作用 |
|---|---|
| `--slug` | 缺省时取成品目录名 |
| `--dry-run` | 只打印将要提交的内容，不提交不推送 |
| `--no-push` | 提交到本地，不推送（网络故障时用） |
| `--overwrite` | 仓库内已有同 slug 的 `materials/<slug>--*` 文件时允许覆盖；**不加就拒绝并退出码 4** |
| `--check` | 只检查配置与仓库连通性，不动文件 |

## 技能本体同步

仓库里两条线分开，互不覆盖：

```
materials/            每次生成的成品，publish_github.py 管（单层扁平，无子目录）
  valley-lodge--listen.html
  valley-lodge--recite.html
  valley-lodge--print.pdf
  valley-lodge--text.md
  index.html          全部篇目的入口主页（build_index.py 生成）
  ...

skill/                技能本体，publish_skill.py 管
  vocab-recite/
    SKILL.md
    assets/           含 verify-log.json 复核台账
    references/
    scripts/
    skill-dependencies.json
```

**触发时机是"改完技能之后"，不是每次出材料。**版本号变了就同步一次，两件事不要混在一个收尾动作里。

```bash
python <skill目录>/scripts/publish_skill.py
```

| 参数 | 作用 |
|---|---|
| `--source` | 指定技能包目录，缺省取脚本所在包 |
| `--dry-run` | 只打印将要同步的位置，不动文件 |
| `--no-push` | 只提交到本地，网络故障时用 |

- 脚本会先清空 `skill/<name>/` 再整目录复制，所以删掉的文件也会在仓库里消失，不会残留。只动自己这一个目录，不碰 `skill/` 下的其他技能。
- 自动排除 `__pycache__`、`*.pyc`、`.DS_Store`、`Thumbs.db`。
- 内容与仓库一致时不产生空提交，返回 `unchanged: true`。
- 复核台账 `assets/verify-log.json` 要跟着上去：它是复核结论的积累，换机器还能接着用，别当中间文件排除掉。
- 退出码：`0` 已同步或无变化；`2` 配置缺失或已禁用；`3` 仓库不可用；`4` 不是技能包；`6` 已本地提交但推送失败。

## 主站被挡时的 API 通道

`git push` 走的是 `github.com` 的 git 服务。有些网络环境会放行 `api.github.com` 却挡掉主站，报错长这样：

```
CONNECT tunnel failed, response 502
```

这时不要反复盲试，也不要找第三方中转。先判断两件事：

```bash
curl -sS -m 15 -o /dev/null -w "%{http_code}\n" https://api.github.com   # 200 说明这条路能用
cd <repo_path> && git ls-remote origin main                              # 通了就照常 git push，别绕路
```

主站不通、API 通的时候，用官方 Git Data API 把本地提交推上去：

```bash
python <skill目录>/scripts/push_via_api.py --dry-run    # 先看要传哪些文件
python <skill目录>/scripts/push_via_api.py              # 真推
```

| 参数 | 作用 |
|---|---|
| `--dry-run` | 只算变更清单，不写远端 |
| `--repo` | 本地仓库路径，缺省取配置里的 `repo_path` |
| `--branch` | 目标分支，缺省取配置里的 `branch` |
| `--base` | 基准提交，缺省用远端同名分支最新提交；可用短 sha |
| `--message` | 覆盖提交信息 |
| `--keep-local` | 成功后不改动本地 HEAD |
| `--timeout` | 单次请求超时秒数，缺省 180 |

**它在做什么**：读取远端分支头 → 用本地未推的提交算出变更文件 → 逐个上传内容（base64 blob）→ 组目录树（删除用 `sha: null`）→ 建提交 → 移动分支指针。全程只与 `api.github.com` 通信，不经过 `git push`，也不经过任何第三方。

**代价说清楚**：本地积压的几个提交会被**压成一个远端提交**，提交信息里列出原来那几条标题。文件内容逐字节一致，但远端历史变成线性的一条。所以它是网络堵死时的应急路，不是日常主路——网络正常一律走 `git push`。

**安全边界**：

- 令牌只发往 `api.github.com`，只加在 `Authorization` 头里，不打印、不写日志。
- 令牌优先取 `GITHUB_TOKEN` / `GH_TOKEN` 环境变量，其次取 `~/.workbuddy/vocab-recite/.token`。
- **不用第三方镜像或加速中转**。那类服务要求你交出令牌和目标地址，私有仓库等于把钥匙递出去，且留档不受你控制。
- 目标仓库不是私有仓库时脚本会打一行警告。

**默认走官方 API 通道（2026-11-20 起）**：`publish_github.py` 与 `publish_skill.py` 都先调 `push_via_api.py`（GitHub Git Data API），输出里 `transport=api` 即表示走的是这条；`github.com:443` 长期被掐断，先试 git 只会白等一次超时。API 失败才回落 `git push`（`transport=git`），两条都不通才保留本地提交。要强制走 git 用 `--transport git`。成功后脚本会 `update-ref` 对齐本地跟踪引用，**不要再手工补一次 `git push`**。

**成功后本地会自动对齐**：`git fetch` + `git reset --mixed origin/<branch>`，只动索引和 HEAD，工作树一个字节都不碰。

**对齐失败的例外（2026-11-17 实际遇到）**：`github.com` 被挡、只有 `api.github.com` 通时，API 推送能成功，但随后的 `git fetch` 也会失败，输出 `"local_reset": "fetch 失败，本地指针未动"`。此时远端多了一个提交，而本地 HEAD 停在原提交上——**内容一致（两边的 tree 哈希相同），但不是远端的祖先**。

网络恢复后按这个顺序收尾，别直接 `git push`（会被判非快进）：

1. 本地还有没推上去的提交（比如之后又改了文档）：`git fetch origin && git rebase origin/main && git push`——rebase 保留你的提交，**不要用 `reset --hard`**，那会把本地提交丢出分支。
2. 本地没有额外提交：`git fetch origin && git reset --hard origin/main` 即可（未跟踪文件不受影响）。
3. 本地缺远端基准提交、fetch 又不通时，`push_via_api.py` 会自动降级成 **tree-diff 模式**（2026-11-20 起）：直接拿远端这棵树的文件清单和本地 HEAD 逐文件比 blob sha，只传变化的那几个文件，再以远端基准为父建新提交。所以不再需要先 fetch，输出里会带 `"mode": "tree-diff（本地无基准提交，按文件 sha 直接比对）"`。

**退出码**：

| 码 | 含义 | 处理 |
|---|---|---|
| 0 | 成功，或本地无待推内容 | 收工 |
| 2 | 配置或令牌有问题 | 按提示补配置；交付照常完成 |
| 3 | `api.github.com` 也不可达 | 这条路也堵死了，保留本地提交，等网络恢复 |
| 4 | 无待推内容 / 远端还没有该分支 | 首条历史用 `git push`；缺基准提交已会自动走 tree-diff，不再报这个错 |
| 5 | 上传文件内容失败 | 看返回的 `file` 定位是哪个文件 |
| 6 | 建树、建提交或移动分支失败 | 看 `detail`；远端可能已有并发提交，重新跑一次 |

首次用这条路建议先开一条临时分支试：`--branch _api-test`，确认远端文件与本地一致后再删掉该分支，别直接拿 `main` 做试验。

## 冲突与失败

| 情况 | 处理 |
|---|---|
| 仓库为空（远端还没有目标分支） | 直接首推，不执行 `pull`，不会报 `couldn't find remote ref` |
| 仓库有远端新提交 | 先 `pull --rebase`，成功再推送；rebase 冲突则中止，**不动工作区**，报告冲突文件名 |
| 推送被拒（权限/令牌过期） | 停止推送，保留本地提交，提示用户检查令牌是否过期或权限缺失 |
| 网络不可达 | 保留本地提交，告知用户稍后重试，本次交付照常完成 |
| 仓库路径不是 git 仓库 | 停止，提示删除 `repo_path` 后重跑（脚本会重新克隆） |
| 本地克隆默认分支叫 `master` | 脚本自动 `checkout -B <branch>` 对齐，避免 push 时 refspec 不存在 |

任何情况下都**不强制推送**、不 `reset --hard`、不删除仓库内其他目录。

## 退出码

| 码 | 含义 |
|---|---|
| 0 | 成功（含"无变更"） |
| 2 | 未配置或已禁用 |
| 3 | 克隆/仓库不可用 |
| 4 | 复制成品失败 |
| 5 | 提交失败 |
| 6 | 推送失败（本地提交已保留） |

交付时按退出码给一句话说明，不要把 stderr 原文直接丢给用户。

## 令牌轮换与撤销

令牌过期或被撤销后推送会失败（退出码 3 或 6）。此时：

1. 让用户在 GitHub 令牌页面重新生成或新建；
2. 同时更新两个文件：`~/.workbuddy/vocab-recite/.token` 与 `~/.workbuddy/vocab-recite/.git-credentials` 中 `https://<user>:<token>@github.com` 那一行；
3. 两个文件权限收到仅当前用户可读（`chmod 600` + `icacls /inheritance:r`）；
4. 跑 `--check` 确认恢复后再推送。

提醒用户：令牌曾以明文出现过的，一律按已泄露处理，重新生成比沿用更稳妥。
