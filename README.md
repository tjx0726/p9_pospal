# P9 PosPal · 银豹网页后台 CLI

**建议让 Pixie 和其他 agent 共用 `p9-pospal`。** Pixie 负责理解请求、说明影响，CLI 负责核对门店与记录并返回 JSON。首个正式版本建议支持两店查价和**获授权的即时调价**。桌面客户端模拟、官方开放 API 的接入均暂缓。

**本地开发版新增[写入命令与验收边界](docs/writes.md)。** 默认使用 London 登录，按目标店分开返回结果。CW 和 RR 支持各自独立登录。已用两种登录路径核对两店的销售、库存、采购、货流、会员和首页查询。商品、规格、分类和供应商操作已用临时记录做过小范围线上验证。[批量停用](docs/writes.md#批量停用商品)支持单店混合提交有库存的普通商品和完整规格组，逐项回查库存。其他写入的验证范围见操作文档。

## 查询两店

在已授权且配置好私有 `.env` 的环境运行。详细说明见[查询清单与实测边界](docs/queries.md)和[命名 profile 示例](examples/profiles.ini)。

```bash
./p9-pospal sales summary --web --store CW --store RR --period yesterday
./p9-pospal stock --web --store RR --barcode "$BARCODE"
./p9-pospal --config-file examples/profiles.ini --profile cw-owner status --web --period month
```

第一条命令只登录 London，分别返回两店结果。第三条明确使用 CW 的 owner 账号。分店 profile 无法改查其他分店。登录失败、门店不匹配时不会自动切换账号。

## 选择要接入的功能

从邀请链接打开私有协作清单，使用获邀账号登录并选择自己的名字。Tony 和 Sara 的优先级、动作、备注分别保存，填写时可直接看到对方的选择。两人都可以对照意见、筛选差异和导出 CSV。详见[协作说明](review/README.md)。

[London 后台清单](docs/london-sitemap.md)包含 258 个后台选项和 3 个跨页面业务任务。[本地交互版](docs/london-sitemap.html)仍可离线使用。之前在浏览器中填写的内容只保存在原浏览器，Tony 可从本地版导出 CSV，在协作版预览并导入。

清单记录 2026-12-14 在 London 实际看到的菜单和部分页面控件。选择只用于安排开发优先级。当前 CLI 支持的命令见下方，业务权限仍按每次请求单独核对。

## 直接试用

在仓库根目录使用 Python 3.10 或更高版本。运行只依赖标准库，演示无需账号、网络或相邻仓库。

```bash
./p9-pospal capabilities
./p9-pospal products --demo --store RR --store CW --barcode 000-ALIAS
./p9-pospal prices impact --demo --store RR --store CW --barcode 000-BOX --to 17.00
./p9-pospal prices plan --demo --issuer HQ --store RR --store CW --job examples/price.json
```

第三条只估算两店零售价变化。第四条演示一张带三个会员等级的调价单，合计影响两条商品记录、八个价格字段，总部只负责开单。所有示例均使用虚构数据。

`python3 -m p9_pospal` 等价于 `./p9-pospal`。也可在独立虚拟环境内执行 `python3 -m pip install .`，之后在任意目录使用 `p9-pospal`。运行测试用 `python3 -B -m unittest discover`。

## 本地账号

用 [配置模板](.env.example) 创建本机 `.env`。分别填写 `London`、`CW`、`RR` 的门店信息与所需凭据。可选账号密码或工号密码登录。每次调用只使用指定账号，详见[登录配置](docs/operations.md)。`--demo` 不读取该文件。

## Pixie 如何调用

例如用户说「查两店这个条码的售价，算一下改到 17 会影响什么，先别改」。Pixie 将请求交给已选定本仓库的 Codex Cloud 任务，运行 `products` 和 `prices impact`，按门店汇报原价、目标价和不确定项。其他 agent 直接执行相同命令。当前无需专用 Pixie 插件。真实的 Dot 触发与结果回传仍需联调。

**授权跟随每次请求。** 生产环境建议由 P9 控制的服务保管银豹凭据及短期会话，按调用人、动作、门店、记录和字段检查授权。云端只传业务意图，不能自行签发授权。这样常规任务无需人工逐次登录，验证挑战仍交回正常登录流程。当前 `--web` 供可信执行环境直接读取，服务端授权与跨任务会话尚未实现。

## 分阶段交付

| 阶段 | 用户能完成的事 | 进入下一阶段前要验证的结果 |
| --- | --- | --- |
| 0. 本地只读 CLI，已实测 | 按 profile 核对门店、查询两店数据、估算调价影响和模拟执行 | 分店错配、分页不全、并发变化、超时及副作用有离线测试 |
| 1. 云端两店只读试点 | Pixie 在受限的 Codex Cloud 环境中查询 RR 和 CW | 在云端验证调用人身份、会话失效、拒绝路径及结果回传，并复核本地样本 |
| 2. 首个正式版本 | 先看影响，再按本次授权对确切商品执行即时调价 | 可信服务核验授权，持久记录操作，保存和执行各至多一次，独立回查两店价格、库存和未选字段，完成丢失响应演练 |
| 3. 扩展网页业务 | Normal 会员价核对、新增规格、采购与收货、调货、会员及营销 | 按动作补齐权限证据与验收标准。采购单、入库单、库存流水分别验收 |

## 仓库导航

- [能力与证据表](docs/coverage.md)列明 P9 已有实现、需后台处理的场景、公开文档对照和缺口。
- [CLI 与运行环境](docs/operations.md)包含输入、输出、配置、演练和生产授权方案。
- [AGENTS.md](AGENTS.md)给 Codex Cloud 及其他 agent 提供调用规则。
- [命令入口](p9_pospal/cli.py)调用[门店映射](p9_pospal/stores.py)、[调价预览](p9_pospal/prices.py)和[从 P9 skill 提取的网页逻辑](p9_pospal/skill/)。[模拟后台](p9_pospal/demo.py)与真实 HTTP 通道隔离。
