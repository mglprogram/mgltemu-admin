# -*- coding: utf-8 -*-
"""KLS 102105 三个新链接（6SetB / 6SetF / 6SetG）图片准备。

每个链接一个 SKC，图片用各自目录里的干净图。
⚠ 跳过含 TELALEO/UPF/SPF/wind 宣称的「三块」拼图。
⚠ 6SetG 用上次已 prep 好的图（out/102105-kls/6SetG/img），这里不重复处理。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\102105")
OUT = Path(r"D:\AI-workplace\TEMU\out\102105-kls-singles")

PLAN = {
    "6SetB": (
        "102105-6SetB_去标.jpg",
        [
            "102105-通用3_去logo_v1.png",
            "102105-通用2_军绿_v2.jpg",
            "通用-1.jpg",
            "通用-5.jpg",
        ],
    ),
    "6SetF": (
        "102105-6SetA_蓝绿棕.jpg",
        [
            "102105-通用3_去logo_v1.png",
            "102105-通用2_军绿_v2.jpg",
            "102105-通用2_绿_v1.jpg",
            "通用-1.jpg",
            "通用-5.jpg",
        ],
    ),
}


def main() -> int:
    for code, (main_name, rest) in PLAN.items():
        base = SRC / ("102105-%s" % code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for idx, name in enumerate([main_name] + rest, 1):
            p = base / name
            if not p.is_file():
                print("  !! 缺图 %s/%s" % (code, name), file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-7s %d 张 | %s" % (code, len(rows), ", ".join(Path(r["out"]).name for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
