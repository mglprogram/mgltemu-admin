# -*- coding: utf-8 -*-
"""KLS 1061-2W：按路径逐层下钻定位叶子类目「男士运动上衣」。"""
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession  # noqa: E402

PORT = 60849
PATH = ["运动与户外用品", "户外休闲", "徒步和户外休闲服装", "男士户外服饰",
        "打底和压缩单品", "男士运动上衣"]
S = TemuSession(PORT)


def children(pid):
    r = S.post("/anniston-agent-seller/category/children/list", {"parentCatId": pid})
    return ((r.get("result") or {}).get("categoryNodeVOS") or [])


pid = 0
for depth, want in enumerate(PATH):
    cands = [it for it in children(pid) if str(it.get("catName")) == want]
    print("第%d层 目标=%s 命中=%s" % (depth + 1, want,
          [(it.get("catId"), it.get("catName"), it.get("isLeaf")) for it in cands]))
    if not cands:
        print("  本级可选:", [it.get("catName") for it in children(pid)][:80])
        break
    it = cands[0]
    pid = it.get("catId")
