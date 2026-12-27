# 银豹写入命令（本地开发版）

**线上抽测仅使用临时业务记录。** 已核验普通商品直接建档和模板建档、资料修改、副条码增删、单目标店复制、批量停用、规格组建档及追加、整组及缺失规格复制、分类新增改名删除、普通供应商建档及资料编辑和启停。批量停用另以正库存普通商品和完整规格组混合实测，确认各 SKU 的库存不因停用而改变。测试范围限无单位换算及普通购销。商品和供应商的清理使用后台原生操作，未开放通用删除命令。会员充值暂缓。本文示例均为合成数据。

## 预览、提交与核对

`ops plan --demo` 和 `ops apply --demo` 只使用内存中的模拟后台。每次运行重建固定数据，后续步骤预置示例前置单据。请勿将示例任务用于真实门店。

```bash
job=$(mktemp)
cat > "$job" <<'JSON'
{"action":"stocktake.apply","key":"demo-count-01","store":"CW","reason":"synthetic count","method":"delta","lines":[{"id":"201","uid":"9007199254749009","barcode":"000101","expected":10,"book":8,"counted":7}]}
JSON
./p9-pospal ops plan --demo --profile CW --store CW --job "$job"
# 将预览返回的 result.planId 传入下方变量
./p9-pospal ops apply --demo --profile CW --store CW --job "$job" --plan-id "$PLAN_ID"
```

合成示例在盘点时账面有 8 件，实盘 7 件，差额为 -1。提交前库存是 10 件，按差额调整后为 9 件。选择 `replace` 则变为 7 件，期间的库存变化会被覆盖。

真实预览用 `ops plan --web`，需要相应读取授权和仓库外、本人所有的 0600 JSON 文件。核对每个门店、SKU、数量、价格和单据。只有获得该次具体写入授权后，才可使用 `ops apply --submit`，传入相同 profile、门店、文件和 `--plan-id`。摘要绑定登录身份、门店映射、任务、预览及读取的商品快照。提交时重新预览。摘要不授予权限，合成摘要不能用于线上。

每次操作使用独立 `key`，限 8 至 64 位 ASCII 字母、数字、下划线或连字符。每张单据、每个阶段独立调用。所有 ID、UID、条码及金额使用字符串。每家目标门店都要明确传入 `--store`，任务内使用 CW、RR、London。单店商品、分类、供应商、库存和采购使用获准的该店 profile。统一调价和跨店调货使用 London 登录，逐店校验可见性。London 为调价开单方时无需将 London 加入目标。商品和规格复制必须同时指定 London 来源和一家目标门店。未接入独立 HQ 登录。

## 操作格式

下列各行分别是一个独立 JSON 文件的内容。可直接在演示模式替换上方任务。调价时间须改为未来的伦敦本地时间。

### 银豹原生盘点单

先在银豹完成盘点采集和汇总。使用已获授权的目标门店 profile，以盘点计划创建日期和计划单号定位唯一计划。用 `ops plan` 读取如下合成任务，核对返回的计划 UID、全部商品、实盘数量、盈亏和审核方式。

```json
{"action":"stocktake.inspect","store":"CW","createdDate":"2026-12-26","schemeNumber":"DEMO-01"}
```

以下合成任务用 `ops plan` 预览，再用同一任务和摘要执行 `ops apply`。

```json
{"action":"stocktake.finish","key":"demo-finish-01","store":"CW","createdDate":"2026-12-26","schemeNumber":"DEMO-01","schemeUid":"9007199254749101","workflow":"audit"}
```

`audit` 要求门店启用审核，生成原生盘点历史单后仍需审核。`direct` 仅适用于无需审核的门店，提交可能立即校正实际库存。两种模式不得自动切换。此动作从已汇总的计划生成单据，不代建计划或填报实盘数。仅支持库存可见、无未盘项的普通商品，最多 10000 行。批次商品、重复 SKU、原库存冲突或明细变化均停止，不强制覆盖。

网页依据为盘点计划 V2 的计划列表、GetStocktakingSchemeDrawerData 和 GetStocktakingCompletionConfirm。仅调用一次 FinishStocktaking。回查须确认同一计划从已汇总变为盘点完成，核对全量明细并取得 `stockTakingId`、`orderNo` 和页面可用的审核状态。单据生成不代表审核通过。若结果不明，用原 `stocktake.inspect` 任务回查，禁止再次提交。演示进程互相独立，建单后的回查在同一次调用内完成。

**同一次盘点只走一种流程。** 已使用原生盘点单时，不要再运行下方本地校正，否则可能重复调整库存。

### 商品、库存及本地盘点校正

```json
{"action":"product.barcode","key":"demo-barcode","store":"CW","reason":"synthetic correction","lines":[{"id":"201","uid":"9007199254749009","barcode":"000101","newBarcode":"0000109"}]}
{"action":"stock.set","key":"demo-set","store":"CW","reason":"synthetic correction","lines":[{"id":"201","uid":"9007199254749009","barcode":"000101","expected":10,"quantity":0}]}
```

主条码仍限单个普通商品。库存更正使用 `stock.set`，本地盘点使用 `stocktake.apply` 并显式选择 `delta` 或 `replace`。两者均可在同一家店一次列出 1 至 100 个 SKU，支持普通商品、停用商品、独立记库存的多规格和有关联拆分规则的整盒与散包。每行必须提供本店的记录 ID、SKU UID、主条码和预期当前库存。允许纠正负库存，目标为非负整数基础单位。停用状态保持不变。

以下合成示例将一盒拆为八包，合计仍为 38 包。CLI 只调整明确列出的数量，不推算另一端或自动执行拆包。

```json
{"action":"stock.set","key":"demo-pair","store":"CW","reason":"synthetic recount","lines":[{"id":"701","uid":"801","barcode":"000701","expected":4,"quantity":3},{"id":"702","uid":"802","barcode":"000702","expected":6,"quantity":14}]}
```

所有行先校验，再按商品组重读。同组有变动的规格按原顺序一次提交，保留默认规格和拆分关系。不同组分别提交，不能跨组回滚。保存后逐条核对商品字段、分组、拆分规则及新增的 `editStock` 流水和最终数量。若流水滞后或不匹配，先读原日志和 `stock-history`，不要再次提交。共享库存、虚拟库存、不计库存、批次、序列号、组合、颜色尺码矩阵和多单位换算均未开放直接覆盖。

**这是 CLI 本地盘点记录和商品库存校正，不会生成银豹原生盘点单、发起审核或批量回滚。** 商品保存使用完整表单，最后一次读取与提交之间仍有并发窗口。建议暂停相关 SKU 的其他操作。

### 总部调价和会员价

```json
{"action":"price.create","key":"demo-schedule","stores":["CW","RR"],"executeAt":"2030-06-20 17:00","lines":[{"barcode":"000101","old":"20","price":"22","tiers":{"9007199254749011":"21"}}]}
```

传入 `--store CW --store RR`。London 创建原生定时调价单。只调会员价时保持 `price` 与 `old` 相同。仅接受已有可售等级 UID，保留未指定等级，不处理个人专属价。跨店 SKU 和提交价格行必须一致。核对服务器时钟，拒绝夏令时跳变或歧义时间。返回 `scheduled` 仅代表已查到待执行单。后续将 action 改为 `price.inspect`，将 key 改名为 `operationKey`，加上返回的 `ruleId`，使用原 profile 执行只读预览。执行后检查 `livePricesVerified`。独立演示进程不保留上一张调价单。

### 采购

```json
{"action":"purchase.create","key":"demo-order","store":"CW","supplierUid":"701","reference":"ORDER-123","basis":"GBP-net","lines":[{"barcode":"000101","quantity":6,"gift":1,"cost":"10.00"}]}
{"action":"purchase.confirm","key":"demo-approve","store":"CW","supplierUid":"701","purchaseId":"301","number":"CG01"}
{"action":"purchase.receive","key":"demo-receive","store":"CW","supplierUid":"701","purchaseId":"301","number":"CG01","reference":"DELIVERY-1","lines":[{"barcode":"000101","quantity":2,"gift":1,"cost":"10.00","receivedPaid":0,"receivedGift":0}]}
```

按本店采购单号和 ID 匹配。建单明确英镑净价，已自动审核时无须重复审核。接收支持部分或全部入库，分别核对已收正品及赠品、未收数量、成本、关联货流与库存变化。仅支持直接确认入库的流程。只读核对用第二行去掉 key 并改为 `purchase.inspect`。

### 跨店调货

```json
{"action":"transfer.create","key":"demo-transfer","source":"CW","destination":"RR","reference":"MOVE-123","valuation":"last","lines":[{"barcode":"000101","quantity":2}]}
{"action":"transfer.dispatch","key":"demo-dispatch","source":"CW","destination":"RR","outId":"101","outUid":"902","number":"FLOW-101","lines":[{"barcode":"000101","quantity":2,"cost":"10.00"}]}
{"action":"transfer.receive","key":"demo-arrive","source":"CW","destination":"RR","outId":"101","outUid":"902","inId":"102","number":"FLOW-101","lines":[{"barcode":"000101","quantity":2,"cost":"10.00"}]}
```

用 London 登录，显式传入两家店。仅支持独立记库存、无拆分与多单位换算的普通 SKU。两店按主条码、SKU UID、名称和基础单位核对，门店记录 ID 和单位 UID 可以不同。每行可分别提供 `sourceRef`、`destinationRef`，各含本店的字符串 `id` 和 `uid`。

预览中的 `total` 为每行数量乘以单价、各自四舍五入至分后相加的金额。审批摘要包含该合计、逐行成本和估值方法。停用商品的调货和库存校正都按商品资料列表复核余额，不能用详情中被隐藏的零覆盖实际库存。调货回查若发现启用状态变化，停止并按原单核对。

`transfer.create` 按 `valuation` 读取原生调货选品器的 `orderPrice`。`last`（5）核对上次进货价，`average`（2）核对平均进货价。缺价、无权限或单价不符即停止。允许明确的零成本，绝不回退到售价。每行可省略 `cost`，提供时视为预期值。预览和摘要包含成本、行金额、两店库存及目的店状态。提交前再次核价，变化后须重新预览审批。后续阶段按原单成本核对。

来源商品必须启用。按[银豹调货设置](https://blog.pospal.cn/kb/8286)，收货店可能允许接收停用商品。对于已存在的停用 SKU，每一阶段都必须从精确的来源店、目的店和 SKU 取得可勾选行。无法选择时返回 `DESTINATION_PRODUCT_DISABLED`。不得推断总部开关的默认值、自动启用商品或代建缺失 SKU。核对返回的 `stock` 和 `destinationEnabled`。原生选品被拒时返回 `TRANSFER_QUOTE_REJECTED`。提交被拒时返回 `TRANSFER_CREATE_REJECTED`、`TRANSFER_DISPATCH_REJECTED` 或 `TRANSFER_RECEIVE_REJECTED`。停止并核对原单，不自动重试。

只支持分步确认出入库。建单核对两店库存不变，发货核对来源店扣减和关联入库单，收货核对目的店增加及两侧流水。发货和收货预览还要核对对应待办单据的原生确认按钮。按钮可见不代表线上写入授权。

只读核对用 `transfer.inspect`，保留 `source`、`destination`、`outId` 和 `lines`。按已确认阶段核对单据和库存流水，返回 `ledgersVerified` 及当前两店库存。默认回查 30 天，可传 `days`（1 至 180）。当前库存另受销售等变动影响。若流水缺失或延迟，先复核原单，不要另开新单。

### 商品、规格、分类和供应商

以下均为合成示例。单店示例用 `--profile CW --store CW`；两个 copy 示例用 `--profile London --store London --store CW`。每行独立保存成一份任务，先用 `ops plan --demo`，再传入相同的任务和预览摘要运行 `ops apply --demo`。演示分步预置所需记录，独立进程之间不保留数据。线上必须先取得对应操作授权，先预览，提交后按返回的真实标识核验。不要使用演示 ID。

#### 商品档案

```json
{"action":"product.create","key":"demo-no-template","store":"CW","isCustomerDiscount":0,"product":{"name":"New item","barcode":"000009","categoryUid":"702","supplierUid":"701","sellPrice":"10","sellPrice2":"10","customerPrice":"10","buyPrice":"6"}}
{"action":"product.create","key":"demo-new-item","store":"CW","template":{"barcode":"000101","id":"201","uid":"9007199254749009"},"product":{"barcode":"000205","name":"Example pack","buyPrice":"4.20","sellPrice":"6","customerPrice":"6","sellPrice2":"6","aliases":["000206"],"categoryUid":"702","supplierUid":"701"}}
{"action":"product.update","key":"demo-edit-item","store":"CW","target":{"barcode":"000101","id":"201","uid":"9007199254749009"},"set":{"name":"Revised pack","buyPrice":"9.50","description":"Synthetic edit","addAliases":["000109"],"categoryUid":"703","supplierUid":"701"}}
{"action":"product.copy","key":"demo-copy-item","store":"CW","source":{"barcode":"000303","id":"101","uid":"9303"}}
```

可直接指定分类、供应商和 isCustomerDiscount（0 或 1）建档，不需要模板，此模式不设单独等级价。也可从启用的无单位普通商品模板建档。只继承分类、供应商和折扣模式等基础选择，初始库存为零，采购另行入库。可指定 `customerPrices`，每项提供模板已有的 categoryUid 和 price。模板的个人价格、图片和标签不会复制给新商品。编辑仅修改列出的字段，可传 `pinyin` 和 `removeAliases`，移除项必须已存在；换主码用 `product.barcode`。跨店只复制 London 已有且目标不存在的普通商品，目标库存为零，不转出来源库存。每次一个目标店，目标分类和供应商须可验证，不自动建档。复杂拆分、共享库存和扩展供应商范围不走普通商品编辑。

#### 批量停用商品

```json
{"action":"product.disable","key":"demo-disable-mixed","store":"CW","reason":"Synthetic mixed batch","lines":[{"id":"201","uid":"9007199254749009","barcode":"000101"},{"id":"202","uid":"810","barcode":"000810"},{"id":"203","uid":"811","barcode":"000811"}]}
{"action":"product.disable","key":"demo-disable-items","store":"CW","reason":"Synthetic seasonal items","lines":[{"id":"201","uid":"9007199254749009","barcode":"000101"},{"id":"204","uid":"904","barcode":"000104"}]}
```

每次指定一家门店及 1 至 100 个已启用的 SKU，可以混合普通商品及独立库存的多规格商品，按门店内 id、uid 和主条码核对。每组必须列出所有规格，包含默认规格。可先用 `variant.inspect` 核对。漏选时拒绝提交，不自动扩选。箱包关联、颜色尺码矩阵及共享库存不在此范围。先预览名称、规格和库存，确认后按 UID 清单批量停用，不同步分店。回查以商品详情的启停状态为准，列表筛选可能同时返回两种状态。停用后详情可能隐藏库存，另从商品资料列表读取余额。若结果不完整，请按原清单逐项核查停用状态及库存，勿重提原任务。

#### 规格

```json
{"action":"variant.group","key":"demo-new-group","store":"CW","template":{"barcode":"000101","id":"201","uid":"9007199254749009"},"groupKey":"3012311234567","products":[{"name":"Example A","barcode":"000401","specification":"A","buyPrice":"2","sellPrice":"4","customerPrice":"4","sellPrice2":"4"},{"name":"Example B","barcode":"000402","specification":"B","buyPrice":"3","sellPrice":"5","customerPrice":"5","sellPrice2":"5"}]}
{"action":"variant.inspect","store":"CW","source":{"barcode":"000810","id":"202","uid":"810"}}
{"action":"variant.create","key":"demo-add-sku","store":"CW","source":{"barcode":"000810","id":"202","uid":"810"},"specifications":[{"sourceUid":"811","name":"Example special","barcode":"000819","specification":"Special","retailPrice":"12","memberPrices":[{"categoryUid":"9007199254749011","price":"11"}]}]}
{"action":"variant.copy","key":"demo-copy-sku","store":"CW","source":{"barcode":"000810","id":"102","uid":"810"},"target":{"barcode":"000810","id":"202","uid":"810"},"uids":["812"]}
```

`variant.group` 以网页格式的 13 位新组号创建 2 至 50 个规格，首个为默认规格。只读 `variant.inspect` 核对组成员和默认项。已有组新增时从指定成员继承基础资料、成本与单位，另设条码、规格、售价和明确指定的等级价，可覆盖 buyPrice。复制到现有组时指定目标店参考规格，保留其成本和本地单位，只提交缺失的 SKU。省略 target 时须指定完整组且无单位换算。拒绝箱盒拆分、颜色尺码矩阵、重复及不完整分组。请先检查商品图片、标签及其他继承属性是否符合业务需要。新增和复制的规格均为零库存。

#### 分类

```json
{"action":"category.create","key":"demo-category","store":"CW","name":"Accessories","parentUid":"702"}
{"action":"category.rename","key":"demo-rename","store":"CW","uid":"703","name":"Empty","newName":"Sleeves"}
{"action":"category.delete","key":"demo-empty","store":"CW","uid":"703","name":"Empty"}
```

用 `categories` 核对门店分类。顶层 parentUid 为字符串 "0"。新增时在提交阶段申请 UID。改名保留父级和助记码。删除仅允许无子分类、无启用或禁用商品的单个空分类，需单独授权。不会自动同步至其他门店。

#### 供应商

```json
{"action":"supplier.create","store":"CW","key":"demo-supplier","number":"0002","set":{"name":"Example Distribution","remarks":"Synthetic supplier"}}
{"action":"supplier.inspect","store":"CW","id":"501","uid":"701","number":"0001"}
{"action":"supplier.update","store":"CW","key":"demo-contact","id":"501","uid":"701","number":"0001","set":{"name":"New supplier name","email":"demo@example.invalid"}}
{"action":"supplier.enable","store":"CW","key":"demo-disable","id":"501","uid":"701","number":"0001","enable":0}
```

`suppliers --demo --store CW --keyword Synthetic` 查询商品选择器内供应商，按名称或编号筛选。列表不代表全部停用记录。只读 `supplier.inspect` 按 id 和 uid 核对状态，number 可选。写入时必须提供编号。新增使用明确编号、普通购销、按单结算，不开通供应商账号。允许维护 name、pinyin、linkman、tel、email、address、remarks。启停用 1 或 0。拒绝编辑寄售、复杂关联、已绑定账号或关键字段被遮蔽的档案，不开放银行、税号和结算设置写入。日志和预览不输出联系人、电话、银行账户等敏感字段。停用前保留该店 id、uid 和 number 供后续核对。

## 故障处理

真实提交前在 `~/.local/state/p9-pospal/operations/<key>.jsonl` 独占创建本机日志，记录阶段、摘要及回查证据。重复 key 拒绝提交。不同机器和目录之间没有共享锁。原始任务及审核依据另行私密保管。

收到超时、拒绝、`recovery=read_only` 或中断后，保留原日志。先按原身份读取单据、商品和库存流水，核对 `verifiedSteps` 和尚未确认的步骤。禁止换 key、换账号或从浏览器补交。回包丢失时只尝试独立回查，`responseUncertain` 表示原应答未确认。权限拒绝或会话失效直接停止。

实现参考 FastPospalMCP 的商品读取和保存流程，以及 P9 Skills 的 538ad7e 版本。2026-12-26 只读核对银豹商品编辑、调价单、盘点历史页面和网页脚本。商品使用 SaveProduct 的 productJson。调价使用 SaveProductPriceSchedule 的 rule、assignUserIds 和 productDiscounts。未使用第三方客户端的自动重发机制。
