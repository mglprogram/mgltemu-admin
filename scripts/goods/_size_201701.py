# -*- coding: utf-8 -*-
"""BHY 201701-1B / 201701-2B 收腹带私有尺码表请求体（对齐 BEL 成功口径）。

工厂尺码表（201701 束腰-单腰带，用户截图，只上前 5 码）：
  尺码              S    M    L    XL   XXL
  腹围-拉链款(cm)   64   68   74   80   84
  高度(cm)          29   30   31   32   33

BEL 实测成功口径（businessId=17596005446021，DOM 验证已添加）：
  classId=80, elements=腰围全围(10005)+裤长(10008), localSizeSource=1,
  S~XXL 五码；请求体不含 catId（见 _create_size_201701.py 生成时移除）。
⚠ 公共模板挂草稿不渲染，必须建商品私有模板（reusable=False, localSizeSource=1），
   BHY 两个货号共用同一张私有表。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BEL_PAYLOAD = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_201701_bel.json")
OUT = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_201701.json")


def main() -> int:
    p = json.loads(BEL_PAYLOAD.read_text(encoding="utf-8"))
    p.pop("catId", None)
    p["name"] = "201701"
    OUT.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", OUT, "classId=", p["classId"],
          "elements=", [e["name"] for e in p["content"]["meta"]["elements"]],
          "localSizeSource=", p["content"]["localSizeSource"])
    for r in p["content"]["records"]:
        print("  ", r["values"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
