# -*- coding: utf-8 -*-
"""102105 大码卫衣尺码表：0XL/1XL/2XL 三码私有模板。

工厂表（2024.7.1，M-XXXXXXL）：
  尺寸        S     M     L     XL    XXL
  衣长        71    72.5  74    75.5  77
  胸围腋下直量 50    54    58    63    67
  袖长(肩顶度) 77.5  79    80.5  82    83.5

用户 2026-12-05 确认：
  · 只上 0XL / 1XL / 2XL 三码，分别取工厂表 L / XL / XXL 三列
  · 胸围**腋下直量是半围** ⇒ TEMU 胸围全围 ×2 = 116 / 126 / 134
  · 上衣口径：衣长 / 胸围全围 / 袖长（肩宽、摆围等不填）

SKU 货号后缀仍用 L / XL / XXL（用户口径），TEMU 尺码规格为 0XL/1XL/2XL。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 40258
TPL_NAME = "102105-plus"
PORT = 51309

#: TEMU 尺码 → 工厂表列
SIZES = ["0XL", "1XL", "2XL"]
VALUES = {
    "衣长":     ["74", "75.5", "77"],       # 工厂 L/XL/XXL
    "胸围全围": ["116", "126", "134"],      # 半围 58/63/67 × 2
    "袖长":     ["80.5", "82", "83.5"],
}
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": 17595938694909, "reusable": False})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板")

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("衣长", "胸围全围", "袖长")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for name in ("衣长", "胸围全围", "袖长"):
            v = VALUES[name][i]
            vals[str(EID[name])] = v
            vlist.append({"id": EID[name], "value": v})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_102105-plus.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for name in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (name, VALUES[name]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
