# P9 PosPal · 银豹网页后台 CLI

**建议让 Pixie 和其他 agent 共用 `p9-pospal`。** Pixie 负责理解请求、说明影响，CLI 负责核对门店与记录并返回 JSON。首个正式版本建议支持两店查价和**获授权的即时调价**。桌面客户端模拟、官方开放 API 的接入均暂缓。

本地原型 0.2.0 已实现网页后台读取和调价预览。只有合成数据能走完保存、执行、回查和恢复演练。尚未部署，未在 RR 或 CW 验证当前角色，也没有开放生产写入。

## 选择要接入的功能

查看 [London 后台清单](docs/london-sitemap.md)，或在浏览器打开本地[交互版](docs/london-sitemap.html)。共 258 个候选项，可以按入口和动作筛选，添加备注，复制选择或导出 CSV。例子是 P37 采购单只做查询，P38 货流管理先接进货和调货。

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
| 0. 本地原型，已完成 | 核对身份、检索商品、按条码估算影响、校验调价表单，在样例上模拟执行 | 分店错配、分页不全、并发变化、超时及副作用有离线测试 |
| 1. 两店只读试点 | Pixie 在受限的 Codex Cloud 环境中查询 RR 和 CW | 逐店比对角色菜单、详情、权限与后台样本，验证调用人身份、会话失效、拒绝路径和结果回传 |
| 2. 首个正式版本 | 先看影响，再按本次授权对确切商品执行即时调价 | 可信服务核验授权，持久记录操作，保存和执行各至多一次，独立回查两店价格、库存和未选字段，完成丢失响应演练 |
| 3. 扩展网页业务 | Normal 会员价核对、新增规格、采购与收货、调货、会员及营销 | 按动作补齐权限证据与验收标准。采购单、入库单、库存流水分别验收 |

## 仓库导航

- [能力与证据表](docs/coverage.md)列明 P9 已有实现、需后台处理的场景、公开文档对照和缺口。
- [CLI 与运行环境](docs/operations.md)包含输入、输出、配置、演练和生产授权方案。
- [AGENTS.md](AGENTS.md)给 Codex Cloud 及其他 agent 提供调用规则。
- [命令入口](p9_pospal/cli.py)调用[门店映射](p9_pospal/stores.py)、[调价预览](p9_pospal/prices.py)和[从 P9 skill 提取的网页逻辑](p9_pospal/skill/)。[模拟后台](p9_pospal/demo.py)与真实 HTTP 通道隔离。
