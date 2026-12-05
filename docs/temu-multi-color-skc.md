# 多复色（多组 SKC + 多组图）

> ⚠️ **2026-12-05 重大修正**：早期「混合色1/2/3」自定义色做法已废弃。
> 自定义色 `specId=0` 会让后台**不生成 SKU 行**，提交时报
> `Product SKU List cannot be empty`，草稿里也无法填写重量/价格/货号。
> 三次踩坑：202301、207310、102105（大码卫衣）。

## 一、TEMU 的硬规则

| 规则 | 说明 |
|---|---|
| **一个颜色只能一个 SKC** | 两组都写「黑色」→ 第二个被**静默吞掉**，`draft/save` 仍返回 success |
| **颜色必须用类目标准色值** | 色表里没有的值 → `specId=0` → 后台**不生成 SKU 行** → 提交报 `Product SKU List cannot be empty` |
| **不同 SKC 必须用不同标准色** | 既要满足"一色一 SKC"，又不能用自定义色 ⇒ 只能借不同的标准色名 |
| **extCode 必须唯一** | SKC 和每个 SKU 的 `extCode` 都不能撞，撞了会被静默丢弃 |

## 二、`Product SKU List cannot be empty` 错误链

```
自定义色 specId=0
  → productSpecPropertyReqs 里没有该颜色（custom 色不进）
  → 前端无法生成 SKU 行
  → 后台提交校验：Product SKU List cannot be empty
  → 草稿中该 SKC 没有重量/价格/货号填写行
```

**修法**：给每个 SKC 分配**不同的类目标准色值**。

## 三、spec 写法（现在的正确写法）

```json
{
  "cat_id": 40258,
  "title_en": "3 Pack Plus Size Mens Hoodies ...",
  "skcs": [
    {"ext_code": "BHY-102105-3BGR",  "color": "军绿色", "images": [...], "sizes": {...}},
    {"ext_code": "BHY-102105-3BHL",  "color": "藏青色", "images": [...], "sizes": {...}},
    {"ext_code": "BHY-102105-3SetC", "color": "浅绿色", "images": [...], "sizes": {...}}
  ]
}
```

每个 SKC 的 `sizes` 里各码 `ext_code` 也要带自己的后缀。

## 四、pipeline 本地拦截（2026-12-05 固化）

`build_draft_save_payload` 现在在 plan 阶段就报错：

1. **自定义色**：颜色不在类目色表里 → 
   `SKC xxx 的颜色 'xxx' 不是类目标准色值（specId=0）——后台不会生成 SKU 行…`
2. **重复色**：多个 SKC 用了同一颜色 → 
   `多个 SKC 用了同一个颜色 'xxx' ——第二个会被静默吞掉…`

所以第一次跑 `--stage plan` 就能发现，不用等到后台提交失败。

## 五、原地更新清不掉旧 SKC

⚠️ 另一个坑：`draft/save` 对 SKC **不是整体替换** —— 
已经存在的自定义色 SKC（specId=0）**不会被新 payload 替换掉**，
会和新 SKC 并存。实测：3 个 SKC 原地更新后变成 4 个（多一条旧的自定义色），
回读 `ok=False`（`skc=(3,4)`）。

所以：
- 一旦草稿里有自定义色残留，**只能重建草稿**（`--new-draft`）
- 旧草稿手动删除，避免误提交

## 六、单色混装款

如果图上就是多色混装、但只有一组图，用色表里的「混合色」标准值即可
（如 31910/32145/31932/40258 都有 `vid=26419, specId=21263`）。
只有"一个 SPU 挂多组复色图"时才需要给每个 SKC 分配不同标准色。

## 七、颜色名与实物不符

借标准色名表达混色套装时，后台颜色显示与实物可能不完全对应：
例如 3BGR 实际是军绿+红+黑三色，后台只显示「军绿色」。
这是 TEMU「一个颜色只能一个 SKC」的限制，靠图片和货号区分实际配色。
