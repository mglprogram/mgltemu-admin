# -*- coding: utf-8 -*-
"""BHY-201701-2B 重新上一条新链接：克隆现有 spec，价格改 $19.99。

原草稿 52901130707（$15.99）保留不动；新草稿用这份 spec 新建。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

SRC = Path(r"D:\AI-workplace\TEMU\out\bhy-201701-2b\spec_BHY-201701-2B.json")
DST = Path(r"D:\AI-workplace\TEMU\out\bhy-201701-2b\spec_BHY-201701-2B_1999.json")
NEW_PRICE = 19.99

d = json.loads(SRC.read_text(encoding="utf-8"))
for sz, cfg in (d.get("sizes") or {}).items():
    cfg["price_usd"] = NEW_PRICE
    print("  %-4s %s -> $%.2f  %s g" % (sz, cfg.get("ext_code"), NEW_PRICE, cfg.get("weight_g")))
DST.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
print("写出:", DST, "| ext_code:", d.get("ext_code"), "| color:", d.get("color"),
      "| size_spec_title:", d.get("size_spec_title"), "| size_template_id:", d.get("size_template_id"))
print("images:", len(d.get("images") or []))
