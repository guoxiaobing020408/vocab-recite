# 本地语料索引（分卷）

`corpus.sqlite` 是本机语料库的完整索引，用于生成材料时毫秒级复核「这个说法真的有人这么说吗」，
不用联网查词典。

索引内容（截至 2026-11-19）：

| 来源 | 句数 | 语域 |
|---|---|---|
| Tatoeba 英语句库（CC-BY 2.0 FR） | 1,888,330 | spoken |
| 简明英语维基（CC BY-SA 4.0） | 1,547,903 | written |
| 剑雅真题抽句（听力原文 + 阅读正文） | 18,114 | spoken / academic |
| **合计** | **3,454,xxx** | |

## 为什么是分卷

GitHub 普通仓库拒绝单文件超过 100MB，而整库 lzma 压缩后仍是 148MB。所以按 40MB 切成
若干 `corpus.sqlite.xz.partNN`，`manifest.json` 里记录了每卷的 SHA-256 与原始字节数。

## 怎么还原

```bash
python <skill>/scripts/pack_corpus.py unpack <本目录>
```

脚本会逐卷校验 SHA-256，解压到 `.cache/corpus/corpus.sqlite`，最后核对总字节数。
任何一卷缺失或校验失败会直接报错，不会产出半个库。

## 不还原也能用

没有索引时技能仍能工作，只是复核环节退回联网查词典（慢 10 倍以上）。重建索引：

```bash
python <skill>/scripts/build_corpus.py build        # Tatoeba + 简明维基，约 30 分钟
python <skill>/scripts/extract_ielts.py             # 需自备真题 PDF（本仓库 ielts-pdfs/）
python <skill>/scripts/build_corpus.py add-jsonl .cache/corpus/ielts.jsonl
python <skill>/scripts/build_corpus.py sync-terms
```

## 真人发音缓存 `pron-cache.zip`

271 个单词的真人读音（有道词典音库，3.2MB），是生词卡发音的来源。
解压到技能目录下即可，省掉首次生成时逐个抓取的时间：

```bash
cd <skill>/.cache && unzip <仓库>/corpus/pron-cache.zip -d pron
```

没有这份缓存也不会失败——`make_audio.py` 会在合成阶段按需抓取，只是首次慢几秒。
新增的词会自动补进去，不需要手动维护。

## 边界

剑雅真题的 PDF 原文在 `ielts-pdfs/`（24 册，669MB），这里只有从那些副本抽出的**句子**，
用途是判断表达是否真实存在。Tatoeba / 维基内容的许可要求署名，自用不受影响，
**不要再把整库内容公开分发**。
