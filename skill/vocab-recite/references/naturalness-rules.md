# 自然度规则：句子得像人话

搭配复核管「这个词这么用对不对」，这一步管「这句话这么说别不别扭」。
两个闸口是两回事：一个词可以落在词典里真有例句的搭配上，整句仍然读着像机器翻的。

用户的原话（2026-11-18）：「单词已经经过审核了，但语法还有用词很别扭……可以校验一些常用的表达，而不是凭空捏造出一些不常用的表达。」
所以这一步的判定标准只有一条：**母语者在日常对话里会不会这么说**。不会，就改。

## 顺序：先机器，后自己

1. 先跑 `check_naturalness.py`，把机械可证的问题清零（error 级必须为 0）。
2. 再对着下面的清单，逐句自问一遍。脚本抓不到语义错配和生造复合词，这部分只能靠读。

```bash
python <skill>/scripts/check_naturalness.py SPEC
python <skill>/scripts/check_naturalness.py SPEC --evidence   # 附带真实句库佐证（联网）
python <skill>/scripts/corpus_lookup.py "put time at the disposal of"   # 本地库，毫秒级
```

`--evidence` 会拿每个目标词的用法片段去查 Tatoeba（百万人写的日常句）。命中数为 0 **不是错**，只说明这个具体说法在大众句库里不常见——配合下面第 2 类问题一起看。真要判"这么说行不行"，按下一节的顺序找依据，别只凭 Tatoeba 一个源。

**本地语料库还有个专门的用法：查语域。** 一句话读着别扭，常常不是搭配错，而是**语域串了**——对话里用了书面腔，或者说明文里用了口头禅。`corpus_lookup.py` 的 `by_register` 直接给出分布：只在 `written` 命中、句子却是对白，就该换说法。这比凭感觉判"别扭"可靠得多。

```bash
python <skill>/scripts/corpus_lookup.py "in spite of the shock"   # 看 spoken / written 分布
```

## 脚本判什么（error = 必须改）

| rule | 说明 | 改法 |
|---|---|---|
| `adverb_in_subject` | 主语里塞副词：no one **still there** was competent | 副词挪到动词旁，或改成从句（the people who stayed） |
| `dangling_tail` | 句尾悬垂非限定短语：…, and I had faith in his plan, **to try once more** | 把目的单独说一句 |
| `prep_chain` | 一句里三个介词短语串起来（固定搭配除外） | 拆一句，或把其中一个改成从句 |
| `long_sentence` | 超过 30 词 | 拆句 |
| `comma_pile` | 4 个以上逗号/破折号 | 一个逗号换一个句号 |
| `no_question` | 双人对话里一个问句都没有 | 让一方真的发问 |

warn 级（看情况改）：`target_pile`（一句塞 3 个以上目标词）、`nominal_stack`（抽象名词成串）、`passive`（被动句）、`same_opener`（连续三句同词开头）、`no_inflection`（目标词全是原形）、`stiff_pattern`（存在句+关系从句、make+宾语+形容词、in the Xtion of 之类）。

## 脚本判不了的（必须逐句自问）

**1. 语义错配** —— 词对，但宾语/主体搭不上。
> We put every spare hour and every last coin **at the disposal of the whole team**.
「时间、硬币交给团队支配」在英语里说不通：at sb's disposal 的主语通常是资源/人，能被人调用，不是「小时数」。
改成：We put our time and our savings at the disposal of the team.

**2. 生造复合词** —— 两个词各自都对，拼起来没人这么说。
> a small **recreation fund** / from the menu to the **rota**
但**"词典里没这个搭配"不等于生造**——先按下一节查真实语料，B、C 级都查空才算生造。
`recreation fund` 在我查过的资源里确实不常见（词典只有 recreation area / centre / facilities），那才改成 `recreation area`。
同理：`rota` 是英式内部行话，学习者材料里换 `schedule`。

**3. 隐喻拉得太远** —— 词典里那个搭配是比喻义，但你的句子把它当字面用。
> we were almost **submerged in debt**（勉强可接受，商业写作里有）
> he could **dictate the terms of our recovery**（dictate the terms 是谈判用语，配 recovery 就飘了）
处理：留一个最自然的，其余换成直白说法；或把它放在上下文已经托住的位置。

**4. 为了塞词硬造的从句** —— 把两件不相干的事用一个逗号焊起来。
> That gave us sufficient confidence, **and** I had absolute faith in his plan, **to try once more**.
拆成两句，各说一件事。

**5. 语域不对** —— 对话里蹦出书面语/公告腔。
`in spite of` 偏正式但可接受；`it was like he could dictate...` 这种「like + 完整从句」在口语里要用 `it felt as if`。

## 拿真实语料当镜子（别自己评自己）

脚本管不了"读着别扭"，因为别扭是相对的——相对的是**母语者真实写/说过的句子**。所以判的时候要有一个外部参照，不能只凭自己的语感。

**查的顺序（用户 2026-11-18 定）**：词典例句 → **剑桥雅思真题/官方范文/官方备考材料** → 大规模语料库与报刊原文。前两级都查不到再判"不自然"。

| 句子类型 | 该看哪类语料 |
|---|---|
| 叙述、复盘、论证（像我们这种对话体） | 剑桥雅思阅读原文、官方范文（examiner model answers）、报刊原文——最接近 |
| 日常口语对白 | Tatoeba、YouGlish、口语词典例句 |
| 固定说法（at sb's disposal / carry sb through） | 词典搭配栏 + 语料实例，**照抄不改** |

**怎么用（避免形式主义）**：

1. **同结构对比**，不是找同词。要确认的是「主句 + 分词短语 + 目的状语」这种骨架是否常见，不是找一模一样的句子。
2. **抄得到原句才算数**。只记得"范文里好像有"就是没有。
3. **雅思语料是书面正式语域**。它能证明「结构在正式叙述里成立」，不能证明「咖啡馆老板嘴上这么说」。我们的对话体介于两者之间——可用雅思语料校验骨架，但用词要落到口语能说的范围（`utilise` 换成 `use`，`commence` 换成 `start`）。
4. **找不到不等于错**，但**找不到又要用一个冷门说法**，就换成更常见的那一个。学习者材料不该拿生僻用法冒险。

## 改写手法（按优先级）

1. **先删**：删掉不承担信息的修饰语，大半别扭是因为句子太长。
2. **拆句**：一个逗号换一个句号；平均句长控制在 10–14 词。
3. **换主语**：把「抽象名词做主语」（the pressure, the situation）换成具体的人（we, he, the auditor）。
4. **换高频动词**：make/conduct/perform/implement → do / get / cut / keep / set up。
5. **把名词化还原成动词**：the execution of the plan → we executed the plan。
6. **固定说法就照抄**：at sb's disposal、cut the waste not the people、carry sb through——别自己改造。
7. **留口语标记**：对话里允许 Then the accounts: / And after he left, / That scare only…，这些是真实语流的连接方式，不是废话。
8. **让问句真的问**：不要写成「老师考学生」（问方只有 And then?），也不要把所有问句写成反问。

## 改完必须回头再验一次搭配

句子一改，台账里那条「这个词在这个用法上核对过」的结论就可能失效。
**改过的句子，涉及的目标词要重新 `--pending` → 联网核 → `--record`**，然后 `--strict` 到 0。
不要以为「上次查过这个词」就能沿用——查的是用法，不是词。

## 反例库（每次遇到新的就补进来）

| 别扭 | 为什么 | 改成 |
|---|---|---|
| no one still there was competent enough | 主语里插副词 | nobody on the staff was competent enough |
| I nearly decided to resign that very day | nearly 修 decided 语义拧 | I was ready to resign that day |
| we executed each step, from the menu to the rota, without missing a single day | 三个介词短语 + 行话 | we executed the plan step by step, without missing a day |
| it was like he could dictate the terms of our recovery | like + 从句，书面腔 | it felt as if he could dictate the terms of our recovery |
| they carried us back | 短语不存在 | they carried us through |
| He laid out each next step so clearly | each next 叠用 | He set out every step so clearly that… |
