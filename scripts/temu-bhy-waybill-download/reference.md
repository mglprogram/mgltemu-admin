# 面单下载：接口记录与验证口径

## 实测时间与环境

- 2026-12-15，BHY / `TM-BHY-YJF` / storeId `27697436126374`，`agentseller-us.temu.com` 美国站；紫鸟窗口有登录态。
- 紫鸟内核 `ziniaobrowser.exe` 的 CDP 端口每次开窗可能改变。实测连接使用 `http://127.0.0.1:<port>/json/version` 的浏览器 WebSocket。不要用模型猜测端口或沿用旧端口。
- 入口页：`https://agentseller-us.temu.com/mmsos/waybill.html`。曾遇到页面卡住，刷新后解决。**用户已授权下载时自动刷新当前 BHY 面单标签页并恢复原单下载**；不自动开启/重启/关闭内核。执行规则以 `scripts/recovery_rules.md` 为准。
- `batch_print_shipping_label` 是**已下单**面单的下载/出 PDF，不是 `batch_send`。不能把“返回成功”当作新物流已下单。

## 请求与返回

### 查询

```
POST /mms/eagle/package/main_batch_query?is_back=1
{"po_sn_list":["PO-211-…"],"parent_order_sn_list":"PO-211-…","logistics_create_time":[1704067200000,4102444800000],"page_number":1,"page_size":50,"sort_type":1,"call_begin_time":1704067200,"call_end_time":4102444800}
```

响应 `success=true, error_code=0`，`result.package_info_result_list[]`：
- `orders = [o.parent_order_sn for o in package.order_send_info_list]`；是父订单 `PO-211-…`，不是子单 `211-…`。
- `package_sn` 是 `PK-…`；`tracking_number` 是物流运单号；记录 `shipping_company_name`（部分列表字段是历史值，需面单接口复核）。
- `shipping_label_status=1`、`has_sent_package=false` 为已下物流面单且未发；**真实页面**在点击打印时会对每个包裹执行时效与可打印性判断。
- 同一 PO 的子单可以同属一个包裹；反向同名/冲突不得自行命名。15 单实测 15 包裹，其中 `PO-211-13491812060790703` 是 2 件套、只有 1 个面单 `SWX914490000300814062`。

### 打印/取 PDF

```
POST /mms/eagle/package/batch_print_shipping_label?is_back=1
{"package_sn_list":["PK-…"],"batch_event_type":2,"pdf_format":true}
```

- SwiftX 返回 `shipping_label_url` 指向签名 `.pdf`，`shipping_label_info_list[0]`：`package_sn`、`tracking_number`、`ship_company_name`、`parent_order_sn_list:["PO-211-…"]`。PDF 是一页 4×6 inch 承运面单，包含运单号。
- 新版 SwiftX `new_rendering=true`，打印按钮必须打印物流面单，不能带装箱单；页面会真实跳打印/下载处理。此处直接取原始 PDF 到指定目录，不操作物理打印机。
- UPS/GOFO 实际返回签名的 `.png` 面单资源；追加 `imageMogr2=format/pdf` 后是有效 PDF（UPS 1 页，GOFO 1 页，只有运单内文可用作复核，UPS 的扫描图像需依赖接口绑定与映射）。
- 示例模板不同：旧模板 `parent_order_sn_list` 可以不回，不能把缺省字段误判矛盾；当返回 `parent_order_sn_list`、`package_sn` 或 `tracking_number` 时必须匹配。
- 签名 URL 的实例、参数、签名与值不入日志；只为该响应即时下载。文件命名由用户约定生成，**不信任打印平台随机下载名**。

### 下载弹窗与重选

- 正常 UI 选包裹 → 批量下载物流面单 → 弹窗「确认下载」→ 到 PDF。老版是二进制请求的组件，**不是 POST 请求体返回 PDF 字节**；POST 返回 JSON 指到下载资源。
- 失效期触发的业务码 `80007`（部分面单不符合打印规则）不等于操作失败可盲重试。需要回到面单页，取消旧确认层，**重新实时查询并勾选该包裹**，在平台提供的确认窗验证其包裹信息、再下载。**默认 `--reselect-expired` 自动刷新当前页并重新勾选、确认下载，用户已授权**；最多 3 轮，失败不循环。保留原 PO、包裹、运单绑定，不重下物流。
- 有平台界面提示 `目前仅支持部分承运商`，只允许在平台支持的六家/白名单实际路径中操作；不能绕过风控挑不存在通道。
- UI 确认窗的 “PDF合并下载 / PDF分开下载” 会改变包内输出，批量不能以单票文件数推断。N 票按需单票或合并后确认实际 outputs；不覆盖已有同名文件。

## 存储与校验

- 用户约定的主归档位置：`C:\Users\saing\AppData\Roaming\ziniaobrowserdatas\ziniao browser\面单`。紫鸟下载原始目录中已有文件不应误算入已保存面单；导出后的原随机文件以有效 PDF 校验为准。
- 文件名为 `po-tracking.pdf`（订单号-运单号），无空格；没有子订单前缀。同一包裹对多个目标 PO 时不可随意克隆；需明确命名。
- 回读 `%PDF-`、EOF、单页可打开、及（有文字时）运单号。UPS 扫描图不算运单文字缺失为失败；有平台的 `package_sn` + `tracking_number` + PDF 内容及实际回读并逐份归档。所有输出文件计数等于去重后的包裹数。
- 审计仅保留：订单、包裹、运单、承运商、HTTP 状态、是否下载、文件名、字节数、sha256。不写 cookies。私有状态与日志放临时目录，不入库。

## 本次真机验证摘要

- 15 个 PO 查询得到 15 个去重包裹；9 张 UPS、4 张 SwiftX、2 张 GOFO（以最后保存的映射/文档字段为准；列表的 SwiftX 有旧显示）。
- 15 份均为单页 PDF，总 1,698,202 字节；归档命名无缺漏，原始签名的 PDF/PNG URL 不入库。
- 本次没有购买/重新下物流单，没有整批发货确认、取消、换仓、改 SKU。只从已下单包裹在平台界面进行 PDF 下载和离线校验。
