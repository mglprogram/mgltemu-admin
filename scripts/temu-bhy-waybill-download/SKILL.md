---
name: temu-bhy-waybill-download
description: BHY（TM-BHY-YJF）已下单的物流面单批量下载并按「订单号-运单号.pdf」归档。用于给一批 PO-211 订单导出面单、补下 SwiftX/GOFO/UPS 面单、把随机文件名改成订单号-运单号。默认只预览；确认后才下载；卡住或 80007 时自动刷新、重新勾选同单重试；不买面单、不确认发货。
---

# TEMU BHY 物流面单下载

目录：`C:\Users\saing\.agents\skills\temu-bhy-waybill-download`，入口 `scripts/run_pipeline.py`（一条命令；原下载能力在 `scripts/bhy_waybill.py`）；记录与恢复分别见[接口与实测字段](reference.md)、[自动刷新恢复规则](scripts/recovery_rules.md)。
仅处理 **BHY / TM-BHY-YJF / storeId `27697436126374`** 的**美国站已下物流面单**。界面偶有旧承运商字段，以面单接口返回和实际 PDF 为准。

## 一条命令（pipeline）

```powershell
python scripts/run_pipeline.py --orders .\po.txt --output "<归档目录>" --state .\pipeline_state.json            # 默认预览（env→plan→download→verify，不下载）
python scripts/run_pipeline.py --output "<归档目录>" --state .\pipeline_state.json --apply --resume        # 确认后真正下载并归档
python scripts/run_pipeline.py --stage plan --state .\pipeline_state.json                                   # 只跑某阶段
python scripts/run_pipeline.py --from download --to verify --state .\pipeline_state.json --apply           # 从某阶段续跑
```

默认 dry-run，只有 `--apply` 会下载。阶段：env（店铺与登录态）→ plan（查订单/包裹）→ download（下载+自动刷新重试+归档）→ verify（PDF 回读）。状态存 `--state`。

## 工作步骤

1. **确认下载目标**：用户指定店铺、订单清单、归档目录，或沿用默认目录。按 `店铺列表 → 现探 CDP 端口 → 登录态 → 列表查询` 的顺序。不要沿用上次端口，不自动重启或切换店铺。
2. **自动预览**（不生成面单；列表查询可能失败时报告，不猜包裹对应关系）：
   ```powershell
   python scripts/bhy_waybill.py --orders .\po.txt --plan-out .\plan.json
   ```
   或 `--orders-inline "PO-211-… PO-211-…"`。`po.txt` 每行一个完整订单号。
3. **核对并确认**：仅在用户要求执行这次下载时加 `--confirm`，目标路径用 `--output`。已核对过预览可 `--saved .\plan.json --confirm --port <实时探测端口>`。
   ```powershell
   python scripts/bhy_waybill.py --orders .\po.txt --output "C:\Users\saing\AppData\Roaming\ziniaobrowserdatas\ziniao browser\面单" --confirm
   ```
   多子订单同一包裹只下一张，默认归给唯一的目标 PO；一个包裹关联多个目标 PO、重复 PO 或映射冲突时停下，不能凭猜测命名。`--resume` 跳过已有有效文件；默认不覆盖。
4. **失败自动恢复（download 阶段）**：用户已授权卡住/超时/HTTP 500 或 `80007` 时，**自动刷新当前 BHY 面单页，重新勾选原包裹并重试下载**，最多 3 轮恢复；仍失败就停止并报告。响应必须绑定原包裹号、运单号、PDF；不另买面单、不换单、不重下物流、不确认发货。详见[恢复规则](scripts/recovery_rules.md)。
5. **回读验收**：逐份检查命名 `订单号-运单号.pdf`、单页、真实 PDF 和内容，核对订单、包裹、运单号。对已归档的 15 份可只看文件不改名；其他“已打印”仅表示看过页，不等于本地已保存。

## 已测接口（从当前 BHY 登录页调用）

- `POST /mms/eagle/package/main_batch_query` → `result.package_info_result_list[]`：`package_sn`、`tracking_number`、`shipping_company_name`、`shipping_label_status`、`order_send_info_list[].parent_order_sn`。
- `POST /mms/eagle/package/batch_print_shipping_label?is_back=1`，**已下单面单**取 PDF：`{"package_sn_list":[PK],"batch_event_type":2,"pdf_format":true}`。
  - 新模板给 `shipping_label_url`（`.pdf`），老模板给带签名的 `.png`，URL 的 `imageMogr2=format/pdf` 取 PDF。**没有面单地址时以 `merged_shipping_label_url` 作为单包裹回退，不拆包或猜。**
  - 成功返回 `result.shipping_label_info_list[]`，包括包裹/运单/承运商/面单 URL；老模板响应不一定包含 `parent_order_sn_list`。
  - 只取已下物流面单：**UPS、GOFO、SwiftX PDF**；不从 URL 随机串拼文件名。用户格式规范是 `订单号-运单号.pdf`，非平台自动命名。
- 旧的 **UPS `下载物流面单 → 确认下载`** 可由页面返回 `shipping_label_info_list`/`merged_shipping_label_url`；`{"package_sn_list":[PK],"download":true,"merge_files":true,"batch_event_type":1}` 是面板下载动作。直接调用可能 `80007`，需重新勾选，不把直接接口试错当作完成。
- 选面单期、承运商、重量后，批量打印弹窗实际调用 `batch_event_type:2, pdf_format:true`；PDF 下载或打印预览与“已去买面单”是两件事。

## 安全与归属

- 登录在**现有紫鸟 BHY 页**复用，不改全局代理、不关闭用户页面、不在别的店铺调用。每次取实时端口，只在页面未响应时按用户允许的刷新建议处理；下载恢复按用户授权可自动刷新原 BHY 面单标签页，不换 URL 参数、不切店、不重启紫鸟窗口或改订单。探接口时可开被动监听，下载流程不依赖监听。
- 禁走：`batch_send`、购买/换物流/重新获取运单、`batch_confirm_send_package`、预约取件/提货单、人工确认发货；也不操纵系统打印机。
- 凭证只在当前内存，绝不写 cookie、mallid、x-phan-data 或签名 URL 到日志/提交。读响应前先核对身份，下载文件只从上一响应拿到的签名面单地址访问。
- PDF 的图片型 UPS 面单不能靠文本搜索，只校验承运商响应、包/运单映射、文件签名、可打开及单页；SwiftX/GOFO 用内嵌运输文字复核。最终检查文件名、页数、数量；其他页面不要盲套。
- 改代码或规则需按工作区约定自动提交（只提交本次相关文件，日志与 PDF 不入库）；打包完成后运行本目录 `tests/test_waybill.py` 与记忆自检。
