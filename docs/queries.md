# 银豹只读查询

`./p9-pospal capabilities` 列出命令。所有业务命令明确选择 `--web` 或 `--demo`。后者只返回合成数据。运行时只用 Python 3.10+ 标准库。没有 MCP、SDK、浏览器、其他仓库或外部 skill 的运行时依赖。

## 登录和门店

默认用 London 登录。用 `--store` 指定业务门店，可以重复。不会隐含查询全部店，也不会把 London 当作 CW 或 RR 的汇总。分店可见性、业务记录归属和本次用户授权应分别核实。

```bash
./p9-pospal check --web --store CW --store RR
./p9-pospal sales summary --web --store CW --store RR --period yesterday
./p9-pospal sales tickets --web --store CW --store RR --date 2026-12-23
./p9-pospal inventory --web --store CW --store RR
./p9-pospal stock --web --store CW --store RR --barcode "$BARCODE"
./p9-pospal stock-history --web --store RR --barcode "$BARCODE" --from 2026-12-01 --to 2026-12-23
```

只在本次请求明确允许时使用相应真实账号。profile 可置于命令前或参数区。默认使用根目录私有 `.env` 中的指定账号块，凭据字段和外部私有文件位置见[运行环境](operations.md)。

| profile | 登录主体和查询范围 |
| --- | --- |
| `London` | 每条命令登录一次，单独验证每个目标 ID。分店查询有各自的内存 Cookie 容器和 HTTPS 连接。命令结束清除会话 |
| `CW`、`RR` | 仅登录对应门店。可省略同名的 `--store`。指定另一家门店会在联网前失败 |
| `direct` | 每个显式选中的门店分别用自己的凭据登录。适合已获授权的多店分开查询 |
| 自定义名称 | 用 INI 的 `login` 指定账号别名，可用 `store` 锁定目标，用 `login_mode` 锁定 owner 或 staff。不得写入凭据 |

如果同一账号同时配置两种登录凭据，需要设置该账号的 `LOGIN_MODE`、传入 `--login-mode` 或在命名 profile 中明确。用 [examples/profiles.ini](../examples/profiles.ini) 可直接指定以下组合。

```bash
./p9-pospal --config-file examples/profiles.ini --profile london-cw sales summary --web --period yesterday
./p9-pospal --config-file examples/profiles.ini --profile rr-owner status --web --period month
./p9-pospal --profile CW logs --web --login-mode owner --source client --period yesterday
./p9-pospal --profile direct status --web --store CW --store RR --login-mode owner --period month
```

`--profile` 优先于进程变量 `P9_POSPAL_PROFILE`，最后才是内置 London。`--config-file` 放在命令前，也可以用进程变量 `P9_POSPAL_CONFIG_FILE` 指定 INI 绝对路径。文件仅用于自定义名称。演示忽略进程中的默认 profile 和账号配置。被拒绝时立即停止该项，不换身份重试。只有明确授权分店登录时才使用分店 profile。

## 查询清单

下表中的命令在 `./p9-pospal` 后使用，另加模式和目标门店。日期范围默认为伦敦当天，可指定 `--date YYYY-MM-DD`、`--from YYYY-MM-DD --to YYYY-MM-DD` 或 `--period today|yesterday|week|month`。周从周一开始。起止日都包含。银豹收到的是门店网页使用的本地时间字符串。历史核对建议显式指定日期。

| 清单 | 命令 | 范围与验收 |
| --- | --- | --- |
| L01、T21 | `check`、`stores` | 验证登录、连锁选择器中请求的分店和身份映射。只返回别名及归属，不返回账号和联系方式 |
| H01 | `dashboard overview` | 首页营业实收、订单总数、网店实收与网店支付订单 |
| H02 | `dashboard top` | 首页原生销量榜和金额榜，保留银豹显示的次序 |
| H02、H05 | `sales ranking` | 按商品汇总，支持 `--sort quantity` 或 `--sort amount`，取完全部页后才赋名次。可用 `--keyword` |
| H03 | `dashboard alerts` | 读取当前八类提醒。本周新增商品和促销分开返回 |
| H04 | `dashboard special` | 反结账、退货、免单、赠送分别返回单数、数量、金额 |
| H06 | `dashboard targets` | 昨日销售额、本月销售额、当前目标与完成进度。仅当前月份 |
| H05、S01 | `sales summary` | 营业报表的销售金额、营业实收、单数、充值本金与赠送。保留原生指标，不自行扣减冲销或将充值重复计入销售 |
| H05、S14 | `sales tickets` | 普通单据，`ticketRemark` 为整单备注，`--reversed` 查反结账，`--sn` 按单号搜索。普通无筛选查询返回零时另核对营业报表 |
| S07 | `sales lines` | 按流水号返回商品行、条码、数量、金额和商品备注 `itemRemark`，支持 `--keyword` |
| P02、P04 | `products` | 精确主码或附加码、关键词、单店商品 ID。仅查询附加条码和当前资料 |
| P32 | `suppliers` | 按名称或编号筛选商品选择器内供应商，返回门店内 ID、UID、名称和可用编号。不含联系方式，停用记录不保证完整 |
| H05、P03 | `categories` | 分类 UID、上级 UID、名称 |
| P08 | `prices list` | 按日期和可选的商品关键词查调价单，逐单验证使用门店，另列开单方。只读取列表和适用范围 |
| P14 | `status` | 仅登录店。查商品状态调整单，含待审、已审、拒绝、作废，按制单时间，可用 `--keyword` 搜单号 |
| P17 | `stock`、`inventory` | `stock` 使用与 `products` 相同的三类选择器，返回库存和库存标志。`inventory` 分页读取启用商品库存，每行的 `categoryName` 为该店库存报表显示的商品分类名称。分类列缺失或内容为空时返回 `null`，保留库存行 |
| P20 | `stock-history` | 先核验唯一 SKU，再按主条码查全部变动类型。支持 `--disabled`。变动方向看类型，数量保留原生值 |
| P37 | `purchases` | 采购单号、供应商、采购量、收货量、金额与状态，支持 `--keyword` |
| P38 | `flows` | 货流单号、双方门店、类型和采购关联，支持 `--sn`。调货同时涉及两店时，两店结果都可能含该单 |
| P39 | `movements` | 原生出入库逐行明细，包括数量、赠品、来源与去向，支持 `--keyword` |
| M04 | `members` | 按建档门店筛选，返回记录 ID、等级、余额、积分和建档时间。仅在已获授权的定向查询用 `--keyword` 加 `--identify` 读取姓名和卡号 |
| M24 | `recharges` | 充值明细含本金、赠送及原始付款标签。`--payment` 对已核实的行按显示标签筛选，Cash 也匹配现金支付。查看 `paymentLabels`，勿把全部非现金认作 Card |
| E01、T24 | `cashiers`、`payments` | 收银员记录 ID、角色和状态，支付方式按页面排列。排除密码和联系方式 |
| T27 | `logs` | 网页操作时间与类型。指定 `--source client` 需分店 profile，读取后台记录的收银端时间和版本。日志正文和操作者信息不输出 |
| T23 | `account` | 仅登录店。验证身份及查询原生时区字段。未提供时返回空值和退出码 2 |
| K27 | `presales` | 仅限可访问活动清单的门店。开通介绍页返回 `PRESALE_LANDING_ONLY`，非空活动清单要求本店身份 |
| F03 | 暂无 | London 总账入口为服务介绍页，没有获取可核验账簿的流程 |

## 核验与失败处理

- 关键词默认只返回启用商品，`--disabled` 只返回停用商品。若银豹索引混入另一种状态，必须在另一索引核实相同记录 ID 和 SKU UID 才按详情筛除。`search.totalRecord` 是原生候选数，`excludedByStatus` 是已核实的筛除数。索引不一致返回 `PRODUCT_ENABLE_MISMATCH`，UID 冲突返回 `PRODUCT_UID_MISMATCH`。缺失行 UID、重复记录、分页行数异常和总数变化分别返回 `PRODUCT_ROW_UID_MISSING`、`PRODUCT_DUPLICATE_ID`、`PRODUCT_PAGE_COUNT` 和 `PRODUCT_TOTAL_CHANGED`。
- `stock` 的 `unitDetails` 提供库存归属 SKU、最小单位系数、单位换算 `exchanges`、箱包关联 `caseLinks` 和普通单单位判定 `ordinarySingleUnit`。证据不足时判定为 `null`。仅当 `blankMeansOneItem=true` 时，空基础单位的数量 1 表示该条码的一个独立库存商品。商品实际包装仍须核对条码和品名。成本只在有权限的调货预览中读取。
- `stock` 的 `lookup` 区分 `found`、`no_match` 和 `incomplete`。查询失败的门店另有 `error`。启用商品的实际零库存保留 0。停用商品通过本店商品资料列表复核 ID、UID、主条码和库存。`stockSource=productSettings` 时 `stock` 使用列表数量，`reportedStock` 保留详情原值，`stockConcealed=true` 表示详情为零但列表非零。列表无法核实或两个非零数字矛盾时，不采用详情零值，返回 `stock=null` 和不完整状态。库存报表只覆盖启用商品，不能用缺行推断零库存。
- `stock`、`products`、`stock-history` 的精确条码默认涵盖启用和停用商品。用 `--disabled` 限定停用商品。停用与零库存分别判断。历史查询仍要求唯一匹配，调价预览的筛选规则不变。
- `stock-history` 的行时间保留银豹原始值。调货流水时间与网页单据显示时间可能不同，不要只用短时间窗口判断未收货。按货流单号、条码、方向、数量和关联出入库单核对，另计期间销售。查询窗口的时区不能用来推断所有行的时区。
- 传输失败时按店检查 `error` 和 `stage`。例如 `TRANSPORT_TIMEOUT` 配合 `shared_identity` 表示共享登录的身份核验超时，尚未查分店。身份核验的网络超时为 60 秒，其他请求为 25 秒。不会自动重登。若仅一店失败，退出码 2 的输出仍包含另一店的结果。
- `TRANSPORT_DNS`、`TRANSPORT_TLS`、`TRANSPORT_CONNECTION` 分别表示域名解析、TLS、连接异常。`RESPONSE_COMPRESSION` 和 `RESPONSE_ENCODING` 表示解压或解码失败。错误中不输出原始异常内容。

2026-12-26 在本地对 CW、RR 做了只读验收。用 London 代查，再分别以两店账号独立查询。两店 2026-12-23 的销售单号集合、逐行金额合计、报表单数相符。两种登录路径返回的营业汇总、商品销售、首页指标、全量库存、分类、计库存商品变动、采购、货流、出入库明细、会员、充值、支付方式、收银员和操作日志结果已比对。采购、货流、充值和调价单使用 12 月 1 日至 23 日窗口。审批和交易均未执行。未将真实记录、门店 ID、凭据和响应保存为测试夹具。

- 核对销售备注时，在同一门店内按 `sales tickets` 的 `number` 与 `sales lines` 的 `ticket` 关联。整单备注取自匹配流水号的附属行，商品备注仅属于该行商品。没有整单备注或商品备注显示为 `-` 时，对应值为空字符串。商品备注列缺失时 `itemRemark` 为 `null`。查找 eBay 等文字时，在两份结果中分别对备注做不区分大小写的匹配，按门店和流水号去重。备注可能含个人信息，勿公开原始输出。
- 订单与流水在网页使用 `userIds[]`。不要把旧 SDK 的单值字段重新引入。商品详情和分类检查门店 ID，采购单检查归属 ID 和店名，会员查建档门店，调价单查适用名单。没有行级门店字段的汇总只能验证请求范围、登录主体和比对样本，不能保证未来网站不变。
- P14 两店样本均为空，真实非空行仍待验证。K27 在 CW 为开通页，在 RR 为空清单。T23 两店没有可读的时区值。T27 只覆盖元数据。完整后台高级筛选、导出、账单明细及资料修改均未验收。
- 对支持分页的报表，`--page-size` 和 `--max-pages` 均接受 1 至 100，默认每页 100、最多 20 页。超过上限时保留已核实部分并返回退出码 2。商品检索固定每页 50。若遇到 `ROW_STORE_MISMATCH`、`STORE_SCOPE_CHANGED` 或页数与总数不符，丢弃该店不可信结果。切勿将异常或部分结果解释成零。
- 使用 `--demo` 做开发和离线测试。用 `python3 -B -m unittest discover` 运行合成用例。模拟结果不代表实际业务。
