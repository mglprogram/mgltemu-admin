# -*- coding: utf-8 -*-
"""102105 九个货号（3件套 x3 + 6件套 x5... 实为 3+6=9 个）的图片准备。

用户 2026-12-05：
  · 3件套：3BGR / 3BHL / 3SetC，$30.99
  · 6件套：6SetA / 6SetB / 6SetC / 6SetD / 6SetE，$40.99

⚠ 违规词图跳过：`102105-通用_三块*.png`（含 TELALEO / UPF / wind 宣称）。
只用干净图：专属色卡 + 通用-1/2/3/5 + 专属真人图。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\102105")
OUT = Path(r"D:\AI-workplace\TEMU\out\102105-plus")

#: 货号 → 主图（专属，干净）
MAIN = {
    "3BGR":  "102105-通用_三块军绿红黑_去logo_v1.png",   # 这张实际含 UPF 文案，下面会替换
    "3BHL":  "3BHL.jpg",
    "3SetC": "3C-1.jpg",
    "6SetA": "102105-6SetA_去标.jpg",
    "6SetB": "102105-6SetB_去标.jpg",
    "6SetC": "102105-6SetC_去标.jpg",
    "6SetD": "102105-6SetC_蓝绿棕.jpg",
    "6SetE": "102105-6SetA_蓝绿棕.jpg",
}

#: 3BGR 用干净的军绿通用图做主图（避开含 UPF 的三块拼图）
MAIN["3BGR"] = "102105-通用2_军绿_v2.jpg"

#: 共用干净图（按图位）
COMMON = ["通用-1.jpg", "通用-5.jpg", "102105-通用3_去logo_v1.png"]


def main() -> int:
    for code, main_name in MAIN.items():
        base = SRC / ("102105-%s" % code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows: list[dict] = []

        src = base / main_name
        if not src.is_file():
            print("  !! 缺主图 %s/%s" % (code, main_name), file=sys.stderr)
            continue
        dst = out_dir / ("01_%s.jpg" % src.stem)
        info = fit_to_34(src, dst)
        info["slot"] = "售卖品体现"
        rows.append(info)

        idx = 2
        for name in COMMON:
            p = base / name
            if not p.is_file():
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = "共用图"
            rows.append(info)
            idx += 1
        # 有 通用-2 的补上
        p = base / "通用-2.jpg"
        if p.is_file():
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = "共用图2"
            rows.append(info)

        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-7s %d 张 | %s" % (code, len(rows), ", ".join(Path(r["out"]).name for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
