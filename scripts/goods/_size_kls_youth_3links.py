# -*- coding: utf-8 -*-
"""KLS 男童新奇 T 恤 / 男童新奇帽衫 3 个链接的私有尺码表（13Y/14Y/15Y/16Y）。

工厂尺码表（用户给图，均为全围口径）：
  102204 短袖 T 恤：衣长 71/72.5/74/76.5/78、胸围全围 100/108/116/126/134、
                    袖长 19.5/20.5/21.5/22.5/23.5
  102503 长袖 T 恤：衣长 71/72.5/74/76.5/78、胸围全围 100/108/116/126/134
  102104 帽衫：沿用 102104 尺码表 13Y~16Y 段（衣长 71/72.5/74/76.5、
               胸围全围 100/108/116/126、袖长 19.5/20.5/21.5/22.5）。
男童尺码映射：13Y=S, 14Y=M, 15Y=L, 16Y=XL（类目标准值，specId>0）。
骨架：KLS 公共 103901（businessId=17592912844989, classId=3 男上装）。
⚠ 公共模板挂草稿不渲染，必须建私有模板（reusable=false, catId=叶子类目, localSizeSource=1）。

已创建：
  KLS-102204-kidsT    (17595996433064, cat 30279)
  KLS-102503-kidsT    (17595996433083, cat 30279)
  KLS-102104-kidsHoodie (17595996431710, cat 30288)
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

PORT = 53027
BONE = 17592912844989

SIZES = ["13Y", "14Y", "15Y", "16Y"]
VALUES = {
    "衣长": ["71", "72.5", "74", "76.5"],
    "胸围全围": ["100", "108", "116", "126"],
    "袖长": ["19.5", "20.5", "21.5", "22.5"],
}
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}

TARGETS = [
    ("KLS-102204-kidsT", 30279),
    ("KLS-102503-kidsT", 30279),
    ("KLS-102104-kidsHoodie", 30288),
]


def build_vo(sess: TemuSession) -> dict:
    base = sess.post("/anniston-agent-seller/sizespec/query",
                     {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 103901")
    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    for n in EID:
        if n in id_of:
            EID[n] = id_of[n]
    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("衣长", "胸围全围", "袖长")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1
    records = []
    for i, sz in enumerate(SIZES):
        vals = {"1": sz}
        vlist = [{"id": 1, "value": sz}]
        for n in ("衣长", "胸围全围", "袖长"):
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records
    return vo


def main() -> int:
    sess = TemuSession(PORT)
    vo = build_vo(sess)
    for name, cat_id in TARGETS:
        payload = pb.build_sizespec_payload(vo, new_name=name,
                                            cat_id=cat_id, reusable=False)
        payload["content"]["localSizeSource"] = 1
        out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_%s.json" % name)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-24s cat=%s 请求体: %s" % (name, cat_id, out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
