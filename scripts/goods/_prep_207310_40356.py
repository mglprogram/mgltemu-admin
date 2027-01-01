# -*- coding: utf-8 -*-
r"""BHY 207310 女士家居服套装（40356）：6 复色 4件套 + 3BHC 5件套 图片准备。

主图用新图库的 `两件套_N_..._4Pack.jpg` 系列（无品牌字，写着 4-Pack）；
3BHC 主图用 `BHY-三件套-黑咖啡灰各一.jpg`。
其余图为旧 4color/3color 已验证的干净补图（同目录同名源文件）。
输出：out\207310-40356\{code}\img\NN_*.jpg  (1340x1785)
      out\207310-40356\{code}_material.jpg (1000x1000 1:1, 从各自主图中心裁)
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207310")
OUT = Path(r"D:\AI-workplace\TEMU\out\207310-40356")

# code -> (folder, main, [extras])
PLAN = {
    "2C": ("207310-2C", "两件套_4_全咖_4Pack.jpg", [
        "粉套_站姿_咖啡_v1.png", "条纹套_背面_咖啡_v1.png", "01_正面平铺.png",
        "08_背面平铺.png", "06_面料特写.png", "02_口袋细节.png", "07_楼梯街拍_原棕.png"]),
    "2H": ("207310-2H", "两件套_5_全灰_4Pack.jpg", [
        "条纹套_椅子_灰_v1.png", "62b0d085-a9e0-4034-9bfb-50755408488c.png",
        "01_正面平铺.png", "06_背面平铺.png", "02_口袋细节.png"]),
    "2B": ("207310-2B", "两件套_1_全黑_4Pack.jpg", [
        "粉套_坐姿_黑_v1.png", "粉套_背面_黑_v1.png",
        "长袖阔腿_不拖地_正面.png", "长袖阔腿_不拖地_背面.png"]),
    "2BH": ("207310-2BH", "两件套_3_黑白灰_4Pack.jpg", [
        "条纹套_椅子_灰_v1.png", "粉套_坐姿_黑_v1.png", "粉套_背面_黑_v1.png",
        "62b0d085-a9e0-4034-9bfb-50755408488c.png", "02_口袋细节.png"]),
    "2BC": ("207310-2BC", "两件套_2_黑咖_4Pack.jpg", [
        "06_面料特写.png", "粉套_坐姿_黑_v1.png", "02_口袋细节.png",
        "粉套_背面_黑_v1.png", "粉套_站姿_咖啡_v1.png", "条纹套_背面_咖啡_v1.png"]),
    "2HC": ("207310-2HC", "两件套_6_灰咖_4Pack.jpg", [
        "62b0d085-a9e0-4034-9bfb-50755408488c.png", "bc08908d-f1d0-46db-a8af-7c4baaae4868.jpg",
        "条纹套_椅子_灰_v1.png", "02_口袋细节.png", "条纹套_背面_咖啡_v1.png", "粉套_站姿_咖啡_v1.png"]),
    "3BHC": ("207310-3BHC", "BHY-三件套-黑咖啡灰各一.jpg", [
        "粉套_坐姿_黑_v1.png", "粉套_背面_黑_v1.png",
        "长袖阔腿_不拖地_正面.png", "长袖阔腿_不拖地_背面.png",
        "3d8527f1-f178-483c-8868-24a9f8831deb.jpg"]),
}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    rows_all = {}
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
        # material 1:1 from main
        src = base / main
        im = Image.open(src).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = OUT / ("%s_material.jpg" % code)
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        rows_all[code] = len(rows)
        print("%-5s %d 张  main=%s  material=%dKB" % (code, len(rows), main[:34], mat.stat().st_size // 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
