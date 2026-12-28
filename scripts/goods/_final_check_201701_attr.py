# -*- coding: utf-8 -*-
"""终检：201701 六草稿改完后的规格 / 属性 / 尺码表 / 图片。"""
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession  # noqa: E402

DRAFTS = [
    ("BHY", 61777, 55753681687, 8),
    ("BHY", 61777, 52901130707, 7),
    ("BEL", 64155, 51502639745, 8),
    ("BEL", 64155, 59655181109, 7),
    ("KLS", 61193, 41805302667, 8),
    ("KLS", 61193, 52683139649, 7),
]


def attr_map(d):
    m = {}
    for p in d.get("productPropertyList") or []:
        n = p.get("propName")
        v = p.get("propValue")
        if v is None:
            v = p.get("numberInputValue")
        if v is None:
            v = p.get("propertyValueList")
        if isinstance(v, list):
            v = [x.get("propValue") if isinstance(x, dict) else x for x in v]
        m.setdefault(n, []).append(v)
    return m


for store, port, did, exp_n in DRAFTS:
    s = TemuSession(port)
    d = s.draft_query(did)
    car = len(d.get("carouselImageUrls") or [])
    skcs = d.get("productSkcList") or []
    sku0 = (skcs[0].get("productSkuList") or [{}])[0]
    specs = [(x.get("parentSpecName"), x.get("specName")) for x in (sku0.get("productSkuSpecList") or [])]
    ws = [((su.get("productSkuWhExtAttr") or {}).get("productSkuWeight") or {}).get("inputValue")
          for su in (skcs[0].get("productSkuList") or [])]
    ps = [(su.get("siteSupplierPrices") or [{}])[0].get("supplierPrice") for su in (skcs[0].get("productSkuList") or [])]
    a = attr_map(d)
    comp = a.get("成分")
    print("%-3s %-12s carousel=%-2d/%d sizeTpl=%s" % (store, did, car, exp_n, d.get("sizeTemplateIds")))
    print("     SKU0 specs=%s" % specs)
    print("     weights=%s prices=%s" % (ws, ps))
    print("     成分=%s 数量=%s 护理=%s 优势=%s 款式来源=%s" % (
        comp, a.get("数量"), a.get("护理说明"), a.get("产品优势"), a.get("款式来源")))
    vos = d.get("productSpecPropertyVOS") or []
    print("     specVOS=%s" % [(v.get("parentSpecName"), v.get("specName") or v.get("specValue")) for v in vos][:8])
