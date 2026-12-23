# -*- coding: utf-8 -*-
"""BHY YOGA 运动裙裤：4 个货号图片 + 独立 1:1 素材图。

4SetB / 8SetA / 8SetB / 8SetC 各目录整目录全传。
4SetB 目录里有 BAN/BD/BS-裙裤4件套主图（其他店铺主图），跳过。
主图用本款专属色卡（4PCS-裙裤-黑黑麻灰咖啡 / 8PACK-裙裤八件套等）。
新 pipeline 要求 material_image 独立 1:1（>=800x800, <=2MB）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\YOGA")
OUT = Path(r"D:\AI-workplace\TEMU\out\YOGA")

MAIN = {
    "4SetB": "4PCS-裙裤-黑黑麻灰咖啡.jpg",
    "8SetA": "8PACK-裙裤八件套.jpg",
    "8SetB": "4PCS-裙裤-黑黑麻灰咖啡.jpg",
    "8SetC": "8PACK-裙裤八件套-模特咖啡色.jpg",
}
SKIP = ("BAN-", "BD-", "BS-")


def main():
    for code, main_name in MAIN.items():
        base = SRC / ("YOGA-" + code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        ordered = [base / main_name]
        for p in sorted(base.iterdir()):
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") \
                    and p != ordered[0] and not p.name.startswith(SKIP):
                ordered.append(p)
        rows = []
        for idx, p in enumerate(ordered, 1):
            if not p.is_file():
                print("  !! 缺图", code, p.name, file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")[:50]))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        # 1:1 素材图
        src = base / main_name
        im = Image.open(src).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = OUT / (code + "_material.jpg")
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        print("%-7s %d 张 | 1:1 素材图 %d bytes" % (code, len(rows), mat.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
