#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把对话从"一问一答、词全在女方"改成"两个亲历者轮流叙述、目标词平分"。

原则：每个目标词保留第一次复核时用过的真实搭配，只换承载它的句子和说话人，
这样已完成的搭配复核结论依然成立。
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\Administrator\.workbuddy\skills\vocab-recite\scripts")

LINES = [
    ("A", "Maria, they asked us both to record this for the town archive, so let me start: your [[extensive]] report on Riverside is why I came back.",
     "玛丽亚，镇上的档案馆让我们两个都来录这段口述，那就我先说——你那份关于滨河镇的详尽报告，是我回来的原因。"),
    ("B", "And yet the town looks [[ordinary]] in my photos, though its rise was [[extraordinary]]: real [[prosperity]] in a single decade.",
     "可在我的照片里，这座镇看上去平平无奇，尽管它的崛起非同寻常：十年之内就有了真正的繁荣。"),
    ("A", "It began with a [[prominent]] engineer who chose this valley for its [[mild]] climate.",
     "一切始于一位杰出的工程师，他看中了这里温和的气候。"),
    ("B", "Right, and within two years workers [[flocked]] to his factory from three counties.",
     "对，两年之内，三个县的工人都涌向了他的工厂。"),
    ("A", "Our [[status]] changed fast. My father said the town stopped being a village that year.",
     "我们的地位变得很快。我父亲说，那年之后镇上就不再是个村子了。"),
    ("B", "But what I recorded was a [[superficial]] calm; the trouble began to [[arise]] under it.",
     "但我记录下来的只是一种表面的平静；麻烦正在这层平静之下出现。"),
    ("A", "It was the old pipes. Inspectors had warned about a [[defect]] in the [[drainage]] system for years, and nobody listened.",
     "问题出在老管道。检查员多年来一直警告排水系统有缺陷，可没人听。"),
    ("B", "Then the river burst and water began to [[submerge]] the main street. By midnight the whole valley was in [[crisis]].",
     "然后河水决堤，大水开始淹没主街。到午夜，整个山谷都陷入了危机。"),
    ("A", "I was on the night shift that evening. I carried two children out of a doorway, but the [[tragic]] loss of one elderly [[resident]] still haunts me, because the [[rescue]] team reached him too late.",
     "那天晚上我在上夜班。我从一个门洞里抱出两个孩子，但一位年长居民的不幸遇难至今让我难以释怀——救援队赶到时已经太晚。"),
    ("B", "Afterwards there was an [[acute]] housing shortage, families fell into [[debt]], and people grew [[weary]] of waiting for help.",
     "灾后住房极度短缺，家家户户背上债务，人们也渐渐厌倦了等待救援。"),
    ("A", "[[Nevertheless]], we organized ourselves. I still keep the list of who cooked for whom that winter.",
     "尽管如此，我们还是组织了起来。我到现在还留着那年冬天谁给谁做饭的名单。"),
    ("B", "Then the inquiry named the [[politician]] who ran the water company. He had taken a [[bribe]], and the council voted to [[expel]] him from its ranks.",
     "后来调查点了那位经营自来水公司的政客的名。他收受过供应商的贿赂，议会表决把他开除出去。"),
    ("A", "He fought it for months before he had to [[concede]] that every charge was true.",
     "他抗辩了好几个月，最后不得不承认所有指控都属实。"),
    ("B", "And a website printed an [[erroneous]] [[translation]] of the mayor's speech: \"repair fund\" became \"secret fund\", and panic spread.",
     "还有个网站把市长讲话译错了——一次错误的翻译把「修缮基金」变成了「秘密基金」，恐慌随之蔓延。"),
    ("A", "That panic cost us weeks. The council voted to [[instruct]] independent engineers to test the network, and once they had [[diagnosed]] the fault, repairs [[commenced]] in early spring.",
     "那次恐慌让我们损失了好几周。议会表决聘请独立工程师检测管网；他们查明故障之后，维修在早春动工。"),
    ("B", "Our [[bid]] for federal money succeeded that spring, and every household paid a small [[deposit]] into a shared repair fund.",
     "那年春天，小镇争取到了联邦拨款，每户人家还往共有的维修基金里存了一小笔钱。"),
    ("A", "That fund [[entitles]] members to free inspections, and the cheap loans [[induced]] young couples to stay.",
     "这笔基金让成员有资格享受免费检修，低息贷款也吸引了年轻夫妇留下来。"),
    ("B", "So we learned to [[harness]] the river instead. Turbines now light the streets, and we refused to let fear [[dictate]] our future.",
     "于是我们学着驾驭这条河。水轮机如今点亮街道，我们也不让恐惧支配自己的未来。"),
    ("A", "The flood became a [[spur]] to reform, and the rebuilding built [[mutual]] trust between neighbours.",
     "那场洪水成了改革的推动力，而重建也建立了邻居之间的相互信任。"),
    ("B", "The new factories [[retained]] their young workers, and the council wrote [[gender]] equality into its hiring rules.",
     "新工厂留住了年轻工人，议会还把性别平等写进了招聘规则。"),
    ("A", "You can see it today: a [[recreation]] centre, a [[dental]] surgery, and a market by the lake.",
     "你今天就能看到：一座康乐中心、一家牙科诊所，还有湖边的集市。"),
    ("B", "Crowds [[assemble]] there every summer, a [[diverse]] mix of families, cyclists and photographers.",
     "每年夏天人群都在那儿聚集，家庭、骑行者、摄影师，各种各样的人。"),
    ("A", "Rooms cost more in July. Demand is [[elastic]]: when prices rise, visitors simply come in May, and the mayor keeps her own schedule [[flexible]] to meet them.",
     "七月的房价更贵。需求是有弹性的：价格一涨，游客就改在五月来；市长把自己的日程安排得很灵活，好接待他们。"),
    ("B", "I first [[encountered]] her at a planning [[convention]]. She had no time for speeches, so I had to [[condense]] my questions into three.",
     "我第一次是在一次规划大会上遇到她的。她没时间听长篇大论，我只好把问题浓缩成三个。"),
    ("A", "People who expected a [[fairy]] tale were living under an [[illusion]].",
     "指望童话式结局的人，其实是活在幻想里。"),
    ("B", "She [[resumed]] work the very morning after the flood, with the water still in the street.",
     "洪水过后第二天早上，水位还没退，她就复工了。"),
    ("A", "One [[incredible]] decade later, our output has [[overtaken]] its old rival, and the factories are [[competitive]] again.",
     "十年过去，难以置信的是，我们的产值超过了老对手，工厂也重新有了竞争力。"),
    ("B", "The lake now [[fascinates]] visitors who once came only to photograph mud. If we keep investing in people, we will [[reap]] the rewards, and our story is an [[inspiration]] to struggling towns everywhere.",
     "现在这片湖让游客着迷，而当年他们来这里只是为了拍淤泥。只要持续在人身上投入，我们就能收获回报——我们的故事也激励着各地正在挣扎的小镇。"),
    ("A", "Then let us stop the recording there, and let the archive keep the rest.",
     "那我们就把录音停在这里，剩下的交给档案馆吧。"),
]

MARK = re.compile(r"\[\[([^\]]+)\]\]")

spec_path = Path("spec.json")
spec = json.loads(spec_path.read_text(encoding="utf-8"))
spec["lines"] = [{"who": who, "en": en, "cn": cn} for who, en, cn in LINES]
spec["speakers"]["A"]["label"] = "DANIEL · 老居民（男声）"
spec["speakers"]["B"]["label"] = "MARIA · 作家（女声）"
spec["subtitle"] = "男女双声 · 四档语速 · 点词查义 · 58 词双方轮流叙述"
spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

# 分布与去重自检
count = {}
seen = {}
for index, line in enumerate(spec["lines"], start=1):
    for word in MARK.findall(line["en"]):
        key = word.lower()
        count[line["who"]] = count.get(line["who"], 0) + 1
        seen.setdefault(key, []).append(index)

targets = [t.lower() for t in spec["target"]]
dups = {w: v for w, v in seen.items() if len(v) > 1}
missing = [t for t in targets if t not in seen]
extra = [w for w in seen if w not in targets]

print("说话人目标词分布：", count, "总计", sum(count.values()))
print("漏掉的目标词：", missing)
print("重复出现：", dups)
print("标了标记但不在目标词表：", extra)
print("行数：", len(spec["lines"]))
