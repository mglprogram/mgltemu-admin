# -*- coding: utf-8 -*-
r"""KLS 207310 六件套剩余 3 色（3B 三黑 / 3C 三咖啡 / 3H 三灰）图片准备。"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207310")
OUT = Path(r"D:\AI-workplace\TEMU\out\207310-40356")

PLAN = {
    "3B": ("207310-3B", "BHY-三件套-三黑.jpg", [
        "粉套_坐姿_黑_v1.png", "粉套_背面_黑_v1.png", "长袖阔腿_不拖地_正面.png",
        "长袖阔腿_不拖地_背面.png", "3d8527f1-f178-483c-8868-24a9f8831deb.jpg"]),
    "3C": ("207310-3C", "BHY-三件套-三咖啡.jpg", [
        "粉套_站姿_咖啡_v1.jpg", "条纹套_背面_咖啡_v1.jpg", "06_面料特写.png",
        "07_楼梯街拍_原棕.png", "02_口袋细节.png"]),
    "3H": ("207310-3H", "三灰常规上衣.jpg", [
        "条纹套_椅子_灰_v1.png", "62b0d085-a9e0-4034-9bfb-50755408488c.png",
        "bc08908d-f1d0-46db-a8af-7c4baaae4868.jpg", "01_正面平铺.png",
        "06_背面平铺.png", "02_口袋细节.png"]),
}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for code, (folder, main, extras) in PLAN.items():
        base = SRC / folder
        img_dir = OUT / code / "img"
        img_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for idx, name in enumerate([main] + extras, 1):
            p = base / name
            if not p.is_file():
                print("  !! 缺图 %s/%s" % (code, name), file=sys.stderr)
                continue
            dst = img_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")[:50]))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (img_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        src = base / main
        im = Image.open(src).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = OUT / ("%s_material.jpg" % code)
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        print("%-4s %d 张 main=%s" % (code, len(rows), main))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
