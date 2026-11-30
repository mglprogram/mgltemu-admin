"""把 207310 的 6 个复色（2HC/2BC/2BH/2B/2C/2H）合成**一个 SPU 的 6 个 SKC**。

用法：python scripts/goods/_merge_207310.py [draftId]
不传 draftId 时先建一个新草稿。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_api as api          # noqa: E402
import temu_publish_build as pb         # noqa: E402
import run_temu_publish as rtp          # noqa: E402

ROOT = Path(r"D:\AI-workplace\TEMU")
TAGS = ["2HC", "2BC", "2BH", "2B", "2C", "2H"]

s = api.TemuSession(61407)
s.mallid = s.get_mallid()
sch = json.loads((ROOT / "data" / "temu-publish" / "schema_BHY.json").read_text(encoding="utf-8"))
pic = rtp.MediaResolver("BHY", None, allow_upload=False)

skcs, template_payload = [], None
for tag in TAGS:
    sp = json.loads((ROOT / "out" / ("207310-%s" % tag)
                     / ("spec_207310-%s.json" % tag)).read_text(encoding="utf-8"))
    payload, errs, _ = pb.build_draft_save_payload(sp, sch, pic_resolver=pic)
    if errs:
        raise SystemExit("%s 有错：%s" % (tag, errs))
    if template_payload is None:
        template_payload = payload
    skc = payload["productSkcReqs"][0]
    bad = [u for u in skc["previewImgUrls"] if not str(u).startswith("http")]
    if bad:
        raise SystemExit("%s 还有本地图未上传：%s" % (tag, bad[:2]))
    skcs.append(skc)
    print("  %-20s 颜色=%-6s 图%d SKU%d" % (
        skc["extCode"], skc["mainProductSkuSpecReqs"][0]["specName"],
        len(skc["previewImgUrls"]), len(skc["productSkuReqs"])))

codes = [k["extCode"] for k in skcs]
skus = [x["extCode"] for k in skcs for x in k["productSkuReqs"]]
colors = [k["mainProductSkuSpecReqs"][0]["specName"] for k in skcs]
assert len(set(codes)) == len(codes), "SKC extCode 重复"
assert len(set(skus)) == len(skus), "SKU extCode 重复"
assert len(set(colors)) == len(colors), "颜色重复：%s" % colors
print("唯一性 OK：%d SKC / %d SKU / 颜色 %s" % (len(codes), len(skus), colors))

draft_id = int(sys.argv[1]) if len(sys.argv) > 1 else 0
if not draft_id:
    bind = (template_payload.get("productSemiManagedReq") or {}).get("bindSiteIds") or [100]
    wh = template_payload.get("productWarehouseRouteReq") or {"targetRouteList": []}
    draft_id = s.draft_add(31932, bind, wh)
    print("新建草稿 productDraftId=%d" % draft_id)

payload = dict(template_payload)
payload["productDraftId"] = draft_id
payload["productSkcReqs"] = skcs
r = s.draft_save(payload)
print("save:", r.get("success"), json.dumps(r.get("result"), ensure_ascii=False)[:120])

d = s.draft_query(draft_id)
got = d.get("productSkcList") or []
print("回读 %d 个 SKC：" % len(got))
for k in got:
    print("  %-20s %-6s 图%d SKU%d" % (
        k.get("extCode"),
        [x.get("specName") for x in (k.get("productSkcSpecList") or [])][0],
        len(k.get("previewImgUrls") or []), len(k.get("productSkuList") or [])))
print("draft:", draft_id)
