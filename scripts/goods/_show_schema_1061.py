# -*- coding: utf-8 -*-
"""查看 KLS 33958 类目属性模板可选值。"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
d = json.loads(Path(r"D:\AI-workplace\TEMU\data\temu-publish\schema_KLS.json").read_text(encoding="utf-8"))
t = d["templates"]["33958"]
print("templateId", t.get("templateId"), "属性数", len(t.get("properties") or []))
for p in t.get("properties") or []:
    vals = [v.get("value") for v in (p.get("values") or [])]
    print("\n[%s] req=%s (%d项)" % (p.get("name"), p.get("required"), len(vals)))
    print("  " + " | ".join(str(x) for x in vals)[:900])
