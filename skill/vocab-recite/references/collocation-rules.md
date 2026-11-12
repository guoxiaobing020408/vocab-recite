# 搭配体检：目标词必须住在真实句子里

写故事最容易犯的错不是语法错，而是**语法没错、英语母语者不说**。为了让一个词出场，把两个不相干的词拼在一起，学习者背下来就是错的口语。这条规则的来源就是用户的原话：别造英语里没有的搭配，那反而误导学习者。

## 判定标准

一个目标词的用法算合格，必须满足其一：

1. 词典（牛津 / 剑桥 / Collins）的搭配栏或例句里出现过同样的词对；
2. 该词采用的是它的固定句型（动词看介词框架，形容词看被修饰名词，名词看量词或固定短语）。

两条都不沾，就改句子，而不是放宽标准。

## 机器判定的三档

`scripts/check_collocations.py` 读 `assets/collocations.json`（通用搭配库）和 `assets/verify-log.json`（复核台账），逐词给结论：

| 结论 | 含义 | 处理 |
|---|---|---|
| 命中 bad | 已知的假搭配 | **必须改写**，退出码 3，不许生成 |
| 命中 ok，且台账有结论 | 白名单收录过，且本人核对过同一用法 | 放行 |
| 命中 ok，台账没结论 | 白名单登记过这种写法，**但本次没核对** | 进待复核清单，必须查 |
| 都没命中 | 库里没有这种用法 | 进待复核清单，必须查 |

白名单命中不等于可以交付。它只是"这种写法在库里登记过"，可能是别人填的，也可能本身就错。**每一篇的每个目标词都要有本次或台账里的复核结论。**

## 复核不是凭记忆

这是这套材料最容易糊弄过去、也最不能糊弄的一环。判断"这个搭配我见过"不算复核：

- 我的记忆里"utter apology 好像也能说"——查剑桥，utter 的例句全是 disaster / nonsense / mess，没有 apology，判假。
- 我的记忆里"substantial money 挺顺"——查牛津，只有 substantial sums of money，判假。

**凭记忆点头，和没查一样。** 只有两种情况算复核过：词典例句里出现了同样的词对；语料库（SKELL / Ngram / COCA）显示真人这么写。方法、源、判定标准全在 `collocation-verify.md`，按那个走。

复核结论要有留痕：`--pending` 导出 → 填 `evidence`（例句原文）和 `source`（地址）→ `--record` 回写台账。**没有依据和来源的结论会被拒收**，覆盖率上不去，`--strict` 过不了，产物就生成不出来。这不是刁难，是把"必须真查"做成机制。

## 按词性查句型

**动词查介词框架。** 框架缺了介词，句子就塌了：

- expel **sb from** sth —— 裸说 expel him 不成句
- shield **A from B** —— from 不能省
- fling sth **into / at** —— 要有落点
- leap **onto / over / into** —— 要有方向
- applaud **sb for** sth —— 赞人给理由

**形容词查被修饰名词。** 形容词的"脾气"由它能带的名词决定：

- utter 只带糟糕状态的抽象名词：chaos / nonsense / mess / disaster / silence / fool / lack。**不带 apology、excuse** 这类具体行为名词——而 utter 作动词本就是"说出"，一混就歧义
- substantial 修钱要带量词：a substantial **sum** / **amount** / **cost** / **funds**。裸的 substantial money 不成立
- desirable 常落在 outcome / option / location 上，或用 highly desirable
- honourable 修人或行为（honourable man / course of action），不修 politics 这种领域名词
- competent 修人、团队、机构（competent team / staff / authority），或 competent **in / at** sth

**名词查量词与固定短语。** 名词的错误大多出在"少一个量词"或"套错框架"：

- in disorder 用于房间、文件、思绪；塌方后的街道说 debris left the street in disorder（对齐 cause / leave sth in disorder），不说 the street was in disorder
- a lighter **sentence**（从轻判决），不是 a lighter deal
- a round of applause；applause 不可数，不说 an applause

**副词与介词短语查位置和搭配。** presumably 放句首或动词前；in haste 要挂在 act / leave / flee 这类动词上，不说 lawyers in haste。

## 词义要跟语境对齐

搭配对了，义项错了同样误导。例：grasp 在"弄懂"的语境里不能注成"抓住机会"。词条的中文义项必须和句中用法一致。

## 交付前的动作

1. `check_collocations.py SPEC --pending pending.json`，导出待复核清单。
2. 逐条联网核对（方法见 `collocation-verify.md`）：查词典例句 → 确认或改写 → 把例句原文和来源填进清单。
3. `check_collocations.py --record pending.json` 回写台账；被拒收的条目说明缺依据，回去补查。
4. `check_collocations.py SPEC --strict` 退出码 0，"已复核 N/N"满格才算定稿。
5. 交付时说明复核了多少个词、有没有走降级；查不到依据时如实标注"未经联网复核"。

白名单没有的词不是"自由发挥"，是"还没核对"。改稿时宁可换句子，也不要为了让检查通过而去放宽 `ok` 里的正则。新词查到的真实搭配补进 `assets/collocations.json`，下次直接受益。
