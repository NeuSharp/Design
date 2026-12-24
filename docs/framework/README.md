# Kx · 面向 C# WASM AOT 的模块化企业框架

新专项从 [Parallel](parallel.md) 开始，按需增加 [Governance](governance.md)、[Usage](usage.md) 和 [Credits](credits.md)。Cloudflare 按负载分配实例。应用只登记计算定义、资源与策略，无需编写线程调度器。

**先读[产品需求与交付条件](product.md)** · [42 项用户结果与验收追踪](requirements.tsv) · [26 条跨模块场景](flows.tsv)

设计基线为 2026-12-23。目标是覆盖 Spring 企业生态的装配、应用入口、数据与事务、通信、可靠执行、集成、AI 与测试能力。首选 Cloudflare，运行时按需装配。标准协议、官方客户端和经验证的宿主实现优先。每个模块按下表独立审查。SQL 是优先验证的数据边界。租户与角色模型、计费、业务工作流和企业 Agent 产品由应用拥有。

**建议阅读顺序**　先看 [Core](core.md) 和 [WASM 实测与限制](wasm.md)，再沿任意一条用例读下去。追踪一次写入时读 [SQLite](sqlite.md) → [Reliability](reliability.md) → [Execution](execution.md)。追踪一个可取消响应时读 [Streaming](streaming.md) → [Rpc](rpc.md) → [SignalR](signalr.md)。看完后按 [联合用例表](gates.tsv) 返回发生约束变化的底层模块。

## 一个应用作者看到的框架

设计参照 [Spring Boot 的自动配置](https://docs.spring.io/spring-boot/reference/using/auto-configuration.html)、[Spring 的事务边界](https://docs.spring.io/spring-framework/reference/data-access/transaction.html)和 [Spring Data 的仓库接口](https://docs.spring.io/spring-data/commons/reference/repositories.html)。把三件事做成可测试的公开约定。合理的默认项能跑通最小应用，显式声明能取代默认项，失败能从应用声明追到拒绝原因。承载这些约定的是 C# 声明、编译器输出和显式宿主能力。具体参考版本、源码、上游测试和保留差异按各模块的 Plan 映射逐行复验。范围按下面的 Kx 模块表划定。

| 应用作者的工作 | 统一入口与明确边界 | 验收 |
| --- | --- | --- |
| 建应用、注入依赖、换默认值 | [Boot](boot.md) 的一个模板只创建一个根。应用显式声明服务，生成器合并静态候选。缺项、歧义、周期和生命周期违规定位到声明。解释报告不得调用业务或展示秘密 | F01、F02、F07、F08、F29 |
| 绑定输入、授权、验证、缓存和重试 | 构造器拿到已解析依赖。入口提供同一请求的上下文、作用域、截止和取消。拒绝时不能先命中缓存或进入业务。每个效果只有一处负责重试 | F03–F06、F18 |
| 暴露请求和流 | 在同一订单夹具比对 DTO 字节、字段错误、首帧后故障、断线清理。协议负责信封和终态，业务服务无传输句柄 | F12–F15、F28 |
| 读取和提交订单 | 接口投影与游标交给 Repositories，复杂语句可直接用类型化 SQL。Data 管身份、租约、事务语义与未知结果。D1、DO 和本地执行器分别给出能力，禁止模拟无法保证的交互事务 | F09、F10、F30、F31 |
| 换宿主、跑任务、接收消息 | 应用选择资源别名和处理器。桥负责绑定、结算、丢失回执和恢复。重启时按持久操作身份重查结果 | F11、F16、F17、F19、F20、F26 |
| 接模型、工具和运维 | 先用脚本模型跑业务，再加工具审批和持久执行。用量按实际证据结算，导出失败不能替换业务结果。测试替身只进入测试构建 | F21–F25、F27 |

六个模板共用 `new → build → test-slice → explain`。minimal 以 app 验证订单查询，web 验证授权后的 42，data 先生成独立 Schema，再跑 Local 仓库，worker 用两次独立事件核对绑定，jobs 复投相同键，ai 只接脚本模型。扩展场景显式安装所需模块。没有 Boot 的库消费者保留显式构造和端口测试。框架提供统一操作和错误归属，宿主专有能力、审批和不可逆效果仍需应用显式选择。

## 独立审查与联合验收

每个实施者领取自己的两页和直接依赖的公开契约，编译器只额外读取元数据夹具。公开章节按标题提取，接口更名或分节变化必须重新验证下游材料。一个模块可在端口替身上推进；只有完成跨包调用、终态与失败恢复核对，才能签收对应联合场景。Core 的通过条件不依赖联合部署。

从一条外部输入核对到最终效果时，分别保留三个判据。消息按 [完整原帧](messaging.md) 确定同一操作；[提交窗口和版本](reliability.md) 决定当前持有者能否写入；[作业恢复](execution.md) 与 [工具审批](harness.md) 只按已核验的原键终局推进。凭投递成功、旧版本仍在缓存或再次收到相同 DTO 都不能推断业务已经完成。

## 决策与依赖边界

[项目图](packages.tsv) 是 84 个拟议项目在 Kx 内部的**直接引用**清单，项目名统一补 `Kx.`。每行只属于一个工作单元，`-` 表示无内部依赖。三方包版本和条件按模块页。图只约束设计，尚未构建这些项目。图中包括编译期资产与工具，不能从行数推断发布包数。

```mermaid
flowchart BT
  App[应用组合根] --> Boot --> Core
  App --> Repositories --> Data --> Sqlite
  Data --> Core
  ReliableData[Data.Reliable] --> Data
  ReliableData --> SqlStore
  CFData[Data.Cloudflare] --> Data
  CFData --> DB
  App --> Serialization
  App --> Gate[Security / Validation / Aop]
  App --> Adapters[宿主与协议适配包]
  Adapters --> Services[Http / Rpc / SignalR]
  Adapters --> CF[Cloudflare.Runtime]
  Host[Cloudflare.Runtime.SharpFlare] --> CF
  DB[Sqlite.Cloudflare] --> Ports[Cloudflare.Abstractions]
  Shard[Data.Sharding] --> Route[Data.Routing] --> Data
  Proj[Data.Projection] --> Data
  ScheduleJob[Scheduler.Execution] --> Scheduler --> Core
  ScheduleJob --> Execution
  Chunk[Batch.Execution] --> Batch --> Core
  Chunk --> Execution
  Remote[AI.Mcp] --> AI
  Management[Cloudflare.Management] --> Core
  Gate --> Core
  Services --> Core
  Harness --> AI --> Streaming --> Core
  Execution --> Reliability --> Messaging --> Core
  Execution --> Resilience --> Core
  Integration --> Messaging
  SqlStore[Reliability.Sqlite] --> Reliability
  SqlStore --> Sqlite
  DB --> Sqlite
  Testing -.测试引用.-> Core
```

图示选取主要路径，箭头从使用者指向依赖。完整直接边按表逐条检查。`portable` 只引用同层公开契约。Core 与 Serialization 各自独立，无宿主和领域依赖。`bridge` 组合明确的模块，`host` 承担具体编译器、SharpFlare 和 ABI，`service` 是独立管理客户端。编译期 `compiler`、离线 `tool` 和测试 `testing` 不成为产品运行时引用。WASM 与文档 CI 没有运行时包。SQL 生成器仍是 SQL 的专用 analyzer 资产。常规生成只用用户声明和显式输入，与其他生成器没有执行先后约定。

三种最小装配固定如下。纯 SQL 渲染只选 Sqlite，.NET 消费者可另加 Local。受保护的 HTTP 服务只组合 Http、Core、Security、Validation，使用静态路由即可，不要求 SignalR、Aop 或数据库。可恢复 Agent 组合 Harness、AI、Streaming 和 Harness.Execution 的传递闭包，再为持久化显式接入 Reliability.Sqlite 与相应执行器。跨进程推送由外部订阅适配器接入，不能新增 Harness → SignalR 的边。

## 每个工作单元的契约

| 工作单元 | 设计及独立验收边界 | 联合验收 |
| --- | --- | --- |
| [Core](core.md) | 静态装配、槽与生命周期，已核验身份、取消和截止时间 | F01 |
| [Aop](aop.md) | 接口代理、同步、异步与流式拦截，事务重入与短路 | F02 |
| [Configuration](configuration.md) | 强类型配置、更新、密钥、功能开关 | F03 |
| [Validation](validation.md) | 规则生成、嵌套路径、错误与多语言 | F04 |
| [Security](security.md) | 核验、授权、撤销、恢复和重入 | F05 |
| [Cache](cache.md) | 作用域、失效、并发填充、本地与 KV | F06 |
| [Generators](generators.md) | 增量生成、DI 图、输出确定性、代码膨胀控制 | F07 |
| [Analyzers](analyzers.md) | 静态误用诊断、错误定位与重复报告 | F08 |
| [Sqlite](sqlite.md) | jOOQ 写法、类型与行为、三种执行环境和离线快照 | F09 |
| [Cloudflare](cloudflare.md) | 运行时绑定、休眠和调用生命周期 | F10 |
| [Providers](providers.md) | 对象存储、条件请求、多段上传、分页 | F11 |
| [Http](http.md) | 路由、请求响应、内容协商、SSE | F12 |
| [Rpc](rpc.md) | C# 契约、静态客户端、HTTP 与 Hub 分派 | F13 |
| [SignalR](signalr.md) | 官方客户端、JSON Hub、连接和休眠 | F14 |
| [Streaming](streaming.md) | 有界拉取、取消、重放和游标 | F15 |
| [Messaging](messaging.md) | 消息标识、逐条确认、重投与隔离 | F16 |
| [Reliability](reliability.md) | 单库原子域、幂等、Outbox、Inbox 和未知提交 | F17 |
| [Resilience](resilience.md) | 重试、熔断、预算、公平性和准入 | F18 |
| [Execution](execution.md) | 持久任务、租约、恢复和补偿 | F19 |
| [Integration](integration.md) | 路由、转换、拆分、聚合、可靠连接器 | F20 |
| [Diagnostics](diagnostics.md) | 跟踪、指标、脱敏、故障隔离 | F21 |
| [Usage](usage.md) | 用量、价格版本、估算与供应商结算 | F22 |
| [AI](ai.md) | 模型与工具接口，可选检索、供应商和用量适配 | F23 |
| [Harness](harness.md) | 会话、状态机、工具预算、子任务与恢复 | F24 |
| [Testing](testing.md) | 时钟、ID、故障脚本、独立消费者和测量标准 | F25 |
| [WASM 兼容性](wasm.md) | 当前 NetWasm 的锁定构建、宿主运行与升级边界 | F26 |
| [Python 文档 CI](ci.md) | Plan 和 Design 的选择、校验和跨仓一致性 | F27 |
| [Serialization](serialization.md) | 可选静态 UTF-8 DTO 编解码、数值精度与版本互通 | F28 |
| [Boot](boot.md) | 新建 Shop、静态装配、默认项让位、解释报告、启动与关停 | F29 |
| [Data](data.md) | 请求级会话、单资源事务、可靠写入和恢复准入 | F30 |
| [Repositories](repositories.md) | Schema 先编译，业务接口生成查询、投影、分页与并发控制 | F31 |
| [Routing](routing.md) | 已授权租户到单资源的精确路由、代际和缺省拒绝 | F32 |
| [Sharding](sharding.md) | 桶到库与受信表槽的映射、迁移、写屏障和核对 | F33 |
| [Projection](projection.md) | 跨对象查询模型、重放、删除、确认、水位和重建 | F34 |
| [Migrations](migrations.md) | 独立部署工具、历史核对、中断接管和开写准入 | F35 |
| [Scheduler](scheduler.md) | UTC 触发、漏跑策略、单机回调与可选持久游标 | F36 |
| [Batch](batch.md) | 内存分页、分区、跳过上限与可选原子检查点 | F37 |
| [MCP](mcp.md) | 显式客户端、目录审核、调用授权与断线核对 | F38 |
| [Management](management.md) | 独立运维宿主、只读清单与分页授权 | F39 |
| [Parallel](parallel.md) | 跨 Worker 分片、任务依赖、树形归并与增量复用 | F40 |
| [Governance](governance.md) | 跨实例容量、租户限额与公平调度 | F41 |
| [Credits](credits.md) | 预留、核销、退还、周期权益与审计 | F42 |

## 端到端回归

[二十六条场景](flows.tsv) 逐条记录起始状态、故障插入点、持久结果与恢复。E01 覆盖授权读取，E02 验证条件更新和投递，E03 比较两种流式传输，E04 检查可靠聚合，E05 恢复工具调用，E06 校验对象存储与隔离，E07 替换工具链，E08 升级持久状态版本，E09 独立验证文档迁移。E10 验证模板到两个入口，E11 验证仓库、原子写与投递，E12 验证迁移中断及回档后的外部对账，E13 将三个独立应用的替身与恢复记录隔离。E14 复核跨对象查询，E15 接入已有工程，E16 覆盖回执读取与客户端，E17 检查值班查询是否带来新副作用。每条路径都引用 F 编号，合计覆盖全部 42 个工作单元。参与联合测试不产生生产引用。

[按需安装与功能交接](product.md#按需安装与功能交接)标出每项能力的最小组合和原验收去向。E18 验证整桶迁移，E19 验证定时导入和作业恢复。E20–E22 分别验证远程工具、管理清单与部署命令，独立验收 M 和 A。E23–E26 验证多 Worker 的分片执行、容量、跨服务权益和成本归集。E26 的 F39 在部署外核对，只有 M、A 两份清单。

## 真实组合的恢复边界

* E02 的回滚分支由 Aop、Sqlite 和宿主共同验收。一次 DO 同步事务只包住本地写入，外部发送等提交之后处理，抛错后用新事件强读原值。D1 另用单批约束回滚。不得以成功的本地回滚推断外部操作已经撤销。
* E03 使用两类上下文。目录按已核验的连接分区登记调用，每次业务授权从相同 trace 的新匿名上下文开始并比对连接身份。事件写端按调用登记，不把过期句柄移交下一事件。恢复凭据必须再次证明同一主体有权读取原资源；位置 42 后第一项是位置 43、本次 Sequence=1。
* E05 使用 AI-03 的 sum 形状，参数 `{"X":2,"Y":3}`、结果 `{"Total":5}`。按外部测试工具的 Uncertain 语义验证丢失确认，不将无副作用的纯计算用例混入。先从受控运行授权与已提交检查点恢复，核实 pending 和意图字节后才能进入审批或核对。观察者断开不取消任务，受理不代表业务完成。另一个被拒请求使用独立 RunId，不能拿它改写已经生效的批准。
* E06 发送前持久保存不可变预期键、内容与租户。分别在第 2 块提交前、Complete 返回前中断。新绑定重新授权，强读完整 65537 字节并对比预期，只确认独占创建键的实际内容。可覆盖键或缺少能力时保留 Unknown。不得从新 ETag 反推某次调用成功，也不得以删除作补偿。

## 上层案例怎样改变底层设计

| 消费者暴露的问题 | 最终裁决与回归位置 |
| --- | --- |
| WebSocket 唤醒、队列或任务恢复不能沿用旧请求的身份 | Core 仅一次 WithIdentity，复验要以同关联信息创建新匿名上下文。Security 在新作用域前核验，拒绝先查缓存。F01、F02、F05、F14 |
| 流的调用已返回，实际数据仍在读取 | Core 的 lease 和 scope 活到读取及清理完成。Streaming 一次一项，Aop 的流式退出单列，Http 已提交后不再写第二个响应。F12、F15 |
| 云端对 64 位值的数字通道不可靠，零行更新能留下孤立事件 | Sqlite 保留提交证据、文本精度与宿主差异。Reliability 用紧邻变更的约束使整个批次回滚。SQ-PORTS 与 Runtime 分层，F09、F10、F17 |
| 超时重试与持久重投重复触发一次外部写入 | KxError.Retryable 只表示错误性质。由 Resilience 按副作用证据裁定重试，持久步骤只执行一次尝试，Unknown 进入核对。F16、F18、F19 |
| 外部调用已受理，进程丢失了租约与审批上下文 | Reliability 只向核对者提供当前待审版本。Execution 以持久到期时间复查，收到业务回执才推进。宿主将审批决定与后继意图一起提交，F17、F19、F24 |
| Harness 从上次已提交状态恢复，不能依赖进程缓存 | Execution 提供授权后的检查点读取，Outbox 和检查点同一提交。大状态走不可变对象引用，观察者断连只结束订阅。F19、F24 |
| RPC 静态 JSON、SQL 映射和 DI 同时依赖生成代码 | Generators 不读同轮其他生成器输出，用户声明元数据或用已编译引用。各模块拥有自己的特性和错误码，Analyzers 避免重复定位。F07、F08 |
| 编译可用但公开包实际解析出错误目标 DLL | WASM 以资产、生成代码、发布结果、真实调用逐层判定。升级失败只撤回受影响的能力，保留独立宿主。F25、F26 |

## 变更和发布规则

1. 公共签名包含可空性、泛型约束、默认值、特性、枚举数值和错误语义。模块页以签名清单表达，示例不构成完整实现。首次候选归档按目标的公开 API 文件。补丁只修复已承诺行为。兼容新增走次版本。删除、签名变化、协议默认或状态语义变化走主版本并保留上一主版本适配至旧持久实例排空。预览包不得替代稳定引用。持久记录和协议各带版本，旧读者先升级，最后停旧写。
2. 将上游稳定标签、主线提交、已阅实现与测试、采纳和不适用理由一起保存。只借鉴行为并独立实现。引入外部包前检查其发布资产、许可与生产适用性。研究快照不随文档 CI 漂移。升级时重做差分，锁定新证据。
3. 任一 F 用例失败，先记录最小输入和期望，确定由底层契约、领域规则还是适配负责。改底层时同时更新模块页、项目边、受影响测试和 Plan 版本锁。先跑负例，再跑独立消费者，再跑经过该边的联合场景。无证据的宿主状态保持未验证。只在层间语义确实共用时下沉。价格、工具权限、Job 状态与 SQL 提交细节均留在各自模块。
4. 旧 [SQLite 合同](../sqlite/README.md) 继续承担 SQL 细节。历史分支的工作顺序、仓库定位和“暂缓通信”结论在新框架下失效。涉及合约升级时先保留旧快照和差分证据，迁移顺序见 [SQLite 增量](sqlite.md)。
