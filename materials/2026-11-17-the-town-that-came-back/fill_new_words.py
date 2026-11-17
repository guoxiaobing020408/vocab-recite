#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补齐改写后新出现的单词词条（音标、词性、中文、用法）。"""

import json
from pathlib import Path

NEW = [
    {"w": "afterwards", "ph": "/ˈɑːftəwədz/", "pos": "adv.", "cn": "之后、后来", "note": "英式 afterwards，美式 afterward；shortly afterwards 不久之后"},
    {"w": "archive", "ph": "/ˈɑːkaɪv/", "pos": "n.", "cn": "档案馆；档案", "note": "the town archive 镇档案馆；动词「把…存档」"},
    {"w": "are", "ph": "/ɑː(r)/", "pos": "v.", "cn": "是", "form": "be 的现在式（you / we / they 用）", "note": "we are / they are；单数用 is"},
    {"w": "asked", "ph": "/ɑːskt/", "pos": "v.", "cn": "问；请求", "form": "ask 的过去式", "note": "ask sb to do sth 请某人做某事；ask for 要求"},
    {"w": "back", "ph": "/bæk/", "pos": "adv.", "cn": "回、回来；向后", "note": "come back 回来；back 也可作名词「背部」"},
    {"w": "because", "ph": "/bɪˈkɒz/", "pos": "conj.", "cn": "因为", "note": "because 后接句子；because of 后只接名词"},
    {"w": "both", "ph": "/bəʊθ/", "pos": "det.", "cn": "两个都", "note": "both of us 我们两个；both ... and ... 既…又…"},
    {"w": "by", "ph": "/baɪ/", "pos": "prep.", "cn": "到…时为止；在…旁边；被", "note": "by midnight 到午夜时；by the lake 在湖边；被动语态用 by"},
    {"w": "carried", "ph": "/ˈkærid/", "pos": "v.", "cn": "抱、搬、携带", "form": "carry 的过去式", "note": "carry sb out of sth 把某人从…抱出来"},
    {"w": "children", "ph": "/ˈtʃɪldrən/", "pos": "n.", "cn": "孩子们", "form": "child 的复数（不规则）", "note": "one child, two children"},
    {"w": "cooked", "ph": "/kʊkt/", "pos": "v.", "cn": "做饭、烹饪", "form": "cook 的过去式", "note": "cook for sb 给某人做饭"},
    {"w": "cost", "ph": "/kɒst/", "pos": "v.", "cn": "使付出（代价）；花费", "note": "cost sb sth 让某人付出…；过去式仍是 cost"},
    {"w": "counties", "ph": "/ˈkaʊntiz/", "pos": "n.", "cn": "县、郡", "form": "county 的复数", "note": "ou 读 /aʊ/，与 country /ˈkʌntri/ 不同"},
    {"w": "doorway", "ph": "/ˈdɔːweɪ/", "pos": "n.", "cn": "门口、门道", "note": "door + way；stand in the doorway 站在门口"},
    {"w": "evening", "ph": "/ˈiːvnɪŋ/", "pos": "n.", "cn": "傍晚、晚上", "note": "this evening 今晚；Good evening 晚上好"},
    {"w": "fast", "ph": "/fɑːst/", "pos": "adv.", "cn": "快地", "note": "change fast 变化很快；也可作形容词「快的」"},
    {"w": "father", "ph": "/ˈfɑːðə(r)/", "pos": "n.", "cn": "父亲", "note": "my father said 我父亲说"},
    {"w": "fought", "ph": "/fɔːt/", "pos": "v.", "cn": "抗争、打斗", "form": "fight 的过去式", "note": "fight a charge 抗辩一项指控"},
    {"w": "has", "ph": "/hæz/", "pos": "v.", "cn": "有（第三人称单数）", "form": "have 的第三人称单数", "note": "has overtaken 已经超过（现在完成时）"},
    {"w": "haunts", "ph": "/hɔːnts/", "pos": "v.", "cn": "（记忆）萦绕、使困扰", "note": "sth haunts sb 某事让某人难以释怀"},
    {"w": "inquiry", "ph": "/ɪnˈkwaɪəri/", "pos": "n.", "cn": "调查", "note": "a public inquiry 公开调查；美式拼作 inquiry/inquiry 同形"},
    {"w": "instead", "ph": "/ɪnˈsted/", "pos": "adv.", "cn": "代替、反而", "note": "instead of 代替（后接名词）；单独用放句末或句首"},
    {"w": "july", "ph": "/dʒuˈlaɪ/", "pos": "n.", "cn": "七月", "note": "专有名词要大写 July；缩写 Jul."},
    {"w": "late", "ph": "/leɪt/", "pos": "adv.", "cn": "晚、迟", "note": "too late 太晚了；late 也作形容词「晚的」"},
    {"w": "list", "ph": "/lɪst/", "pos": "n.", "cn": "名单、清单", "note": "keep a list 保留一份名单；make a list 列清单"},
    {"w": "listened", "ph": "/ˈlɪsnd/", "pos": "v.", "cn": "听", "form": "listen 的过去式", "note": "listen to sb 听某人说（必须带 to）"},
    {"w": "me", "ph": "/miː/", "pos": "pron.", "cn": "我（宾格）", "note": "作宾语或表语；主语用 I"},
    {"w": "midnight", "ph": "/ˈmɪdnaɪt/", "pos": "n.", "cn": "午夜", "note": "at midnight 在午夜；与 midday 中午相对"},
    {"w": "more", "ph": "/mɔː(r)/", "pos": "adv.", "cn": "更、更多", "note": "cost more 更贵；more than 多于"},
    {"w": "named", "ph": "/neɪmd/", "pos": "v.", "cn": "点名、指出", "form": "name 的过去式", "note": "name sb 点名某人；be named after 以…命名"},
    {"w": "nobody", "ph": "/ˈnəʊbədi/", "pos": "pron.", "cn": "没有人", "note": "nobody 作主语时谓语用单数"},
    {"w": "our", "ph": "/ˈaʊə(r)/", "pos": "det.", "cn": "我们的", "note": "our 后必须接名词；代词用 ours"},
    {"w": "ourselves", "ph": "/ɑːˈselvz/", "pos": "pron.", "cn": "我们自己", "note": "we organized ourselves 我们自己组织起来"},
    {"w": "own", "ph": "/əʊn/", "pos": "adj.", "cn": "自己的", "note": "her own schedule 她自己的日程；on one's own 独自"},
    {"w": "photos", "ph": "/ˈfəʊtəʊz/", "pos": "n.", "cn": "照片", "form": "photo 的复数", "note": "take photos 拍照"},
    {"w": "printed", "ph": "/ˈprɪntɪd/", "pos": "v.", "cn": "印刷、刊登", "form": "print 的过去式", "note": "print a story 刊登一篇报道"},
    {"w": "record", "ph": "/rɪˈkɔːd/", "pos": "v.", "cn": "记录、录制", "note": "作名词时重音前移 /ˈrekɔːd/ 表「记录、唱片」"},
    {"w": "recorded", "ph": "/rɪˈkɔːdɪd/", "pos": "v.", "cn": "记录、录下", "form": "record 的过去式", "note": "record an interview 录一次访谈"},
    {"w": "recording", "ph": "/rɪˈkɔːdɪŋ/", "pos": "n.", "cn": "录音", "note": "stop the recording 停止录音；也可作 record 的 -ing 形式"},
    {"w": "rest", "ph": "/rest/", "pos": "n.", "cn": "其余部分；休息", "note": "the rest 剩下的部分，谓语随所指单复数变化"},
    {"w": "right", "ph": "/raɪt/", "pos": "adv.", "cn": "对、正是", "note": "Right, and ... 对，而且…；口语里表示「没错」"},
    {"w": "said", "ph": "/sed/", "pos": "v.", "cn": "说", "form": "say 的过去式", "note": "发音 /sed/，不是 /seɪd/"},
    {"w": "shift", "ph": "/ʃɪft/", "pos": "n.", "cn": "班次", "note": "night shift 夜班；work a shift 上一个班"},
    {"w": "speech", "ph": "/spiːtʃ/", "pos": "n.", "cn": "演讲、讲话", "note": "give/make a speech 发表演讲"},
    {"w": "start", "ph": "/stɑːt/", "pos": "v.", "cn": "开始", "note": "let me start 让我先说；start doing/to do sth"},
    {"w": "still", "ph": "/stɪl/", "pos": "adv.", "cn": "仍然、还", "note": "still haunts me 仍让我难以释怀"},
    {"w": "stop", "ph": "/stɒp/", "pos": "v.", "cn": "停止", "note": "stop doing sth 停止做某事；stop to do 停下来去做"},
    {"w": "stopped", "ph": "/stɒpt/", "pos": "v.", "cn": "停止、不再", "form": "stop 的过去式（双写 p）", "note": "the town stopped being a village 镇上不再是个村子"},
    {"w": "though", "ph": "/ðəʊ/", "pos": "conj.", "cn": "虽然、尽管", "note": "though 引导让步状语从句，可放句末表「不过」"},
    {"w": "too", "ph": "/tuː/", "pos": "adv.", "cn": "太；也", "note": "too late 太晚；too ... to ... 太…而不能"},
    {"w": "two", "ph": "/tuː/", "pos": "num.", "cn": "两个", "note": "与 to、too 同音，写作时别混"},
    {"w": "us", "ph": "/ʌs/", "pos": "pron.", "cn": "我们（宾格）", "note": "作宾语；主语用 we"},
    {"w": "village", "ph": "/ˈvɪlɪdʒ/", "pos": "n.", "cn": "村庄", "note": "a fishing village 渔村；villager 村民"},
    {"w": "we", "ph": "/wiː/", "pos": "pron.", "cn": "我们", "note": "作主语；宾语用 us"},
    {"w": "website", "ph": "/ˈwebsaɪt/", "pos": "n.", "cn": "网站", "note": "visit a website 访问网站"},
    {"w": "weeks", "ph": "/wiːks/", "pos": "n.", "cn": "周、星期", "form": "week 的复数", "note": "cost us weeks 让我们损失好几周"},
    {"w": "whom", "ph": "/huːm/", "pos": "pron.", "cn": "谁（宾格）", "note": "介词后必须用 whom：for whom 给谁"},
    {"w": "winter", "ph": "/ˈwɪntə(r)/", "pos": "n.", "cn": "冬天", "note": "in winter 在冬天；四季首字母一般小写"},
    {"w": "within", "ph": "/wɪˈðɪn/", "pos": "prep.", "cn": "在…之内", "note": "within two years 两年之内；within reach 触手可及"},
    {"w": "year", "ph": "/jɪə(r)/", "pos": "n.", "cn": "年", "note": "that year 那一年；a single decade 十年"},
]

path = Path("spec.json")
spec = json.loads(path.read_text(encoding="utf-8"))
have = {w["w"].lower() for w in spec["words"]}
added = [item for item in NEW if item["w"] not in have]
spec["words"].extend(added)
spec["words"].sort(key=lambda x: x["w"].lower())
path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
print("added:", len(added), "total entries:", len(spec["words"]))
