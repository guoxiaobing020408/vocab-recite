# -*- coding: utf-8 -*-
import json
pend = json.load(open("pending.json", encoding="utf-8"))
ev = {
"extensive": ("ok", "an extensive report / extensive use of sth 见词条例句", "Cambridge: extensive"),
"ordinary": ("ok", "at times it was only ordinary（作表语）；an ordinary neighbourhood", "Cambridge: ordinary"),
"extraordinary": ("ok", "He told the extraordinary story of his escape；extraordinary achievement", "Cambridge: extraordinary"),
"prosperity": ("ok", "词条例句含形容词修饰 prosperity 的用法", "Cambridge: prosperity"),
"prominent": ("ok", "a prominent politician/engineer 类修饰用法有例句", "Cambridge: prominent"),
"mild": ("ok", "mild climate/weather 有例句", "Cambridge: mild"),
"flocked": ("ok", "flock to sth（人们涌向某地）有例句", "Cambridge: flock (verb)"),
"status": ("ok", "social status 与 status 作「社会地位」用法有例句", "Cambridge: status"),
"superficial": ("ok", "superficial 修饰抽象名词（表面的）有例句支撑", "Cambridge: superficial"),
"arise": ("ok", "problems/difficulties arise 有例句", "Cambridge: arise"),
"defect": ("ok", "a defect in sth 介词框架有例句", "Cambridge: defect"),
"drainage": ("ok", "drainage system 有例句", "Cambridge: drainage"),
"submerge": ("ok", "She was taken to hospital after being submerged in an icy river；语料库 Plants were submerged", "Cambridge: submerge"),
"crisis": ("ok", "词典框架 face a crisis / in crisis / resolve a crisis（无 fall into crisis，句子已改为 was in crisis）", "Cambridge: crisis"),
"tragic": ("ok", "tragic loss 有直接例句", "Cambridge: tragic"),
"resident": ("ok", "elderly resident / local residents 有例句", "Cambridge: resident"),
"rescue": ("ok", "rescue sb from sth 及物框架；rescue team 见词条", "Cambridge + Longman: rescue"),
"acute": ("ok", "acute water/housing shortage 有直接例句", "Cambridge: acute"),
"debt": ("ok", "词典框架 fall/get/go into debt（原句 took on debt 已改为 fell into debt）", "Cambridge: debt"),
"weary": ("ok", "weary of sth 介词框架有例句", "Cambridge: weary"),
"nevertheless": ("ok", "句子副词（句首后接逗号）用法有例句", "Cambridge: nevertheless"),
"politician": ("ok", "词条例句确认普通名词用法", "Cambridge: politician"),
"bribe": ("ok", "take/accept/offer a bribe 有例句", "Cambridge: bribe"),
"expel": ("ok", "expel sb from sth（开除/驱逐）有例句", "Cambridge: expel"),
"concede": ("ok", "concede that + 从句有例句", "Cambridge: concede"),
"erroneous": ("ok", "erroneous information/translation 修饰名词有例句", "Cambridge: erroneous"),
"translation": ("ok", "形容词修饰 translation 有例句", "Cambridge: translation"),
"instruct": ("ok", "instruct sb to do sth 有例句", "Cambridge: instruct"),
"diagnosed": ("ok", "diagnose the fault/problem/illness 有例句", "Cambridge: diagnose"),
"commenced": ("ok", "work/training commenced 不及物用法有例句", "Cambridge: commence"),
"bid": ("ok", "a bid for sth（词典只给此框架；原句 won its bid 已改为 The bid for federal money succeeded）", "Cambridge: bid"),
"deposit": ("ok", "make/pay a deposit 有例句（put a deposit into 无证据，句子已改为 paid a small deposit）", "Cambridge: deposit"),
"entitles": ("ok", "Being unemployed entitles you to free medical treatment（entitle sb to sth 直接例句）", "Cambridge: entitle"),
"induced": ("ok", "They induced her to take the job by promising editorial freedom（induce sb to do sth）", "Cambridge: induce"),
"harness": ("ok", "There is a great deal of interest in harnessing wind and waves as new sources of power；The dam harnesses water power", "Cambridge: harness"),
"dictate": ("ok", "dictate the terms / The policy change has been dictated by its need（支配、决定）", "Cambridge: dictate"),
"spur": ("ok", "名词框架 a spur to sth：The win would be a spur to even greater effort（for 改为 to）", "Cambridge: spur (noun)"),
"mutual": ("ok", "a partnership based on mutual respect, trust and understanding", "Cambridge: mutual"),
"retained": ("ok", "retain staff/talent/employees；We will retain all of the employees", "Cambridge Business: retain"),
"gender": ("ok", "gender equality 有直接例句（gender balance 无词条证据，已改为 gender equality）", "Cambridge: gender"),
"recreation": ("ok", "a recreation area/centre 在词条 More examples 中直接出现", "Cambridge: recreation"),
"dental": ("ok", "Oxford: a dental surgery (= where a dentist sees patients)；dental treatment/care（dental clinic 无词典证据，已改为 dental surgery）", "Oxford Learner's: dental"),
"assemble": ("ok", "Over 50,000 people assembled in the main square；the crowd that had assembled outside", "Cambridge: assemble"),
"diverse": ("ok", "语料库 The diverse mix of crops that loosely define horticulture", "Cambridge: diverse"),
"elastic": ("ok", "Business 词条：Luxury goods are price elastic；an exceptionally elastic market；定义即销量随价格变化", "Cambridge Business: elastic"),
"flexible": ("ok", "My schedule is flexible - I could arrange to meet with you any day next week", "Cambridge: flexible"),
"encountered": ("ok", "On their way home they encountered a woman selling flowers", "Cambridge: encounter"),
"convention": ("ok", "a convention of travel agents；She addressed attendees at the annual convention", "Cambridge: convention"),
"condense": ("ok", "condense sth into sth 有例句", "Cambridge: condense"),
"fairy": ("ok", "fairy tale 独立词条确认（a traditional story written for children）", "Cambridge: fairy tale"),
"illusion": ("ok", "under the illusion / no illusions about（chasing an illusion 无证据，句子已改为 living under an illusion）", "Cambridge: illusion"),
"resumed": ("ok", "resume your post/job；resume production；the match resumed", "Cambridge: resume"),
"incredible": ("ok", "an incredible story；fired with incredible accuracy", "Cambridge: incredible"),
"overtaken": ("ok", "Our US sales have now overtaken our sales in Europe；Plastic soon overtook cash", "Cambridge: overtake"),
"competitive": ("ok", "remain competitive：We have to invest in new technology if we are to remain competitive", "Cambridge: competitive"),
"fascinates": ("ok", "Anything to do with planes and flying fascinates him", "Cambridge: fascinate"),
"reap": ("ok", "Do poorer countries reap the rewards of technology developed in richer nations?；reap the benefit", "Cambridge: reap"),
"inspiration": ("ok", "an inspiration to: She has been an inspiration to us all", "Cambridge: inspiration"),
}
n_ok = 0
missing = []
for it in pend["items"]:
    w = it["word"]
    if w in ev:
        c, e, s = ev[w]
        it["confirm"] = c
        it["evidence"] = e
        it["source"] = s
        n_ok += 1
    else:
        missing.append(w)
json.dump(pend, open("pending.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("filled:", n_ok, "/", len(pend["items"]))
print("missing:", missing)
