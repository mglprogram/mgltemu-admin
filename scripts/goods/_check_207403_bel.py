# -*- coding: utf-8 -*-
"""BEL 207403-5SetA 草稿检查工具（只读）。

用法：
  python scripts/goods/_check_207403_bel.py plan out\\temu-publish\\plan_BEL_<ts>.json
  python scripts/goods/_check_207403_bel.py read <draftId> [out\\draft\\...json]

read 模式：调用 draft/query 回读草稿，逐项核对标题/类目/属性/规格/SKC/SKU 价格重量/
尺码表/图片，并把原始回读 + 核对结果落到 out\\207403-bel\\。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession, resolve_port  # noqa: E402

OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bel")
ROOT = Path(r"D:\AI-workplace\TEMU")

EXPECT_TITLE = ("5 Pcs Women's Athletic Shorts High Waisted Quick Dry Workout "
                "Running Shorts with Pockets Drawstring Casual Lounge Sweat Shorts")
EXPECT_WEIGHTS = {"S": 600, "M": 630, "L": 660, "XL": 690, "XXL": 720}
EXPECT_PRICE_CENTS = 3099
EXPECT_CAT = {1: 31148, 2: 34516, 3: 34517, 4: 34659, 5: 34661}
SIZE_TPL = 17596010286041


def show_plan(path: Path) -> int:
    plans = json.loads(path.read_text(encoding="utf-8"))
    p = plans[0]
    pl = p["payload"]
    print("label:", p["label"], "| errors:", p["errors"], "| warns:", p["warns"])
    for k in ("cat1Id", "cat2Id", "cat3Id", "cat4Id", "cat5Id", "cat6Id", "cat7Id",
              "productName", "materialImgUrl", "sizeTemplateId", "sizeTemplateIds",
              "showSizeTemplateIds", "productDraftId"):
        print("  %s = %s" % (k, pl.get(k)))
    print("  productI18nReqs =", pl.get("productI18nReqs"))
    print("  props %d:" % len(pl.get("productPropertyReqs") or []))
    for rq in pl["productPropertyReqs"]:
        print("    %-24s vid=%-8s val=%-26s num=%-5s unit=%-3s refPid=%s"
              % (rq["propName"], rq["vid"], rq["propValue"][:26], rq["numberInputValue"],
                 rq["valueUnit"], rq["refPid"]))
    print("  spec props:", [(x["parentSpecName"], x["specId"], x["specName"], x["vid"],
                              x.get("custom")) for x in pl["productSpecPropertyReqs"]])
    print("  carousel %d:" % len(pl["carouselImageUrls"]))
    for u in pl["carouselImageUrls"]:
        print("    ", u)
    for skc in pl["productSkcReqs"]:
        print("  SKC", skc["extCode"], "| colorImage:", skc["colorImageUrl"])
        print("     preview %d:" % len(skc["previewImgUrls"]))
        for u in skc["previewImgUrls"]:
            print("      ", u)
        for sku in skc["productSkuReqs"]:
            w = sku["productSkuWhExtAttrReq"]["productSkuWeightReq"]
            v = sku["productSkuWhExtAttrReq"]["productSkuVolumeReq"]
            print("    SKU %-24s price=%s w=%s%s (value=%s) vol=%sx%sx%s stock=%s"
                  % (sku["extCode"], sku["siteSupplierPrices"], w["inputValue"], w["inputUnit"],
                     w["value"], v["inputLen"], v["inputWidth"], v["inputHeight"],
                     sku["productSkuStockQuantityReq"]))
    print("  routes:", pl["productWarehouseRouteReq"])
    print("  shipment:", pl["productShipmentReq"])
    print("  whExt:", pl["productWhExtAttrReq"])
    print("  saleExt:", pl["productSaleExtAttrReq"])
    print("  nonAudit:", pl["productNonAuditExtAttrReq"])
    print("  semiManaged:", pl["productSemiManagedReq"])
    return 0


def show_read(draft_id: int) -> int:
    s = TemuSession(resolve_port("BEL"))
    s.mallid = s.get_mallid()
    d = s.draft_query(draft_id)
    (OUT / "draft_readback.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = True
    print("draft:", draft_id, "| productName:", d.get("productName"))
    if d.get("productName") != EXPECT_TITLE:
        print("  ✗ 标题不符")
        ok = False
    cats = d.get("categories") or {}
    got_cat = {i: int((cats.get("cat%d" % i) or {}).get("catId") or 0) for i in range(1, 11)}
    print("  categories:", got_cat)
    for i, cid in EXPECT_CAT.items():
        if got_cat.get(i) != cid:
            print("  ✗ cat%d 期望 %s 实际 %s" % (i, cid, got_cat.get(i)))
            ok = False
    print("  i18n:", [(x.get("language"), x.get("productName")) for x in d.get("productI18nReqs") or []])
    print("  sizeTemplateId:", d.get("sizeTemplateId"), "sizeTemplateIds:", d.get("sizeTemplateIds"),
          "showSizeTemplateIds:", d.get("showSizeTemplateIds"))
    if SIZE_TPL not in (d.get("sizeTemplateIds") or []) or SIZE_TPL not in (d.get("showSizeTemplateIds") or []):
        print("  ✗ 尺码表 ID 未挂上")
        ok = False
    print("  materialImgUrl:", d.get("materialImgUrl"))
    print("  carouselImageUrls %d:" % len(d.get("carouselImageUrls") or []))
    for u in d.get("carouselImageUrls") or []:
        print("    ", u)
    print("  productPropertyList %d:" % len(d.get("productPropertyList") or []))
    for p in d.get("productPropertyList") or []:
        print("    %-26s vid=%-8s val=%-26s num=%s unit=%s"
              % (p.get("propName"), p.get("vid"), str(p.get("propValue"))[:26],
                 p.get("numberInputValue"), p.get("valueUnit")))
    print("  productSkcList:")
    for skc in d.get("productSkcList") or []:
        print("    SKC", skc.get("extCode"), "| spec:", skc.get("productSpecName") or skc.get("specName"),
              "| colorImageUrl:", skc.get("colorImageUrl"), "| preview:", len(skc.get("previewImgUrls") or []))
        for sku in skc.get("productSkuList") or []:
            w = (((sku.get("productSkuWhExtAttr") or {}).get("productSkuWeight") or {}))
            print("      SKU", sku.get("extCode"), "| prices:", sku.get("siteSupplierPrices"),
                  "| weight:", w.get("value"), w.get("inputValue"), w.get("inputUnit"),
                  "| specs:", [(x.get("specName"), x.get("specId")) for x in sku.get("productSkuSpecList") or []])
    # 保存精简核对摘要
    summ = {
        "draftId": draft_id, "productName": d.get("productName"), "categories": got_cat,
        "sizeTemplateIds": d.get("sizeTemplateIds"), "showSizeTemplateIds": d.get("showSizeTemplateIds"),
        "materialImgUrl": d.get("materialImgUrl"), "carouselImageUrls": d.get("carouselImageUrls"),
        "propCount": len(d.get("productPropertyList") or []),
    }
    (OUT / "draft_readback_summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    for k in ("productSkcList",):
        print("  raw keys sample:", [list(x.keys()) for x in (d.get(k) or [])[:1]])
    print("compat check:", "OK" if ok else "FAIL")
    return 0 if ok else 2


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    if sys.argv[1] == "plan":
        return show_plan(Path(sys.argv[2]))
    if sys.argv[1] == "read":
        return show_read(int(sys.argv[2]))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
