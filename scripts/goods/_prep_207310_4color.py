# -*- coding: utf-8 -*-
"""207310 四复色（2B/2BH/2C/2H）图片准备。

主图用**抹掉品牌词**的版本（out/207310-cover/），其余用原图。
图位顺序沿用：售卖品体现 → 材质/版型 → 详情 → 场景 → 补充。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207310")
COVER = Path(r"D:\AI-workplace\TEMU\out\207310-cover")
OUT = Path(r"D:\AI-workplace\TEMU\out\207310-4color")

#: 复色 → (抹品牌词后的主图名, [(源文件名, 图位)])
PLAN = {
    "2B": (
        "207310-2B__两件套_全黑_色卡v6.jpg",
        [("粉套_坐姿_黑_v1.png", "版型效果"),
         ("粉套_背面_黑_v1.png", "背面"),
         ("长袖阔腿_不拖地_正面.png", "正面平铺"),
         ("长袖阔腿_不拖地_背面.png", "背面平铺")],
    ),
    "2BH": (
        "207310-2BH__两件套_黑白灰_版式_v2.jpg",
        [("条纹套_椅子_灰_v1.png", "版型效果"),
         ("粉套_坐姿_黑_v1.png", "细节-黑"),
         ("粉套_背面_黑_v1.png", "背面-黑"),
         ("62b0d085-a9e0-4034-9bfb-50755408488c.png", "材质效果"),
         ("02_口袋细节.png", "细节特写")],
    ),
    "2C": (
        "207310-2C__两件套_全咖_版式_v8.jpg",
        [("粉套_站姿_咖啡_v1.png", "真人-咖"),
         ("条纹套_背面_咖啡_v1.png", "背面-咖"),
         ("01_正面平铺.png", "正面平铺"),
         ("08_背面平铺.png", "背面平铺"),
         ("06_面料特写.png", "材质效果"),
         ("02_口袋细节.png", "细节特写"),
         ("07_楼梯街拍_原棕.png", "场景")],
    ),
    "2H": (
        "207310-2H__两件套_全灰_版式_v7.jpg",
        [("条纹套_椅子_灰_v1.png", "版型效果"),
         ("62b0d085-a9e0-4034-9bfb-50755408488c.png", "材质效果"),
         ("01_正面平铺.png", "正面平铺"),
         ("06_背面平铺.png", "背面平铺"),
         ("02_口袋细节.png", "细节特写")],
    ),
}


def main() -> int:
    for code, (cover_name, items) in PLAN.items():
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows: list[dict] = []

        src = COVER / cover_name
        if not src.is_file():
            raise SystemExit("缺抹词版主图: %s（先跑 _cover_207310_brand.py）" % src)
        dst = out_dir / ("01_%s.jpg" % src.stem)
        info = fit_to_34(src, dst)
        info["slot"] = "售卖品体现"
        rows.append(info)

        base = SRC / ("207310-%s" % code)
        idx = 2
        for name, slot in items:
            p = base / name
            if not p.is_file():
                print("  !! 缺图 %s/%s" % (code, name), file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = slot
            rows.append(info)
            idx += 1

        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-5s %d 张 | %s" % (code, len(rows), ", ".join(r["slot"] for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
