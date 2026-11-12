# 配置指南

本 Skill 依赖四项环境条件。前三项无需账号、无需 Token、无付费；第四项（可选的仓库推送）需要一个 GitHub 细粒度令牌，权限只到指定仓库的 Contents 读写。

## 1. python-runtime（必需）

- 用途：运行全部脚本。
- 受影响功能：全部功能。
- 支持版本：3.10 及以上。
- 官方主页与下载：https://www.python.org/
- 官方文档：https://docs.python.org/3/
- 安装步骤：
  1. 访问 https://www.python.org/downloads/ 下载当前稳定版安装包；
  2. Windows 安装时勾选 "Add python.exe to PATH"；
  3. 验证：`python --version` 输出 3.10 及以上。
- verify：`python --version`
- security：无凭据；升级直接覆盖安装官方包。
- 轮换/撤销：卸载走系统"应用与功能"，或用官方安装包修复。
- 核验日期：2026-11-11；适用版本：Python 3.10–3.13。

## 2. edge-browser（可选，缺则 PDF 降级）

- 用途：无头打印 A4 背诵页为 PDF。
- 受影响功能：PDF 导出。
- 支持版本：Edge 或 Chrome 任意近期版本。
- 官方主页与下载：https://www.microsoft.com/edge/download
- 官方文档：https://learn.microsoft.com/microsoft-edge/
- 安装步骤：
  1. 访问 https://www.microsoft.com/edge/download 下载并安装；
  2. 无需登录、无需设置；脚本自动在常见安装路径与 PATH 中查找 msedge/chrome。
- verify：终端运行 `msedge --headless --version` 或确认安装路径存在 msedge.exe。
- security：无凭据；无头模式仅读取本地 HTML。
- 轮换/撤销：卸载走系统设置；撤销后 PDF 功能降级，其余不受影响。
- 核验日期：2026-11-11。

## 3. edge-tts（可选，缺则音频降级）

- 用途：调用微软 Edge 语音服务合成句子与单词音频（开源 Python 库，免 API Key、免注册）。
- 受影响功能：句子音频、单词发音、四档语速网页。
- 官方主页与文档：https://github.com/rany2/edge-tts
- 包索引：https://pypi.org/project/edge-tts/
- 安装步骤：
  1. `python -m pip install edge-tts`；
  2. 国内镜像加速：`python -m pip install edge-tts -i https://pypi.tuna.tsinghua.edu.cn/simple`；
  3. 验证：`python -c "import edge_tts; print('ok')"`。
- verify：`python -c "import edge_tts; print('ok')"`
- security：无凭据、无密钥；库联网调用微软公开语音接口，不发送个人数据。
- 网络要求：需能连通 speech.platform.bing.com:443。
- 过期/故障处理：微软接口偶发限流，脚本内置 3 次重试；持续失败属网络问题，恢复网络后重跑即可补齐。
- 轮换/撤销：`python -m pip uninstall edge-tts`。
- 核验日期：2026-11-11；适用版本：edge-tts 7.x。

## 4. github-private-repo（可选，缺则只交本地文件）

- 用途：把每篇成品提交并推送到用户的私有仓库做备份。
- 受影响功能：github-publish。
- 官方入口（令牌）：https://github.com/settings/tokens?type=beta
- 官方文档：https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens
- 登录入口：https://github.com/login
- 支持版本：Git 2.40 及以上，GitHub 细粒度 PAT。
- 配置步骤：
  1. 在 GitHub 网页手动创建一个空私有仓库（细粒度令牌没有建仓库权限）；
  2. 打开令牌页面 Generate new token，Expiration 选 90 days；
  3. Repository access 选 Only select repositories，**只勾目标仓库**；
  4. Repository permissions 只给 **Contents: Read and write**，其余全部 No access；
  5. 把仓库地址写入 `~/.workbuddy/vocab-recite/github.json` 的 `repo_url`；
  6. 把 `https://<用户名>:<令牌>@github.com` 写入 `~/.workbuddy/vocab-recite/.git-credentials`，并收紧文件权限。
- verify：`python <skill>/scripts/publish_github.py --check` 输出 `ok: true`。
- security：令牌只能访问指定仓库、仅 Contents 读写；存放于仓库外的受保护文件；脚本不读取、不打印、不传递令牌。
- 轮换/撤销：在令牌页面点 Regenerate 或 Delete；换值后更新 `.git-credentials` 再跑 `--check`。曾以明文出现过的令牌一律按已泄露处理，直接重新生成。
- 权限验证：`--check` 返回凭据无效时，先看令牌是否过期，再看 Repository access 里是否包了目标仓库。
- 核验日期：2026-11-11。

## 环境检查

配置完成后运行：

```bash
python <skill>/scripts/check_environment.py
```

输出 status 为 ready / partial / needs_setup / unavailable，只报告状态，不输出任何敏感值。
