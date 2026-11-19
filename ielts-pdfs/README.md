# 剑雅真题 PDF（自备副本）

这个目录是从使用者自己的题库仓库拉下来的剑桥雅思真题册，供 `extract_ielts.py`
抽句入本地语料库。**不随材料成品分发**，只在这台私有仓库里做备份，免得到处重新下载。

## 只有 `剑19A类.pdf` 被切分了

GitHub 普通仓库拒绝单文件超过 100MB，而这个文件是 100.5MB。合并回去：

```bash
cd ielts-pdfs
cat 剑19A类.pdf.part00 剑19A类.pdf.part01 剑19A类.pdf.part02 > 剑19A类.pdf
# 校验：应为 105388262 字节
```

其余 23 个都是原样 PDF，可直接打开。

## 哪些能直接抽句，哪些要先 OCR

| 能直接抽取（18 本） | 说明 |
|---|---|
| 剑 1、2、3、4、5、6、7、8、9（`_9_…91.pdf` 这份）、10、11、12、13、14、15、17 | 有完整文字层，每页约 1600 字符 |

| **纯扫描件（5 本，零文字层）** | 说明 |
|---|---|
| 剑 16、18、19、剑20 的 Test1–4 | 每页只剩「扫描全能王 创建」水印（约 12 字符），必须先 OCR |

`_9_剑桥雅思真题9.pdf`（21MB）与 `_9_剑桥雅思真题91.pdf`（10MB）是同一册的两个版本，
前者是扫描件、后者文字层完整。抽取器会自动跳过前者。

## 怎么用

```bash
python <skill>/scripts/extract_ielts.py --pdf-dir <本目录>      # 抽句
python <skill>/scripts/build_corpus.py add-jsonl .cache/corpus/ielts.jsonl
python <skill>/scripts/build_corpus.py sync-terms               # 屈折回退要用
```

抽取器只留两类句子：听力录音原文（`script`，口语语域）和阅读文章正文（`passage`）。
填空横线、题号、答题指令、评分表、答案页会被丢掉——理由见
`skill/vocab-recite/references/corpus-sources.md`。

## 边界

Cambridge IELTS 是 Cambridge University Press & Assessment 的商业出版物。
这些文件仅作为使用者自备副本存放在**私有**仓库，用于本机构建本地语料索引，
不要再分发、不要再公开镜像。
