# -*- coding: utf-8 -*-
"""回读验证 201701 三店 6 个草稿：轮播图数量 / 主图 / 实际像素 / 尺码表。"""
import asyncio
import io
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from PIL import Image  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

DRAFTS = [
    ("BHY", 61777, 55753681687, 8),
    ("BHY", 61777, 52901130707, 7),
    ("BEL", 64155, 51502639745, 8),
    ("BEL", 64155, 59655181109, 7),
    ("KLS", 61193, 41805302667, 8),
    ("KLS", 61193, 52683139649, 7),
]


def size_of(url: str, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            data = urllib.request.urlopen(req, timeout=timeout).read()
            im = Image.open(io.BytesIO(data))
            return im.size, len(data)
        except Exception as e:
            err = e
            asyncio.run(asyncio.sleep(1)) if False else None
    return ("ERR:%s" % str(err)[:60], 0)


def main() -> int:
    for store, port, did, exp_n in DRAFTS:
        s = TemuSession(port)
        d = s.draft_query(did)
        car = d.get("carouselImageUrls") or []
        mat = d.get("materialImgUrl") or ""
        skcs = d.get("productSkcList") or []
        nsku = sum(len(k.get("productSkuList") or []) for k in skcs)
        sizes = []
        for u in car:
            sz, n = size_of(u)
            sizes.append((sz, n))
        ok = len(car) == exp_n and all(x[0] == (1000, 1000) for x in sizes)
        print("%-3s %s | 轮播=%d/%d 主图=%s SKU=%d | %s"
              % (store, did, len(car), exp_n, mat[-44:], nsku, "OK" if ok else "BAD"))
        for i, (sz, n) in enumerate(sizes):
            print("      [%d] %-12s %s %.0fKB" % (i, sz, (car[i] or "")[-40:], n / 1024))
        print("      materialImgUrl=%s" % mat)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
