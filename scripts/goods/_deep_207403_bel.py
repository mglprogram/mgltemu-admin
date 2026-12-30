# -*- coding: utf-8 -*-
"""BEL 207403-5SetA 草稿深度核对（只读，基于 out\\207403-bel\\draft_readback.json）。

核对：草稿唯一性（pageQuery）、状态、SKC 颜色规格、SKU 规格/价格/重量/体积/库存、
i18n、仓库路由、尺码表挂载、属性值 vs spec。结果写 out\\207403-bel\\final_verify.json。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession, resolve_port  # noqa: E402

OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bel")
DRAFT_ID = 56857967629
TITLE = ("5 Pcs Women's Athletic Shorts High Waisted Quick Dry Workout "
         "Running Shorts with Pockets Drawstring Casual Lounge Sweat Shorts")
EXPECT_W = {"S": 600, "M": 630, "L": 660, "XL": 690, "XXL": 720}
EXPECT_PRICE = 3099


def walk_keys(obj, prefix="", depth=0, maxdepth=2):
    out = []
    if isinstance(obj, dict) and depth <= maxdepth:
        for k, v in obj.items():
            t = type(v).__name__
            out.append("%s%s (%s)" % (prefix, k, t))
            if isinstance(v, (dict, list)) and depth < maxdepth:
                out.extend(walk_keys(v, prefix + "  ", depth + 1, maxdepth))
    elif isinstance(obj, list) and obj and depth <= maxdepth:
        out.append("%s[0] (%s)" % (prefix, type(obj[0]).__name__))
        out.extend(walk_keys(obj[0], prefix + "  ", depth + 1, maxdepth))
    return out


def main() -> int:
    d = json.loads((OUT / "draft_readback.json").read_text(encoding="utf-8"))
    print("draft/query 顶层 keys:")
    print("  " + ", ".join(d.keys()))
    print("productDraftId:", d.get("productDraftId"), "| status-ish:",
          {k: d.get(k) for k in d.keys() if any(x in k.lower() for x in ("status", "state", "audit"))})
    print("i18n keys:", {k: (str(v)[:300]) for k, v in d.items() if "i18n" in k.lower()})
    cats = d.get("categories") or {}
    print("categories:", json.dumps(cats, ensure_ascii=False)[:1200])
    print("ids:", {k: d.get(k) for k in ("productId", "goodsId", "supplierId", "productType",
                                         "sourceType", "supplierSourceType", "productCreateTime")})
    print("sizeTemplateId:", d.get("sizeTemplateId"), d.get("sizeTemplateIds"), d.get("showSizeTemplateIds"))
    print("freight:", (((d.get("productSaleExtAttr") or {}).get("productShipment") or {}).get("freightTemplate") or {}))
    print("warehouse routes:", json.dumps((d.get("productWarehouseRoute") or {}), ensure_ascii=False)[:600])
    print("origin:", (d.get("productWhExtAttr") or {}).get("productOrigin"))

    skc = (d.get("productSkcList") or [{}])[0]
    print("\nSKC keys:", list(skc.keys()))
    print("SKC extCode:", skc.get("extCode"))
    print("SKC productSkcSpecList:", json.dumps(skc.get("productSkcSpecList"), ensure_ascii=False)[:800])
    print("SKC previewImgUrls n=%d" % len(skc.get("previewImgUrls") or []))
    print("SKC colorImageUrl:", skc.get("colorImageUrl"))
    print("SKC productSkcWhExtAttr:", json.dumps(skc.get("productSkcWhExtAttr"), ensure_ascii=False)[:300])

    sku0 = (skc.get("productSkuList") or [{}])[0]
    print("\nSKU0 keys:", list(sku0.keys()))
    print("SKU0 WhExtAttr:", json.dumps(sku0.get("productSkuWhExtAttr"), ensure_ascii=False)[:1200])
    for k in sku0:
        if any(x in k.lower() for x in ("stock", "price", "spec", "id")):
            print("  SKU0.%s = %s" % (k, json.dumps(sku0.get(k), ensure_ascii=False)[:500]))

    # 逐 SKU 核对
    result = {"draftId": DRAFT_ID, "checks": {}, "skus": []}
    print("\n逐 SKU 核对：")
    for sku in skc.get("productSkuList") or []:
        ext = sku.get("extCode") or ""
        sz = ext.rsplit("-", 1)[-1]
        price = (sku.get("siteSupplierPrices") or [{}])[0].get("supplierPrice")
        wh = sku.get("productSkuWhExtAttr") or {}
        w = wh.get("productSkuWeight") or wh.get("productSkuWeightReq") or {}
        v = wh.get("productSkuVolume") or wh.get("productSkuVolumeReq") or {}
        specs = [(s.get("specName"), s.get("specId"), s.get("parentSpecName")) for s in (sku.get("productSkuSpecList") or [])]
        row = {"extCode": ext, "size": sz, "price": price, "weight_raw": w, "volume_raw": v,
               "specs": specs, "skuId": sku.get("productSkuId"), "stock": sku.get("productSkuStockQuantity")}
        print(" ", json.dumps(row, ensure_ascii=False)[:700])
        result["skus"].append(row)

    # 草稿唯一性（pageQuery 全量翻页）
    s = TemuSession(resolve_port("BEL"))
    hits = []
    total = None
    page = 1
    all_items = []
    while page <= 20:
        res = s.draft_list(page=page, page_size=50)
        items = res.get("pageItems") or []
        total = res.get("total")
        all_items.extend(items)
        if not items or len(all_items) >= int(total or 0):
            break
        page += 1
    for it in all_items:
        nm = str(it.get("productName") or "")
        if "Athletic Shorts" in nm or str(it.get("productDraftId")) == str(DRAFT_ID):
            hits.append(it)
    print("\ndraft/pageQuery total=%s, 拉取=%d" % (total, len(all_items)))
    for h in hits:
        print("  hit:", {k: h.get(k) for k in ("productDraftId", "productName", "catId", "status", "modifyTime", "createTime") if k in h},
              "| keys:", list(h.keys())[:30])
    result["checks"]["draft_total"] = total
    result["checks"]["title_hits"] = [
        {"productDraftId": h.get("productDraftId"), "productName": h.get("productName")} for h in hits]
    result["checks"]["draft_items_sample_keys"] = list((all_items[0] if all_items else {}).keys())
    (OUT / "final_verify.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
