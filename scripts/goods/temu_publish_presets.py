# -*- coding: utf-8 -*-
"""按商品形态预置的商品属性组（用户口径）。

用途：`spec["attributes_preset"] = "套装"` 就能带出整套默认属性，
不用每个 spec 手抄一遍；spec 里 `attributes` 写到的键会覆盖预设。

来源：2026-11-30 用户给的套装商品属性截图（后台「商品属性」区实际填法）。
"""
from __future__ import annotations

import copy
from typing import Any

#: 套装（上装+下装）默认属性，对应用户截图
SET_ATTRS: dict[str, Any] = {
    # 成分：截图是 95% 聚酯纤维 + 5% 氨纶
    "材质": "针织样式",
    "成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "细节": "口袋",
    "图案": "纯色",
    "适用人群": "成人",
    "是否透明": "否",
    "领型": "圆领",
    "季节": "春/夏/秋",
    "护理说明": "可机洗且不可干洗",
    "风格": "学院",
    "印花类型": "无印花",
    "面料": "微弹",
    "织造方式": "针织(含钩织、毛织面料)",
    "套装组成件数": "2件套",
    "款式来源": "打版款",
    # 双层纹理 + 克重 + 成分（套装类目通常要求 1/2 两层）
    "面料纹理1": "光面",
    "面料纹理1克重（g/m²)": "180",
    "面料纹理1成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "面料纹理2": "光面",
    "面料纹理2克重（g/m²)": "180",
    "面料纹理2成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "里料纹理1": "无里料/无内衬",
    "里料纹理2": "无里料/无内衬",
    "是否有胸垫": "否",
}

#: 单选上衣（T恤/卫衣/背心）默认属性
#
# ⚠ 只放**几乎所有服装类目都有**的属性。`基布成分`、`面料克重2` 这类只在部分类目存在，
#   放进来会让其它类目直接报「类目模板里找不到属性」（实测 32249 瑜伽连帽衫就没有基布成分）。
#   需要的话在 spec 的 attributes 里单独写。
TOP_ATTRS: dict[str, Any] = {
    "材质": "针织面料",
    "成分": {"聚酯纤维(涤纶)Polyester": 100},
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "图案": "纯色",
    "是否透明": "否",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
}

PRESETS: dict[str, dict[str, Any]] = {
    "套装": SET_ATTRS,
    "set": SET_ATTRS,
    "上衣": TOP_ATTRS,
    "top": TOP_ATTRS,
}


def resolve(name: str, override: dict[str, Any] | None = None) -> dict[str, Any]:
    """取预设并把 spec 自己写的属性叠上去（spec 优先）。"""
    base = copy.deepcopy(PRESETS.get(str(name or "").strip()) or {})
    base.update(copy.deepcopy(override or {}))
    return base


def names() -> list[str]:
    return sorted(PRESETS)
