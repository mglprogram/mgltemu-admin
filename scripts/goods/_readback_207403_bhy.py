# -*- coding: utf-8 -*-
"""BHY 207403-5SetA 草稿回读深校验（draft/query vs 最后一次 plan 的 payload）。

用法：python scripts/goods/_readback_207403_bhy.py <draftId>
产出：out\\207403-bhy\\readback_58328913058_raw.json + readback_BHY-207403-5SetA.json
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession, resolve_port  # noqa: E402

OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bhy")
PUB = Path(r"D:\AI-workplace\TEMU\out\temu-publish")
PLAN = PUB / "plan_BHY_20261230-181957.json"
EXPECT_TPL = 17596010285611
EXPECT_TITLE = ("5 Pcs Women's Athletic Shorts High Waisted Quick Dry Workout "
                "Running Shorts with Pockets Drawstring Casual Lounge Sweat Shorts")
EXPECT_PRICE = {"S": 3099, "M": 3099, "L": 3099, "XL": 3099, "XXL": 3099}
EXPECT_WEIGHT = {"S": 600, "M": 630, "L": 660, "XL": 690, "XXL": 720}


def main() -> int:
    did = int(sys.argv[1]) if len(sys.argv) > 1 else 58328913058
    s = TemuSession(resolve_port("BHY"))
    got = s.draft_query(did)
    (OUT / ("readback_%d_raw.json" % did)).write_text(
        json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
    pl = json.loads(PLAN.read_text(encoding="utf-8"))[0]
    sent = pl["payload"]

    problems = []
    checks = {}

    # 1) 标题 / 类目
    checks["title_match"] = (got.get("productName") == EXPECT_TITLE == sent.get("productName"))
    cats = got.get("categories") or {}
    catpath = [int((cats.get("cat%d" % i) or {}).get("catId") or 0) for i in range(1, 6)]
    checks["category_path"] = catpath
    checks["cat_match"] = (catpath == [31148, 34516, 34517, 34659, 34661])
    i18n = got.get("productI18nList") or got.get("productI18nReqs") or []
    checks["title_en_match"] = any((x.get("productName") == EXPECT_TITLE) for x in i18n)

    # 2) 属性回读（逐条比较 sent 中每一条）
    gprops = got.get("productPropertyList") or []
    gmap = {}
    for p in gprops:
        gmap[(int(p.get("templatePid") or 0), int(p.get("vid") or 0))] = p
    prop_diffs = []
    for sp in sent.get("productPropertyReqs") or []:
        key = (int(sp["templatePid"]), int(sp["vid"]))
        gp = gmap.get(key)
        if not gp:
            prop_diffs.append("缺少属性 %s(%s) vid=%s" % (sp["propName"], sp["propValue"], sp["vid"]))
            continue
        for f in ("propName", "propValue", "valueUnit", "numberInputValue"):
            if str(sp.get(f) or "") != str(gp.get(f) or ""):
                prop_diffs.append("%s.%s 发=%r 回读=%r" % (sp["propName"], f, sp.get(f), gp.get(f)))
    if len(gprops) != len(sent.get("productPropertyReqs") or []):
        prop_diffs.append("属性条数 发=%d 回读=%d" % (len(sent.get("productPropertyReqs") or []), len(gprops)))
    checks["props_sent_count"] = len(sent.get("productPropertyReqs") or [])
    checks["props_readback_count"] = len(gprops)
    checks["prop_diffs"] = prop_diffs

    # 关键属性点名
    key_wanted = {
        "材质": "聚酯纤维(涤纶）", "风格": "运动", "护理说明": "可机洗且不可干洗",
        "类型": "短裤型", "图案": "纯色", "是否透明": "否", "面料": "高弹",
        "细节": "口袋", "印花类型": "无印花", "织造方式": "针织(含钩织、毛织面料)",
        "面料纹理1": "光面", "面料纹理2": "光面", "里料纹理": "无里料/无内衬",
        "面料克重1（g/m²)": "180", "面料克重2（g/m²)": "180", "里料克重（g/m²)": "180",
        "基布成分": "聚酯纤维(涤纶）", "是否含PFAS物质": "否", "款式来源": "打版款",
        "内里是否加绒": "否",
    }
    pnames = {}
    for p in gprops:
        pnames.setdefault(p.get("propName"), []).append(p)
    key_mismatch = []
    for k, v in key_wanted.items():
        hits = pnames.get(k) or []
        if not hits or str(hits[0].get("propValue")) != v:
            key_mismatch.append((k, v, [x.get("propValue") for x in hits]))
    comp = [(p.get("propValue"), p.get("numberInputValue")) for p in (pnames.get("成分") or [])]
    checks["key_mismatch"] = key_mismatch
    checks["成分回读"] = comp
    if sorted([(a, b) for a, b in comp]) != sorted([("聚酯纤维(涤纶)Polyester", "95.00"), ("氨纶Elastane", "5.00")]):
        problems.append("成分回读不符: %s" % comp)

    # 3) SKC / SKU
    skcs = got.get("productSkcList") or []
    checks["skc_count"] = len(skcs)
    sku_rows = []
    if len(skcs) != 1:
        problems.append("SKC 数=%d（期望 1）" % len(skcs))
    for skc in skcs:
        spec_list = skc.get("productSkcSpecList") or []
        color_name = [(x.get("parentSpecName"), x.get("specName"), x.get("specId")) for x in spec_list]
        checks["skc"] = {"extCode": skc.get("extCode"), "specs": color_name,
                         "colorImageUrl": skc.get("colorImageUrl"),
                         "previewImgUrls": skc.get("previewImgUrls")}
        if skc.get("extCode") != "BHY-207403-5SetA":
            problems.append("SKC extCode=%r" % skc.get("extCode"))
        if not any(x[1] == "混合色" and x[2] == 21263 for x in color_name):
            problems.append("SKC 颜色不符: %s" % color_name)
        if list(skc.get("previewImgUrls") or []) != list(sent["productSkcReqs"][0]["previewImgUrls"]):
            problems.append("SKC previewImgUrls 与发送不一致")
        for sku in skc.get("productSkuList") or []:
            ext = sku.get("extCode") or ""
            sz = ext.rsplit("-", 1)[-1]
            prices = sku.get("siteSupplierPrices") or []
            price_by_site = {int(p.get("siteId")): int(p.get("supplierPrice")) for p in prices}
            wext = sku.get("productSkuWhExtAttr") or {}
            wt = wext.get("productSkuWeight") or {}
            vol = wext.get("productSkuVolume") or {}
            specs = [(x.get("parentSpecName"), x.get("specName"), x.get("specId"))
                     for x in (sku.get("productSkuSpecList") or [])]
            row = {"extCode": ext, "price_by_site": price_by_site,
                   "weight_value": wt.get("value"), "weight_input": wt.get("inputValue"),
                   "weight_unit": wt.get("inputUnit"),
                   "volume": [vol.get("len"), vol.get("width"), vol.get("height"),
                              vol.get("inputLen"), vol.get("inputWidth"), vol.get("inputHeight")],
                   "specs": specs}
            sku_rows.append(row)
            if ext != "BHY-207403-5SetA-%s" % sz:
                problems.append("SKU extCode 异常: %r" % ext)
            if price_by_site.get(100) != EXPECT_PRICE.get(sz):
                problems.append("%s 价格回读=%s 期望=%s" % (sz, price_by_site, EXPECT_PRICE.get(sz)))
            if wt.get("value") != EXPECT_WEIGHT.get(sz, -1) * 1000 or str(wt.get("inputValue")) != str(EXPECT_WEIGHT.get(sz)):
                problems.append("%s 重量回读=%s/%s 期望=%s" % (sz, wt.get("value"), wt.get("inputValue"), EXPECT_WEIGHT.get(sz)))
            if specs and (specs[0][1] != "混合色" or specs[-1][1] != sz):
                problems.append("%s SKU specs=%s" % (sz, specs))
    checks["sku_count"] = len(sku_rows)
    checks["skus"] = sku_rows
    if len(sku_rows) != 5:
        problems.append("SKU 数=%d（期望 5）" % len(sku_rows))

    # 4) 尺码表挂载
    checks["sizeTemplateId"] = got.get("sizeTemplateId")
    checks["sizeTemplateIds"] = got.get("sizeTemplateIds")
    checks["showSizeTemplateIds"] = got.get("showSizeTemplateIds")
    for f in ("sizeTemplateId", "sizeTemplateIds", "showSizeTemplateIds"):
        v = got.get(f)
        vv = v if isinstance(v, list) else ([v] if v else [])
        if [int(x) for x in vv] != [EXPECT_TPL]:
            problems.append("%s 回读=%r 期望=%s" % (f, v, EXPECT_TPL))

    # 5) 图片回读
    checks["materialImgUrl"] = got.get("materialImgUrl")
    checks["carouselImageUrls"] = got.get("carouselImageUrls")
    if got.get("materialImgUrl") != sent.get("materialImgUrl") or not str(got.get("materialImgUrl") or "").startswith("http"):
        problems.append("materialImgUrl 不符/sent 未替换为 fancy: %r" % got.get("materialImgUrl"))
    if list(got.get("carouselImageUrls") or []) != list(sent.get("carouselImageUrls") or []):
        problems.append("carouselImageUrls 与发送不一致")
    if any(not str(u).startswith("http") for u in (got.get("carouselImageUrls") or [])):
        problems.append("carousel 有非 URL")
    checks["carousel_all_fancy"] = all("/fancy/" in str(u) for u in (got.get("carouselImageUrls") or []))
    checks["material_fancy"] = "/fancy/" in str(got.get("materialImgUrl") or "")

    # 6) 运费/站点/仓库/产地
    sale = got.get("productSaleExtAttr") or {}
    checks["freight"] = (((sale.get("productShipment") or {}).get("freightTemplate") or {}).get("freightTemplateId"))
    checks["bindSites"] = [b.get("siteId") for b in ((sale.get("productSemiManaged") or {}).get("bindSites") or [])]
    checks["origin"] = ((got.get("productWhExtAttr") or {}).get("productOrigin") or {}).get("countryShortName")
    checks["productWarehouseRoute"] = got.get("productWarehouseRoute")
    if checks["freight"] != "HFT-17641354508533933163":
        problems.append("freight=%r" % checks["freight"])
    if checks["bindSites"] != [100]:
        problems.append("bindSites=%r" % checks["bindSites"])
    wh_ids = []
    try:
        wr = got.get("productWarehouseRoute") or {}
        for it in (wr.get("targetRouteList") or wr.get("warehouseRouteList") or []):
            wh_ids.append(it.get("warehouseId"))
    except Exception:
        pass
    checks["warehouse_route_ids"] = wh_ids

    # 7) 草稿箱里该货号只有本一条
    items = []
    page = 1
    while page <= 10:
        d = s.draft_list(page=page, page_size=50)
        pit = d.get("pageItems") or []
        items.extend(pit)
        if len(items) >= int(d.get("total") or 0) or not pit:
            break
        page += 1
    mine = [it for it in items if str(it.get("productDraftId")) == str(did)]
    checks["draft_total"] = len(items)
    checks["draft_in_list"] = [{"productDraftId": it.get("productDraftId"), "productName": it.get("productName")} for it in mine]
    # 草稿箱里同标题/同货号的条目
    same_ext = []
    for it in items:
        itid = it.get("productDraftId")
        if not itid:
            continue
        if itid == did:
            continue
        # 仅对可能同货号的草稿做 query 太贵，这里只按标题粗筛记录
    checks["same_title_others"] = [it.get("productDraftId") for it in items
                                   if it.get("productName") == EXPECT_TITLE and it.get("productDraftId") != did]

    checks["problems"] = problems
    checks["ok"] = (not problems) and (not prop_diffs) and (not key_mismatch) and (not checks["key_mismatch"])
    checks["draftId"] = did
    OUT.joinpath("readback_BHY-207403-5SetA.json").write_text(
        json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8")

    print("draft", did)
    print("title_match:", checks["title_match"], "| title_en:", checks["title_en_match"])
    print("category path:", catpath, "| cat_match:", checks["cat_match"])
    print("props:", checks["props_sent_count"], "->", checks["props_readback_count"], "| prop_diffs:", prop_diffs[:5])
    print("key_mismatch:", key_mismatch)
    print("成分回读:", comp)
    print("SKC count:", checks["skc_count"], "| SKU count:", checks["sku_count"])
    print("sizeTemplateIds:", checks["sizeTemplateIds"], "| show:", checks["showSizeTemplateIds"], "| id:", checks["sizeTemplateId"])
    print("materialImgUrl:", checks["materialImgUrl"])
    print("carousel:", len(checks["carouselImageUrls"]), "| all_fancy:", checks["carousel_all_fancy"])
    for i, u in enumerate(checks["carouselImageUrls"], 1):
        print("   [%d] %s" % (i, u))
    print("freight:", checks["freight"], "| bindSites:", checks["bindSites"], "| origin:", checks["origin"])
    print("warehouse routes:", checks["productWarehouseRoute"])
    for r in sku_rows:
        print("  %-24s %s g=%s vol=%s specs=%s" % (r["extCode"], r["price_by_site"], r["weight_input"], r["volume"], r["specs"]))
    print("draft_total:", checks["draft_total"], "| in list:", checks["draft_in_list"])
    print("same title others:", checks["same_title_others"])
    print("problems:", problems)
    print("OK" if checks["ok"] else "FAIL")
    return 0 if checks["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
