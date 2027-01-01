# -*- coding: utf-8 -*-
"""KLS 47212437579：只追加剩余 3 个复色（3B 三黑 / 3C 三咖啡 / 3H 三灰）。

用户 2027-01-01：「47212437579：KLS店铺把剩余的复色加上去，但是不动我其他修改的部分，你只加复色」

做法：先用 draft_query 快照当前草稿，从它重建 spec（标题/属性/图片/价格/尺码表等
全部取当前值），再只 append 3 个新 SKC，build payload 后 draft/save 带 productDraftId。

用法：python _add_colors_kls_207310.py [--apply]
  不带 --apply 只 build + 比对（不保存）
"""
import copy
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402
from run_temu_publish import MediaResolver  # noqa: E402

ROOT = Path(r"D:\AI-workplace\TEMU")
OUTP = ROOT / "out" / "temu-publish"
BASE = ROOT / "out" / "207310-40356"
STORE, PORT, DID = "KLS", 61193, 47212437579

# 新增 3 色：code -> (标准色, 主图/图目录 code 同上)
NEW = {"3B": "石墨色", "3C": "巧克力色", "3H": "银灰色"}


def attrs_from_draft(plist):
    attrs = {}
    for p in plist:
        n, v, num = p["propName"], p["propValue"], (p.get("numberInputValue") or "")
        if (p.get("valueUnit") or "") == "%" and num != "" and float(num) >= 0:
            attrs.setdefault(n, {})[v] = float(num)
        else:
            if n in attrs:
                raise SystemExit("重复标量属性 %s -> %r / %r" % (n, attrs[n], v))
            attrs[n] = v
    return attrs


def skcs_from_draft(d):
    out = []
    for skc in d["productSkcList"]:
        color = skc["productSkcSpecList"][0]["specName"]
        sizes = {}
        for su in skc["productSkuList"]:
            specs = su["productSkuSpecList"]
            sz = next(x["specName"] for x in specs if x.get("parentSpecName") == "尺码")
            wt = su["productSkuWhExtAttr"]["productSkuWeight"]["inputValue"]
            price = su["siteSupplierPrices"][0]["supplierPrice"]
            sizes[sz] = {"ext_code": su["extCode"], "price_cents": int(price),
                         "weight_g": float(wt) if "." in str(wt) else int(wt), "stock": 0}
        out.append({"ext_code": skc["extCode"], "color": color,
                    "images": list(skc["previewImgUrls"]), "sizes": sizes})
    return out


def new_skc(code, color):
    img_dir = BASE / code / "img"
    imgs = sorted(str(p).replace("\\", "/") for p in img_dir.glob("*.jpg"))
    if not imgs:
        raise SystemExit("缺图 %s" % img_dir)
    sizes = {}
    for sz, g in (("S", 450), ("M", 460), ("L", 470), ("XL", 480), ("XXL", 490)):
        sizes[sz] = {"ext_code": "BK-207310-%s-%s" % (code, sz), "price_cents": 3799,
                     "weight_g": g, "stock": 0}
    return {"ext_code": "BK-207310-%s" % code, "color": color, "images": imgs, "sizes": sizes}


def main():
    apply = "--apply" in sys.argv
    schema = json.loads((ROOT / "data" / "temu-publish" / "schema_KLS.json").read_text(encoding="utf-8"))
    s = TemuSession(PORT)
    d = s.draft_query(DID)
    snap = OUTP / "snap_47212437579_before_addcolors.json"
    snap.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print("快照:", snap, "| SKC", len(d["productSkcList"]))

    ship = ((d.get("productSaleExtAttr") or {}).get("productShipment") or {})
    freight = ((ship.get("freightTemplate") or {}).get("freightTemplateId")) or ""
    print("当前 freightTemplateId:", repr(freight), "| shipmentLimitSecond:", ship.get("shipmentLimitSecond"))

    spec0 = {
        "cat_id": 40356,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州3仓"],
        "title": d["productName"], "title_en": d["productName"],
        "attributes": attrs_from_draft(d["productPropertyList"]),
        "size_template_ids": d["sizeTemplateIds"],
        "material_image": d["materialImgUrl"],
        "carousel_images": list(d["carouselImageUrls"]),
        "freight_template_id": freight,
        "shipment_limit_hours": int(ship.get("shipmentLimitSecond") or 172800) // 3600,
        "origin": (d.get("productWhExtAttr") or {}).get("productOrigin") or {"countryShortName": "CN", "region2Id": 43000000000006},
        "default_volume_cm": [30, 25, 5],
        "currency": "USD",
        "skcs": skcs_from_draft(d),
    }
    payload0, e0, w0 = pb.build_draft_save_payload(spec0, schema)
    print("重建 build: errors=%d warns=%d" % (len(e0), len(w0)))
    for x in e0[:20]:
        print("  ERR:", x)
    for x in w0[:10]:
        print("  WARN:", x)
    (OUTP / "rebuild_47212437579_payload.json").write_text(json.dumps(payload0, ensure_ascii=False), encoding="utf-8")

    # ---- 对比重建结果 vs 当前草稿（应只查不改）----
    op, np_ = d["productPropertyList"], payload0.get("productPropertyReqs") or []
    print("属性条数 现稿=%d 重建=%d 内容相同=%s" % (len(op), len(np_), json.dumps(op, sort_keys=True, ensure_ascii=False) == json.dumps(np_, sort_keys=True, ensure_ascii=False)))
    if json.dumps(op, sort_keys=True, ensure_ascii=False) != json.dumps(np_, sort_keys=True, ensure_ascii=False):
        so = {json.dumps(x, sort_keys=True, ensure_ascii=False) for x in op}
        sn = {json.dumps(x, sort_keys=True, ensure_ascii=False) for x in np_}
        for x in list(so - sn)[:5]:
            print("   only现稿:", x[:260])
        for x in list(sn - so)[:5]:
            print("   only重建:", x[:260])
    print("title equal:", payload0.get("productName") == d["productName"])
    print("carousel equal:", payload0.get("carouselImageUrls") == d["carouselImageUrls"],
          "|", len(payload0.get("carouselImageUrls") or []), "vs", len(d["carouselImageUrls"] or []))
    print("material equal:", str(payload0.get("materialImgUrl")) == str(d["materialImgUrl"]))
    print("sizeTpl equal:", payload0.get("sizeTemplateIds") == d["sizeTemplateIds"])
    for i, (sk, dk) in enumerate(zip(payload0.get("productSkcReqs") or [], d["productSkcList"])):
        same_img = sk.get("previewImgUrls") == dk.get("previewImgUrls")
        same_code = sk.get("extCode") == dk["extCode"]
        s_prices = [x["siteSupplierPrices"][0]["supplierPrice"] for x in sk.get("productSkuReqs") or []]
        d_prices = [x["siteSupplierPrices"][0]["supplierPrice"] for x in dk["productSkuList"]]
        s_ws = [x["productSkuWhExtAttrReq"]["productSkuWeightReq"]["inputValue"] for x in sk.get("productSkuReqs") or []]
        d_ws = [x["productSkuWhExtAttr"]["productSkuWeight"]["inputValue"] for x in dk["productSkuList"]]
        print("  skc[%d] %-20s imgSame=%-5s codeSame=%-5s price=%s/%s wt=%s/%s" % (
            i, dk["extCode"], same_img, same_code, s_prices == d_prices, d_prices[:1], s_ws == d_ws, d_ws[:1]))

    # ---- 追加 3 色 ----
    spec = copy.deepcopy(spec0)
    for code, color in NEW.items():
        spec["skcs"].append(new_skc(code, color))
    mr = MediaResolver(STORE, s, allow_upload=apply)
    payload, errs, warns = pb.build_draft_save_payload(spec, schema, pic_resolver=mr)
    print("追加后 build: SKC=%d errors=%d" % (len(payload.get("productSkcReqs") or []), len(errs)))
    for x in errs[:20]:
        print("  ERR:", x)
    if errs:
        return 2
    (OUTP / "addcolors_47212437579_payload.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    if not apply:
        print("(dry) 未保存。传 --apply 执行 draft/save")
        return 0

    payload["productDraftId"] = DID
    resp = s.draft_save(payload)
    print("draft/save:", resp.get("success"), str(resp.get("errorMsg") or "")[:200])
    d2 = s.draft_query(DID)
    (OUTP / "snap_47212437579_after_addcolors.json").write_text(json.dumps(d2, ensure_ascii=False), encoding="utf-8")
    print("回读: SKC=%d SKU=%d props=%d carousel=%d title=%r" % (
        len(d2.get("productSkcList") or []),
        sum(len(k.get("productSkuList") or []) for k in (d2.get("productSkcList") or [])),
        len(d2.get("productPropertyList") or []), len(d2.get("carouselImageUrls") or []),
        (d2.get("productName") or "")[:50]))
    for k in d2.get("productSkcList") or []:
        skus = k.get("productSkuList") or []
        print("  SKC", k.get("extCode"), [(z.get("specName")) for z in (k.get("productSkcSpecList") or [])],
              "img", len(k.get("previewImgUrls") or []),
              "wt", [((x.get("productSkuWhExtAttr") or {}).get("productSkuWeight") or {}).get("inputValue") for x in skus][:2],
              "price", [(x.get("siteSupplierPrices") or [{}])[0].get("supplierPrice") for x in skus][:1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
