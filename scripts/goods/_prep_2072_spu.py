# -*- coding: utf-8 -*-
"""2072 两个货号的图片准备（3:4 / 1340x1785）。

源目录里 4 张共用图 + 1 张专属人数色卡 + 1 张网球海报。

⚠ 三张图上的功效宣称（7A ANTIBACTERIAL / COOLING VALUE ≥0.15）已由
  `_cover_2072_claims.py` 抹掉，这里取的是 `out/2072-cover/` 下的版本，
  **不要**回退到图库里带宣称的原图。

图位顺序（沿用 207310 的经验）：
  售卖品体现（人数色卡）→ 材质/版型 → 细节 → 场景（网球海报）→ 补充
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\2072")
COVER = Path(r"D:\AI-workplace\TEMU\out\2072-cover")
OUT = Path(r"D:\AI-workplace\TEMU\out\2072-spu")

#: 共用图（顺序即图位）——含「遮盖版」的用遮盖版
COMMON = [
    ("2072-5SetA", "网球海报_去标英文版_v2.jpg", "场景-cov"),      # 遮盖版
    ("2072-5SetA", "image_5(2).jpg", "版型效果"),
    ("2072-5SetA", "image_4(7)(1).jpg", "细节特写"),
    ("2072-5SetA", "0c521775-e381-4c82-9672-5c8ab1aec424.png", "真人-酒红"),
    ("2072-5SetA", "3473d64f-fb40-46d2-a612-9ad268728165.png", "真人-藕粉背面"),
]

#: 货号 → (专属色卡文件名, 遮盖版 key)
MAIN = {
    "5SetA":  ("五人短袖_白蓝互换加标识_v2.jpg", "2072-5SetA__五人短袖_白蓝互换加标识_v2.jpg"),
    "10SetA": ("十人短袖_10PCS角标_v3.jpg", "2072-10SetA__十人短袖_10PCS角标_v3.jpg"),
}


def main() -> int:
    for code, (main_name, cover_name) in MAIN.items():
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows: list[dict] = []

        # 1) 主图：遮盖版色卡
        src = COVER / cover_name
        if not src.is_file():
            raise SystemExit("缺遮盖版主图: %s（先跑 _cover_2072_claims.py）" % src)
        dst = out_dir / ("01_%s.jpg" % src.stem)
        info = fit_to_34(src, dst)
        info["slot"] = "售卖品体现"
        info["order"] = 1
        rows.append(info)

        # 2) 其余共用图
        idx = 2
        for folder, name, slot in COMMON:
            p = SRC / folder / name
            if not p.is_file():
                print("  !! 缺图 %s" % p, file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = slot
            info["order"] = idx
            rows.append(info)
            idx += 1

        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-8s %d 张 | %s" % (code, len(rows), ", ".join(r["slot"] for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
