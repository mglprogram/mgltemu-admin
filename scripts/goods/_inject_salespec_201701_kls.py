# -*- coding: utf-8 -*-
"""KLS 29116 收腹带销售规格注入（只改 KLS 自己的 schema 缓存）。

KLS category/template/query 只返回 22 个非销售属性，销售父规格需从
sku/spec/parent/list 得知（颜色=1001、腰带尺寸=45720176），标准值 ID 与
BEL 店铺同口径（颜色 黑色 2001/vid376；腰带尺寸 S/M/L/XL/XXL =
10004/9005/9006/9007/9008，vid=315/317/319/321/323）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
P = Path(r"D:\AI-workplace\TEMU\data\temu-publish\schema_KLS.json")
d = json.loads(P.read_text(encoding="utf-8"))
tpl = d["templates"]["29116"]
props = tpl.setdefault("properties", [])
existing = {p.get("name") for p in props if p.get("isSale")}

SALE = [
    {
        "templatePid": 862851, "pid": 13, "refPid": 63, "name": "颜色",
        "propertyValueType": 0, "valueUnit": [], "showCondition": None,
        "required": False, "isSale": True, "parentSpecId": 1001,
        "isSku": True, "mainSale": True, "controlType": 1,
        "hasSub": False, "showType": 1,
        "values": [{"vid": 376, "value": "黑色", "group": None, "specId": "2001"}],
    },
    {
        "templatePid": 862850, "pid": 14, "refPid": 65, "name": "腰带尺寸",
        "propertyValueType": 0, "valueUnit": [], "showCondition": None,
        "required": False, "isSale": True, "parentSpecId": 45720176,
        "isSku": True, "mainSale": True, "controlType": 1,
        "hasSub": False, "showType": 1,
        "values": [
            {"vid": 315, "value": "S", "group": None, "specId": "10004"},
            {"vid": 317, "value": "M", "group": None, "specId": "9005"},
            {"vid": 319, "value": "L", "group": None, "specId": "9006"},
            {"vid": 321, "value": "XL", "group": None, "specId": "9007"},
            {"vid": 323, "value": "XXL", "group": None, "specId": "9008"},
        ],
    },
]
added = [p for p in SALE if p["name"] not in existing]
props.extend(added)
P.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
print("注入销售规格:", [p["name"] for p in added], "模板属性总数=", len(props))
