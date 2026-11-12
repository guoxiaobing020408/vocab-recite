# 联网复核：确认母语者真的这么说

写故事时最容易犯的错不是语法错，是**语法没错、母语者不这么说**。为了让一个词出场，把两个不相干的词拼在一起，学习者背下来就是错的口语。所以每个目标词的搭配都必须**真的去查一遍**，而不是"我觉得可以"。

用户的原话：不存在的搭配、母语者不用的搭配，写出来就是误导学习英语的人。

白名单 `assets/collocations.json` 只是通用搭配库，它可能有漏、可能有错，也不能覆盖新词。**白名单命中只说明"这种写法在库里登记过"，不等于本次已经核对过。** 复核是每次生成都必须实际执行的动作。

## 复核什么

不是查"这个词什么意思"，是查**这个词跟它旁边的词能不能搭**。要回答三个具体问题：

1. 这个名词能不能被这个形容词修饰？（utter + apology？）
2. 这个动词能不能带这个介词、这个宾语？（expel him？还是 expel him from the site？）
3. 这个短语在真实语料里有没有人这么写？（a substantial money？）

词的释义对、搭配错，一样是错。

## 权威源与查法

证据分三级。**只有一级和二级能作为通过依据，三级不算证据。**

| 级别 | 源 | 能证明什么 | 怎么查 |
|---|---|---|---|
| 一级 | 剑桥、牛津学习者词典、Longman LDOCE、Collins COBUILD、Merriam-Webster Learner's | 词典收了这个词对，给出例句和介词框架 | 直接搜词条，看 **collocations / + noun / + prep** 栏和例句；不要只看第一条释义 |
| 二级 | SKELL 搭配检索、Google Books Ngram、COCA/BNC、YouGlish | 真实语料里有人这么用、频次多少 | SKELL 搜词看左右搭配词表；Ngram 比两条候选短语的高下；YouGlish 听真人怎么说 |
| 三级 | 翻译工具、同义词站、非母语者写的网页、模型自己的印象 | 不能作为依据 | —— |

`--pending` 导出的清单里，每个词都带好了上述源的可点地址，直接打开核对。

**查法要点：**

- 先看词条有没有搭配栏。有，就把句中的词对拿去比对；没有，读 2–3 条例句，看介词和名词位置出现过什么。
- Ngram 用来**比**，不用来**证**。两条候选短语一起查，看哪条有人用：`utter disaster` 有明显曲线，`utter apology` 平在零点——那就不是搭配。单条为零也可能是语料偏差，不能只凭它下结论。
- SKELL 查"这个词右边常跟什么词"，比词典更能看出真实习惯。
- 词形先还原：crashed → crash、bored → bore、shelves → shelf，用原形去查。

## 判定：什么算"有依据"

| 情况 | 结论 |
|---|---|
| 词典例句里出现了同样的词对（哪怕换了人称时态） | 通过，把例句原文抄进台账 |
| 词典搭配栏列出了这个名词/介词位置 | 通过 |
| 词典只有词条、没有相关例句，但 Ngram 或 SKELL 显示常见 | 通过，来源写语料库 |
| 只有翻译工具给我这个说法 | 不算，改写 |
| Ngram 平在零点、SKELL 也没有 | 判定为假，改写 |
| 词典说"A 才这么用"，而我写的是 B | 判定为假，改写 |

**台账只收带依据的结论。** 没有 `evidence`（例句原文）和 `source`（地址或词条名）的"我觉得可以"会被直接拒收——记不进去，覆盖率上不去，`--strict` 过不了，产物就生成不出来。这是故意的。

## 母语者不说的五个信号

拿不准时逐条对照，命中任何一条就先怀疑：

1. **换个近义词句子就塌** —— 这个搭配是被语义硬挤出来的，不是固定搭配。`substantial money` → 换成 `substantial funds` 顺了，说明它要的是量词或特定名词。
2. **词典例句里那个位置从没出现过你要的词** —— utter 的例句全是 disaster / nonsense / mess / chaos，你写 apology，就是越界。
3. **中文能顺译，英文读起来太整齐** —— `the street was in disorder` 中文"街道一片混乱"完全通顺，英文却是翻译腔。
4. **要加解释才说得通** —— 需要"这里其实是指……"才能讲清的搭配，基本就是编的。
5. **Ngram 平线、SKELL 查不到** —— 语料里没人说过。

## 查不到依据怎么办

按这个顺序退，**不许硬上**：

1. **改句子**，让目标词落到它真正的句型里（`expel him` → `expel him from the site`）；
2. **换义项**，用这个词另一个有例句支撑的用法；
3. **换词**，实在套不进去就换个目标词，宁可少一个词，也不给学习者一个错搭配。

查不到依据的搭配，一律不许进成品，也不许在交付里写"搭配已核对"。

## 复核留痕：导出 → 填 → 回写

三个命令构成一条闭环，每一步都可复核：

```bash
# 1. 导出待复核清单（只列还没有本人结论的词，附查询地址）
python <skill>/scripts/check_collocations.py SPEC --pending pending.json

# 2. 逐条联网核对，在 pending.json 里填 confirm / evidence / source
#    confirm = "ok"  → 这个用法成立，把词典例句原文填进 evidence，地址填进 source
#    confirm = "bad" → 这个用法不成立，改写句子
#    可选：手填 ok / bad 覆盖自动生成的用法片段（如 disorder 的关键在 left ... in disorder）

# 3. 回写台账
python <skill>/scripts/check_collocations.py --record pending.json
```

`auto_ok` 是脚本从原句里截出来的"本次用法单元"，命中即复用。它按句截断，只取目标词后两三个词，偶尔截得不够准（比如把 `left ... in disorder` 截成 `disorder for hours`）——这时手填 `ok` 写成你想确认的那段即可。

同一篇复跑第二次就快了：台账里已有的用法直接复用，只有新词和换了用法的词会进清单。台账结论有效期 540 天，过期自动回到待复核。

## 联网复核不成立时的降级

- 查不到网、打不开词典：**不许**用记忆代替核对，也不许宣称已复核。如实标注"本篇搭配未经联网复核"，等能查了补。
- 只查了白名单、没做复核：交付时必须说明"仅通过白名单校验，未做逐词复核"，不能说"搭配已核对"。
- 核心正确性无法保障（大量词查不到依据、语料矛盾）：停下来问用户，不要硬着头皮交付。

## 已经踩过的坑（都是真事）

| 写过的 | 为什么错 | 正确的 |
|---|---|---|
| utter apology | utter 只修饰 chaos / mess / disaster / nonsense 这类状态名词，且与动词 utter（说出）混淆 | an utter mess |
| substantial money | 修饰钱要带量词或换名词 | a substantial sum / cost / funds |
| expel him | 词典句型是 expel sb from sth，裸接人不成立 | expel him from the site |
| shield the files | shield 必须带 from | shield the files from anyone who came near |
| the street was in disorder | in disorder 用于房间、文件、思绪；街道要挂在 leave 上 | debris left the street in disorder |
| a lighter deal | 从轻判决的固定说法是 sentence | a lighter sentence |
| more desirable than a patch | desirable 常落 outcome / option 上 | a far more desirable outcome |
| factory crashed | 公司倒闭说 go under / close down / collapse | the market crashed；the factory closed down |
| shops went bare | 货架空了说 shelves were bare | the shelves went bare |
| honourable politics | honourable 修人或行为，不修领域名词 | Would you call that honourable? |
| a merry ending | 固定说法是 happy ending，merry 只搭 Christmas / mood | the whole town was merry |

这张表每次遇到新坑就加一行——它是这套材料最值钱的部分，比任何规则都具体。
