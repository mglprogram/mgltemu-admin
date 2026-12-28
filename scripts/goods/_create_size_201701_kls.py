# -*- coding: utf-8 -*-
"""KLS 201701-1B / 201701-2B 创建两个商品私有尺码表，打印 businessId。"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession  # noqa: E402

PORT = 61193
s = TemuSession(PORT)
res = {}
for key in ("1B", "2B"):
    pf = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_201701-%s_kls.json" % key)
    payload = json.loads(pf.read_text(encoding="utf-8"))
    r = s.post("/anniston-agent-seller/sizespec/createSizeSpec", payload)
    bid = ((r.get("result") or {}).get("businessId")
           or (r.get("result") or {}).get("sizeSpecId")
           or r.get("result"))
    print("%s createSizeSpec -> %s" % (key, json.dumps(r, ensure_ascii=False)[:500]))
    res[key] = bid
print("汇总:", json.dumps(res, ensure_ascii=False))
