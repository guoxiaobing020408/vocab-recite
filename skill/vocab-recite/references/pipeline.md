# 技术管线：spec 格式、脚本用法与故障处理

## spec.json（唯一输入）

```json
{
  "title": "The Morning Interview",
  "cn_title": "晨间访谈",
  "subtitle": "男女双声 · 四档语速 · 点词查义",
  "dict_voice": "en-US-AvaMultilingualNeural",
  "target": ["politics", "crashed"],
  "speakers": {
    "A": {"label": "DANIEL · 主持人（男声）", "voice": "en-US-AndrewMultilingualNeural", "gender": "male"},
    "B": {"label": "MARIA · 市长（女声）", "voice": "en-US-AvaMultilingualNeural", "gender": "female"}
  },
  "levels": [
    {"code": "follow", "name": "跟读", "pause_ms": 1200, "ref": "练习速度，不对应考试", "rate": {"male": -21, "female": -18}}
  ],
  "intro": {"en": "Mia acts in a small theatre company and Theo is its assistant director. ...",
            "cn": "米娅在一家小剧团当演员，西奥是副导演……"},
  "reading": {"goal_seconds": 45},
  "words": [{"w": "politics", "ph": "/ˈpɒlətɪks/", "pos": "n.", "cn": "政治", "form": "", "note": ""}],
  "lines": [{"who": "A", "en": "... [[politics]] ...", "cn": "..."}]
}
```

- `lines[].en` 里用 `[[word]]` 标目标词；每个目标词只标一次。
- `words` 覆盖全文每个不重复单词（含目标词原形），**背景段 `intro` 的词形也算在内**。
- `intro`：20–50 词背景，不含目标词；PDF 首页、听读页顶部、文字版开头三处渲染，缺省则该段不出现（不报错）。
- 只有单口述时 speakers 留一个键；level code 自由命名但保持小写。
- 完整可运行示例：assets/example-dialogue.json（25 词 / 9 句对话，位于 Skill 包 assets 目录）。

## 脚本

```bash
python <skill>/scripts/check_environment.py            # 只读检查，输出 JSON 状态
python <skill>/scripts/check_collocations.py SPEC --pending pending.json      # 导出待复核清单
python <skill>/scripts/check_collocations.py --record pending.json         # 回写复核台账
python <skill>/scripts/check_collocations.py SPEC --strict              # 定稿复核，run_all 会自动先跑它
python <skill>/scripts/run_all.py     SPEC --out OUT --pdf --browser <browser路径>   # 一条命令跑完下面四步
python <skill>/scripts/build_material.py SPEC --out OUT --pdf --browser <browser路径>
python <skill>/scripts/make_audio.py  SPEC --out OUT   # 句子×档位 + 单词，写入 wpm.json
python <skill>/scripts/fetch_images.py SPEC --out OUT                    # 配图（库→词光→彩色 emoji→图标）
python <skill>/scripts/check_images.py SPEC [--set 词=ok|drop] [--apply] [--strict]   # 配图核验（硬闸口）
python <skill>/scripts/pack_player.py SPEC --audio OUT --out OUT
python <skill>/scripts/merge_audio.py SPEC --out OUT   # 每档拼一整段 MP3（已停用，仅 --merge 时用）
python <skill>/scripts/publish_github.py OUT --slug <slug>   # 默认走 API 通道（--transport git 可改）
python <skill>/scripts/publish_skill.py                      # 改完技能后同步本体到 skill/
python <skill>/scripts/push_via_api.py --repo REPO --branch main   # 官方 Git Data API 通道，两个发布脚本默认都调它
```

### 语料库相关（一次性维护，不参与每篇生成）

```bash
python <skill>/scripts/build_corpus.py build          # 建库：Tatoeba + 简明维基，约 30 分钟
python <skill>/scripts/fetch_ielts_pdfs.py            # 拉真题册 PDF（--only 1,2 可限量）
python <skill>/scripts/extract_ielts.py               # PDF → 干净句子（script / passage 两类）
python <skill>/scripts/build_corpus.py add-jsonl .cache/corpus/ielts.jsonl
python <skill>/scripts/build_corpus.py sync-terms     # 重建词表，屈折回退依赖它
python <skill>/scripts/pack_corpus.py pack|unpack     # 索引分卷 / 还原（跨机器搬运用）
python <skill>/scripts/wanglu_wordlist.py --build     # 王陆听力高频词表
python <skill>/scripts/fetch_pronunciation.py --spec SPEC   # 真人单词发音预热
```

其中 `extract_ielts.py` 必须用装了 PyMuPDF 的解释器跑（本机是 `C:\Program Files\python\python.exe`，
Python 3.8）；默认的 `python` 是 3.13 且只有 pypdf，同样 23 册要跑 40 分钟而不是 1 分钟。

| 脚本 | 产物 | 退出码 |
|---|---|---|
| check_environment.py | 状态 JSON（ready / partial / needs_setup / unavailable） | 0 |
| check_collocations.py | 逐目标词判定（pass / review / fail）+ 待复核清单 + 复核台账 | 0 无硬伤；2 有结论被拒收（缺依据）；3 有假搭配；4 `--strict` 下还有没复核的词 |
| run_all.py | 成品一次产齐；build 与 audio 并行，之后 pack、merge | 0 成功；4 搭配复核没过（未生成）；5 有步骤失败（failed_steps 指明哪个） |
| build_material.py | 文字版 .md、背诵页 .html、可选 .pdf | 0 成功；2 spec 错误；3 缺词条；4 PDF 失败 |
| make_audio.py | l01_A_cet4.mp3 等、words/*.mp3、wpm.json | 0 成功；2 缺 edge-tts；5 部分失败 |
| pack_player.py | 听读页 .html（音频内嵌） | 0 成功；5 句子音频不全 |
| merge_audio.py | `<标题>-跟读.mp3` 等四档整段音频（2026-11-20 起不再交付，默认不跑） | 0 成功；3 缺分句音频或帧头无法解析 |
| publish_github.py | 私有仓库内的一次提交 | 见 github-publish.md 的码表 |
| publish_skill.py | 技能本体同步到仓库 `skill/<name>/` | 0 已同步或无变化；2 配置缺失；3 仓库不可用；4 不是技能包；6 已提交未推送 |
| push_via_api.py | 走 GitHub 官方 API 提交，绕过 git 协议 | 0 成功或无待推；2 配置/令牌；3 API 不可达；4 无可推内容；5 上传失败；6 建树/提交/移动分支失败 |

- `make_audio.py` 可重跑补齐：句子按「文本+音色+语速」签名缓存到 `.audio_manifest.json`，单词按文件是否存在判断，已成功的一律跳过。
- 音频并发数默认 8，可用 `--concurrency` 调整；实测并发 10 仍全部成功，再往上没有明显收益。
- 播放层 `AP` 统一把内嵌音频转成 Blob URL 再交给播放器，并保留 Web Audio 解码兜底、单通道互斥（句子与点词共用一个通道，点词会中断连播）。实测 data URI 直喂在 Edge 与 iPad 上也能播，Blob 路径属加固而非修 bug，不要把它当成兼容性问题的必然解法。
- 整段 MP3（`merge_audio.py`）原本是给「根本不执行脚本」的环境兜底：iPad 文件 App、车机、U 盘、手环。**用户 2026-11-20 明确不要再出这四档**：分句音频已经内嵌在听读页里，四档只是重复封装，还多花几十秒、多推几 MB。默认不生成，需要时加 `--merge`。
- `--allow-missing` 只在用户明确接受降级时使用，输出必须标注缺失项。

## 标准顺序

1. 环境检查 → 按结果路由（见 SKILL.md）。
2. 写故事/对话（按 content-rules），写 spec.json。
3. `run_all.py --pdf` → 文字版 + 背诵页 + PDF + 分句音频 + 单文件听读页（不出整段 MP3），整篇约 40 秒（网络顺畅时 35 秒上下）。
4. 核对：打开 PDF 截图检查版式；打开听读页抽 3 个词点一遍确认弹卡内容。
5. `publish_github.py` → 推送本次成品到私有仓库（默认执行，失败只记录不阻塞）。

第 5 步为什么快：PDF 要等 Edge 冷启动约 20 秒，音频要联网合成一百多段，两者互不依赖，`run_all.py` 就同时开跑，总耗时等于较慢的那一个而不是两者之和。

三层省时叠加，实测（12 句 / 130 词）：
- 并发合成：音频从约 4 分钟降到 40 秒；
- 签名缓存：音频按「文本+音色+语速」判断，只补改动过的句子；
- PDF 复用：打印页逐字未变且 PDF 已在时直接复用，不再等浏览器启动。

| 场景 | 耗时 |
|---|---|
| 全新生成 | 45 秒（实测，含网络波动） |
| 原样重跑 | 约 7 秒 |
| 改一句后重跑 | 约 21 秒（PDF 需重出，音频只补那一句的四档） |

拼整段音频是一秒级的纯本地字节操作，四档合计不到 2 MB，不构成新的瓶颈。

## 故障处理

| 情况 | 处理 |
|---|---|
| 找不到浏览器 | 交付文字版 + 背诵页 HTML，明确说 PDF 未生成；提示用户手动打印 HTML |
| iPad / iPhone 打开听读页一片空白、按钮全无反应 | 文件 App 的「快速查看」只做静态预览，**不执行 JavaScript**，而页面的句子、按钮、词卡全靠脚本渲染。换真浏览器打开本地文件即可（Edge 实测可用，Safari 同类）。不要先怀疑音频格式 |
| 真浏览器里仍没声音 | 播放层已 Blob + Web Audio 双路兜底。再查设备静音、静音开关、页面是否需要点一下解锁 |
| edge-tts 未安装或网络不通 | 按 setup-guide 引导安装；用户拒绝时网页降级为浏览器自带语音，PDF 与文字版不受影响 |
| 缺词条（退出码 3） | 为缺失词补词条后重跑；不许用 --allow-missing 交差 |
| 搭配复核没过（退出码 3/4） | 3 按输出给的句型改写那句英文；4 先 `--pending` 导出清单，逐条联网核对后 `--record` 回写。不许跳过关卡直接生成，也不许凭印象填条 |
| 音频部分失败（退出码 5） | 重跑一次自动补齐；仍失败则列出失败文件，询问用户接受降级还是稍后再试 |
| 生成 100MB 级超长内容 | 词数超过 40 时建议拆成两篇，避免单文件网页过大 |
| 推送失败（退出码 6） | 本地提交已保留，告知用户稍后重跑或检查令牌；三件套照常交付 |

## 交付物命名

一篇材料一个目录：`<工作目录>/vocab-story/<日期>-<slug>/`，各脚本命令的 `--out` 全部指向它。目录内成品固定三件：`<标题>-文字版.md`、`<标题>.pdf`、`<标题>-听读页.html`（分句音频已内嵌，四档语速在页面里换）。四档整段 MP3 自 2026-11-20 起不再交付，听读页另有 `<标题>-背诵页.html`。文字版必须在聊天里贴出全文。

根目录另有 `index.html`（`build_index.py` 生成，`run_all.py` 收尾自动跑）：全部篇目的入口主页，每篇给听读页/背诵页/PDF/文字版四个入口，带搜索与目标词表。仓库侧 `materials/index.html` 由 `publish_github.py` 推送时自动刷新。

同一目录也是推送单元：`publish_github.py` 只挑出成品（听读页/背诵页 HTML、文字版 MD、PDF；旧篇的整段 MP3 若有也保留），以 `<slug>--listen.html` / `--recite.html` / `--print.pdf` / `--text.md` 平铺拷进仓库 `materials/` 根目录，其余 `spec.json`、`wpm.json`、`img/`、分句音频 `l01_A_cet4.mp3` 等中间文件一律不进仓库。所以中间文件可以放心留在同一目录里。仓库侧 `materials/index.html` 由 `publish_github.py` 推送时自动刷新，链接直接指向这些扁平文件名。
