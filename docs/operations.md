# CLI 与运行环境

## 命令及返回值

新增 [ops 写入命令](writes.md)，包含独立的预览、提交和核对入口。

**先读[查询清单与实测边界](queries.md)。** 默认使用 London 登录。分店专用命令、日期参数、全部查询名称及 INI 设置见该清单。下表保留通用入口和调价预览说明。

`./p9-pospal` 和安装后的 `p9-pospal` 接受相同参数。查询命令必须显式选择 `--demo` 或 `--web`，未配置时直接失败。演示不读取银豹凭据，不会发网络请求。真实查询失败后不会退回演示。

| 命令 | 输入与边界 |
| --- | --- |
| `capabilities` | 无需配置。返回本版本的命令和模式，不查询当前角色 |
| `check` | 核对登录主体与目标店，工号模式还核实账号和工号 |
| `products` | 三选一，`--keyword`、`--barcode` 或可重复的 `--product-id`。ID 只能查单店 |
| `prices impact` | 精确条码和 `--to`，默认仅估算零售价。用可重复的 `--tier` 同时估算指定已有等级价 |
| `prices plan` | 目标门店、开单方 `--issuer`、原生调价表单任务 `--job`。用各门店最新商品详情核对任务 |
| `prices simulate` | 仅允许 `--demo`。需要与预览相同的输入以及 `--plan-id`。每次运行均从全新样例开始 |

账号为 `London`、`CW`、`RR`。CW 表示 Canary Wharf，RR 表示 Roman Road。旧名称 Bow 仅作为 RR 的输入别名。London 和 HQ 不自动互换。拒绝重复选择同一门店。London 不隐含全选或总部改价。分店 profile 会锁定目标。`--issuer HQ` 只匹配开单方映射，预览不会登录总部验证写权限。

针对已启用商品，按名称查候选，再按精确主码或副码核对。保留前导零、64 位 UID 和每家店自己的记录 ID。

```bash
./p9-pospal check --demo --store RR --store CW
./p9-pospal products --demo --store RR --keyword 'Synthetic Box'
./p9-pospal products --demo --store RR --product-id 322
./p9-pospal prices impact --demo --store RR --store CW --barcode 000-BOX --to 17.00 --tier 800000000000000002
```

- `products` 和 `stock` 的关键词默认只查启用记录。两者及 `stock-history` 的精确条码默认查启用和停用记录，按门店内商品 ID 去重，核对 UID，以详情的 `enable` 为准。`--disabled` 单独查停用记录。按 ID 直接读详情，不做启停筛选。返回的 `sellPrice` 为门店商品售价，缺失值保留为 `null`，零价保留为零。
- 检索每页 50 条，默认上限 20 页。`--max-pages` 可设为 1 至 100。精确条码的页数上限分别应用于两种状态，合并后的 `search.enable` 为 `all`，任一状态截断时 `totalRecord` 为 `null`。条码查询会对候选逐条读详情并核对别名。命中数可能少于检索总数。稳定的分页总数仍无法排除同数量替换。
- `prices impact` 要求每店在启用范围内只有一个精确命中，各店 SKU UID 一致。个人专属价不参与计算。它只估算指定字段，不生成可提交表单，不预测收银端折扣、标签和同步效果。
- 除帮助外，每次调用返回一个 JSON 文档，包含 `schemaVersion` 和 `liveWrites`。仅显式选择 `ops apply --submit` 时后者为 true，表示允许尝试提交，成功状态须查结果。退出码 `0` 表示请求完成，`1` 表示参数、配置、权限或数据校验失败，`2` 表示只返回部分检索结果。失败写入 stderr，其余结果写入 stdout。调用方应检查退出码、`mode` 及分店结果。部分检索不可报告为「全店没有」。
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

从源码运行时，CLI 自动读取本仓库根目录的 `.env`。安装后的命令读取当前工作目录的 `.env`。只在可信目录运行。首次设置时把 [空白模板](../.env.example) 复制为 `.env`，已有文件请保留。仅在本机私下填写。不要把真实值放入 Git、聊天、命令行参数、日志或截图。

```bash
(umask 077 && test ! -e .env && cp .env.example .env)
chmod 600 .env
```

将下表中的 `<店>` 分别换为 `LONDON`、`CW`、`RR`。账号和工号均为文本。用户名、工号和门店数字 ID 是三个不同的字段。

| 变量 | 用途 |
| --- | --- |
| `POSPAL_URL` 或 `POSPAL_<店>_URL` | 已确认的银豹 HTTPS 租户源，形如 `https://<tenant>.pospal.cn`。分账号设置优先。不要填带路径或跳转参数的地址 |
| `POSPAL_<店>_USER_ID` | 独立确认的银豹门店 ID。核对登录主体 ID 和目标分店的可见性 |
| `POSPAL_<店>_ACCOUNT` | 两种登录方式共用的银豹账号名，不附加工号 |
| `POSPAL_<店>_PASSWORD` | 账号登录 `owner` 的密码 |
| `POSPAL_<店>_STAFF_ID`、`POSPAL_<店>_STAFF_PASSWORD` | 工号登录 `staff` 的工号和员工密码。保留前导零。无需填写店主密码 |
| `POSPAL_<店>_LOGIN_MODE` | 可设 `owner` 或 `staff`。只有一套完整凭据时可留空。两套同时存在时必须明确选择 |
| `POSPAL_CREDENTIALS_FILE` | 可选的进程环境变量，指定另一个仓库外的私有文件绝对路径，替代默认文件 |

`--login-mode` 对本条命令的所有目标账号生效。省略时优先采用各账号的配置，再采用全局 `POSPAL_LOGIN_MODE`。同名运行时绑定优先于文件。缺失、重复或冲突的身份配置会被拒绝，登录受阻时不会换账号或改用店主权限。值按 UTF-8 文本解析，可用引号包住包含空格或特殊符号的值。不会执行命令、插值或自动查找上级目录。

保留旧的 `P9_POSPAL_<店>_USER_ID`、`P9_POSPAL_<店>_BLOCK` 及 `pospal_<block>_username` / `pospal_<block>_password`。使用自定义块名时，该块控制账号与凭据字段。旧的 HQ 只用作开单方。使用 London 开单时明确填 `--issuer London`，不会自动将 London 加入调价目标。

以下命令仅供已获实际查询授权的环境，`BARCODE` 代表本次商品条码。

```bash
./p9-pospal check --web --store London
./p9-pospal check --web --profile direct --store CW --store RR --login-mode staff
./p9-pospal products --web --store RR --store CW --barcode "$BARCODE"
```

每个账号使用独立的内存会话，不导出 Cookie。新进程按所选配置登录。工号登录沿用 P9 Staff 网页流程，核对首页显示的账号、工号和门店身份。读取时通过 `/Setting/Info` 核对登录身份，London 代查还需在读取前后核对门店选择器。若员工不可见该页面或出现验证挑战，命令停止。查询使用 POST，仅放行 GET 无法完成查价。离线用例覆盖两种登录方式。London、CW、RR 已通过本机 owner 独立登录测试。

## Codex Cloud 接入方案

1. **离线环境**。使用私有 GitHub 仓库的已审核版本，选定 Python 3.10+。在仓库根目录运行 `python3 -B -m unittest discover` 和 `./p9-pospal capabilities`。演示不需要开启外网或注入生产配置。先用新的云任务验证命令、JSON 和退出码。
2. **线上读取**。建议由 P9 单独控制的服务运行本项目网页适配器。Cloud CLI 将增加受限服务调用模式，云环境只允许访问该服务。根据 [Codex Cloud 环境文档](https://learn.chatgpt.com/docs/environments/cloud-environments)，网络密钥可由代理对指定 HTTPS 443 目标替换占位值。优先将这种机制用于服务认证。不要假设银豹表单密码在 URL 编码后能正确替换。项目未配置云环境，也未部署此服务。
3. **身份与范围**。共享服务凭据只标识调用环境。由可信入口在确认调用人和本次请求后签发短效授权，限定主体、动作、角色、门店、记录、字段、金额或数量、有效期和请求编号。服务端取这些范围与银豹实际权限的交集。普通查询不得升级为写入。不能可信确认请求人时禁用写入。拒绝任意 URL、原始请求转发及从任务文本自报的权限。
4. **保存前**。服务端重取表单和记录，比对门店与计划摘要。对批量或难撤销变更，先展示涉及门店、记录数、逐项差异及相关库存或权益影响。只执行当次明确授权的范围。变更方案变化时必须重新评估。已授权的相同范围无需重复泛化确认。
5. **保存后**。服务端持久化请求编号和受保护的操作记录，拒绝并发重入。调价单只保存一次，独立查单，确认为待执行时才执行一次。再查状态和完整记录，核对价格、等级关联、库存、成本及未分配门店。超时或回查不符时冻结后续写入，按原编号查单，禁止自动重放。权限拒绝不切换账号。
6. **审计与恢复**。审计只保留调用人标识、请求编号、门店别名、动作、计划摘要、数量、时间和核对状态。原始基线、回执及恢复资料另存于访问受控的存储。Cookie 与凭据不落盘。无法核实的结果必须明确标为未决，纠正已执行操作需要单独授权的补偿业务单。
