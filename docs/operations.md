# CLI 与运行环境

## 命令及返回值

`./p9-pospal` 和安装后的 `p9-pospal` 接受相同参数。业务命令必须显式选择 `--demo` 或 `--web`，未配置时直接失败。演示不读取银豹凭据，不会发网络请求。真实查询失败后不会退回演示。

| 命令 | 输入与边界 |
| --- | --- |
| `capabilities` | 无需配置。返回本版本的命令和模式，不查询当前角色 |
| `check` | 每个目标门店各写一次 `--store`，只核实当前登录门店 ID |
| `products` | 三选一，`--keyword`、`--barcode` 或可重复的 `--product-id`。ID 只能查单店 |
| `prices impact` | 精确条码和 `--to`，默认仅估算零售价。用可重复的 `--tier` 同时估算指定已有等级价 |
| `prices plan` | 目标门店、开单方 `--issuer`、原生调价表单任务 `--job`。用各门店最新商品详情核对任务 |
| `prices simulate` | 仅允许 `--demo`。需要与预览相同的输入以及 `--plan-id`。每次运行均从全新样例开始 |

`RR`、`Roman Road`、`Bow` 指同一门店，`CW`、`Canary Wharf` 指另一家。拒绝重复选择同一门店。没有默认店、隐含全选或总部改价。`--issuer HQ` 只匹配开单方映射，预览不会登录总部验证写权限。

针对已启用商品，按名称查候选，再按精确主码或副码核对。保留前导零、64 位 UID 和每家店自己的记录 ID。

```bash
./p9-pospal check --demo --store RR --store CW
./p9-pospal products --demo --store Bow --keyword 'Synthetic Box'
./p9-pospal products --demo --store RR --product-id 322
./p9-pospal prices impact --demo --store RR --store CW --barcode 000-BOX --to 17.00 --tier 800000000000000002
```

- `products` 的关键词和条码检索默认只查启用记录。`--disabled` 单独查停用记录。按 ID 直接读详情，不做启停筛选。返回的 `sellPrice` 为门店商品售价，缺失值保留为 `null`，零价保留为零。
- 检索每页 50 条，默认上限 20 页。`--max-pages` 可设为 1 至 100。条码查询会对候选逐条读详情并核对别名。命中数可能少于检索总数。稳定的分页总数仍无法排除同数量替换。
- `prices impact` 要求每店在启用范围内只有一个精确命中，各店 SKU UID 一致。个人专属价不参与计算。它只估算指定字段，不生成可提交表单，不预测收银端折扣、标签和同步效果。
- 除帮助外，每次调用返回一个 JSON 文档，包含 `schemaVersion` 和 `liveWrites:false`。退出码 `0` 表示请求完成，`1` 表示参数、配置、权限或数据校验失败，`2` 表示只返回部分检索结果。失败写入 stderr，其余结果写入 stdout。调用方应检查退出码、`mode` 及分店结果。部分检索不可报告为「全店没有」。
- 处理 `STORE_MISMATCH` 时核对目标门店映射。遇到 `ACCESS_OR_SESSION`、`LOGIN_DESTINATION` 或验证挑战，停止并通过原账号正常续接。遇到 `AMBIGUOUS_BARCODE` 时先列出候选。遇到 `PLAN_CHANGED` 或 `CONCURRENT_*` 时重新读取并比对，不得沿用旧授权。

## 调价单演练

[示例任务](../examples/price.json)采用 `p9-pospal-web` 的即时调价格式。以下两步中的标识只用于检查输入和基线是否一致，没有授权效力。

```bash
./p9-pospal prices plan --demo --issuer HQ --store RR --store CW --job examples/price.json
```

核对每条记录、变化字段、原值和目标值后，将输出中的 `planId` 作为下一条命令的 `PLAN_ID`。

```bash
./p9-pospal prices simulate --demo --issuer HQ --store RR --store CW \
  --job examples/price.json --plan-id "$PLAN_ID"
```

模拟后台解析实际表单编码，校验调价单，按需执行，再查调价单和完整商品。未分配的总部副本参与保护性核对。`audit` 只返回步骤名。模拟日志在临时私有目录内，演练结束即清除，不具备跨任务防重能力。`simulatedResult.executed` 仅指演练，最外层 `applied` 保持为假。

真实预览使用 `--web`，从受控输入流 `--job -` 或仓库外的私有文件读取，最大 2 MiB。任务字段如下。

| 字段 | 要求 |
| --- | --- |
| `source` | 新鲜原生 `rule` 和 `items`。规则必须为新建、即时执行，时间来自实际表单。仅支持已知固定金额行，禁止自动折扣 |
| `scope` | `operationUserId`、`assignUserIds`、`products` 中的 UID 及主条码、`categoryUids`、稳定的 `operationKey`。使用字符串 ID |
| `price` | 非负十进制字符串，最多两位小数。统一调整零售价和至少一个已有通用会员等级，不调整个人价 |
| `productSeeds` | 每个目标店与 SKU 的唯一组合各一条 `{userId, id, uid}`，不含未分配的总部记录 |

当前 CLI 尚不能自动采集原生调价表单。没有该表单时用 `prices impact`。不要拿示例时间、折扣字段或商品详情拼造生产表单。跨店零售价、批发价或通用等级价与基线不符时需按门店分别准备。缺失等级、零原价、定时调价和自动折扣属于独立业务分支。

## 可信执行环境的网页读取

只在已授权的执行环境中配置，禁止把真实值写进仓库、任务提示、命令行参数或日志。以下仅列出变量名。

| 变量 | 用途 |
| --- | --- |
| `POSPAL_URL` | 已确认的租户 HTTPS 源，当前只接受 `https://<tenant>.pospal.cn`，禁止路径、端口及跨源跳转 |
| `P9_POSPAL_RR_USER_ID`、`P9_POSPAL_CW_USER_ID` | 预先独立确认的门店 ID，按需要配置，互不相同 |
| `P9_POSPAL_HQ_USER_ID` | 总部开单预览时才需要的总部 ID |
| `P9_POSPAL_RR_BLOCK`、`P9_POSPAL_CW_BLOCK` | 可选的凭据块名，默认 `rr`、`cw`。支持已有编号块，需先查明映射。不得以总部凭据代替分店 |
| `pospal_rr_username`、`pospal_rr_password` 及对应的 `pospal_cw_*` | 默认凭据块的运行时绑定名。仅支持授权的店主 HTTP 登录。员工身份不可自动切换为店主 |
| `POSPAL_LOGIN_MODE` | 沿用原身份。仅有店主凭据时可推断为 `owner`。员工模式 `staff` 和未明确选择的多重身份会停止 |
| `POSPAL_CREDENTIALS_FILE` | 可信本地进程可显式选择仓库及当前工作目录之外的私有绝对路径。沿用 P9 凭据格式，按所选块读取，相同条目的运行时绑定优先。不自动扫描文件 |

一次命令内每家店使用独立内存会话，不导出 Cookie。新进程会通过已有绑定自动登录，遇到交互验证停止。每店先匹配 `/Setting/Info`，随后才允许摘要、分页和商品详情等读取。网页查询使用 POST，因此仅放行 GET 无法完成查价。不要授予不受信任的代码持有店主凭据的权限，CLI 的参数检查只能约束此程序的正常调用。

已获真实查询授权并完成私有配置后，可用下列命令核对两店和指定条码。只查一家时只传该店。`BARCODE` 是本次请求的商品条码。

```bash
./p9-pospal check --web --store RR --store CW
./p9-pospal products --web --store RR --store CW --barcode "$BARCODE"
```

## Codex Cloud 接入方案

1. **离线环境**。使用私有 GitHub 仓库的已审核版本，选定 Python 3.10+。在仓库根目录运行 `python3 -B -m unittest discover` 和 `./p9-pospal capabilities`。演示不需要开启外网或注入生产配置。先用新的云任务验证命令、JSON 和退出码。
2. **线上读取**。建议由 P9 单独控制的服务运行本项目网页适配器。Cloud CLI 将增加受限服务调用模式，云环境只允许访问该服务。根据 [Codex Cloud 环境文档](https://learn.chatgpt.com/docs/environments/cloud-environments)，网络密钥可由代理对指定 HTTPS 443 目标替换占位值。优先将这种机制用于服务认证。不要假设银豹表单密码在 URL 编码后能正确替换。项目未配置云环境，也未部署此服务。
3. **身份与范围**。共享服务凭据只标识调用环境。由可信入口在确认调用人和本次请求后签发短效授权，限定主体、动作、角色、门店、记录、字段、金额或数量、有效期和请求编号。服务端取这些范围与银豹实际权限的交集。普通查询不得升级为写入。不能可信确认请求人时禁用写入。拒绝任意 URL、原始请求转发及从任务文本自报的权限。
4. **保存前**。服务端重取表单和记录，比对门店与计划摘要。对批量或难撤销变更，先展示涉及门店、记录数、逐项差异及相关库存或权益影响。只执行当次明确授权的范围。变更方案变化时必须重新评估。已授权的相同范围无需重复泛化确认。
5. **保存后**。服务端持久化请求编号和受保护的操作记录，拒绝并发重入。调价单只保存一次，独立查单，确认为待执行时才执行一次。再查状态和完整记录，核对价格、等级关联、库存、成本及未分配门店。超时或回查不符时冻结后续写入，按原编号查单，禁止自动重放。权限拒绝不切换账号。
6. **审计与恢复**。审计只保留调用人标识、请求编号、门店别名、动作、计划摘要、数量、时间和核对状态。原始基线、回执及恢复资料另存于访问受控的存储。Cookie 与凭据不落盘。无法核实的结果必须明确标为未决，纠正已执行操作需要单独授权的补偿业务单。
