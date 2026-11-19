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

## 依据从哪来：词典 ≠ 唯一标准

用户 2026-11-18 明确提过：**不要只认词典词条里出现的那几句原话**。词典例句是抽样，收词有上限——很多母语者天天在说、雅思考官自己也在写的说法，词条里根本没列。拿"词典没这句"当"不能这么写"，会把自然句子硬改成别扭句子。

所以证据不再限词典，改为四个来源层级。**A、B、C 三级都可以单独作为通过依据。**

| 级别 | 源 | 能证明什么 | 怎么查 |
|---|---|---|---|
| **A 词典** | 剑桥、牛津学习者词典、Longman LDOCE、Collins COBUILD、Merriam-Webster Learner's | 这个词对是词典承认的固定搭配，给出介词框架 | 搜词条，看 **collocations / + noun / + prep** 栏和例句 |
| **B 考试语料 / 权威原文** | **剑桥雅思真题（Cambridge IELTS 4–19 阅读听力原文）、剑桥官方范文（examiner model answers）、IELTS 官方样题与备考材料**；**Ludwig.guru 的精确短语检索**（收 NYT / Guardian / Economist / 学术期刊原句并给出处）、**Merriam-Webster「Recent Examples on the Web」**（当日报刊原句） | 受过训练的母语写作者在正式语境里就是这么组织的——真实、可引用、语域明确 | 精确短语加引号搜 `"..." ielts`／`"..." "cambridge ielts"`；Ludwig 直接开 `https://ludwig.guru/s/短语`；MW 开 `/sentences/<词>` |
| **C 大规模语料** | **本地语料库 `.cache/corpus/`（Tatoeba 190 万句 + 书面语料，离线秒查）**、SKELL（BNC 语料）、COCA、Google Books Ngram、Tatoeba、YouGlish、主流英文报刊（Guardian/BBC/Reuters）原文 | 真实语料里有人这么用、频次多少、口语里是否成立 | 本地库用 `corpus_lookup.py` 秒查；SKELL 看左右搭配词表；Ngram 比两条候选高下；YouGlish 看口语实例 |
| **D 不算** | 翻译工具、同义词站、非母语者写的网页、模型自己的印象、AI 生成的"范文" | 不能作为依据 | —— |

`--pending` 导出的清单里，每个词都带好了上述源的可点地址，直接打开核对。

### 先查本地语料库（零联网、毫秒级）

**这一步要放在最前面**，因为它最快、也最不容易被"我觉得可以"糊过去。

`.cache/corpus/corpus.sqlite` 里存着一次性建好的真实句库（当前约 190 万条 Tatoeba 日常句 + 书面语料），支持短语精确检索：

```bash
python <skill>/scripts/corpus_lookup.py "proposed a plan"          # 命中数 + 例句 + 语域
python <skill>/scripts/corpus_lookup.py --check pending.json       # 整份清单批量速查
```

`--pending` 生成的清单里，每个词已经自带 `corpus` 字段（hits / by_register / samples），不用再手查。

怎么读这些数字：

| 结果 | 含义 | 下一步 |
|---|---|---|
| `hits ≥ 50` | 这个说法在真实句库里常见 | 可以直接用，`samples` 抄一句进 evidence |
| `3 ≤ hits < 50` | 有人这么用，不算常见 | 可用；若是关键句，再查 A 级确认 |
| `1 ≤ hits < 3` | 罕见 | 保留但复核语域；能换更常见的说法就换 |
| `hits = 0` | **这个具体说法在库里没出现** | **不等于错**。库里是口语为主的抽样，正式/书面搭配常常为 0 → 转 A 级词典或 B 级检索 |

`by_register` 还有个额外用处：它直接告诉你**这个搭配偏口语还是偏书面**。句子是对话却只在 `written` 里命中，就是语域不对，得换说法——这正是"读着别扭"最常见的来源。

语料库的边界要如实说：Tatoeba 是日常口语（简单句为主），`at the disposal of`、`proposed a plan` 这类正式搭配在里面注定是 0 命中。所以**本地 0 命中永远只是"该去别处查"的信号，不是判死的理由**。库里没有剑桥雅思真题原文——那是版权作品，不随技能分发；如你自己有合法副本，用 `build_corpus.py add-pdfs` 指向本地目录即可（只建本机索引，不推送）。

### 语域必须对得上（这条最容易被忽略）

**依据的语域要和句子的语域一致，否则等于换了种错法。**

- 故事/对话是**口语**：优先用 C 级的口语语料（Tatoeba、YouGlish、口语词典例句）和 A 级词典里的口语例句；拿雅思写作范文证明一句口语对白，不算数——书面正式语域成立，不代表嘴上会这么说。
- 故事情节若是**书面叙述**：B 级雅思/教材语料最贴，可用。
- 同一个词在两种语域里搭配可以不同（`resign` 口语 "I quit"／书面 "tender one's resignation"）。跨语域借证据，要在台账 `note` 里写明"依据语域不同，仅作结构参考"。

### B 级语料怎么用才不作假

1. **必须抄到原句**，不能只写"雅思里常见"。抄不到原句就等于没有依据。
2. **写清出处**：哪一本（Cambridge IELTS 14 GT Test 2）、哪一段（examiner model answer / Reading Passage 2）、哪个链接；用 Ludwig 就写它标注的报刊名与日期（NYT, 2000-08-30）。
3. **不能改写后再引用**：把范文句子改两个字充当"依据"，是伪造证据。
4. **搜不到就承认搜不到**，退回 A 级词典或改写句子，不要用"雅思应该会这么说"顶上。

### 真实案例（2026-11-18）：只认一本词典，把好句子改坏了

原句 `we proposed a plan to reverse the decline`。剑桥词条里只有 `propose to do sth`，**没有 `propose a plan` 的例句**，当时按"词典没这句"判死，改成了 `we proposed to reverse the decline`——结果反而更别扭（少了宾语）。

补查 B 级：

- Merriam-Webster 词条例句：**The mayor proposed a plan for a new bridge.**
- Ludwig 精确检索 60 条真人用例：NYT「First, it is not for us to propose a plan.」、Washington Post「Obama could propose a plan that funds health costs for patients…」

结论：原句成立，改回。**一本词典没列，只说明这本没列，不说明错。** 这是放松证据范围最直接的理由。

**查法要点：**

- 先看词条有没有搭配栏。有，就把句中的词对拿去比对；没有，读 2–3 条例句，看介词和名词位置出现过什么。
- Ngram 用来**比**，不用来**证**。两条候选短语一起查，看哪条有人用：`utter disaster` 有明显曲线，`utter apology` 平在零点——那就不是搭配。单条为零也可能是语料偏差，不能只凭它下结论。
- SKELL 查"这个词右边常跟什么词"，比词典更能看出真实习惯。
- 词形先还原：crashed → crash、bored → bore、shelves → shelf，用原形去查。

## 判定：什么算"有依据"

| 情况 | 结论 |
|---|---|
| A 级：词典例句里出现了同样的词对（哪怕换了人称时态） | 通过，把例句原文抄进台账 |
| A 级：词典搭配栏列出了这个名词/介词位置 | 通过 |
| B 级：剑桥雅思真题/官方范文/官方备考材料里抄到了同结构原句，且语域对得上 | **通过**，抄原句，`source` 写清是哪一本哪一节 + 链接 |
| B 级：只在书面范文里找到，却要用来支撑口语对白 | 不作数，换 C 级口语语料或改写 |
| C 级：Ngram / SKELL / Tatoeba / 报刊原文显示常见 | 通过，`source` 写语料库或报刊名 |
| A 级只有词条无例句，但 B 或 C 级有真实用例 | 通过（这正是放宽的意义） |
| 只有 D 级（翻译工具、同义词站、模型印象）给我这个说法 | 不算，改写 |
| A、B、C 三级都查不到 | 判定为假，改写 |
| 词典说"A 才这么用"，而我写的是 B，且 B 也没有真实用例 | 判定为假，改写 |

**关键：A 级查不到 ≠ 错。** 只有 B、C 也一起查空，才是错。反过来说，A 级查得到也不代表这句就自然——那是 `check_naturalness.py` 和下面的清单管的事。

**台账只收带依据的结论。** 没有 `evidence`（例句原文）和 `source`（地址或词条名）的"我觉得可以"会被直接拒收——记不进去，覆盖率上不去，`--strict` 过不了，产物就生成不出来。这是故意的。

## 母语者不说的五个信号

拿不准时逐条对照，命中任何一条就先怀疑：

1. **换个近义词句子就塌** —— 这个搭配是被语义硬挤出来的，不是固定搭配。`substantial money` → 换成 `substantial funds` 顺了，说明它要的是量词或特定名词。
2. **词典例句里那个位置从没出现过你要的词** —— utter 的例句全是 disaster / nonsense / mess / chaos，你写 apology，就是越界。
3. **中文能顺译，英文读起来太整齐** —— `the street was in disorder` 中文"街道一片混乱"完全通顺，英文却是翻译腔。
4. **要加解释才说得通** —— 需要"这里其实是指……"才能讲清的搭配，基本就是编的。
5. **Ngram 平线、SKELL 查不到** —— 语料里没人说过。

## 查不到词典依据怎么办

按这个顺序退，**不许硬上**：

0. **先别改句子**——去 B 级（剑桥雅思真题/官方范文/官方备考材料）和 C 级（语料库、报刊、Tatoeba）找真实用例。词典没收录、真实语料里却在用，这是最常见的情况，尤其雅思和报刊语料。找到了就直接通过，别为了迁就词典把好句子改坏。
1. **改句子**，让目标词落到它真正的句型里（`expel him` → `expel him from the site`）；
2. **换义项**，用这个词另一个有例句支撑的用法；
3. **换词**，实在套不进去就换个目标词，宁可少一个词，也不给学习者一个错搭配。

三级都查空的搭配，一律不许进成品，也不许在交付里写"搭配已核对"。

## 复核留痕：导出 → 填 → 回写

三个命令构成一条闭环，每一步都可复核：

```bash
# 1. 导出待复核清单（只列还没有本人结论的词，附查询地址）
python <skill>/scripts/check_collocations.py SPEC --pending pending.json

# 2. 逐条联网核对，在 pending.json 里填 confirm / evidence / source
#    confirm = "ok"  → 这个用法成立，把依据原句原文填进 evidence（词典例句 / 雅思范文原句 / 语料库实例都行）
#                      source 填地址，B 级要连"哪本书哪一节"一起写，如
#                      "Cambridge IELTS 14 GT Test 2 examiner model answer · https://..."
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
| **词典例句没收录就断定"不能这么写"** | 词典是抽样，不是全集。`reverse the losses`、`propose a plan` 这类说法雅思与报刊里都在用，因为词条例句没列就判死，是把自然句改坏 | 先查 B/C 级真实语料，再判 |

这张表每次遇到新坑就加一行——它是这套材料最值钱的部分，比任何规则都具体。
