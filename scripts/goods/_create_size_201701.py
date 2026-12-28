# -*- coding: utf-8 -*-
"""BHY 201701 创建 1 个私有尺码表（classId=80, 不含 catId, reusable=False）。"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession

p = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_201701.json")
payload = json.loads(p.read_text(encoding="utf-8"))
payload.pop("catId", None)
s = TemuSession(61777)
r = s.post("/anniston-agent-seller/sizespec/createSizeSpec", payload)
bid = ((r.get("result") or {}).get("businessId")
       or (r.get("result") or {}).get("sizeSpecId")
       or r.get("result"))
print("createSizeSpec ->", json.dumps(r, ensure_ascii=False)[:500])
print("businessId =", bid)
if bid:
    vo = s.sizespec_detail(int(bid), reusable=False)
    print("回读:", vo.get("name"), "classId=", vo.get("classId"),
          "localSizeSource=", (vo.get("contentVO") or {}).get("localSizeSource"))
    for rec in (vo.get("contentVO") or {}).get("records") or []:
        print("  ", rec.get("values"))
