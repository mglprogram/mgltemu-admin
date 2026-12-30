# -*- coding: utf-8 -*-
"""KLS 207403 女士阳离子运动短裤 5 件套 私有尺码表（classId=6 下装）。

模板四要素（34661 类目标准）：腰围全围 / 臀围全围 / 裤长 / 裤内长。
  S   腰围 66  臀围 93   裤长 34  裤内长 10
  M   腰围 71  臀围 99   裤长 35  裤内长 10.5
  L   腰围 76  臀围 106  裤长 36  裤内长 11
  XL  腰围 85  臀围 114  裤长 37  裤内长 11.5
  XXL 腰围 93  臀围 121  裤长 38  裤内长 12
（半围 33/35.5/38/42.5/46.5 ×2 = 66/71/76/85/93）

骨架：公共 204605 尺码表（businessId 17595594491954，classId=6）。
必须建商品私有模板：reusable=False, catId=34661, content.localSizeSource=1；
公共模板挂草稿不渲染。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

PORT = 61193
CAT_ID = 34661
TPL_NAME = "207403"
BONE = 17595594491954   # 公共 204605 尺码表（classId=6）

OUT = Path(r"D:\AI-workplace\TEMU\out\207403-kls")

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "腰围全围": ["66", "71", "76", "85", "93"],
    "臀围全围": ["93", "99", "106", "114", "121"],
    "裤长":     ["34", "35", "36", "37", "38"],
    "裤内长":   ["10", "10.5", "11", "11.5", "12"],
}
EIDS = {"腰围全围": 10005, "臀围全围": 10006, "裤长": 10008, "裤内长": 10009}
ORDER = ["腰围全围", "臀围全围", "裤长", "裤内长"]


def readback(s, bid: int) -> dict:
    vo = s.sizespec_detail(bid, reusable=False)
    if not vo:
        raise SystemExit("回读不到私有尺码表 %s" % bid)
    content = vo.get("contentVO") or {}
    meta = content.get("meta") or {}
    els = {int(e["id"]): e.get("name") for e in (meta.get("elements") or [])}
    rows = {}
    for rec in content.get("records") or []:
        v = rec.get("values") or {}
        rows[str(v.get("1"))] = {els.get(int(k), str(k)): str(x) for k, x in v.items() if str(k) != "1"}
    return {
        "businessId": vo.get("businessId"), "name": vo.get("name"),
        "classId": vo.get("classId"), "reusable": vo.get("reusable"),
        "catId": vo.get("catId"), "catIdList": vo.get("catIdList"),
        "elements": [els[k] for k in sorted(els)], "localSizeSource": content.get("localSizeSource"),
        "rows": rows,
    }


def check(s, bid: int, req_payload: dict | None = None) -> tuple[bool, dict]:
    """回读核对。注意 sizespec/query 不返回 reusable/catId 字段（恒为 null），
    私有性用「reusable=True 查不到 + 不在公共列表」来证明。"""
    rb = readback(s, bid)
    pub = {int(x.get("businessId")): x.get("name") for x in s.sizespec_list(cat_id=CAT_ID, limit=100)}
    public_query = bool(s.sizespec_detail(bid, reusable=True))
    rb["private_proof"] = {"in_public_list": bid in pub, "reusable_true_query_nonempty": public_query}
    rb["request_reusable"] = req_payload.get("reusable") if req_payload else None
    rb["request_catId"] = req_payload.get("catId") if req_payload else None
    ok = (rb["name"] == TPL_NAME and rb["classId"] == 6
          and rb["localSizeSource"] == 1 and rb["elements"] == ORDER
          and not rb["private_proof"]["in_public_list"]
          and not rb["private_proof"]["reusable_true_query_nonempty"]
          and (req_payload is None or (req_payload.get("reusable") is False
                                       and req_payload.get("catId") == CAT_ID
                                       and req_payload["content"]["localSizeSource"] == 1))
          and all(rb["rows"].get(sz, {}).get(n) == VALUES[n][i]
                  for i, sz in enumerate(SIZES) for n in ORDER))
    return ok, rb


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    s = TemuSession(PORT)
    res_path = OUT / "size_result.json"
    req_path = OUT / "sizespec_request.json"
    if res_path.exists():
        old = json.loads(res_path.read_text(encoding="utf-8"))
        bid = int(old.get("businessId") or 0)
        if bid:
            req = json.loads(req_path.read_text(encoding="utf-8")) if req_path.exists() else None
            ok, rb = check(s, bid, req)
            print("已建过（%s），回读校验 businessId=%s" % (res_path.name, bid))
            print(json.dumps(rb, ensure_ascii=False, indent=1))
            print("校验:", "OK" if ok else "MISMATCH")
            res_path.write_text(json.dumps({
                "businessId": bid, "name": rb["name"], "classId": rb["classId"],
                "reusable": rb["request_reusable"], "catId": rb["request_catId"],
                "private_proof": rb["private_proof"],
                "localSizeSource": rb["localSizeSource"], "elements": rb["elements"],
                "rows": rb["rows"], "match_expected": ok,
            }, ensure_ascii=False, indent=1), encoding="utf-8")
            return 0 if ok else 1

    vo = s.sizespec_detail(BONE, reusable=True)
    if not vo:
        raise SystemExit("取不到骨架模板 %s" % BONE)
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"), "businessId=", vo.get("businessId"))
    if int(vo.get("classId") or 0) != 6:
        raise SystemExit("骨架 classId 不是 6: %r" % vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id")) for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ORDER:
        if n not in id_of:
            raise SystemExit("骨架缺元素 %s" % n)
        EIDS[n] = id_of[n]

    meta["elements"] = [{"id": EIDS[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"} for n in ORDER]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, sz in enumerate(SIZES):
        vals = {"1": sz}
        vlist = [{"id": 1, "value": sz}]
        for n in ORDER:
            vals[str(EIDS[n])] = VALUES[n][i]
            vlist.append({"id": EIDS[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME, cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    # 落盘请求体供核对
    (OUT / "sizespec_request.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体: name=%s catId=%s classId=%s reusable=%s localSizeSource=%s"
          % (payload["name"], payload["catId"], payload["classId"],
             payload["reusable"], payload["content"]["localSizeSource"]))

    new_id = s.sizespec_create(payload)
    print("✓ 已新建私有尺码表 businessId=%s" % new_id)

    ok, rb = check(s, new_id, payload)
    print("回读:", json.dumps(rb, ensure_ascii=False))
    res = {
        "businessId": new_id, "name": rb["name"], "classId": rb["classId"],
        "reusable": rb["request_reusable"], "catId": rb["request_catId"],
        "private_proof": rb["private_proof"],
        "localSizeSource": rb["localSizeSource"], "elements": rb["elements"],
        "rows": rb["rows"], "match_expected": ok,
    }
    res_path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("校验:", "OK" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
