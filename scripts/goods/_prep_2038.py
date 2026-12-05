# -*- coding: utf-8 -*-
"""2038 孕妇瑜伽长裤 8 件套图片准备（3:4 / 1340x1785）。

图位顺序：售卖品体现（8PCS 色卡）→ 真人正面 → 真人背面 → 卖点 → 多角度 → 场景
用户 2026-12-05：主图保留原样（不抹 WARM PLUS 图标）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\2038\2038-8SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\2038-8SetA\img")

#: (源文件名, 图位) —— 按内容排，不按字典序
ORDER = [
    ("2038-左粉模特_右8件套_两灰改黑.jpg", "售卖品体现"),
    ("GB0A8713 拷贝.jpg", "真人正面"),
    ("GB0A8719 拷贝.jpg", "真人背面"),
    ("image_2(1)(1).jpg", "卖点-upside支持"),
    ("image_3(2).jpg", "卖点-4way弹力"),
    ("image_5(2).jpg", "多角度展示"),
    ("image_6(1)(2).jpg", "场景"),
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, (name, slot) in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            print("  !! 缺图 %s" % name, file=sys.stderr)
            continue
        dst = OUT / ("%02d_%s.jpg" % (idx, p.stem))
        info = fit_to_34(p, dst)
        info["slot"] = slot
        rows.append(info)
    (OUT / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张 | %s" % (len(rows), ", ".join(r["slot"] for r in rows)))
    for r in rows:
        print("  ", Path(r["out"]).name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
