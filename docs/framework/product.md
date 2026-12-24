# Kx 产品需求与设计决策

2026-12-24 · 首个完整版本的范围。当前交付为设计、实现规格和独立实验。产品可用性按候选版本和已通过的能力声明判定。

**产品承诺**　一个使用 C# 的团队可以从新模板或已有工程开始，用相同的应用服务完成本地测试、接入 Cloudflare、定位拒绝、升级和故障恢复。业务代码只在选择不同语义时改变，例如从单库提交改为跨对象查询。换一份相同能力的适配器只改组合根和资源映射。没有要求接入整套框架的基础包。

[逐项用户需求](requirements.tsv) 规定 42 项新增验收条件。[已有模块合同](README.md) 的正常、边界、失败、性能与兼容向量继续执行。每行的 case 是回归入口，完整交付取模块页、[联合用例](gates.tsv)与[端到端场景](flows.tsv)约束的并集。

## 用户、问题与产品边界

| 目标用户与现状 | 完成任务的可见结果 | 拒绝条件 |
| --- | --- | --- |
| 第一次使用的业务开发者往往先要写适配器才能看见第一条响应 | 按 [Boot](boot.md) 在无业务凭据的目录运行 Shop，得到 `order 42`；用同一工具运行 app 切片，查看时钟来源 | 最小应用强制访问云、模型、数据库，或解释报告执行 Main |
| 已有 .NET 工程维护者需要保留原构建、依赖和资源所有权 | 指定原项目，先手装一个服务，再添加生成器。比较两次结果、错误位置及资源释放。移除新绑定可恢复原路径 | 工具改写原工程、扫描未选择的程序集、服务两次释放或自动取得处置权 |
| 订单团队希望只写一次查询和提交逻辑 | 手写 SQL、生成 DAO 与仓库接口按同一组数据比对。D1、DO 和本地能力在部署前明确。能够回答写入是否成功、该读哪一代数据 | 重试未知写入、错租户、缺口被报为最新或在不同库之间承诺单事务 |
| API 与客户端维护者需要滚动升级 | 静态契约同时驱动服务端与消费者。旧客户端继续读，字段错误有路径，对象改变版本后不会拼接两次下载 | 私有字段被访问、请求错误发给另一次调用、已提交响应再写头 |
| 值班与发布人员需要在不触发业务的情况下查明故障 | 可定位候选配置来源、就绪失败项、未决意图、作业版本、会话与费用。支持按原键核对及恢复 | 查询产生外发、推进任务、泄漏凭据、跨租户观测或增计费用 |
| 库与平台维护者需要独立升级 | 使用公开契约包验证一个模块。工具链可从干净目录重建，兼容证据与实际上传资产一致 | 以本地替身签收云能力、删掉失败样本、锁与编译器不一致 |

Kx 提供执行与开发基础设施。订单规则、付款判定、租户分配、计价策略、模型选择和审批权限由接入方显式给出。示例中的 Shop、库存和工具调用是验收数据。默认不申请资源、不发真实通知、不连接模型、不执行数据库回档。应用指定业务策略，框架负责校验能力、隔离上下文、执行既定规则、返回可操作错误与保留必要证据。

## 谁负责业务组合

[场景清单](flows.tsv) 的 `owner` 指定唯一责任模块，`gates` 仅列完整验收前置。Core 只交付作用域、上下文和装配合同，并提供 F01 身份与截止证明。Core 的独立签收不依赖任何联合验证，不因 F01 排在首位而负责上层应用。

| 场景 | 组合验收负责人 | 验收重点 |
| --- | --- | --- |
| E01、E02 | Aop、Reliability | 受保护读取与单资源提交 |
| E03、E04 | Rpc、Integration | 双传输流和带过期扫描的可靠聚合 |
| E05、E06 | Harness、Providers | 恢复工具调用和跨请求资源隔离 |
| E07、E08 | WASM、Execution | 编译与宿主资格、进行中作业的升级 |
| E09 | CI | 文档迁移单独验收 |
| E10–E22 | 按场景清单逐项交接 | 业务组合只在各参与模块提供相应证据后运行，不给主包加反向依赖 |
| E23、E24、E25、E26 | Parallel、Governance、Credits、Usage | 多 Worker 分群、限额、共享权益和独立成本复核 |

## 按需安装与功能交接

从一条业务操作选根项目，取 [框架直接引用表](packages.tsv) 的传递闭包。下表省去 `Kx.` 前缀。收到某项传递引用不会启用新行为。应用必须显式登记策略、端口和能力，启动前核对所需的声明与版本。无默认提供者时按领域合同拒绝装配。业务代码不应为了库的拆分增加分派分支。

| 用户任务 | 最小边界 | 单独选择的能力与旧用例交接 |
| --- | --- | --- |
| 现有服务接入 | Core 管作用域、调用上下文和资源所有权 | Boot 只在选择静态应用根时使用，Boot.Tool 在工程外运行。Aop 只包围被选入口。C15、BT12、A17 |
| 规则和输入 | Configuration、Validation、Security 都能分别只依赖 Core | Cloudflare.Configuration 读宿主输入。格式化由消费端决定，身份适配器由宿主提供。CFG12、VAL11、SEC12 |
| 可替换缓存 | Cache 接定制实现或独立读穿 | Cache.Memory 与 Cloudflare.Cache 分开安装，CA11 内存默认还需应用声明。CA13 核对只装 KV 时无本地实现 |
| 模型与编译 | Serialization 可独立使用，运行时不引 Roslyn | Generators 与 Analyzers 可各自安装。领域贡献静态特性，SQL 保留专用生成器。J-Isolation、G16、N15 |
| SQL 与仓库 | Sqlite 可独立构造查询。Data 提供单资源工作单元。Repositories 提供接口和行映射 | 本地或云执行器另选，Data.Reliable 接原子意图。S7、DA08、RP04 保留原合同 |
| 租户与分片 | 单资源继续用 Data。多目标目录装 Data.Routing | 按键分库分表再装 Data.Sharding。RT01–08、SH01–10 验无回落、表组、批读和整桶迁移。目录不隐式开多个连接 |
| 跨对象读与部署 | Data.Projection 接收版本化更新，和分片互不依赖 | DA14、RP17、S9 在 E14 汇合。S8、DA10–12 的部署和恢复交给独立 Data.Migrations，BT12 仅转发。E12、E18、E22 保留工具回归 |
| 平台与存储 | Cloudflare.Runtime、Providers 分别拥有平台端口与对象语义 | 具体适配按需选 Cloudflare.Runtime.SharpFlare 和 Providers.Cloudflare。数据库另走 SQL 端口，管理 API 移交 Cloudflare.Management。CF5、CF10–15 归 F39 |
| 请求、连接与流 | Http、SignalR、Rpc、Streaming 可分别使用 | Rpc.Http 或 Rpc.SignalR 提供普通调用。流式调用才装 Rpc.Http.Sse 或 Rpc.SignalR.Streaming。F12–F15 仍覆盖取消、断线和双传输 |
| 事件、恢复与重试 | Messaging 定义信封，Reliability 持有原子记录，Resilience 管重试策略 | 队列桥与 SQL 日志适配按宿主选择。MSG20、REL23、RS16、F17、F18 防止重复重试和提前确认 |
| 作业与批处理 | Execution 管持久状态和租约。Scheduler、Batch 各自只需 Core | Scheduler.Execution、Batch.Execution 由持久场景显式接入。EX22–27 与 SC01–05、BA01–05 同时保留，EX29 核对扩展提交 |
| 集成流 | Integration 处理消息路由、变换与拆分 | Integration.Reliable 增加可靠转发，Integration.Groups 增加持久聚合与超时。IN17、IN18、IN25 对照 |
| 诊断与费用 | Diagnostics 管本地信号，Usage 记录计量 | Diagnostics.Health 不要求导出器，Diagnostics.OpenTelemetry 另装。Usage.Pricing 负责价格和费用核算，Usage.Cloudflare 对接调用事实。DG-11–14、US-12–22 |
| 并行计算 | Parallel 提供分片规则、归约与预览 | Parallel.Execution 组合持久任务。Parallel.Cloudflare 适配 Worker 调用。PL01–16、EX30–32、REL24–25、MSG21 |
| 多租户保护 | Governance 管并发许可与用量窗口 | Governance.Cloudflare 落到单池对象，外呼保护仍归 Resilience。GV01–13、RS17 |
| 预付权益 | Credits 独立预留、扣减、退款与对账 | Credits.Cloudflare 在钱包对象内事务提交。CR01–16。自营订阅适配由应用持有 |
| 模型与代理 | AI 负责模型协议，Harness 负责会话和工具策略。AI.Retrieval 只需 Core | 云检索与模型供应商分装。AI.Mcp 承接 AI-05，远端调用按 MC01–05。持久会话用 Harness.Execution，异步审批再装 Harness.Approvals。AI-18、HA-18 |
| 验证与发布 | Testing 只供独立消费者。WASM 和文档 CI 不发行运行库 | T12、W9–10 和 DX03 分别检查进程、部署与项目引用。文档通过不替代运行环境资格 |

**迁移顺序**　先冻结旧入口的输入、输出、错误与次数，再分离项目和公开接口。每次只替换一个提供者，同一套调用分别跑最小根和扩展根。新旧编号并行保留。撤掉扩展后重建最小根，旧数据、待处理任务和未决提交仍可读且有归属，方可移除旧注册。涉及写权切换的路径先封写、对账、换代后再放行。旧端不得与新端同时宣告写权。

## 哪些承诺先兑现

P0 在对应基础能力交付前阻断使用。P1 标识需要显式安装或启用的扩展。在完整版本中两者均须通过。P1 尚未通过时，不登记该扩展、模板入口或能力。优先级表示功能范围，严重度取决于故障后果。任何已开放能力造成数据损坏都必须停止该路径。

| 交付范围 | 必须看见的结果 | 集成验收 |
| --- | --- | --- |
| 独立库 | Core 手写调用、依赖所有权、上下文传播、异常与取消可复现。一个主包不引入宿主包或上层测试资产 | 各模块 M1–M4 单独裁定。Core 不等待模板或联合用例 |
| 本地开发 | 最小工程和既有工程都可构建。默认值可替换、可解释；插件失效可发现。六个切片在各自模板或独立夹具中以原生宿主启动 | E01、E07、E09、E10、E15。引入真实 Worker 的步骤另有 N 和 C 证据 |
| 在线业务 | 受保护请求、双向通信、取消与版本化文件、单库下单、消息交付和跨对象查询可用 | E02、E03、E06、E11、E14、E16 |
| 持久工作与运维 | 聚合、工具审批、旧版本续作、故障回档、用量与就绪诊断在重启后能核对 | E04、E05、E08、E12、E13、E17、E19、E20 |
| 容量与独立部署 | 目录与分片按需引入，迁移可接管，运维清单与 Worker 分开授权 | E18、E21、E22 |
| 分布式计算与商业履约 | 失联后仍不超发、增量不重算未变输入、跨 Hub 一次核销与实际成本逐项可查 | E23、E24、E25、E26 |

各范围可并行研发。局部通过只允许声称该范围和环境的结果。完整产品必须在同一候选中覆盖全部 26 个场景和 42 个模块的消费断言。已验证的生产版本不会因新候选失败自动失效。若故障也能在旧版复现，旧版的受影响能力同时撤回。

## 重新对齐 Spring 的取舍

以应用作者看到的行为为评审单位。源码和对应测试固定到各模块 Plan 的最后一节。下表规定在 C#、AOT 和 Worker 环境中如何转化这些行为。

| 参考和用户预期 | Kx 的设计选择 | 关键反例 |
| --- | --- | --- |
| [Boot 自动配置和条件报告](https://docs.spring.io/spring-boot/reference/using/auto-configuration.html) | [Boot](boot.md) 管默认项退让，[Generators](generators.md) 管静态首选解析，[Configuration](configuration.md) 单独解释实际配置来源 | 两个首选、改变文件顺序、错误来源和缺失插件。编译报告不冒充运行时配置快照 |
| [容器生命周期](https://docs.spring.io/spring-framework/reference/core/beans/factory-nature.html) 与 [代理调用边界](https://docs.spring.io/spring-framework/reference/core/aop/proxying.html) | [Core](core.md) 按所有者清理，[Aop](aop.md) 只拦截显式代理入口。自行转接口仍不能获得代理语义 | 外部服务双关、自调用跳过授权、方法验证失败却再次执行目标 |
| [Spring Data 仓库](https://docs.spring.io/spring-data/commons/reference/repositories.html) 与 [事务传播](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/tx-propagation.html) | [Repositories](repositories.md) 生成强类型查询，[Data](data.md) 管租约与版本，[SQLite](sqlite.md) 管语句和原子条件。跨库投影有独立水位 | 陈旧写、未确认提交、回档后重发、已删除记录被旧事件复活 |
| [MVC 范围请求](https://docs.spring.io/spring-framework/reference/web/webmvc/mvc-range.html) 和 [用户目的地](https://docs.spring.io/spring-framework/reference/web/websocket/stomp/user-destination.html) | [HTTP](http.md) 根据条件决定响应，[Providers](providers.md) 打开准确版本，[SignalR](signalr.md) 逐连接复核身份 | 元数据读取后被覆盖、撤权后收到通知、公开投影执行私有 getter |
| [Spring Integration](https://docs.spring.io/spring-integration/reference/) 与 [Spring Batch](https://docs.spring.io/spring-batch/reference/) | 线路先验兼容、作业只读查验、租约与持久意图分开。外部确认与业务完成分开记录 | 查询领取任务、确认丢失后二次调用、滚动升级使旧任务失去消费者 |
| [Spring AI 模板](https://docs.spring.io/spring-ai/reference/api/prompt.html) 和 [Actuator](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html) | 模板在出网前校验，观察端只查状态，审批和持久执行继续按 [Harness](harness.md) 的专门运行协议。健康、就绪、用量各自受权 | 观察者重连执行工具、导出失败掩盖业务故障、状态查询增加外部费用 |
| [Boot 测试切片](https://docs.spring.io/spring-boot/reference/testing/spring-boot-applications.html) | [Testing](testing.md) 固定替换目标、独立构建、完成协议及生产产物检查。Boot 工具只在开发机运行 | 替换未匹配却增加新服务、进程退出零但测试没有完成、默认 apphost 失败 |

## 从安装到维护，应用作者需要做哪些决定

将 [Spring Boot 的 starter](https://docs.spring.io/spring-boot/reference/using/build-systems.html)、[自动配置的条件退让](https://docs.spring.io/spring-boot/reference/features/developing-auto-configuration.html)、[按领域切片](https://docs.spring.io/spring-boot/appendix/test-auto-configuration/slices.html)及 [Spring Modulith 的依赖验证](https://docs.spring.io/spring-modulith/reference/verification.html)落实到以下用户操作。Kx 使用显式项目和构建期解析，没有 JVM 运行时扫描。应用指定业务接口、策略、授权范围和部署资源，框架负责装配顺序、版本匹配、错误归属、取消与清理。只有跨物理资源、外部效果未知或缺少必要能力时，应用才需要改变业务流程或走人工核对。

| 从哪里出发 | 首次成功与加装能力 | 变更和恢复时必须能看见的结果 |
| --- | --- | --- |
| minimal 或已有工程 | 用原入口借入现有服务，显式提供者覆盖同键默认项。根工程隔离测试源文件和测试程序集，既有版本管理策略继续生效 | 对照构建解释与运行时配置预检。默认项未构造，显式选择的工厂和校验链一致。旧工程撤出测试接入后仍由原入口启动 |
| web | 订单方法、授权资源、校验规则各声明一次。加 RPC、Hub 或 Worker 时，入口复用操作标识和业务声明。传输层只做资源提取、解码、投影和终态处理 | 必需生命周期跟随所选根。web 切片不启动无关后台服务。入参错绑、无权、缺少必须的 hook 在业务调用前可定位。可选字段升级后新旧客户端并存 |
| data | 本地订单查询和回滚后加可靠提交。Local、D1 与 SQLite DO 共用业务命令，切换提交适配、绑定和迁移清单。主库写与会话续读、投影可见性分别报告 | 读者能区分已提交、未确认、投影未追上。恢复后同键重取原结果，列表顺序与权威库相同。跨桶操作显式走迁移或投影。恢复工具在宿主外运行 |
| worker 与 jobs | 入口只登记绑定、处理器、作业定义和调度规则。可靠转发保留原始请求，分区进度属于具体运行 | 丢应答后能按原键核对。重复部署不重排旧槽。停收后能分页找到暂停和待核任务，再决定是否可撤旧定义 |
| ai | 本地脚本模型先跑通工具循环，按需增加持久化、审批和 MCP。调用方无需构造持久帧或猜待办键 | 审批人重启后仅凭授权身份列出待办。权限或工具定义变化阻断旧批准。显示已确认和待核费用，遥测重试不重复业务调用 |

模板的原样运行、显式替换、注入故障、冷启动恢复、删除扩展后再构建分别取证。一个模板的通过不能代表另一个模板。每次只替换一个因素，保留解释报告、入口计数、首次提交与恢复后的状态差异。云环境缺失时只能认定本地能力。

## 组合规则的来源和适用范围

* [Spring Modulith](https://docs.spring.io/spring-modulith/reference/verification.html) 约束依赖方向和公开接口。Kx 以直接项目和独立消费测试表达，额外检查不成环的隐式引用。发布层参考 [NuGet PackageReference 的资产控制](https://learn.microsoft.com/en-us/nuget/consume-packages/package-references-in-project-files#controlling-dependency-assets)，将编译工具、运行时库与独立工具分开核对。
* [Spring Boot 外部配置](https://docs.spring.io/spring-boot/reference/features/external-config.html)提供来源优先级参照。[Spring Validator](https://docs.spring.io/spring-framework/reference/core/validation/validator.html)提供直接验证入口。[Spring Cache](https://docs.spring.io/spring-framework/reference/integration/cache/strategies.html)将声明与提供者分离。Kx 仅允许显式输入和静态组装，业务授权不依赖具体传输或缓存命中。
* 数据库路由按 [Routing](routing.md) 对照 Spring，分片转由 [Sharding](sharding.md) 对照 ShardingSphere，部署工具按 [Migrations](migrations.md) 对照 Flyway 和 Liquibase，跨库读模型由 [Projection](projection.md) 单独证明。既不让普通仓库持有部署权限，也不承诺跨 DO、D1 或分片的全局原子提交。
* 其余领域的具体取舍和偏差以[各模块页](README.md)的固定源码、对应测试和可复现输入为准。新增跨模块功能先验证公共契约是否足够。涉及取消、代际、租约或未知提交的修改须先补原提供者的反例，再重跑所有使用该承诺的路径。

## 默认行为与可观测结果

1. **开始使用。** 新目录按 Boot 标准树创建。已有项目明确给路径，绝不选择目录中碰巧出现的第一个项目。构建和解释失败只显示本次诊断。提示含操作、定位、稳定编号和修复动作，禁用旧报告。支持直接手装，未安装 Boot 的调用者不承担自动装配依赖。
2. **一次请求。** 从核验过的入口生成上下文和唯一资源集合，经授权、一次校验再访问缓存或资源。失败投影仅取公开字段。取消后不启动新的效果，已派发操作仍须结算。读取可以在显式许可下回源，写入未知必须保持待核。
3. **一次持久提交。** 普通 CRUD 与可恢复写入入口分离。操作身份、数据身份与请求 trace 独立。同一事件的重复交付可以多次，业务已确认的效果不得重复。跨对象订单以 DO 为权威、D1 为查询模型的约定只在显式选择该组合时适用。查询未追上指定版本时点查最多回源一次，列表返回 Pending 与空结果，不扇出查询所有对象。
4. **一次排障。** 支持按可公开的编号和代际定位。读取就绪状态、流水、任务或用量不得越权或重放。报告禁止包含原始凭据、机密配置、模型私有内容及未经投影的业务对象。可由受权操作者持原键重新核对，状态查询不能代替审批。
5. **一次升级。** 在发布前比对公开 API、生成声明、诊断编号、序列化字节、schema、持久帧、CLI 报告、宿主导入和实际资源映射。兼容新增先放读端，再放写端。破坏性变化需要新版本、迁移、明确拒绝旧写及回滚演练。旧消息与持久任务未终结前保留对应读取与处理能力。无法读取新状态时隔离写入并保持可诊断，禁止盲目降级。

## 面向商业应用的 Cloudflare 执行路径

ArcForges 的验收对象是从已授权的 CRM 事件产生可复核的人群，按时交给营销自动化，事后能说明换了哪一批、用掉什么资源、为何付费或免单。数据导入要能从页边界恢复。面向应用作者有三种独立选择，分别是纯规则、有状态运行和付费服务。普通应用不需要钱包、管理令牌、分片协议或外部账单服务。只在组合根装配选择的能力，规则源码在本机和 Worker 共用。当前交付只含 C#，以 SharpFlare.Sdk 0.2.1、NetWasm 0.17.1 的 net10.0-netwasm 为准。未来 WASI 宿主复用可移植契约，另过能力、字节和故障探针。本期不增加另一套运行时、编译器、GC、SIMD 或平台绑定。

| 应用提出的要求 | 负责交付的现有或新增项目 | 明确的边界和失败结果 |
| --- | --- | --- |
| 同一条分群定义可预览、排队、恢复、取消、更新 | [Parallel](parallel.md) 负责规则、分片和合并，Parallel.Execution 负责跨分区依赖及发布，Parallel.Cloudflare 接实际路由 | 只发布封版结果。源水位、算法、抑制名单或同意状态变更时重验依赖。过期代次、未停止的旧执行和部分输出不能触发营销 |
| 定时、批量导入和故障后继续 | [Scheduler](scheduler.md) 计算时槽，[Batch](batch.md) 交接页，[Execution](execution.md) 拥有单个任务的租约、重试及恢复 | 一次持久重试只有一个所有者。[Reliability](reliability.md) 交付本地原子写与待送记录，[Resilience](resilience.md) 保护外呼。跨对象使用幂等回执与补偿 |
| 忙时限制资源，跨租户保持可用 | [Governance](governance.md) 和 Governance.Cloudflare 把并发票和窗口交给受信池；[Cloudflare](cloudflare.md) 与 [Providers](providers.md) 用平台现有能力 | [平台限制](https://developers.cloudflare.com/workers/platform/limits/)是上界。按数据所属分区投递，地区提示不保证落点。硬驻留要求无法证明即拒绝。Kx 只控制在途量、页、请求和字节预算。[消费者扩缩](https://developers.cloudflare.com/queues/configuration/consumer-concurrency/)和实例供应归平台 |
| 能追问为何变慢以及重试花了多少钱 | [Diagnostics](diagnostics.md) 关联追踪及性能，[Usage](usage.md) 与 Usage.Cloudflare 保存有来源的实际消耗，Usage.Pricing 独立重算，[Management](management.md) 在受控环境核对 | 不再建平行的 Observability 包。诊断可采样，收费凭证不可依赖采样。一次调用只有一个 CPU 总量，多片同批只留关联，缺测公开标记未知 |
| 自营各 Hub 共享权益且不影响商户 | [Credits](credits.md) 与 Credits.Cloudflare 只做通用权益和账务。Paddle、套餐和结算政策在私有 SaaS | Billing Hub 对外提供的账本与自营应用分部署、身份、凭据、存储和对账任务。相同租户或业务号也无权跨账。没有自营应用适配时，框架不上报客户数据、不发起扣款 |

**验收数据。** 使用合成记录重现真实业务约束。冻结 asOf、同意版本、手工排除、来源清单、规则版本与租户。按稳定客户号折叠跨片重复，取截止前最新有效事件，同版本冲突拒绝。拒绝联系优先。预览不可直接投递。发布前重新校验授权，变化则作废本次投递许可，构造新快照。自动化只用封版清单和幂等接收键，对端回执未知先核对。静态汇总与商业履约分离，营销发送另取授权，不能因重放汇总而再次发送。

**商业边界。** 默认套餐不增加按 CPU 收费项。用户明确选择付费计算才按已同意的上限预留。空输入、已证全复用和预览免费，增量仅计新增的合同工作。若合同要求独占算法 CPU，但只有 [调用级日志](https://developers.cloudflare.com/logs/logpush/logpush-job/datasets/account/workers_trace_events/)，拒绝开通。失败尝试仍计入平台成本。确认无履约才释放，结果未知保留待查。客户自带模型密钥的用量可观测，禁止重复转售。终局后退款用反向分录。

每月预付 20 美元、100 万 Credits 是敏感性样本。L1、L2、L3、L4 的预算分别是 100、1000、10000、100000 CPU 毫秒，每次分别模拟 1、10、100、1000 Credits。四档在满用时同为 1 亿毫秒，调用次数、数据库写入和并行成本不同。只有平台允许且预算覆盖时才准入相应任务，绝不把等级解释成平台保证。真实价目默认禁用。E26 用完整月度发票与高分位业务组合验证，按批准的合同版本、风险准备、目标毛利及生效周期开启。缺任一项维持关闭，额度试验不能发布价格。

## 参考实现如何约束验收

[Grafbase 在 Workers 上的案例](https://blog.cloudflare.com/powering-platforms-on-workers/)提供平台背景。另按当前源码的 [构图](https://github.com/grafbase/grafbase/blob/b8223903090f38b50d74c6678656d90d4e8dadb7/crates/engine/src/prepare/operation_plan/builder.rs#L71-L100)、[执行状态](https://github.com/grafbase/grafbase/blob/b8223903090f38b50d74c6678656d90d4e8dadb7/crates/engine/src/execution/operation/state.rs#L74)和 [nested_join](https://github.com/grafbase/grafbase/blob/b8223903090f38b50d74c6678656d90d4e8dadb7/crates/engine/query-solver/src/tests/entities.rs#L40) 设计双父就绪测试。就绪依据是两个不同的有效父回执。重复回放其中一个永远不能放行。案例不证明当前源码能直接在 SharpFlare 上运行。

[Cloudflare 的 Pumpkin 移植](https://blog.cloudflare.com/rust-workers-emscripten-target/)展示了对象状态与协作式让出。对读 [上游调度](https://github.com/Pumpkin-MC/Pumpkin/blob/a8c53eb2b9196e78d009722a5d54318fc53158da/crates/pumpkin-world/src/chunk_system/schedule.rs#L418)及 [恢复](https://github.com/Pumpkin-MC/Pumpkin/blob/a8c53eb2b9196e78d009722a5d54318fc53158da/crates/pumpkin-world/src/chunk_system/tests.rs#L68)、[取消](https://github.com/Pumpkin-MC/Pumpkin/blob/a8c53eb2b9196e78d009722a5d54318fc53158da/crates/pumpkin-world/src/chunk_system/tests.rs#L297)。E23 注入让出后重启、取消后父回报，恢复点必须持久，已取消分支不得充当成功输入。只研究行为，不移植 JSPI、线程运行时或游戏源码。

分布式调度以 Ballista 为主。DataFusion 约束流式批量和内存，Rayon 只约束分割和归约接口。Timely、Differential 与 [Materialize 的索引复用](https://materialize.com/docs/fundamentals/concepts/arrangements/)用于确定何时可见、何时撤回和重用哪些输入。本期支持有界快照的增量更新，不承诺任意无限流。Temporal 约束持久历史和失租，APISIX 约束限额作用域，workers-rs 用作桥边界对照，OpenMeter 约束权益和余额重放。各模块分别锁定源码、上游测试、Kx 反例和许可证。Grafbase 为 MPL-2.0，Pumpkin 为 GPL-3.0-only，均限行为研究。RipGit 与 AGPL 依赖排除。工具、运行时和产物的不同授权必须分别通过 [WASM 发布检查](wasm.md)。

## 可量化的质量边界

- **上手与改造。** 在预装锁定 SDK、工具和本地包源的干净工作区，六种模板各生成一次。首次成功不要求编辑生成文件、填写真实云凭据或手工添加注册。手工改动生成物、调用外部生产服务、复用上次成功输出的次数均为零。既有工程的源文件和项目文件在只读解释前后摘要相同。
- **正确性优先。** 错租户结果数、越权业务调用、丢失的已确认写、为未知操作发起的新重放、结束后活跃的框架句柄均为零。未知结果保留原状态与核对入口。声称支持的路径出现任一违反即阻断。
- **兼容与成本。** [Testing 的性能裁定](testing.md) 给出样本数和复验阈值。无基线时保留手写对照与绝对数，不承诺未经测量的延迟。模块预算更严时采用更严的值。模块版本、平台限制、数据量和环境随结果提交。
- **部署。** [当前 NetWasm](wasm.md) 只使用 N。云端 C 验证相同原件。独立数据库、普通托管、NativeAOT、浏览器消费者按实际角色保留。可替换边界为公开端口、编译器导入、宿主桥和资源生命周期。未来编译目标不进入当前交付清单。
- **可维护性。** [项目直接引用表](packages.tsv) 是运行时边界，需求与集成协作不能添加反向引用。每个模块可以先写自己的消费者和独立反例。问题修复必须回到拥有该行为的模块，并在最小调用和跨模块用户路径各复跑一次。
