# 套装上链接经验固化（多复色 + 双尺码表）

> 2026-11-30 实战总结。以 207310 两件套 6 复色（`BHY-207310-2HC/2BC/2BH/2B/2C/2H`）为样本，
> 一路踩坑到成功提交，草稿 `44608808594` → productId `44608808594`。

## 一、提交校验的错误链（按出现顺序）

每修一个，错误码就往后走一步。**记住这个顺序，遇到时直接跳到对应项**：

| 错误码 / 提示 | 真正原因 | 修法 |
|---|---|---|
| `Product SKU List cannot be empty` | 某个 SKC 的 `productSkuReqs` 是空的 —— 因为它的**颜色不是类目标准值**（`specId=0`），前端不生成 SKU 行 | 颜色必须用色表里的标准名，逐个核对 `specId > 0` |
| `属性[面料纹理N成分]校验错误，缺少父属性值` | 填了第 N 层的成分，但没填第 N 层纹理（或反之） | 纹理层数与件数对齐：2 件套只填 1/2 层，**3/4/5 层连成分一起不要提交** |
| `1000002 Material Image cannot be empty` | `materialImgUrl` 为空 | 填一个非空 URL（用第一张颜色图即可） |
| `2000016 服饰类目货品轮播图不合法` | 顶层 `carouselImageUrls` **没包含每个 SKC 的首图** | 顶层轮播图 = 各 SKC 的 `colorImageUrl` 依次排列 |
| `素材图 <url> 校验失败，应符合图片宽高比例为1:1，宽>=800px，高>=800px,<=2M` | ⚠️ **比例文案是误导**！真正原因是该 **fancy URL 404 失效**（2026-12-05 实测） | 把失效图**强制重新上传**生成新 URL，再原地更新草稿。平台本身支持 3:4，不用改成 1:1 |

### 图片失效专项（2026-12-05 固化）

- 报错里的「宽高比例应为 1:1」是**通用提示文案**，不是真的要求方图。
  用户实测：从文件夹重新上传 1350×1800（3:4）的图就能提交。
- 真正原因：`img.kwcdn.com/product/fancy/<uuid>.jpg` 这类 URL **404 了**。
  `material_ensure_uploaded` 按 MD5 命中素材库会**复用旧 URL**，
  一旦旧 URL 失效就一直带着坏 URL 提交。
- 修法（强制刷新 URL）：
  1. 用 `PIL` 重新编码图片（改 `quality`，比如 92→91），让 **MD5 变化**
  2. 走完整链路 `get_upload_signature → upload_store_image → material_create → material_edit`
     拿全新 fancy URL
  3. 用新 URL 原地更新草稿 `draft/save`
- 提交前体检：`python scripts/goods/check_draft_images.py <draftId>`
  逐个 HEAD 检查所有图片 URL，404 的直接列出来。

## 二、多复色的颜色名规则

**一个颜色只能一个 SKC**，且色值必须是类目标准值：

- 两个 SKC 都写「混合色」（同 specId）→ 第二个被**静默吞掉**，`draft/save` 照样返回 success
- 自定义文本（`混合色1`）能存住，但**后台填不了重量/价格/货号**，提交时该 SKC 的 SKU 为空
- 所以：**每个 SKC 必须用色表里不同的标准色**

色表里没有想要的色时（如女装没有「黑灰色」），只能换一个近似的已存在色。

## 三、双尺码表（套装的正确做法）

套装类目（如 31932）的 `classId=16`（女套装）`allowRange=false`、可选量体项为空
→ **平台不允许给套装自建尺码表**。

正确做法是建**两张私有表**再一起挂：

| 表 | 来源模板 | classId | 量体项 |
|---|---|---|---|
| `207310-上衣` | `207310-top` | 5 | 胸围全围 / 衣长 / 袖长 |
| `207310-下装` | `207310-pant` | 6 | 腰围全围 / 臀围全围 / 裤长 / 裤内长 |

```json
"sizeTemplateId": <上衣表>,
"sizeTemplateIds": [<上衣表>, <下装表>],
"showSizeTemplateIds": [<上衣表>, <下装表>]
```

## 四、createSizeSpec 的真实请求体（★ 最容易搞错）

前端「添加尺码表 → 确认」发的是：

```json
{"content":{...}, "classId":5, "name":"207310-上衣", "reusable":false, "ext":{...}}
```

**没有 `catId` 字段，但 `reusable` 必须是 `false`。**

早先把 `reusable` 写成 `cat_id is None` 是错的 —— 建出来是公共模板，草稿里挂上也不渲染，
后台一直显示「+ 添加尺码表」。已改为默认 `reusable=False`。

## 五、图片顺序

`prep_images.py` 按**文件名字典序**排，会把「01_02_口袋细节」这种细节图排到第一张。
需要按业务语义重排。用户口径：

**色卡/版式图 → 真人模特 → 平铺/背面 → 细节图（口袋、面料特写）放最后**

## 六、图片复用陷阱

207310 的源目录里，多个复色**共用同一批图**（MD5 完全相同）：

| 复色 | 专属图 | 总图数 |
|---|---|---|
| 2HC 灰色 | **1 张** | 7 |
| 2BC 咖啡色 | **1 张** | 7 |
| 2BH 深灰色 | **1 张** | 7 |
| 2B 黑色 | 7 张 | 9 |
| 2C 深棕色 | 6 张 | 10 |
| 2H 浅灰色 | 3 张 | 7 |

上传后 MD5 相同 → 指向同一个 `fancy/` URL，无法区分。所以这几个复色在页面上看起来很像。
**这是源素材问题，不是代码问题**；要区分只能补独立图。

## 七、product/add 提交

`draft/save` 只是存草稿，**提交审核走 `product/add`**（41~42 个字段，比 draft/save 多 `productDraftId`）。

提交前前端会先调一串接口，都不是必需的：
`title/check` → `language/detection` → `customization/detection` → `similar/hint/query` → `checkGuideFile` → `product/add`

⚠ **直接重放前端报文也会被拒**：实测把浏览器抓到的那份 `product/add` body 原样用接口发，
仍报 `2000016 轮播图不合法`。说明校验还依赖请求上下文（cookie/header），
**最终提交建议人工在页面点**，pipeline 负责把草稿准备到"点一下就能过"的状态。

## 八、其他坑

- **`draft/save` 对 SKC 是整体替换**：只提交 1 个会把其余全删掉，spec 里必须写全
- **extCode 重复 → 该条静默丢弃**（save 返回 success），pipeline 已加本地拦截
- **HTTP 403 `{"error_code":40001}`**：不是风控，是 CDP websocket 失效（监听进程退出后常见），
  新建 `TemuSession` 重连即可
- **成分字典自动展开**：`{"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5}` → 两条 prop，校验合计 100%
- **属性预置组按类目过滤**：`attributes_preset` 里类目没有的键/值会静默跳过并给警告，
  只有 spec 显式写的属性出错才中断

## 九、代码位置

| 内容 | 文件 |
|---|---|
| 装配 + 轮播图规则 + 属性预置过滤 | `scripts/goods/temu_publish_build.py` |
| 属性预置数据（套装/上衣） | `scripts/goods/temu_publish_presets.py` |
| 尺码表选择与创建 | `temu_publish_build.pick_size_template` / `ensure_size_template` |
| 多 SKC 合并工具 | `scripts/goods/_merge_207310.py`（可复用的模板） |
| 单测 | `tests/test_multi_color.py`、`test_multi_color_carousel.py`、`test_presets.py`、`test_size_template_reusable.py` |
| 抓包工具 | `scripts/goods/watch_net.py`（实时落盘、断线重连） |
