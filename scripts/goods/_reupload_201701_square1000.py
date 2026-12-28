# -*- coding: utf-8 -*-
"""201701 三店 6 个草稿：轮播图重新上传，换成图库里新的 1:1 1000x1000 图。

用户 2026-12-28：平台要求轮播图「宽高比例要为 1:1 且宽高均大于 800px」⇒ 1000x1000；
并要求把三店 6 个 201701 草稿的旧 3:4 轮播图重新上传替换。

- 1B 用图库 201701-1B 全部 8 张（主图 a7469d0474087785e9cc9c380bd5c7d4.jpg 单件）
- 2B 用图库 201701-2B 全部 7 张（主图 5-2PCS束腰.jpg 两件套）
- material_image = 同货号主图（1000x1000，1:1）
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"D:\AI-workplace\TEMU")
LIB = Path(r"D:\together\货号\运动户外\运动户外\图库\201701")

ONE_B = [
    "a7469d0474087785e9cc9c380bd5c7d4.jpg",  # 主图：单件收腹带
    "2-SHAPE-WAIST.jpg",
    "3-SWEAT.jpg",
    "1-BEFORE-AFTER.jpg",
    "4-细节图.jpg",
    "6-模特束腰.jpg",
    "束腰模特图 HOPLYNN logo.jpg",
    "束腰尺码表 201701 五尺码.jpg",
]
TWO_B = [
    "5-2PCS束腰.jpg",                        # 主图：2 件套
    "2-SHAPE-WAIST.jpg",
    "3-SWEAT.jpg",
    "1-BEFORE-AFTER.jpg",
    "4-细节图.jpg",
    "6-模特束腰.jpg",
    "0-尺码表.jpg",
]

SPECS = {
    r"out\bhy-201701-1b\spec_BHY-201701-1B.json": ("1B", "201701-1B", ONE_B),
    r"out\bhy-201701-2b\spec_BHY-201701-2B.json": ("2B", "201701-2B", TWO_B),
    r"out\bel-201701-1b\spec_BEL-201701-1B.json": ("1B", "201701-1B", ONE_B),
    r"out\bel-201701-2b\spec_BEL-201701-2B.json": ("2B", "201701-2B", TWO_B),
    r"out\201701-kls\spec_BK-201701-1B.json": ("1B", "201701-1B", ONE_B),
    r"out\201701-kls\spec_BK-201701-2B.json": ("2B", "201701-2B", TWO_B),
}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    for rel, (code, sub, names) in SPECS.items():
        p = ROOT / rel
        if not p.is_file():
            print("!! 缺 spec:", p)
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        base = LIB / sub
        paths = []
        for n in names:
            q = base / n
            if not q.is_file():
                raise SystemExit("缺图: %s" % q)
            paths.append(str(q).replace("\\", "/"))
        d["images"] = paths
        d["material_image"] = paths[0]
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%-52s %s -> %d 张 1000x1000 图" % (rel, d.get("ext_code"), len(paths)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
