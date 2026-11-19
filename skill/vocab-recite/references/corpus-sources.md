# 语料来源与授权边界

这份文档回答三个问题：**哪些语料能自动拿、哪些得用自己的副本、拿到之后怎么入库。**
下面是 2026-11-19 的实测结果。

## 一、剑雅真题：只用使用者自己的副本

Cambridge IELTS 1–21 是 Cambridge University Press & Assessment 的商业出版物。
网上流传的「免费全套 PDF」多为盗版转载，**技能本身不去找这些源**。

当使用者明确提供自己的题库仓库/自购副本时，按下面的流程把**句子**抽进本机索引：

```bash
python <skill>/scripts/fetch_ielts_pdfs.py          # 从使用者给的仓库拉 PDF（支持 --only 1,2）
python <skill>/scripts/extract_ielts.py             # 抽成干净句子
python <skill>/scripts/build_corpus.py add-jsonl .cache/corpus/ielts.jsonl
python <skill>/scripts/build_corpus.py sync-terms   # 刷新词表（屈折回退要用）
```

边界：PDF 原文不进任何推送，只留在 `.cache/corpus/raw/`；索引里的**句子**用于判断
「这个说法真的有人这么说吗」，不在成品里转述原文题目。

## 二、抽取器为什么不能「整页切句」

真题册里能用的句子只占很小一部分。整页直接切句会灌进大量垃圾：

| 垃圾类型 | 例子 | 处理 |
|---|---|---|
| 填空横线 | `(14) $ .....` | 含 2 个以上连续句点整句丢弃 |
| 题号尾标 | `... a stolen briefcase. Q3` | 行尾 `Q\d` / `Example` / `Repeat` 剥离 |
| 答题指令 | `Write your answers in boxes 8-10` | 短语黑名单整句丢弃 |
| 选项残片 | `C share work with their friends.` | 单字母 + 小写开头丢弃 |
| 答案页 / 评分表 | `Answer key`、`Band 7: Handles … well.` | 页面级识别，整页跳过 |
| 表格拼接 | `List of Factors A Books are…` | 一行内多个选项标记 → 丢弃 |
| 扫描层错乱 | `Uiey w ill go to hnuseuhn`、`sta「ted` | 非 ASCII 字符 / 单字母碎词 / 碎片占比 > 35% → 丢弃 |

只保留两类：

- **`script` 听力录音原文** —— `R: Good evening, City Police Station.` 这类对白，
  是口语语域的最高价值来源（对话式材料的复核主要靠它）。
- **`passage` 阅读文章正文** —— 学术书面语域，用于校验说明文式表达。

**排版差异要当心**：不同批次的册子排版不一，说话人标签有时与台词同行（`R: 内容`），
有时单独占一行（`R:` 换行再写内容），且扫描件的字符大小写常常乱掉（`vIsITOR`）。
识别逻辑对两种排版都做了合并处理，判据是「短行 + 冒号结尾」而不依赖大小写。

## 三、实测：23 册里哪些能用

| 情况 | 册次 | 说明 |
|---|---|---|
| 有完整文字层 | 剑 1–8、9（完整版）、10–15、17 | 直接抽取，每页约 1600 字符 |
| **纯扫描件（零文字层）** | 剑 16、18、19、剑 20（4 个 test） | 每页仅 12 字符（只剩「扫描全能王 创建」水印），**必须 OCR 才能用** |
| 损坏副本 | 剑 9（第一份） | 与完整版重复，已跳过 |

规律很明确：**越新的册子越可能是扫描版**。24 个 PDF 里只有 18 个能直接抽。

本机最终入库 **18,114 句**（script 5,187 / passage 12,927），加上 Tatoeba 与简明维基
共 **345 万句**。OCR 未做的册子会在抽取报告里显示「脚本 0 / 正文 0」，看到这个数字就是没文字层，
不要误以为抽取失败。

## 四、王陆雅思听力语料库：回答的是另一个问题

`PipiTang233/wanglu-dictation-app` 内置 5208 条听力高频词（其中 2312 条是短语），
带音标与中文。它能回答「这个词算不算雅思高频、属于哪个场景」：

```bash
python <skill>/scripts/wanglu_wordlist.py --build
python <skill>/scripts/wanglu_wordlist.py accommodation syllabus
```

**它不是句子语料，不能当搭配是否自然的证据。** 用途只有两个：判断词频、辅助选词。

它的网页版「真人发音」调用 `api.dictionaryapi.dev` 的音频地址，实测该地址已全部 404
（连它自己也在代码里写了回退到合成音的分支）。技能改用有道词典音库，见第五节。

## 五、真人单词发音

```bash
python <skill>/scripts/fetch_pronunciation.py --spec spec.json   # 预热
python <skill>/scripts/fetch_pronunciation.py --stats
```

- 来源：有道词典语音（`dict.youdao.com/dictvoice`，`type=1` 英音 / `type=2` 美音），
  实测单词级命中率高（含 syllabus、supervisor 这类此前其他接口取不到的词）。
- 只覆盖**单个单词**；短语和整句没有词典音，仍走 Edge TTS。
- 缓存留在 `.cache/pron/`，不进推送。个人学习用途、按篇批量（每篇几十个词）调用，不做整库爬取。

## 六、可自动获取的公开语料（技能默认用这些）

| 源 | 规模（实际入库） | 许可 | 语域 | 地址 |
|---|---|---|---|---|
| **Tatoeba** 英语句库 | 188.8 万句 | CC-BY 2.0 FR | `spoken` 日常口语 | `downloads.tatoeba.org/exports/per_language/eng/eng_sentences.tsv.bz2` |
| **Simple English Wikipedia** dump | 154.8 万句 | CC BY-SA 4.0 | `written` 说明文 | `dumps.wikimedia.org/simplewiki/latest/…xml.bz2` |

一个补「嘴上怎么说」，一个补「正式书面怎么写」。`by_register` 就是从这里来，
能直接判「对话里用了个书面搭配」这类别扭。

本地自用不受影响，**但不要把整库内容再分发**。

### 探索过但本机拿不到 / 不划算的

- **dictionaryapi.dev 音频**：JSON 接口可达，但 `media/pronunciations/…mp3` 全部 404。
- **Wikimedia Commons / Wiktionary 直连**：SSL 握手失败 / 代理 502，拿不到真人录音原件。
- **OPUS**（TED2020、Europarl）：下载站 SSL 校验失败。
- **Google Books Ngram**：JSON 接口 502。
- **Project Gutenberg**：503，且文学语言偏旧。
- **SKELL / COCA**：需交互或订阅，无法批量建库。

## 七、索引怎么搬到别的机器

索引重建约 30 分钟，直接搬更省事：

```bash
python <skill>/scripts/pack_corpus.py pack           # 压缩 + 分卷，产物在 .cache/corpus/dist/
python <skill>/scripts/pack_corpus.py unpack <目录>  # 还原，逐卷校验 SHA-256
```

分卷是为了绕开 GitHub 单文件 100MB 限制（整库 lzma 压缩后仍约 110MB）。

## 八、怎么确认库是好的

```bash
python <skill>/scripts/build_corpus.py stats                    # 各来源/语域句数
python <skill>/scripts/corpus_lookup.py "in spite of"           # 应几百条，以 spoken 为主
python <skill>/scripts/corpus_lookup.py "at the disposal of"    # 应个位数，以 written 为主
python <skill>/scripts/corpus_lookup.py "propose a plan"        # 应命中 variant: proposed a plan
```

最后一条验证屈折回退：FTS5 的短语查询里 `*` 不生效，靠词表（`term` 表）找真实屈折形式
再拼精确短语。看到 `variant:` 标记说明这一步在工作。
