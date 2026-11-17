#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把标定结果写回 spec 的 levels。"""

import json
from pathlib import Path

cal = json.loads(Path("calibration.json").read_text(encoding="utf-8"))
path = Path("spec.json")
spec = json.loads(path.read_text(encoding="utf-8"))

REF = {
    "follow": "练习速度，不对应考试",
    "cet4": "四级听力 120-140",
    "cet6": "六级听力 140-160",
    "ielts": "雅思真题 150-170",
}
NAME = {"follow": "跟读", "cet4": "四级", "cet6": "六级", "ielts": "雅思"}
PAUSE = {"follow": 1200, "cet4": 700, "cet6": 500, "ielts": 350}

for level in spec["levels"]:
    code = level["code"]
    if code not in cal:
        continue
    level["rate"] = {
        "male": int(cal[code]["male"]["rate"].rstrip("%")),
        "female": int(cal[code]["female"]["rate"].rstrip("%")),
    }
    level["ref"] = REF.get(code, level.get("ref", ""))
    level["name"] = NAME.get(code, level.get("name", ""))
    level["pause_ms"] = PAUSE.get(code, level.get("pause_ms", 600))

path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
for level in spec["levels"]:
    print(level["code"], level["rate"])
