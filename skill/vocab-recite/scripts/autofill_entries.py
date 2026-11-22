#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 spec 里缺的词条一次性自动填满，只把真正需要人判断的生词留给人。

为什么要有这个脚本：
听读页要求每个 token 都有词条（build_material.coverage() 是硬闸门），
一篇 32 句的对话会膨胀到 250 多个词形。其中虚词（the/a/to/of/is）和屈折形
（asked/called/dispersed）占了八成，这些根本不需要人想；真正要斟酌的
只有十几个生词。以前是逐条手写，光这一步就要写掉七八千 token、耗掉几分钟。

现在的做法：本地 word-atlas（7298 条，带音标/词性/中文/搭配）直命中或还原命中，
虚词与数字走内置表，剩下报缺口。实测 253 个词形里只剩 16 个要人写。

用法：
    python autofill_entries.py spec.json                 只报，不写
    python autofill_entries.py spec.json --write         写回 spec.json
    python autofill_entries.py spec.json --write --force 覆盖已有词条（重填一遍）

退出码：0 全填满；2 仍有缺口（缺口清单打到 stdout 的 todo 字段）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPTS.parent
ATLAS = SKILL_ROOT / ".cache" / "word-atlas.json"

sys.path.insert(0, str(SCRIPTS))
from build_material import coverage, lemmas, MARK_RE  # noqa: E402

# ---- 内置功能词表：音标 / 词性 / 中文。这些词点开只为确认，不需要斟酌措辞。
FUNC: dict[str, tuple[str, str, str]] = {
    "a": ("/ə/", "art.", "一个、一件（不定冠词）"),
    "an": ("/ən/", "art.", "一个、一件（不定冠词，用于元音前）"),
    "the": ("/ðə/", "art.", "这、那（定冠词）"),
    "to": ("/tuː/", "prep.", "到、向；（不定式符号）"),
    "of": ("/əv/", "prep.", "……的；属于"),
    "in": ("/ɪn/", "prep.", "在……里；在……期间"),
    "on": ("/ɒn/", "prep.", "在……上面；关于"),
    "at": ("/ət/", "prep.", "在（某处、某时）"),
    "for": ("/fə(r)/", "prep.", "为了；给；持续（一段时间）"),
    "from": ("/frəm/", "prep.", "从、来自"),
    "by": ("/baɪ/", "prep.", "由、被；在……旁边"),
    "with": ("/wɪð/", "prep.", "和……一起；用"),
    "without": ("/wɪˈðaʊt/", "prep.", "没有、不带"),
    "and": ("/ənd/", "conj.", "和、并且"),
    "or": ("/ɔː(r)/", "conj.", "或者"),
    "but": ("/bət/", "conj.", "但是"),
    "because": ("/bɪˈkɒz/", "conj.", "因为"),
    "while": ("/waɪl/", "conj.", "当……的时候；而"),
    "though": ("/ðəʊ/", "conj.", "虽然"),
    "unless": ("/ənˈles/", "conj.", "除非"),
    "not": ("/nɒt/", "adv.", "不、没有"),
    "no": ("/nəʊ/", "det.", "没有、无；不"),
    "yes": ("/jes/", "adv.", "是、对"),
    "is": ("/ɪz/", "v.", "是（be 的第三人称单数）"),
    "are": ("/ɑː(r)/", "v.", "是（be 的复数形式）"),
    "was": ("/wɒz/", "v.", "是（be 的过去式，单数）"),
    "were": ("/wɜː(r)/", "v.", "是（be 的过去式，复数）"),
    "am": ("/əm/", "v.", "是（be 的第一人称单数）"),
    "be": ("/biː/", "v.", "是；存在"),
    "been": ("/biːn/", "v.", "be 的过去分词"),
    "being": ("/ˈbiːɪŋ/", "v.", "be 的现在分词；存在"),
    "do": ("/duː/", "v.", "做；（构成疑问、否定的助动词）"),
    "does": ("/dʌz/", "v.", "do 的第三人称单数"),
    "did": ("/dɪd/", "v.", "do 的过去式"),
    "done": ("/dʌn/", "v.", "do 的过去分词；完成的"),
    "have": ("/həv/", "v.", "有；（构成完成时的助动词）"),
    "has": ("/həz/", "v.", "have 的第三人称单数"),
    "had": ("/həd/", "v.", "have 的过去式／过去分词"),
    "will": ("/wɪl/", "modal", "将、会"),
    "would": ("/wʊd/", "modal", "会、将（will 的过去式）；愿意"),
    "can": ("/kən/", "modal", "能、可以"),
    "could": ("/kəd/", "modal", "能够（can 的过去式）；可能"),
    "shall": ("/ʃəl/", "modal", "将、应该"),
    "should": ("/ʃʊd/", "modal", "应该"),
    "may": ("/meɪ/", "modal", "可能；可以"),
    "might": ("/maɪt/", "modal", "或许、可能"),
    "must": ("/məst/", "modal", "必须；一定"),
    "cannot": ("/ˈkænɒt/", "modal", "不能、无法（can not 的合写）"),
    "this": ("/ðɪs/", "det.", "这、这个"),
    "that": ("/ðæt/", "det.", "那、那个；（引导从句）"),
    "these": ("/ðiːz/", "det.", "这些"),
    "those": ("/ðəʊz/", "det.", "那些"),
    "his": ("/hɪz/", "det.", "他的"),
    "her": ("/hɜː(r)/", "det.", "她的；她（宾格）"),
    "hers": ("/hɜːz/", "pron.", "她的（东西）"),
    "him": ("/hɪm/", "pron.", "他（宾格）"),
    "he": ("/hiː/", "pron.", "他"),
    "she": ("/ʃiː/", "pron.", "她"),
    "it": ("/ɪt/", "pron.", "它"),
    "its": ("/ɪts/", "det.", "它的"),
    "they": ("/ðeɪ/", "pron.", "他们、它们"),
    "them": ("/ðem/", "pron.", "他们、它们（宾格）"),
    "their": ("/ðeə(r)/", "det.", "他们的"),
    "theirs": ("/ðeəz/", "pron.", "他们的（东西）"),
    "we": ("/wiː/", "pron.", "我们"),
    "us": ("/əs/", "pron.", "我们（宾格）"),
    "our": ("/aʊə(r)/", "det.", "我们的"),
    "ours": ("/ˈaʊəz/", "pron.", "我们的（东西）"),
    "you": ("/juː/", "pron.", "你、你们"),
    "your": ("/jɔː(r)/", "det.", "你的、你们的"),
    "yours": ("/jɔːz/", "pron.", "你的（东西）"),
    "i": ("/aɪ/", "pron.", "我"),
    "me": ("/miː/", "pron.", "我（宾格）"),
    "my": ("/maɪ/", "det.", "我的"),
    "mine": ("/maɪn/", "pron.", "我的（东西）"),
    "who": ("/huː/", "pron.", "谁；……的人"),
    "whom": ("/huːm/", "pron.", "谁（宾格）"),
    "whose": ("/huːz/", "pron.", "谁的"),
    "which": ("/wɪtʃ/", "pron.", "哪一个；……的那个"),
    "what": ("/wɒt/", "pron.", "什么"),
    "when": ("/wen/", "conj.", "当……时；什么时候"),
    "where": ("/weə(r)/", "conj.", "在……的地方；哪里"),
    "why": ("/waɪ/", "adv.", "为什么"),
    "how": ("/haʊ/", "adv.", "怎样、如何"),
    "then": ("/ðen/", "adv.", "然后；那时"),
    "there": ("/ðeə(r)/", "adv.", "那里；there be 表存在"),
    "here": ("/hɪə(r)/", "adv.", "这里"),
    "so": ("/səʊ/", "adv.", "所以；这么、那么"),
    "if": ("/ɪf/", "conj.", "如果"),
    "as": ("/əz/", "conj.", "像……一样；当……时；作为"),
    "than": ("/ðən/", "conj.", "比"),
    "too": ("/tuː/", "adv.", "太；也"),
    "very": ("/ˈveri/", "adv.", "很、非常"),
    "just": ("/dʒʌst/", "adv.", "刚刚；只是；正好"),
    "only": ("/ˈəʊnli/", "adv.", "只、仅仅"),
    "also": ("/ˈɔːlsəʊ/", "adv.", "也、而且"),
    "all": ("/ɔːl/", "det.", "全部、所有"),
    "any": ("/ˈeni/", "det.", "任何；一些（疑问、否定句）"),
    "some": ("/səm/", "det.", "一些"),
    "both": ("/bəʊθ/", "det.", "两者都"),
    "each": ("/iːtʃ/", "det.", "每个"),
    "every": ("/ˈevri/", "det.", "每一个"),
    "such": ("/sʌtʃ/", "det.", "这样的、如此的"),
    "own": ("/əʊn/", "adj.", "自己的"),
    "same": ("/seɪm/", "adj.", "相同的"),
    "other": ("/ˈʌðə(r)/", "adj.", "其他的"),
    "another": ("/əˈnʌðə(r)/", "det.", "另一个"),
    "more": ("/mɔː(r)/", "adv.", "更多"),
    "most": ("/məʊst/", "adv.", "最、最多"),
    "much": ("/mʌtʃ/", "adv.", "很、much 修饰不可数"),
    "many": ("/ˈmeni/", "det.", "许多（可数）"),
    "few": ("/fjuː/", "det.", "很少（几乎没有）"),
    "little": ("/ˈlɪtl/", "det.", "很少（不可数）；小的"),
    "now": ("/naʊ/", "adv.", "现在"),
    "again": ("/əˈɡen/", "adv.", "再次"),
    "still": ("/stɪl/", "adv.", "仍然"),
    "even": ("/ˈiːvn/", "adv.", "甚至"),
    "up": ("/ʌp/", "adv.", "向上；起来"),
    "down": ("/daʊn/", "adv.", "向下"),
    "out": ("/aʊt/", "adv.", "出去、在外"),
    "off": ("/ɒf/", "adv.", "离开、关掉"),
    "over": ("/ˈəʊvə(r)/", "prep.", "在……上方；超过；结束"),
    "into": ("/ˈɪntə/", "prep.", "进入、到……里面"),
    "onto": ("/ˈɒntə/", "prep.", "到……上面"),
    "about": ("/əˈbaʊt/", "prep.", "关于；大约"),
    "after": ("/ˈɑːftə(r)/", "prep.", "在……之后"),
    "before": ("/bɪˈfɔː(r)/", "prep.", "在……之前"),
    "between": ("/bɪˈtwiːn/", "prep.", "在……之间"),
    "through": ("/θruː/", "prep.", "穿过、通过"),
    "against": ("/əˈɡenst/", "prep.", "反对；靠着"),
    "around": ("/əˈraʊnd/", "prep.", "在……周围；大约"),
    "under": ("/ˈʌndə(r)/", "prep.", "在……下面"),
    "since": ("/sɪns/", "prep.", "自从"),
    "until": ("/ənˈtɪl/", "prep.", "直到"),
    "during": ("/ˈdjʊərɪŋ/", "prep.", "在……期间"),
    "upon": ("/əˈpɒn/", "prep.", "在……之上（书面）"),
}

# 数字：这类词点开只为确认，给一条就够
NUM = {
    "one": ("/wʌn/", "num.", "一；一个"), "two": ("/tuː/", "num.", "二"),
    "three": ("/θriː/", "num.", "三"), "four": ("/fɔː(r)/", "num.", "四"),
    "five": ("/faɪv/", "num.", "五"), "six": ("/sɪks/", "num.", "六"),
    "seven": ("/ˈsevn/", "num.", "七"), "eight": ("/eɪt/", "num.", "八"),
    "nine": ("/naɪn/", "num.", "九"), "ten": ("/ten/", "num.", "十"),
    "eleven": ("/ɪˈlevn/", "num.", "十一"), "twelve": ("/twelv/", "num.", "十二"),
    "thirteen": ("/ˌθɜːˈtiːn/", "num.", "十三"), "fifteen": ("/ˌfɪfˈtiːn/", "num.", "十五"),
    "twenty": ("/ˈtwenti/", "num.", "二十"), "thirty": ("/ˈθɜːti/", "num.", "三十"),
    "forty": ("/ˈfɔːti/", "num.", "四十"), "fifty": ("/ˈfɪfti/", "num.", "五十"),
    "hundred": ("/ˈhʌndrəd/", "num.", "百"), "thousand": ("/ˈθaʊznd/", "num.", "千"),
    "first": ("/fɜːst/", "num.", "第一"), "second": ("/ˈsekənd/", "num.", "第二"),
    "third": ("/θɜːd/", "num.", "第三"), "fourth": ("/fɔːθ/", "num.", "第四"),
    "fifth": ("/fɪfθ/", "num.", "第五"), "sixth": ("/sɪksθ/", "num.", "第六"),
    "tenth": ("/tenθ/", "num.", "第十"), "twelfth": ("/twelfθ/", "num.", "第十二"),
    "twentieth": ("/ˈtwentiəθ/", "num.", "第二十"), "thirtieth": ("/ˈθɜːtiəθ/", "num.", "第三十"),
    "fortieth": ("/ˈfɔːtiəθ/", "num.", "第四十"),
}


# 不规则动词的过去式/过去分词 → 原形。lemmas() 的规则还原处理不了这些，
# 而对话体里 gave / knew / took 这类词几乎每篇都有，让模型手写纯属浪费。
IRREGULAR = {
    "was": "be", "were": "be", "been": "be", "am": "be", "is": "be", "are": "be",
    "had": "have", "has": "have", "did": "do", "does": "do", "done": "do",
    "gave": "give", "given": "give", "knew": "know", "known": "know",
    "ran": "run", "stood": "stand", "took": "take", "taken": "take",
    "went": "go", "gone": "go", "saw": "see", "seen": "see",
    "said": "say", "made": "make", "came": "come", "got": "get", "gotten": "get",
    "bought": "buy", "brought": "bring", "thought": "think", "told": "tell",
    "found": "find", "left": "leave", "felt": "feel", "kept": "keep",
    "held": "hold", "meant": "mean", "met": "meet", "paid": "pay",
    "sold": "sell", "sent": "send", "spent": "spend", "taught": "teach",
    "understood": "understand", "won": "win", "wore": "wear", "worn": "wear",
    "wrote": "write", "written": "write", "spoke": "speak", "spoken": "speak",
    "broke": "break", "broken": "break", "chose": "choose", "chosen": "choose",
    "drove": "drive", "driven": "drive", "ate": "eat", "eaten": "eat",
    "fell": "fall", "fallen": "fall", "flew": "fly", "flown": "fly",
    "forgot": "forget", "forgotten": "forget", "grew": "grow", "grown": "grow",
    "hid": "hide", "hidden": "hide", "led": "lead", "lent": "lend",
    "lost": "lose", "rode": "ride", "ridden": "ride", "rose": "rise",
    "risen": "rise", "sang": "sing", "sung": "sing", "sat": "sit",
    "slept": "sleep", "stole": "steal", "stolen": "steal", "swam": "swim",
    "threw": "throw", "thrown": "throw", "woke": "wake", "woken": "wake",
    "began": "begin", "begun": "begin", "drank": "drink", "drunk": "drink",
    "rang": "ring", "rung": "ring", "sank": "sink", "sunk": "sink",
    "shook": "shake", "shaken": "shake", "bit": "bite", "bitten": "bite",
    "blew": "blow", "blown": "blow", "brought": "bring", "built": "build",
    "burnt": "burn", "burned": "burn", "caught": "catch", "cost": "cost",
    "cut": "cut", "dealt": "deal", "dug": "dig", "fed": "feed",
    "fought": "fight", "froze": "freeze", "frozen": "freeze", "hung": "hang",
    "hit": "hit", "hurt": "hurt", "laid": "lay", "latin": "latin",
    "lay": "lie", "lain": "lie", "let": "let", "lit": "light",
    "put": "put", "quit": "quit", "read": "read", "set": "set",
    "shone": "shine", "shot": "shoot", "shut": "shut", "sought": "seek",
    "sped": "speed", "spelt": "spell", "split": "split", "spread": "spread",
    "stuck": "stick", "stung": "sting", "struck": "strike", "swept": "sweep",
    "swore": "swear", "sworn": "swear", "tore": "tear", "torn": "tear",
    "wound": "wind", "wore": "wear",
}


def strip_possessive(word: str) -> str:
    w = word.lower()
    for suf in ("'s", "\u2019s", "'", "\u2019"):
        if w.endswith(suf) and len(w) > len(suf) + 1:
            return w[: -len(suf)]
    return w


def proper_nouns(spec: dict) -> set[str]:
    """从 speakers 标签和正文里认出专有名词（人名、地名），这些只要一条占位条目。"""
    names: set[str] = set()
    for sp in (spec.get("speakers") or {}).values():
        label = sp.get("label") or ""
        for chunk in re.split(r"[·｜|、,，\s]+", label):
            chunk = chunk.strip()
            if len(chunk) >= 2 and chunk.isupper() and chunk.isalpha():
                names.add(chunk.lower())
                names.add(chunk.capitalize().lower())
    # 正文与导语中首字母大写、且不是句首、不是常见虚词首字母大写的词
    texts = [MARK_RE.sub(lambda m: m.group(1), line.get("en") or "")
             for line in spec.get("lines") or []]
    intro = (spec.get("intro") or {}).get("en") or ""
    if intro:
        texts.append(intro)
    for text in texts:
        for m in re.finditer(r"\b([A-Z][a-z]{2,})\b", text):
            names.add(m.group(1).lower())
    return {n for n in names if n not in FUNC and n not in NUM}


# ---- 高频基础词。word-atlas 只收「重点词」，go / import / office 这类都被排除了，
# 而对话体里它们几乎句句出现。这里补上，释义给通用义，点到时够看即可。
BASE: dict[str, tuple[str, str, str]] = {
    # 动词
    "go": ("/ɡəʊ/", "v.", "去、走"), "come": ("/kʌm/", "v.", "来"),
    "get": ("/ɡet/", "v.", "得到、变得"), "give": ("/ɡɪv/", "v.", "给"),
    "take": ("/teɪk/", "v.", "拿、带；花费（时间）"),
    "make": ("/meɪk/", "v.", "做、制造；使"), "see": ("/siː/", "v.", "看见"),
    "know": ("/nəʊ/", "v.", "知道、认识"), "say": ("/seɪ/", "v.", "说"),
    "think": ("/θɪŋk/", "v.", "想、认为"), "want": ("/wɒnt/", "v.", "想要"),
    "need": ("/niːd/", "v.", "需要"), "look": ("/lʊk/", "v.", "看"),
    "find": ("/faɪnd/", "v.", "找到、发现"), "tell": ("/tel/", "v.", "告诉"),
    "ask": ("/ɑːsk/", "v.", "问、要求"), "work": ("/wɜːk/", "v.", "工作；运转"),
    "seem": ("/siːm/", "v.", "似乎"), "feel": ("/fiːl/", "v.", "感觉"),
    "try": ("/traɪ/", "v.", "尝试"), "leave": ("/liːv/", "v.", "离开；留下"),
    "call": ("/kɔːl/", "v.", "打电话；叫"), "keep": ("/kiːp/", "v.", "保持、保留"),
    "let": ("/let/", "v.", "让、允许"), "put": ("/pʊt/", "v.", "放、搁"),
    "mean": ("/miːn/", "v.", "意思是"), "set": ("/set/", "v.", "设置、放置"),
    "run": ("/rʌn/", "v.", "跑；经营"), "move": ("/muːv/", "v.", "移动"),
    "live": ("/lɪv/", "v.", "住、生活"), "believe": ("/bɪˈliːv/", "v.", "相信"),
    "hold": ("/həʊld/", "v.", "握住；举行"), "bring": ("/brɪŋ/", "v.", "带来"),
    "happen": ("/ˈhæpən/", "v.", "发生"), "write": ("/raɪt/", "v.", "写"),
    "sit": ("/sɪt/", "v.", "坐"), "stand": ("/stænd/", "v.", "站；忍受"),
    "lose": ("/luːz/", "v.", "失去、输"), "pay": ("/peɪ/", "v.", "付钱"),
    "meet": ("/miːt/", "v.", "见面"), "include": ("/ɪnˈkluːd/", "v.", "包括"),
    "continue": ("/kənˈtɪnjuː/", "v.", "继续"), "learn": ("/lɜːn/", "v.", "学"),
    "change": ("/tʃeɪndʒ/", "v.", "改变"), "lead": ("/liːd/", "v.", "领导；导致"),
    "understand": ("/ˌʌndəˈstænd/", "v.", "理解"), "watch": ("/wɒtʃ/", "v.", "观看"),
    "follow": ("/ˈfɒləʊ/", "v.", "跟随"), "stop": ("/stɒp/", "v.", "停止"),
    "create": ("/kriˈeɪt/", "v.", "创造"), "speak": ("/spiːk/", "v.", "说话"),
    "read": ("/riːd/", "v.", "读"), "spend": ("/spend/", "v.", "花费"),
    "grow": ("/ɡrəʊ/", "v.", "生长、增长"), "open": ("/ˈəʊpən/", "v.", "打开"),
    "walk": ("/wɔːk/", "v.", "走"), "win": ("/wɪn/", "v.", "赢"),
    "offer": ("/ˈɒfə(r)/", "v.", "提供"), "remember": ("/rɪˈmembə(r)/", "v.", "记得"),
    "love": ("/lʌv/", "v.", "爱"), "buy": ("/baɪ/", "v.", "买"),
    "wait": ("/weɪt/", "v.", "等"), "send": ("/send/", "v.", "寄、送"),
    "build": ("/bɪld/", "v.", "建造"), "stay": ("/steɪ/", "v.", "停留"),
    "fall": ("/fɔːl/", "v.", "落下"), "cut": ("/kʌt/", "v.", "切、割"),
    "reach": ("/riːtʃ/", "v.", "到达"), "remain": ("/rɪˈmeɪn/", "v.", "仍然是；留下"),
    "sell": ("/sel/", "v.", "卖"), "use": ("/juːz/", "v.", "使用"),
    "help": ("/help/", "v.", "帮助"), "start": ("/stɑːt/", "v.", "开始"),
    "turn": ("/tɜːn/", "v.", "转；变成"), "play": ("/pleɪ/", "v.", "玩；扮演"),
    "hear": ("/hɪə(r)/", "v.", "听见"), "close": ("/kləʊz/", "v.", "关闭"),
    "rise": ("/raɪz/", "v.", "上升"), "pass": ("/pɑːs/", "v.", "通过；递给"),
    "hope": ("/həʊp/", "v.", "希望"), "carry": ("/ˈkæri/", "v.", "携带"),
    "break": ("/breɪk/", "v.", "打破、弄坏"), "eat": ("/iːt/", "v.", "吃"),
    "drink": ("/drɪŋk/", "v.", "喝"), "sleep": ("/sliːp/", "v.", "睡"),
    "wake": ("/weɪk/", "v.", "醒来"), "wear": ("/weə(r)/", "v.", "穿、戴"),
    "drive": ("/draɪv/", "v.", "开车"), "fly": ("/flaɪ/", "v.", "飞"),
    "choose": ("/tʃuːz/", "v.", "选择"), "decide": ("/dɪˈsaɪd/", "v.", "决定"),
    "explain": ("/ɪkˈspleɪn/", "v.", "解释"), "agree": ("/əˈɡriː/", "v.", "同意"),
    "allow": ("/əˈlaʊ/", "v.", "允许"), "expect": ("/ɪkˈspekt/", "v.", "期望"),
    "matter": ("/ˈmætə(r)/", "v.", "要紧"), "care": ("/keə(r)/", "v.", "在乎"),
    "mind": ("/maɪnd/", "v.", "介意"), "sound": ("/saʊnd/", "v.", "听起来"),
    "sit up": ("/sɪt ʌp/", "phr.", "坐直；熬夜"),
    # 名词
    "time": ("/taɪm/", "n.", "时间"), "people": ("/ˈpiːpl/", "n.", "人们"),
    "way": ("/weɪ/", "n.", "方式；路"), "day": ("/deɪ/", "n.", "天"),
    "man": ("/mæn/", "n.", "男人"), "woman": ("/ˈwʊmən/", "n.", "女人"),
    "child": ("/tʃaɪld/", "n.", "孩子"), "world": ("/wɜːld/", "n.", "世界"),
    "life": ("/laɪf/", "n.", "生活、生命"), "hand": ("/hænd/", "n.", "手"),
    "part": ("/pɑːt/", "n.", "部分"), "place": ("/pleɪs/", "n.", "地方"),
    "case": ("/keɪs/", "n.", "情况；箱子"), "week": ("/wiːk/", "n.", "周"),
    "month": ("/mʌnθ/", "n.", "月"), "year": ("/jɪə(r)/", "n.", "年"),
    "night": ("/naɪt/", "n.", "夜"), "morning": ("/ˈmɔːnɪŋ/", "n.", "早上"),
    "home": ("/həʊm/", "n.", "家"), "house": ("/haʊs/", "n.", "房子"),
    "room": ("/ruːm/", "n.", "房间"), "door": ("/dɔː(r)/", "n.", "门"),
    "car": ("/kɑː(r)/", "n.", "车"), "city": ("/ˈsɪti/", "n.", "城市"),
    "country": ("/ˈkʌntri/", "n.", "国家；乡村"), "school": ("/skuːl/", "n.", "学校"),
    "book": ("/bʊk/", "n.", "书"), "word": ("/wɜːd/", "n.", "词"),
    "name": ("/neɪm/", "n.", "名字"), "number": ("/ˈnʌmbə(r)/", "n.", "数字"),
    "money": ("/ˈmʌni/", "n.", "钱"), "business": ("/ˈbɪznəs/", "n.", "生意"),
    "company": ("/ˈkʌmpəni/", "n.", "公司"), "job": ("/dʒɒb/", "n.", "工作"),
    "price": ("/praɪs/", "n.", "价格"), "market": ("/ˈmɑːkɪt/", "n.", "市场"),
    "reason": ("/ˈriːzn/", "n.", "原因"), "problem": ("/ˈprɒbləm/", "n.", "问题"),
    "question": ("/ˈkwestʃən/", "n.", "问题"), "answer": ("/ˈɑːnsə(r)/", "n.", "答案"),
    "idea": ("/aɪˈdɪə/", "n.", "想法"), "fact": ("/fækt/", "n.", "事实"),
    "thing": ("/θɪŋ/", "n.", "东西、事情"), "kind": ("/kaɪnd/", "n.", "种类"),
    "type": ("/taɪp/", "n.", "类型"), "group": ("/ɡruːp/", "n.", "群体"),
    "team": ("/tiːm/", "n.", "团队"), "family": ("/ˈfæməli/", "n.", "家庭"),
    "mother": ("/ˈmʌðə(r)/", "n.", "母亲"), "father": ("/ˈfɑːðə(r)/", "n.", "父亲"),
    "son": ("/sʌn/", "n.", "儿子"), "daughter": ("/ˈdɔːtə(r)/", "n.", "女儿"),
    "friend": ("/frend/", "n.", "朋友"), "office": ("/ˈɒfɪs/", "n.", "办公室"),
    "factory": ("/ˈfæktri/", "n.", "工厂"), "shop": ("/ʃɒp/", "n.", "商店"),
    "road": ("/rəʊd/", "n.", "路"), "garden": ("/ˈɡɑːdn/", "n.", "花园"),
    "water": ("/ˈwɔːtə(r)/", "n.", "水"), "food": ("/fuːd/", "n.", "食物"),
    "coffee": ("/ˈkɒfi/", "n.", "咖啡"), "tea": ("/tiː/", "n.", "茶"),
    # 形容词
    "good": ("/ɡʊd/", "adj.", "好的"), "bad": ("/bæd/", "adj.", "坏的"),
    "big": ("/bɪɡ/", "adj.", "大的"), "small": ("/smɔːl/", "adj.", "小的"),
    "long": ("/lɒŋ/", "adj.", "长的"), "short": ("/ʃɔːt/", "adj.", "短的"),
    "old": ("/əʊld/", "adj.", "老的、旧的"), "new": ("/njuː/", "adj.", "新的"),
    "young": ("/jʌŋ/", "adj.", "年轻的"), "high": ("/haɪ/", "adj.", "高的"),
    "low": ("/ləʊ/", "adj.", "低的"), "right": ("/raɪt/", "adj.", "对的；右边的"),
    "wrong": ("/rɒŋ/", "adj.", "错的"), "true": ("/truː/", "adj.", "真的"),
    "sure": ("/ʃʊə(r)/", "adj.", "确定的"), "able": ("/ˈeɪbl/", "adj.", "能够的"),
    "free": ("/friː/", "adj.", "自由的；免费的"), "full": ("/fʊl/", "adj.", "满的"),
    "empty": ("/ˈempti/", "adj.", "空的"), "hard": ("/hɑːd/", "adj.", "困难的；硬的"),
    "easy": ("/ˈiːzi/", "adj.", "容易的"), "late": ("/leɪt/", "adj.", "晚的"),
    "early": ("/ˈɜːli/", "adj.", "早的"), "real": ("/rɪəl/", "adj.", "真实的"),
    "whole": ("/həʊl/", "adj.", "整个的"), "best": ("/best/", "adj.", "最好的"),
    "better": ("/ˈbetə(r)/", "adj.", "更好的"), "great": ("/ɡreɪt/", "adj.", "很好的；巨大的"),
    "fine": ("/faɪn/", "adj.", "好的；细的"), "cheap": ("/tʃiːp/", "adj.", "便宜的"),
    "expensive": ("/ɪkˈspensɪv/", "adj.", "贵的"), "strong": ("/strɒŋ/", "adj.", "强的"),
    "weak": ("/wiːk/", "adj.", "弱的"), "safe": ("/seɪf/", "adj.", "安全的"),
    "quiet": ("/ˈkwaɪət/", "adj.", "安静的"),
    # 副词与连接
    "well": ("/wel/", "adv.", "好地"), "never": ("/ˈnevə(r)/", "adv.", "从不"),
    "always": ("/ˈɔːlweɪz/", "adv.", "总是"), "often": ("/ˈɒfn/", "adv.", "经常"),
    "sometimes": ("/ˈsʌmtaɪmz/", "adv.", "有时"), "already": ("/ɔːlˈredi/", "adv.", "已经"),
    "yet": ("/jet/", "adv.", "还；（疑问、否定）已经"),
    "soon": ("/suːn/", "adv.", "很快"), "later": ("/ˈleɪtə(r)/", "adv.", "后来"),
    "maybe": ("/ˈmeɪbi/", "adv.", "也许"), "perhaps": ("/pəˈhæps/", "adv.", "或许"),
    "almost": ("/ˈɔːlməʊst/", "adv.", "几乎"), "enough": ("/ɪˈnʌf/", "adv.", "足够"),
    "away": ("/əˈweɪ/", "adv.", "离开"), "back": ("/bæk/", "adv.", "回来"),
    "together": ("/təˈɡeðə(r)/", "adv.", "一起"),
    "alone": ("/əˈləʊn/", "adv.", "独自"),
    "instead": ("/ɪnˈsted/", "adv.", "代替"), "anyway": ("/ˈeniweɪ/", "adv.", "无论如何"),
}
FUNC.update(BASE)


def load_atlas() -> dict:
    if not ATLAS.exists():
        return {}
    return {o["w"].lower(): o for o in json.load(open(ATLAS, encoding="utf-8"))}


def from_atlas(entry: dict) -> dict:
    senses = entry.get("senses") or [{}]
    s0 = senses[0]
    col = (entry.get("col") or [""])[0]
    note = ""
    if col:
        note = col.split("｜")[0].strip()
        if len(note) > 2:
            note = f"常用搭配：{note}"
    return {
        "ph": entry.get("uk") or entry.get("us") or "",
        "pos": s0.get("pos") or "",
        "cn": s0.get("zh") or "",
        "note": note,
    }


def build_entry(word: str, atlas: dict, proper: set[str] | None = None
                ) -> tuple[dict | None, str]:
    """返回 (词条, 来源)。来源：atlas / func / num / lemma / proper / miss"""
    proper = proper or set()
    key = word.lower()
    if key in atlas:
        e = from_atlas(atlas[key])
        if e["cn"]:
            return e, "atlas"
    if key in FUNC:
        ph, pos, cn = FUNC[key]
        return {"ph": ph, "pos": pos, "cn": cn, "note": ""}, "func"
    if key in NUM:
        ph, pos, cn = NUM[key]
        return {"ph": ph, "pos": pos, "cn": cn, "note": ""}, "num"

    # 所有格：daughter's → daughter
    base = strip_possessive(key)
    if base != key:
        e, src = build_entry(base, atlas, proper)
        if e:
            e["note"] = (f"{base}'s 为所有格" + ("；" + e["note"] if e["note"] else ""))
            return e, "lemma"

    # 不规则动词 / 屈折形
    cands = []
    if key in IRREGULAR:
        cands.append(IRREGULAR[key])
    cands += [c for c in lemmas(key) if c != key]
    for cand in cands:
        if cand in atlas and from_atlas(atlas[cand])["cn"]:
            e = from_atlas(atlas[cand])
            e["note"] = (f"原形 {cand}" + ("；" + e["note"] if e["note"] else ""))
            return e, "lemma"
        if cand in FUNC:
            ph, pos, cn = FUNC[cand]
            return {"ph": ph, "pos": pos, "cn": cn, "note": f"原形 {cand}"}, "lemma"

    # 专有名词：人名、地名，给占位条目即可
    if key in proper or base in proper:
        return {"ph": "", "pos": "n.", "cn": "（专有名词·人名/地名）", "note": ""}, "proper"

    return None, "miss"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--force", action="store_true", help="覆盖已有词条")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    path = Path(args.spec).expanduser()
    spec = json.load(open(path, encoding="utf-8"))
    atlas = load_atlas()
    target = {t.lower() for t in spec.get("target", [])}

    table = {w["w"].lower(): w for w in spec["words"]}
    proper = proper_nouns(spec)
    stat = {"keep": 0, "atlas": 0, "func": 0, "num": 0, "lemma": 0,
            "proper": 0, "miss": 0}
    todo, changed, auto_target = [], 0, []

    for key, w in list(table.items()):
        has = bool((w.get("cn") or "").strip() and (w.get("ph") or "").strip())
        if has and not args.force:
            stat["keep"] += 1
            continue
        e, src = build_entry(key, atlas, proper)
        if e is None:
            stat["miss"] += 1
            todo.append(key)
            continue
        w.update({"ph": e["ph"], "pos": e["pos"], "cn": e["cn"], "note": e["note"]})
        stat[src] += 1
        changed += 1
        if key in target:
            auto_target.append(key)

    if args.write and changed:
        json.dump(spec, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    # coverage 是硬闸门，缺词形也要报
    left = coverage(spec)
    if left:
        todo = sorted(set(todo) | set(left))

    out = {
        "words": len(table),
        "filled": changed,
        "stat": stat,
        "todo": todo,
        "todo_target": [t for t in todo if t in target],
        "auto_target": auto_target,
        "written": bool(args.write and changed),
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"词形 {out['words']}，本次填写 {changed}（保留 {stat['keep']}）")
        print("  来源：atlas %d / 功能词 %d / 数字 %d / 词形还原 %d / 专名 %d"
              % (stat["atlas"], stat["func"], stat["num"], stat["lemma"], stat["proper"]))
        if todo:
            print(f"仍需手写 {len(todo)} 条" + (f"，其中目标词 {len(out['todo_target'])}" if out["todo_target"] else ""))
            print("  " + ", ".join(todo))
        else:
            print("全部词条已齐")
        if auto_target:
            print(f"另有 {len(auto_target)} 个目标词是自动填的，释义需按语境复核：")
            print("  " + ", ".join(auto_target))
        if out["written"]:
            print(f"已写回 {path.name}")
    return 0 if not todo else 2


if __name__ == "__main__":
    sys.exit(main())
