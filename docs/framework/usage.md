# Kx.Usage · 基础设施观测、价格版本与账单核对

主包只引用 [Core](core.md)。会丢弃样本的 [Diagnostics](diagnostics.md) 不能成为用量数据源。这里的额度仅作基础设施预算预警，不作扣款、授信或商业配额决策。免费量和供应商规则按账户及有效期配置，不能将网页当前价格编译进包中。

## 公开契约

### US-12 · 按需安装

- 只采集时引用 `Kx.Usage` 与 Core，公开 Source、Receipt、Meter、Period、Observation、IUsageSink、IUsageReader、MemoryUsageStore、UsageWire、ResourceAttempt 和 AttemptUsage。已授权的宿主直接执行 `await sink.RecordAsync(new Observation(meter, eventId, atUnixMs, 1, Source.Measured), context)`。不装价格、发票、导入器、AI 或诊断包。摄取按原键和发生时刻去重，缺测同样有记录。接模型时由 Kx.AI.Usage 调相同端口，不需要知道价格版本。
- 查价、账单核对和按别名审阅增加 `Kx.Usage.Pricing`，直接引用 Usage、Core。计价侧类型由此包声明，包括 Alert、Tier、Tariff、Slice、Estimate、InvoiceLine、Comparison、IPricing、IInvoiceReader、Pricing、PricingWire、快照与集合接口、Review、SetReview 和 UsageClient。两个程序集均使用命名空间 `Kx.Usage`，避免类 Pricing 与子命名空间同名。写入路径只调 sink，管理员报价才打开快照。价表服务失效不应影响独立写入，禁用报价也不得清理原始记录。
- 不把供应商客户端、数据库或调度器接入上述两包。导入器由宿主提供，按下文原始分区、版本与发布事务契约交付快照，缺少完整性证据不得发布。录制样本由计价包的测试工程承接。变更价格重新报价时引用原始计量证据与新发布 ID，持续量按下文重验切点，原快照仍可复查。参照 [OpenCost 深拷贝](https://github.com/opencost/opencost/blob/96c67b0ce4223049ec94b44659123aa7b0f8c1b8/core/pkg/pricing/pricingset.go#L84-L100) 与 [独立性测试](https://github.com/opencost/opencost/blob/96c67b0ce4223049ec94b44659123aa7b0f8c1b8/core/pkg/pricing/pricingset_test.go#L165-L198)，在读取前固定每个 Tier 的值，不保留调用者持有的可变集合。

### US-13 · 业务只履约一次，资源尝试逐笔保留

只装主包即可把一次订单的原请求、两次外部派发和并行分片串起来。一次业务可以对应多次收费资源消耗，也可以完全没有派发。业务操作的幂等域、授权与最终结算在应用和商业账中。Usage 不持有钱包、用户或供应商令牌。新增声明属于 `Kx.Usage`，下列方法按签名列出。

```csharp
public sealed record ResourceAttempt(string OperationId, string AttemptId,
    string? ParentAttemptId, long AtUnixMs);
public static class AttemptUsage {
    public static Observation Point(ResourceAttempt attempt, Meter meter,
        long? quantity, Source source);
}
```

* 宿主从已核验租户与业务回执取得 OperationId。每次物理派发前另登记一个不可复用的 AttemptId，首次进入 Worker 时即登记该 invocation。OperationId 和 AttemptId 必填。所有非 null ID 为 1..128 位 ASCII 字母、数字、点、下划线或连字符，保留大小写，禁止以 `cf.`、`seg.` 起始。父键只有根可空，禁止自指。业务原键不合此文法时由宿主持久登记不透明别名和反向唯一约束。按发行域统一分配 AttemptId，跨冷启动、租户和脚本唯一。余额确认、响应缓存命中、任务 fence 更新都不能重用旧派发键。只重送同一派发的计量回执则必须重用原键及原时刻。
* Point 纯投影，校验键、非负的 UTC 毫秒和数量、Source 与 Meter，返回 `new Observation(meter, attempt.AttemptId, attempt.AtUnixMs, quantity, source)`。错单位报 usage.unit，其他输入非法报 usage.invalid。storage/byte_second 和 do.duration/gb_ms 是区间量，传给 Point 报 usage.invalid。父项必须已登记、同一归属和操作，按先父后子约束禁止环。一次批量 invocation 用专属批操作，逐项关联另存多对多关系，不改写各项业务操作。只有批本身可记整次 CPU。已登记尝试换父或同键异值报 usage.conflict，跨域报 usage.denied，父不存在或出现环报 usage.snapshot。
* 生产组合根按受信域分别持久化尝试表（AttemptId 唯一，原四列、资源槽与版本、授权归属引用、预期 Meter 集）及证据表（来源版本、稳定来源键、原时刻、收取时刻、单位、原始数量文本和尝试外键）。不写请求、提示词或任意标签。先记意图再派发，结论独立记录为未发、已发待证、已证实或待核。已发不等于收费，失败不等于免费。派发与落结论之间失联，查原凭据或保持待核，恢复者零次重发业务。无法在入口前登记的崩溃按覆盖缺口处理，禁止把已登记集合宣称为全账户全集。
* 证据交付前生成不可变工作项，保存 US-07 原字节、目标来源分区与每维确认位，按 Meter 六列再 EventId 的 ordinal 顺序依次等待 RecordAsync，AI 组保留 US-10 的既定次序。Inserted 或 Duplicate 才推进，冲突报 usage.conflict 并隔离该组。业务记录与待投递意图共事务或由同一不可变回执补建。关停后只恢复计量。父子、来源与确认位使用宿主持久列，不向版本 1 的 Observation 追加字段。

### US-14、US-15 · 可选的 Cloudflare 调用证据

`Kx.Usage.Cloudflare` 直接引用 Core、Usage、Cloudflare.Runtime，命名空间 `Kx.Usage.Cloudflare`。它投影经授权的回执，不部署日志作业，不提供 Worker 管理凭据，不引用 Pricing、Diagnostics、Management 或 SharpFlare。Runtime 的 Submission 仅说明提交结论。导入器先对独占的不可变行调 ReadNonce，从受信通道对应的登记表按唯一 nonce 解析 CpuLink，未匹配的行进入隔离计数，禁止逐个尝试最近的候选。CpuEvidence 是匹配后才可传给 Cpu 的内部业务数据，不接受公网反序列化。

```csharp
public sealed record CpuLink(string Account, string Script, string EventType,
    string Nonce, string AttemptId);
public sealed record CpuEvidence(CpuLink Link, long EventUnixMs, long ReceivedUnixMs,
    long CpuTimeMs);
public static class CfUsage {
    public static string? ReadNonce(ReadOnlyMemory<byte> row);
    public static CpuEvidence? ReadCpu(ReadOnlyMemory<byte> row, CpuLink link,
        long receivedUnixMs);
    public static Observation Cpu(ResourceAttempt invocation, Meter meter, CpuEvidence? evidence);
    public static Observation? Submitted(ResourceAttempt attempt, Meter meter,
        Kx.Cloudflare.Runtime.Submission submission, bool dispatched, long? measuredUnits);
}
```

```csharp
// 受信导入器已核对通道、槽、脚本版本和事件归属。缺测与补证使用不同快照分区。
var item = CfUsage.ReadCpu(row, link, receivedUnixMs);
var cpu = CfUsage.Cpu(invocation, cpuMeter, item);
await stagingSink.RecordAsync(cpu, context);
```

1. **来源。** [官方 CPU 说明](https://developers.cloudflare.com/workers/platform/limits/#cpu-time)区分执行 CPU 与 I/O 等待。首版只解析 [Workers Trace Events](https://developers.cloudflare.com/logs/logpush/logpush-job/datasets/account/workers_trace_events/) 的 Logpush 完成事件，取 CPUTimeMs 原始整数毫秒。EventTimestampMs 是平台收到事件的 UTC 毫秒。ReceivedUnixMs 是收集端接收时刻，差值包含执行时间。字段单位与类型锁定，拒绝用位数猜秒或纳秒。Service Binding 调用按[平台规则](https://developers.cloudflare.com/workers/platform/pricing/#service-bindings)核入口请求和各脚本自己的 CPU，禁止叠加一个含子项的总量。Worker 内没有本桥可用的同步 CPU 读数。[Workers Logs](https://developers.cloudflare.com/workers/observability/logs/workers-logs/) 的 invocation 记录及[事后触发的 Tail](https://developers.cloudflare.com/workers/observability/logs/tail-workers/)可独立复核，字段和授权另验，不作为第二笔用量。排除 WallTimeMs、Date.now、Stopwatch、SQL duration、处理器利用率、BridgeStats、日志样本和分析百分位。实测 0 表示该精度报告的零，不能反推精确的亚毫秒用量。CPUTimeMs 包含该次调用的框架和宿主工作，不能标成某段纯业务计算的耗时。
2. **投递与关联。** 默认关闭。核验 [Workers Logpush](https://developers.cloudflare.com/workers/observability/logs/logpush/) 的账户资格、区域、脚本启用状态、受控目的地和读权限。仅专用、已审查全部控制台输出的部署可发标记。宿主为每次调用单独生成 32 位小写十六进制非全零随机 Nonce，在登记事务内唯一绑定 AttemptId、账户、环境、脚本版本、入口及部署时段，冲突拒绝。仅受信入口向平台控制台写一次单字符串 `kx.cpu.v1.<Nonce>`，与 Diagnostics 采样无关。禁止拼接用户数据或把标记回显、放入请求头或 OTLP。不能独占标记输出或不能阻止业务向控制台转储敏感数据时关闭该路径。按受信归档通道固定唯一账户、部署版本和脚本，跨版本混流须在宿主先用经实证的 ScriptVersion 区分，否则整批隔离。目的地只允许所需字段，不取 Event、Exceptions。解包端限流、解压后逐行限长，在受控内存中只提取匹配项，禁止持久化或外发自由文本。入库只保留规范字段与受保护的来源引用。[Ray ID 可能重复](https://developers.cloudflare.com/fundamentals/reference/cloudflare-ray-id/)，也禁止单用 TraceId、时间邻近、消息 ID 或数组位置关联。
3. **单行。** ReadNonce 与 ReadCpu 共用解析器。ReadNonce 对合规单标记返回去掉前缀的 Nonce，缺标记或截断返回 null，标记冲突与结构错误遵守下述同一规则。ReadCpu 接收去掉行分隔符的单个 JSON 对象。1..1048576 字节，严格 UTF-8、无 BOM、深度至多 32、每对象至多 128 个字段，拒绝重名（含转义后重名）、坏代理项、注释及尾部数据。link 的 Account、Script、EventType 限 1..256 UTF-8 字节且无控制字符，AttemptId 和 Nonce 沿用登记规则，非法参数报 usage.invalid。按大小写严格匹配非空 ScriptName、EventType 与 link，EventTimestampMs 和 CPUTimeMs 按非负十进制 JSON 整数取 Int64，不经 double，JS 适配端超过安全整数须从原始字节读。Logs 数组至多 4096 项，只从对象中的 Message 单字符串数组精确提取上述前缀标记。无 CPU、无时间、无标记、缺日志或发现以 `<<<Logpush:` 开头或包含该段的日志消息返回 null。两个标记即使一样、保留前缀格式错或标记与登记不符均报 usage.conflict，归属不符报 usage.denied。结构或类型错报 usage.format，整数越界报 usage.overflow。未知字段只校验结构后跳过。先完整验证结构，再判归属、冲突、缺项。读取时间取首次接收的非负宿主 UTC 毫秒。重放沿用首次接收时间，延迟单独保留，不据此改换账期。
4. **投影。** Cpu 要求 cloudflare、cpu/ms 和已授权的 Worker SKU，核对证据账户与尝试键，拒绝错绑，数量非负。按原 invocation.AtUnixMs 出点，保留供应商 EventUnixMs 两者对照。二者落在不同账期、价段或部署窗口时禁止自动归期。无证据投影 Estimated/null，有证据投影 Measured/CpuTimeMs。只有一个匹配标记对应一次 invocation。父子 Worker 须有各自证据且范围互斥；[Service Binding](https://developers.cloudflare.com/workers/platform/pricing/#service-bindings) 的子调用不能直接加收一个外部请求。批、并发或跨租户共用 invocation 时不得把同一个 CPU 值复制、均分或按 span 占比分账。纯计算段无独立可信计量时禁用按段用量收费。已获授权的固定履约套餐只按其独立合同与终局凭据结算，成本缺口留待核。
5. **完整性。** [日志采样配置](https://developers.cloudflare.com/logs/logpush/logpush-job/api-configuration/#understanding-sample_rate-and-sampleinterval)与 Workers Logs 头采样、业务跟踪采样分别登记。逐项记录作业版本、过滤范围、作业 sample_rate、已知上游采样状态与覆盖窗口，禁止假定本数据集有 SampleInterval。抽样命中的行仅表明这一笔，禁止乘逆概率补明细。作业停用、丢批、账户受限、未知采样、截断、缺登记均使相关覆盖待核。[Logpush 异步分批且不能补历史](https://developers.cloudflare.com/logs/logpush/)，不存在本协议承诺的到达时限。按来源固定事件时间水位、收取时间和关窗政策版本。达到等待上限也只转待核。登记数、匹配数、重复数、孤行数、缺测数和独立账户汇总须逐窗对照，禁用或有过滤不能靠已匹配率宣称全量。
6. **迟到与核对。** 来源已能逐项列清却有显式 null 时可发布含未知值的估算，缺少全集证明时仅展示内部尝试清单，账户报价报 usage.snapshot。缺证 A 与补证 B 分区隔离。迟到、乱序和更正先按同一来源键核对原字段，重复只确认，异值拒绝自动覆盖。获准补证从原始证据重建 B，全组确认、核对范围与授权后 CAS 切换，A 可重算。供应商账户日量、调用明细、实际发票和商业账分别保存，日量只作独立核对或整窗替代来源，不能与明细相加。缺乏互斥范围、舍入依据或时区对齐时保留差异，不把余额或差额摊回调用。
7. **提交结论。** Submitted 仅用于本页 CF 点量，按 Point 验证键、计量和时刻，排除 CPU、模型、队列汇总视图与持续量，禁止用非 cloudflare 的 Provider。dispatched=false 只准 NotSubmitted 且 measuredUnits=null，返回 null，表示没有资源派发。其余未派发组合报 usage.invalid。已派发时三种 Submission 都不能单独推断消费，有同次可信单位时 Measured，缺单位时 Estimated/null，已确认未写入也可能发生读取或请求成本。非法枚举、负数或非法来源拒绝。检查取消、复核授权、登记、记录证据和提交工作项均由组合根负责，桥无网络与重试。

### US-16 至 US-22 · 用同一份资源清单检查每个付费边界

下表扩展 Meter 的维度和单位白名单。维度按实际受信 SKU、区域、计费账户分别存原值。只有独立计费项进入报价，共享池先按价目版本形成一套去重的计价视图。来源值缺失记 null，单位不兼容报 usage.unit。缺少必要明细、未知 SKU 或隐含重试不能定位时留待核。禁止为取计量再发一次业务请求。

| 证据与单位 | 投影及冲突检查 |
|---|---|
| US-16 [D1 回执](https://developers.cloudflare.com/d1/worker-api/return-object/) 的 meta.rows_read、rows_written → db.read/row、db.write/row | 同次 batch 每条语句有独立稳定子键，只累加逐条证据。若只能取得整批实测，整批记一次，禁止并用。结果条数、changes、索引推断均不能替代，某语句缺字段只使对应维度未知。现有绑定未暴露时保持缺测，不改变 SQL 包。 |
| US-16 [DO](https://developers.cloudflare.com/durable-objects/platform/pricing/) 的 request/count、do.duration/gb_ms、SQL 行和 storage/byte_second | DO 计费活跃区间按对象合并并排除可休眠时段，依供应商证据登记一次，GB-s 精确乘 1000 转 GB-ms，不能无损表示时拒绝换算。并发请求墙钟不能相加。持续量按 US-02 处理，计费周期、存储最低期限及舍入必须另核。 |
| US-17 [R2](https://developers.cloudflare.com/r2/pricing/) 的 r2.a/count、r2.b/count、storage/byte_second、transfer/byte | 按存储类别和实际 API 划分，如 PutObject、ListObjects 属 A，HeadObject、GetObject 属 B。每次真实分段上传请求独立，流片与实际传输字节不直接变成请求数或收费流量。存储量与供应商日均量不能无依据互换。 |
| US-17 [Queue](https://developers.cloudflare.com/queues/platform/pricing/) 的 queue.write/count、queue.read/count、queue.delete/count | 确认每条消息各阶段实际收费块。按含内部元数据的已核实总字节数逐条除以 64000 后向上取整。[每条上限](https://developers.cloudflare.com/queues/platform/limits/)为 128000 字节，内部约 100 字节不能当作固定常数，重投、过期删除与死信写入独立。仅按本地长度估计时标 Estimated，未知编码开销不推。共享操作池在独立视图以 queue.operation/count 汇合，每个来源键加固定阶段前缀区分，禁止再把三项或 message/count 加入报价。 |
| US-18 AI 的 ai.*、[Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/) 的 model.compute/neuron 与第三方 api.call/count、transfer/byte | 对可信模型回执沿用 TokenObserver.CreateObservations 的原 operationId 和时刻，由尝试表建立一对一来源映射，禁止 Point 再写同一回执。独立 Neurons 来源按原始非负整数记 model.compute，不强套 token 计价组。覆盖同一次调用的两种量只选实际价目的一种报价。供应商重试另收费但无独立 token 回执时记录缺口，整期禁止当已齐。第三方按实际供应商账户、模型或端点 SKU 分隔，网关转发与模型不能重复入账。包内无默认 token 换算、汇率或免费量。 |
| US-19 并行分片、US-20 队列和恢复、US-21 账户核对、US-22 商业履约 | 宿主将 ParallelAttempt 的前述同名四列投影为 ResourceAttempt。分片重试使用新的 AttemptId，原调用、协调器、队列读写、DO、对象和数据库各自独立。Rows、ReadBytes、WriteBytes 和 Subrequests 是预算或性能记录。只合并互斥物理证据，保留失败、取消及结果未采用的尝试。固定一次业务终局，实际发票更正和成本回补均不得二次扣款。 |

队列视图限定相同 Provider、Account、Sku、Region、账期和计费规则。每条原始点以 `qw.`、`qr.`、`qd.` 之一加原 EventId 变为视图键，保留原时间、数量和 Source，ordinal 归并，超长或重复拒绝发布。不能独立还原三阶段时直接选择供应商整窗操作数来源，禁止再生成分项。所有新增维度沿用 US-07 版本 1 字节。旧读者未识别新维度时保留新分区并停止切换。撤销日志权限后停止新增采集，撤销读权后不得再开租约，历史计量与商业账按各自保留策略受控归档。

### US-09 · 用业务别名记录、估算和核对

本节手装项目引用 Kx.Usage.Pricing、Kx.Usage 和 Kx.Core。已有 Boot 应用可使用下面的导出。宿主为每个获授权的计量账户建立 Scoped 的 UsageClient，导出 `[KxExport("Costs", typeof(UsageClient))]`，键表只从受信配置读取。下面是同一业务跨两个请求的用法。首个请求把宿主生成的键和发生时刻与业务回执一并保存。核对请求由有权读取整个供应商账户的后台主体发起。

```csharp
var receipts = App.Costs(scope);
Receipt written = await receipts.RecordAsync("orders", eventId, atUnixMs,
    1, Source.Measured, scope.Context);
var report = await App.Costs(adminScope).ReviewAsync("orders", new Period(0, 2000),
    "USD", 30, adminScope.Context);
```

* 计价包增加 `UsageClient(IReadOnlyDictionary<string,Meter> meters, IUsageSink sink, IPricing pricing, IUsageSnapshots snapshots, IClock clock, KxContext verified)`。模板工厂 `[KxProvide("costs", KxLife.Scoped)]` 用 `new UsageClient(aliases, sink, new Pricing(clock), snapshots, clock, verified)`。orders 映射到 `new Meter("demo","shop","edge","global","request","count")`。复制别名表，ordinal 匹配，禁止空白和重复。调用核对绑定身份，别名缺失或身份错配报 usage.denied。sink 和 snapshots 对写入、全账户读取分别重验授权。默认无采集、无价格、无账单，演示用 MemoryUsageStore 不接生产。替换读端不改变写端。
* `Task<Receipt> RecordAsync(string alias, string eventId, long atUnixMs, long? quantity, Source source, KxContext context)` 映射到唯一 Observation，保留原始时间和 null。写后失联查原键或按完全相同值重送。禁止在装饰器退出时再生成 ID 或从采样指标还原请求数。
* `Task<Review> ReviewAsync(string alias, Period period, string currency, long thresholdNanos, KxContext context, string? snapshotId = null)` 返回 `sealed record Review(string SnapshotId, Estimate Estimate, Alert Alert, Comparison Comparison)`。调用 `IUsageSnapshots.OpenAsync(Meter meter, Period period, string? snapshotId, KxContext context)` 返回 `ValueTask<IUsageSnapshot>`。接口 `IUsageSnapshot : IAsyncDisposable` 提供只读 `string Id`、`IReadOnlyList<Tariff> Schedule`、`IUsageReader Usage` 和 `IInvoiceReader Invoices`，另有 `ValueTask EnsureAuthorizedAsync(KxContext context)`，按该租约的账户、窗口与快照复核当前权限，拒绝报 usage.denied。snapshotId 为 null 时固定当前已发布快照，显式 ID 要求原版本。先验整期完整性和身份，取同一租约下的计价视图、价表和已出具账单，在 QuoteAsync 前与 CompareAsync 完成后各调用一次该租约的 EnsureAuthorizedAsync，中间顺序为 QuoteAsync、Check、CompareAsync。末次授权在票据枚举器释放后、交还报告前完成，随后在 finally 等待释放租约一次，再检查停止。处理失败优先于释放错误，仅释放失败报 usage.snapshot，无部分结果。无发票时只让 InvoicedNanos 和 DeltaNanos 为空。当前指针换版不影响已打开的租约。缺少来源、租约内版本错配或授权失效必须失败，禁止换快照重试。返回的 SnapshotId 可用于同价复核。US-09 使用两段合成价表。示例账期在 1000 换价，整期免 10 单位，前 5 个累计付费单位在两段分别单价 2、3，此后分别为 4、6，Basis=1。两段各有 13 与 5 次事件，发票 37 和更正 -2，核对 30、35、5 及 Reached。

### US-10 · 同一条助手回执只计一次

应用按需增加 Kx.AI.Usage。简易模式将 TokenObserver 交给 ObservedModelClient。可靠模式按 [Harness](harness.md) 的模型意图预存派发时间和操作键，使用 CompleteAtAsync 并在确认后由外层工作项调用 CreateObservations。两条路径互斥。导入器在三维确认齐全或确认替代的两维后才允许发布，原子切换包含价表、用量与账单的快照。缺确认时不得把本期当零投放。此流程不要求 Usage 依赖 AI 或任务调度。

核读 [OpenCost 的按来源和窗口取数](https://github.com/opencost/opencost/blob/96c67b0ce4223049ec94b44659123aa7b0f8c1b8/pkg/cloudcost/memoryrepository.go#L36-L50) 和 [来源、时间均须命中的测试](https://github.com/opencost/opencost/blob/96c67b0ce4223049ec94b44659123aa7b0f8c1b8/pkg/cloudcost/memoryrepository_test.go#L13-L70)。这里额外绑定不可变快照。US-10 强制在读取价表和首行之间切换指针，旧报告与指定旧 ID 重算相同，新的缺测输入只使相关成本变为未知。

### US-11 · 核对一张包含多种资源的账期报告

运维者希望同时核对订单请求与数据库读行成本。分两次读“当前”版本可能正好跨过账单修订，两个单项都正确，加总结果却无法重现。沿用 [OpenCost 的跨窗口集合汇总](https://github.com/opencost/opencost/blob/96c67b0ce4223049ec94b44659123aa7b0f8c1b8/core/pkg/opencost/cloudcost.go#L444)思路。Kx 只汇总同一完整账期、同一账户与币种、计费维度互不重叠的受信快照，不合并免费额度、不自动补账、不进行扣款。

```csharp
var summary = await App.Costs(adminScope).ReviewSetAsync(
    ["orders", "reads"], new Period(0, 2000), "USD", 35,
    adminScope.Context);
```

1. 计价包给 UsageClient 增加 `Task<SetReview> ReviewSetAsync(IReadOnlyList<string> aliases, Period period, string currency, long thresholdNanos, KxContext context, string? snapshotId = null)`。返回 `public sealed record SetReview(string SnapshotId, IReadOnlyList<Review> Items, Comparison Total, Alert Alert)`。Items 为只读副本，按别名 Ordinal 升序，一项一个 Meter。单项 Alert 与 US-09 一样使用输入阈值，整体 Alert 单独比较汇总估算。此报告仅供运维查看，不进入 UsageWire。禁止把报告当作新的观测入账。
2. 在 IUsageSnapshots 旁公开可选派生接口 `IAccountUsageSnapshots : IUsageSnapshots`，提供 `ValueTask<IUsageSet> OpenSetAsync(IReadOnlyList<Meter> meters, Period period, string? snapshotId, KxContext context)`。`public interface IUsageSet : IAsyncDisposable` 有只读 `string Id` 和 `IReadOnlyList<IUsageSnapshot> Items`，并提供 `ValueTask EnsureAuthorizedAsync(KxContext context)` 复核当前主体对整个集合的读取资格，拒绝为 usage.denied。旧端口不具备此能力时报 usage.snapshot，不能循环使用单项“最新”读来代替。Items 与请求顺序严格相同，仅成员值对象可带出。成员租约由集合拥有，调用方只释放整个集合。打开失败时提供者回收所有已开资源。读完或失败后 UsageClient 等当前枚举器释放，再在 finally 中等待集合逆序释放所有成员。释放错误不替换前面的主错，只有释放失败时以 usage.snapshot 失败，不给部分报告。
3. 入口先按 US-09 复核身份与别名授权。别名数不在 1..32、同名或同 Meter 重复报 usage.invalid，不同 Provider 或 Account 报 usage.denied，均不读快照。只允许独立计费的 Meter，选择 ai.input_total 报 usage.invalid。合并导入器先以整个账户和账期校验票据行唯一、计费范围不重叠、来源完备、免费额度独立，再一次性发布同一 Id。共享阶梯、共用免费池、重复发票行、来源缺失或不能证明互斥均报 usage.snapshot，保留原指针。共享同一个事件 ID 的不同物理维度按原有 Meter 规则核验。
4. 固定一次账户指针和读取租约。核对快照 Id、数量、每项 Id、次序、价表 Meter 与窗口，禁止自动切到新版本。仅由集合复核权限，不另调用成员的 EnsureAuthorizedAsync 或释放成员。各项按顺序用 US-09 的 Quote、Check 和 Compare，每次开始计价前和最终合计后、释放集合前依次复查停止、调用 EnsureAuthorizedAsync 一次、再复查停止。不得从报告访问底层读端。币种错误、过期授权和取消不返回任何部分结果。EstimatedNanos 与 InvoicedNanos 各自先查空，任一项为 null 则该列合计 null，否则按顺序 checked Int64 求和。DeltaNanos 仅在两项合计已知时 checked 相减。估算未知则整体 Alert=Unknown，已知且达到阈值则 Reached，其余 Below。溢出报 usage.overflow。缺票仅影响开票与差额，已知零额按 0 计算。

### 基础类型与规则

```csharp
public enum Source { Estimated, Measured }
public enum Receipt { Inserted, Duplicate }
public enum Alert { Below, Reached, Unknown }
public sealed record Meter(string Provider, string Account, string Sku,
    string Region, string Dimension, string Unit);
public sealed record Period(long StartUnixMs, long EndUnixMs);
public sealed record Observation(Meter Meter, string EventId, long AtUnixMs,
    long? Quantity, Source Source);
public sealed record Tier(long? UpperExclusive, long NanoPrice, int Basis);
public sealed record Tariff(Meter Meter, string Version, Period Effective,
    string Currency, long FreeUnits, IReadOnlyList<Tier> Tiers);
public sealed record Slice(string Version, long Units, long Free, long? NanoCost);
public sealed record Estimate(Meter Meter, Period Window, string Currency, long? NanoCost,
    IReadOnlyList<Slice> Parts, bool HasEstimates);
public sealed record InvoiceLine(Meter Meter, Period Window, string Issuer, string InvoiceId,
    string LineId, string Currency, long SignedNanos, string? CorrectsLineId);
public sealed record Comparison(long? EstimatedNanos, long? InvoicedNanos, long? DeltaNanos);
public interface IUsageSink {
    Task<Receipt> RecordAsync(Observation observation, KxContext context);
}
public interface IUsageReader {
    IAsyncEnumerable<Observation> ReadAsync(Meter meter, Period period, KxContext context);
}
public interface IInvoiceReader {
    IAsyncEnumerable<InvoiceLine> ReadAsync(Meter meter, Period period, KxContext context);
}
public interface IPricing {
    Task<Estimate> QuoteAsync(Meter meter, Period period, IReadOnlyList<Tariff> schedule,
        IUsageReader reader, KxContext context);
    Task<Comparison> CompareAsync(Estimate estimate, IInvoiceReader reader, KxContext context);
    Alert Check(Estimate estimate, string currency, long thresholdNanos);
}
```

实现为 `Pricing(IClock clock) : IPricing` 和 `MemoryUsageStore(int capacity, IClock clock) : IUsageSink, IUsageReader`。后者仅作单实例控件，容量 1..65536，满时拒绝新键 `usage.capacity`，不淘汰去重键。生产存储通过上述接口接入应用所选持久存储，须通过同一套一致性测试，内存实现不得被宣传为跨实例去重。单次 Quote 只处理一个准确计费粒度，账户与区域来自受信绑定，宿主应在读写前核验对应权限，禁止采信请求 DTO 的账户值。上层分摊不能重复使用免费额度。

## 数据、重放与边界

* UsageClient、Pricing、MemoryUsageStore 由同一宿主注入同一 IClock。入口及每次打开、授权、写入、读取（含首项与 EOF 的 MoveNextAsync）前后和交付前用 `context.ThrowIfStopped(clock)`，取消先于截止。内存写取得临界区后、查重和变更前再验。Open 成功立即纳入 finally 再做后置检查。异常、取消、超时或权限失效均须等枚举器与租约依次释放，清理不因停止跳过。提交后调用中断按原键查证或同值重放，禁止推定未写。

* Meter 六维和值对象字符串均非空，比较使用 ordinal，长度按 UTF-8 限 256 字节。无分区用 `global`。时间为 UTC Unix 毫秒，所有窗口左闭右开且非空，月界由供应商导入器给出，禁止按固定天数推算。单个事件仅属于发生时刻。禁止把点事件平均分摊。QuoteAsync 只定位点，不接收区间。持续量由采集器用账期与价段边界切分原区间，按时间升序为每个非空交集发一条 Observation，AtUnixMs 取交集左端。子键由采集器在该 Meter 专属命名空间固定为 `seg.<原键>.<左端>.<右端>`，两端为无前导零的十进制毫秒，超长拒绝 usage.invalid，重放复用原切点与键。有实测子增量时按原值标 Measured，未测子窗逐个发 Estimated、Quantity=null。仅有总量且全窗恒速可证时，按总量乘子窗长度除以全长向下取整（采集器用精确整数商余运算避免中间积溢出），末窗用总量减前项和，整组 Estimated。无实测子增量且不能证明恒速或缺总量时，各窗均为 Estimated、Quantity=null。
* US-02 导入器把原区间、Meter、来源行键、总量、实测子增量或恒速依据、分段算法与完整切点另存为不可变来源。新价界或账界落在任一旧子窗内部时，拒绝直接复用左端点观测。按原始证据在独立临时快照重做整组切分与余数分配，不能按旧分段已舍入的数量再分摊。只能证明旧窗增量时，无法拆分的细窗按缺测处理。无原区间或无法核对来源时报 usage.snapshot，指针不动。没有穿越子窗的新边界时可原样复用。新发布只选一套互斥的分段，与原观测隔离，按原分区读旧快照仍得旧报价。QuoteAsync 不解释 seg 键。
* E21 的宿主导入先验证经审核的 (AccountId,SourceId,LineId) 与原始完整行绑定，三列均非空、重放稳定且同批唯一。与同账户同来源候选按全字段多重集合核对，不能以页码、序号、抓取时间、相同数值或内容摘要代替行键。原键为 `cf.` 后依次附三段，每段为 UTF-8 字节数的无前导零十进制、下划线和原串。点量用作 EventId，持续量再按 seg 切分。所有键含子键须在 256 字节内。先整批预检，缺键、同键异值、超长、单位或来源不明均转复核且零写。同值不同 LineId 分开保留，换序重放仍可逐行查重。管理 SDK 留在管理宿主。

* 维度/单位白名单包括 US-16 至 US-22 资源表以及 request/count、cpu/ms、db.read/row、db.write/row、storage/byte_second、message/count、ai.input/token、ai.cached/token、ai.output/token、ai.input_total/token。单位不同拒绝 `usage.unit`，CPU 不由耗时推断。未知 Quantity 为 null，零为已知无消耗。ai.input_total 是缓存拆分未知的替代总量，不与 ai.input 或 ai.cached 相加，不允许套用缓存差价，Quote 返回未知。供应商 SKU、区域与计费单位不吻合时不可强行换算。新增维度需更新枚举表、导入器和向量。
* Record 在单个事务内以 `(Meter,EventId)` 唯一。已存在且所有字段相同返回 Duplicate，任一不同抛 `usage.conflict`，保持原值。跨重启重放必须携带同一个时间戳。独立计数源不能把同一逻辑事件同时作为推算与实测重复写入。冲突需在导入器形成新快照并保存原证据。Invoice 侧独立按 `(Issuer,InvoiceId,LineId)` 唯一，更正使用独立行和有符号差额，引用同一张发票之前的原行，不覆盖历史。
* 两种 Reader 均要求稳定快照，按上述唯一键严格升序（Invoice 更正行可先于原行，导入时核对引用）。越界、乱序、重复键和读到其他计量组均拒绝 `usage.snapshot`。同一快照不混入并发写。I/O 逐项消费，每次读取前后检查预算和取消，finally 异步释放，写后中断按同键重读。持久导入以原始行标识和精确十进制文本入库，JS 交互的 long 传十进制字符串，超域报 `usage.overflow`。不要求 BigInteger、反射或线程。

## 定价和核对算法

1. 每份报价传入覆盖恰好一个供应商账期的不可变版本表。1..64 个按生效时间升序、版本唯一、相邻不重叠、共同覆盖账期无缺口的价段，所有价段 Meter、Currency、FreeUnits 一致。Currency 为三位大写 ASCII 代码，免费量非负。缺失、重叠或单位不符拒绝 `usage.tariff`。保存每个价段的原始来源链接、导入时间、配置修订和内容摘要，历史报价按原快照重放。禁止在原版本上原地改价。
2. 按 AtUnixMs 二分价段，对每段累加非负 Quantity，null 使该段及此后受免费量/累计阶梯影响的段成本未知，整期返回 null。Slice.Units、Free 仅报告已知部分，后续未知段 Free=0 表示未分配，非零已知值与未知成本可并存。HasEstimates 表示存在推算事件。顺序按生效期分配免费量，再把**累计付费量**区间与本价段的阶梯相交，换价不重置累计量。每段 1..32 阶，从 0 开始，UpperExclusive 严格递增，最后必须为 null。内存 O(价段数)，不保存全部原始事件。未配置固定费、承诺折扣、税费或供应商特殊舍入不推算为已覆盖，导入器将对应项目单列到结算差异。
3. 所有计算用 checked Int64。NanoPrice 是每 Basis 个最小计量单位的 10⁻⁹ 货币单位数，非负，Basis 取 1..1,000,000。同段同阶合并后仅舍入一次，取最近整数，恰半取偶。为免中间溢出，对数量 n 和价格 p 分别按 Basis b 做商余分解。先求 `a=(n/b)*p+(n%b)*(p/b)`，`r=(n%b)*(p%b)`，取 `a+r/b` 再据 `2*(r%b)` 与 b 比较进位，等号仅奇数进位。超出最终域即报 `usage.overflow`。报价与结算分开按币种累加，禁止 float/double、默认汇率或按单事件先舍入。账单小数精度超过 9 且多出位非零，报 `usage.precision`。
4. Compare 只接收已出具且窗口、计量粒度和币种完全相同的供应商行，货币不同报 `usage.currency`。空集的 InvoicedNanos 为 null，明确零额发票是 0。Delta=已开票−估算，任一未知则 null。核对永远不能修改原报价。Check 要求相同币种及非负阈值，未知返回 Unknown，大于等于阈值返回 Reached，其他 Below，不触发封禁或支付。记录字段按固定顺序序列化，数字回读逐字符验证，禁止对负数溢出取绝对值。

### 读写顺序、缺测传播与核对

1. `MemoryUsageStore` 对受信计量账户开放，实例不接受不可信前端直接传入 Meter。先检查停止、字段与维度，再在短临界区内执行查重、容量判定、插入。时间戳与数量非负，Quantity 允许 null，非法为 usage.invalid。ReadAsync 在首次 MoveNext 捕获匹配项的不可变副本，释放锁后按 EventId 的 StringComparer.Ordinal 排序，枚举期间不阻塞写入。外部数据库比较必须等价于 UTF-16 ordinal，不能直接把 UTF-8 二进制排序当同义实现。持久导入器对排序键使用无 BOM 的 UTF-16BE 字节，按字段独立索引，拒绝未配对代理项。
2. QuoteAsync 在第一次读取前深复制配置并验证第一段起点、末段终点与账期两端严格一致，Tier 首个有限上界必须大于 0。报价对同段事件先合计所有已知值。首个含缺测的段只展示已知 Units 及可确定分配给这些单位的 Free 下界，NanoCost=null，后续所有段保守返回 Free=0、NanoCost=null。ai.input_total 的每一段成本始终为 null，禁止混入差价。HasEstimates 只要见过 Estimated 就为 true，包括数量未知的记录。完整空快照的普通 Meter 每段 Units=Free=NanoCost=0。避免计量缺口被空集冲掉，未完成的 AI 维度组不得发布为完整快照。
3. 同一账户和 SKU 的模型操作 ID 跨租户及冷启动唯一。导入器按 (Provider,Account,Sku,Region,EventId) 验证相同时间和来源，要求 output 加 input 与 cached 两项，或 output 加 input_total，二者互斥。分次写入中途只留未发布工作项，写入冲突不补新键。已知输入、命中缺测时允许单独报告总输入，不能据此给缓存差价报价。只知道命中而未知总输入时保留原始计数作证据，input_total=null。MemoryUsageStore 仅用于原子性测试，跨维度完整性由导入器在发布前检查，不在每次 Record 时要求其他维度已到达。

   导入器在完整分组验证通过后提供单独的计价视图，实现 IUsageReader。读取 ai.input 或 ai.cached 时，把同一 Provider、Account、Sku、Region、Unit 和窗口内每条 ai.input_total 各投影一次到所读 Meter，保留 EventId、AtUnixMs、Source，Quantity 固定 null。与该维度原始行按 EventId ordinal 归并返回。重复键拒绝 usage.snapshot。其他维度原样读取。投影不写入原始快照，禁止把总输入用作未命中或命中数量。计价方只向 QuoteAsync 交付此视图，避免混合分组被报成全量。
4. CompareAsync 先校验 Estimate 的币种、段数、版本唯一性、0≤Free≤Units、非负成本与合计，已知总计必须等于每个已知段之和，存在未知段则总计必须未知，错误为 usage.snapshot。更正行引用验证在导入与核对两处执行。核对按 Issuer、InvoiceId、LineId 分组流读，每张票最多 65536 行，保存当前票的原行 ID 集和待核引用，换票前逐一检查，跨票、自引、孤立引用和更正再更正均为 usage.snapshot，超限 usage.capacity。开票累加按固定顺序逐步 checked，任一步或最终相减越界报 usage.overflow。不通过绝对值转符号。Check 的阈值负数为 usage.invalid，币种不同优先报 usage.currency，包括金额未知时。

## 持久化字节与重放

主包静态类 `UsageWire` 仅提供 `byte[] Encode(Observation value)` 和 `DecodeObservation`。计价包静态类 `PricingWire` 对 Tariff、Estimate、InvoiceLine 分别提供 `byte[] Encode(T value)` 重载和对应的 `DecodeTariff`、`DecodeEstimate`、`DecodeInvoiceLine`。从旧草案迁移时，后三种记录的调用方只更换类名，沿用全部版本 1 字节。解码方法均只收一个 `ReadOnlyMemory<byte> bytes`，返回对应非空记录，不使用运行时泛型分派。一条记录使用一个 JSON 数组，首项为数值 1，第二项分别为字符串 observation、tariff、estimate、invoice，其余依 record 形参顺序平铺。嵌套 record 只写有序字段数组，列表再套外层数组。枚举照写名称，所有整数含 Basis 都是十进制字符串，禁止负零、正号、前导零、小数和指数；空值写 null，布尔为 JSON 布尔。UTF-8 无 BOM、无空白或尾行，禁止孤立代理项，只转义引号、反斜线及控制字符（小写四位十六进制）。每条 ≤ 1 MiB，按最小字段数检查后分配，额外项、非规范重编码、版本/类型错配报 usage.format；不自动将缺测默认成零。

导入器按来源快照 ID 分区，先落只读原始数据，再写临时版本。数据库唯一列使用独立字段及二进制排序，不拼接未转义的 ID。逐条校验 Meter、数量和时间，检查价表唯一性、更正引用、整期覆盖与权威账单合计。发布事务内按 (Meter,Version) 在持久目录登记规范价段内容，以同一格式的 PricingWire.Encode(Tariff) 逐字节比对，跨格式先按原版解码。同版本异值报 usage.tariff。登记成功后以旧快照 ID 为 CAS 条件切换指针，失败回滚该事务。崩溃前未切换的临时版本不可见，切换后丢确认按同一 ID 读回核实。Pricing 只验证本次传入的配置，跨发布校验由导入器承担。

报价宿主在读取配置前一次固定来源快照 ID 并持有该分区的读取租约，由同一 ID 同时装配 schedule 和已绑定分区的 IUsageReader。首次 MoveNext 只捕获该分区的记录，禁止再解析当前指针。等待枚举器释放后才在 finally 中释放租约。历史报价连同来源 ID 保存，重算按原 ID 装配。Reader 无事件时仅对完整来源快照中的普通维度报价 0。缺失或不完整来源拒绝为 usage.snapshot。

格式迁移只能按原版本解码后写新快照。迁移验收以同组逐键匹配、数量、逐段价格、估算、币种、开票金额和 Delta 全部一致为准，任何精度丢失都不得发布。旧有报价保留原价表和原始记录引用。回滚只切换读取指针，保留原事件、去重键、确认状态和更正链；跨版本重复按领域字段相等判断，不按格式版本重计。无版本旧文件一律拒绝。

## 2026-12-23 参考和取舍

* OpenCost [v1.122.0](https://github.com/opencost/opencost/tree/96c67b0ce4223049ec94b44659123aa7b0f8c1b8) · [develop `3535a89e5aa7`](https://github.com/opencost/opencost/tree/3535a89e5aa7d76f267c4b8bf0187f72f134b383)（Apache-2.0）。[cloudcost.go](https://github.com/opencost/opencost/blob/3535a89e5aa7d76f267c4b8bf0187f72f134b383/core/pkg/opencost/cloudcost.go) 的 CloudCostSetRange.LoadCloudCost 与 [cloudcost_test.go](https://github.com/opencost/opencost/blob/3535a89e5aa7d76f267c4b8bf0187f72f134b383/core/pkg/opencost/cloudcost_test.go) 的 TestCloudCost_LoadCloudCost（Off Grid 窗口）→ US-02。借鉴 [成本与分配规范](https://opencost.io/docs/specification/) 的窗口和供应商成本区分，点事件保留原时刻，避免用浮点比例重分配账单。
* FinOps Foundation 的 [FOCUS](https://focus.finops.org/docs/specification/v1-5/) [v1.5](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/tree/09d09ab07fbbb098eea09452222154c5d14eb407) · [working_draft `2f0fe5c1e64b`](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/tree/2f0fe5c1e64b8bda2b86ad627c1bc94cabc0df59)。对照 [billedcost.md](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/blob/2f0fe5c1e64b8bda2b86ad627c1bc94cabc0df59/specification/datasets/cost_and_usage/columns/billedcost.md)、[consumedquantity.md](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/blob/2f0fe5c1e64b8bda2b86ad627c1bc94cabc0df59/specification/datasets/cost_and_usage/columns/consumedquantity.md) 设计 US-03/05，开票金额独立于估算，保留币种和更正证据。引用 Joint Development Foundation Projects 及 FOCUS 贡献者的 [CC BY 4.0 资料](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec/blob/09d09ab07fbbb098eea09452222154c5d14eb407/license.md)，未声明完整 FOCUS 导出兼容。
* [Workers 价格文档](https://developers.cloudflare.com/workers/platform/pricing/) → US-04。按账户、月度、请求和 CPU 独立维度建模。此处的数值向量为合成数据，供应商导入器须独立锁定价格生效条件与适用计划。
