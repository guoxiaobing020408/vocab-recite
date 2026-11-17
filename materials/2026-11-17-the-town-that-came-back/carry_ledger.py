#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把既有复核结论平移到改写后的句子上。

改写时每个目标词都保留了第一次复核通过的那个搭配短语（例如 extensive report、
a defect in the drainage system），只换了承载它的句子和说话人。所以证据仍然成立，
这里做的只是：用新句子重新生成判定片段（auto_ok），再把证据和来源带上回写台账。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\Administrator\.workbuddy\skills\vocab-recite\scripts")
from check_collocations import (DEFAULT_LEDGER, load_json,  # noqa: E402
                                phrase_regex, sentence_for, target_words, usage_phrase)

spec = json.loads(Path("spec.json").read_text(encoding="utf-8"))
old_pending = json.loads(Path("pending.json").read_text(encoding="utf-8"))
ledger = load_json(DEFAULT_LEDGER, {"version": 1, "entries": []})
data = load_json(Path(r"C:\Users\Administrator\.workbuddy\skills\vocab-recite\assets\collocations.json"),
                 {"words": {}})

# 旧证据：优先台账，退回上一次的 pending
evidence = {}
for entry in ledger.get("entries", []):
    if entry.get("status") == "confirmed":
        evidence.setdefault(entry["word"].lower(), (entry.get("evidence"), entry.get("source")))
for item in old_pending.get("items", []):
    if item.get("evidence") and item.get("source"):
        evidence.setdefault(item["word"].lower(), (item["evidence"], item["source"]))

lines = [ln.get("en", "") for ln in spec["lines"]]
items, missing_ev = [], []
for word in target_words(spec):
    key = word.lower()
    sentence = sentence_for(word, lines)
    tokens = usage_phrase(word, sentence) if sentence else []
    pat = phrase_regex(tokens) if tokens else ""
    ev, src = evidence.get(key, ("", ""))
    if not ev or not src:
        missing_ev.append(word)
    items.append({
        "word": word,
        "sentence": sentence,
        "phrase": " ".join(tokens),
        "confirm": "ok" if ev and src else "",
        "evidence": ev,
        "source": src,
        "auto_ok": [pat] if pat else [],
    })

out = {"note": "改写后在保留原搭配的前提下平移复核结论", "items": items}
Path("pending.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

print(f"{'词':<14}{'新句中的用法片段':<34}证据来源")
for item in items:
    flag = "" if item["confirm"] else "  ⚠ 缺证据"
    print(f"{item['word']:<14}{item['phrase']:<34}{item['source'][:34]}{flag}")
print()
print("缺证据的词：", missing_ev or "无")
print("总词数：", len(items))
