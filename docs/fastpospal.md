# FastPospalMCP 对 P9 银豹 CLI 的参考价值

2026-12-26 核对 [FastPospalMCP 0.2.4，提交 f091e74](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/pyproject.toml)、[London 功能清单](london-sitemap.md)和 [P9 当前 CLI](../p9_pospal/cli.py)。在隔离环境运行了 MCP 和 SDK，全部银豹响应均为合成数据。未登录生产账号或核验实际权限。

**建议保留 `p9-pospal` 作为 Pixie 和其他 agent 的共同入口。** 借鉴上游把网页请求、业务判断和工具入口分开的做法。优先补营业概况、库存流水和充值明细查询。既有即时调价仍是首个计划开放的写入流程。桌面客户端与官方 Open API 继续暂缓。

## 哪些操作可以借鉴

以下按 P9 要完成的任务比较，覆盖清单中 14 项历史预选及首页整体概况。每个接口都还要核对 P9 门店、实际返回字段和当前角色。[已实现的命令](operations.md)以本仓库 `./p9-pospal capabilities` 为准。

| 清单与任务 | 上游能提供的参考 | P9 实现和验收要点 |
| --- | --- | --- |
| H01 整体概况、S01 营业概况 | [按时段读首页指标](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/service.py#L575-L598)，[解析指标卡片](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/parsers.py#L195-L214) | 以 London 时区定义今日、昨日和本周，逐店列出范围和数据来源。分别比对销售额、营业实收、笔数。区分当天进行中的数据和已完结日，单店缺失须明确标出。 |
| L01 登录与会话恢复 | [登录及会话检查](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/client.py#L116-L204) | 保留账号和工号两种登录，明确登录身份与目标门店。只读会话失效后可按原身份恢复并重新验店。拒绝访问时停止。 |
| P02 商品资料、P04 规格 | [商品检索、建档、更新](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/products.py) | 现有 `products` 逐店核对主码、副码和详情。新增规格还需确认所属商品组、初始库存和复制到哪些店。 |
| P08 调价单、P14 状态调整单 | [修改单个商品的售价和启用标记](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/products.py#L85-L108) | 不足以证明原生调价单、等级价、定时启停的完整流程。保留 `prices impact`、`prices plan` 与独立回查。生产写入尚未开放。 |
| P17 库存、P20 变动明细、W01 同店规格间转库存 | [库存与变动历史](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/service.py#L377-L435)及[库存上下限](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/stock.py#L80) | 先按同一门店、两个不同 SKU、相同计量单位核实数量。验收要看来源扣减、目标增加、合计守恒及两笔关联流水。未发现同店转规格工具。不能以跨店调货、设上下限或两笔独立改数代替。 |
| P37 采购、P38 货流、P39 出入库明细 | [采购单查询](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/reports.py#L146-L164)、[货流列表](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/service.py#L437-L470) | 列表用于检索。采购建单、确认、部分收货、关联入库和库存核对各有独立前提。逐行核对采购单、实收与赠品数量、货单及流水。 |
| M04 会员、M24 充值明细、W02 会员赠送储值 | [会员资料维护](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/customers.py#L72-L89)、[充值汇总及按支付方式筛选明细](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/reports.py#L64-L100) | 先唯一确定会员和储值账户。分列实收本金、赠送额、支付方式。区分刷卡、现金及其他实际渠道，缺失时标未知。纯赠送应验证实收为零，不推断支付方式。未发现赠送入账工具，不能直接改会员余额。 |

### 对 P9 影响最大的差异

1. **多店范围。** 上游[部分查询取逗号前的第一家店，未知名称回退默认店](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/semantic/shops.py#L33-L42)，[MCP 复用一套账号](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/deps.py#L13-L33)。P9 必须逐店给出核验结果。两家店指 RR 和 CW。即使用 London 登录，也不能自动汇入 London 的数据。
2. **商品识别。** 上游[精确条码没命中时可能返回首项](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/service.py#L185-L203)，[语义库存查询取第一条并用真值选库存字段](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/semantic/service.py#L59-L85)。P9 保留[详情逐条核验](../p9_pospal/skill/web.py)，模糊候选仅用于展示。库存为零、缺失、虚拟库存与未跟踪要分开。分页未完成时保留已核实结果，退出码为 2。
3. **汇总口径。** 上游[用运行机器的本地日期生成默认区间](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/semantic/datetime_range.py#L6-L15)。[业务汇总包装](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/semantic/service.py#L160-L182)可把缺失的指标映射为空对象并返回成功。P9 要检查时区、业务成功标记和必需字段，避免把失败解释为零营业额。
4. **操作结果不明。** 上游[可将会话 Cookie 写入文件](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/client.py#L116-L139)，[遇到登录页会重新提交部分 POST](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/client.py#L222-L245)。P9 只在内存中保存会话。写入响应不明时查原日志、单据、流水和余额，不重发。工具可见性、门店权限和当次授权分别判断。

## 工具数量如何理解

按 [8 个工具模块](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/__init__.py)、[默认与高级配置](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/profile.py)及[上游注册测试](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/tests/test_mcp.py)逐项核对。共 49 个注册声明，默认可见 42 个，另 7 个为高级工具。默认集合中有 16 个工具的说明明确标注写入。精简工具列表仍需独立的授权检查。数量包含重复查询和外卖场景，不能换算为 261 项清单的覆盖率。

| 模块 | 默认 | 仅高级 | 标注写入 | 与 P9 的关系 |
| --- | ---: | ---: | ---: | --- |
| [会话](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/session.py) | 1 | 1 | 0 | L01 登录状态 |
| [面向业务的查询](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/semantic.py) | 8 | 0 | 0 | 营业、库存、销售和补货建议等，部分与底层查询重合 |
| [商品](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/products.py) | 4 | 2 | 3 | P02，部分涉及 P08、P14 的字段 |
| [分类](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/categories.py) | 4 | 0 | 3 | P03 商品分类 |
| [会员](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/customers.py) | 6 | 0 | 3 | M04 会员资料 |
| [库存](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/stock.py) | 2 | 2 | 1 | P17、P20、P30、P38 |
| [报表与供应商](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/reports.py) | 6 | 2 | 1 | 营业、销售、充值、网单、采购单和供应商 |
| [外卖](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/mcp/tools/waimai.py) | 11 | 0 | 5 | 与 T17–T19 部分相关，独立评估平台适用性 |
| 合计 | 42 | 7 | 16 | 以业务动作逐项验收 |

## MCP 与 Python SDK 离线实测

使用 CPython 3.12、FastMCP 3.4.3 和 MCP Python 1.28.1。上游 33 项离线测试通过。独立子进程通过 stdio 返回默认和高级两套工具清单，数量与源码统计一致。将 HTTP 请求交给内存模拟后台，禁用外部网络与会话写盘。单轮调用 51 次，覆盖 31 个工具，含模拟写入、回查和异常响应。

- 单店查询可读出库存表及 HTML 变动明细。仅返回 `stockChangeLogs` 数组时，即使有记录，工具也会返回空列表。
- 同时传两家店时只取得第一家的指标。单独查第二家店时，指标可以属于第二家，返回店名仍可能来自登录店。传入未知门店也会取得默认店的数据。
- 只传条码前缀时，条码详情和语义库存工具都返回了第一条相似商品。营业汇总请求遭模拟拒绝时，语义层仍返回成功及空指标。
- 给一次商品保存返回登录页，观察到两次模拟保存。未核实原操作结果前，不应把上游的通用提交逻辑接入生产写入。

[Python SDK](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/__init__.py) 可直接导入 `PospalClient`、`PospalService` 和 `PospalSemanticService`。用安装后的包成功调用了 [list_tickets](https://github.com/ironfrancis/FastPospalMCP/blob/f091e74423259384d4d2c2ce897ad5ddbaa4e168/fastpospal/raw/service.py#L758-L806) 读取合成销售单据，当前 MCP 没有这个工具。上游要求 Python 3.11+，需与 P9 CLI 的 Python 3.10 基线隔离。构建出的 wheel 缺少控制台入口所需的顶层 `server` 模块。从源码目录用 FastMCP 启动 stdio 服务可用。

## 原评估时的开发顺序

以下是接入前的评估记录。当前 CLI 已落地的 profile、查询和逐店实测结果见[只读查询](queries.md)。

1. **先做可核对的读操作。** 建议从 `sales summary` 开始，用同一门店、同一营业日比较首页 H01 与报表 S01。P9 Staff 快照 `2dd803f` 的 `backend/app/pospal/sales_acquisition.py` 已将实收与销售额分列，另核对冲销、退款、充值本金和赠送。它使用营业报表，上游使用首页指标，二者需要独立对账。再增加 `stock history` 和 `members recharge-history`。这些是拟议命令。
2. **对齐 P9 已有实现。** 本仓库提取自早期 [P9 skill 版本](coverage.md)。另核对了 `p9_skills` 的 `473b7cd` 快照。其 `p9-pospal-web/scripts/query_products.py` 已有单次 London 登录、按店核验、库存与折扣查询。当前 CLI 仍逐账号登录，商品输出未包含库存。迁移前分别验证独立工号与总部代查，禁止失败后自动换身份。
3. **为写操作设置单独验收。** 优先沿用 P9 原生调价单。采购和跨店调货可参考新版 skill 的 `ops_purchase.py`、`ops_transfer.py`、`ops_stock.py`。其中调货明确限制为不同门店。会员模块也未提供充值任务。W01 和 W02 各需核实原生业务流程、防重复机制及独立回查，未核实前只做查询和预览。

若以后需要 MCP，CLI 和 MCP 调用同一组 Python 业务函数，共用门店校验、按次授权和审计。维持 CLI 标准库可运行，不在本项目常驻第三方服务或增加生产依赖。
