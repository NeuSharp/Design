# Kx.Diagnostics · 有界追踪、结构化日志和指标

只依赖 [Core](core.md)。每次调用显式持有一个观测会话，横切入口负责终止。禁止将日志当作 [Usage](usage.md) 的消费记录、权限判断依据或持久审计证明。业务模块无需引用本包，组合根用装饰器接入。本包无常驻线程、后台定时器、全局当前请求或静态租户缓存。

## 公开面

### DG-08 · 给业务入口加一层观测

应用增加 Kx.Diagnostics，将下面两个声明放在已标记的 App 上。模板默认用 DisabledObservation.Instance，只有显式提供 IExporter 和独立 span ID 源的配置才发信号。导出器只借用当前请求允许使用的传输。替换 exporter 不改业务调用。

```csharp
[KxExport("Telemetry", typeof(IObservation))]
internal static partial class App {
    [KxProvide("telemetry", KxLife.Scoped)]
    internal static IObservation BuildTelemetry(IClock clock,
        [KxFrom("span")] IIdSource? ids = null, IExporter? exporter = null)
        => exporter is null ? DisabledObservation.Instance :
            new Observation(clock, ids ?? throw new KxException(
                new KxError("diagnostics.missing_ids", "Span ID source required.")),
                exporter, ["cart.ask", "model.call"],
                ["cart.accepted"], ["ai.rate_limited"], 100);
}
```

两项可选依赖均按 [静态装配](generators.md) 的缺省 null 规则处理。未绑定 IExporter 时即使提供 ID 源也禁用，不调用 NewId。显式启用导出却没有键为 span 的独立 ID 源时，在解析 Telemetry 时拒绝并抛出不可重试的 diagnostics.missing_ids，禁止借用业务 ID 源。

应用在外层入口调用一次，内部调用借同一会话并显式传递 parent。以下 finally 位于最后一次读取响应体之后、scope 释放之前。清理预算由宿主给出，必须匹配原身份和 TraceId。

```csharp
var telemetry = App.Telemetry(scope);
try {
    return await Observe.RunAsync(telemetry, "cart.ask", parent, scope.Context,
        span => service.AskAsync(question, span.Current, scope.Context));
} finally {
    var report = await telemetry.FlushAsync(cleanup);
}
```

主包静态 `Observe.RunAsync<T>(IObservation observation, string operation, Parent? parent, KxContext context, Func<ISpan,Task<T>> action)` 返回 Task<T>。Start 一次，每次只执行一次 action。正常返回结束为 Ok。原上下文取消且抛取消异常记 Cancelled，core.deadline_exceeded 记 Expired，其他异常记 Failed。RunAsync 只把捕获的 KxException.Error.Code 传给 End，其他异常传 null，不读消息或派生属性。它不持有错误目录。先 End 再 Dispose，保持原结果或异常，Flush 只在最外层。使用装饰器时只在一个边界登记操作，避免双计。流的整个 await foreach 和释放放在 action 内，禁止只包创建枚举器。未采样时两项指标仍产生，禁用则不消耗 ID。核读 [Micrometer 的生命周期](https://github.com/micrometer-metrics/micrometer/blob/7febb8c35d04f729f22a222a84af172e6aa3bf0d/micrometer-observation/src/main/java/io/micrometer/observation/SimpleObservation.java#L149-L189) 与 [无处理器和谓词测试](https://github.com/micrometer-metrics/micrometer/blob/7febb8c35d04f729f22a222a84af172e6aa3bf0d/micrometer-observation/src/test/java/io/micrometer/observation/ObservationTests.java#L54-L84)，DG-08 验证嵌套顺序、禁用、采样和失败隔离。

### DG-11 · 选择探针、观测和导出器

| 最小装配 | 唯一所有者 | 无此装配时 |
|---|---|---|
| Kx.Diagnostics.Health → Core | Health、Availability、IReadinessCheck、Probes、CheckStatus、ReadinessReport 与 DG-09、DG-10。保留命名空间 Kx.Diagnostics，不使用会与枚举同名的子命名空间 | 宿主可继续读取本地生命周期。禁止隐式开放健康端点 |
| Kx.Diagnostics → Core | IObservation、IExporter、Observation、Observe 和传播、计数、队列、Flush。传入手写 IExporter 即可消费，DG-01 至 DG-04、DG-08 无需探针与 OTLP | 探针仍可独立运行，既不采样也不依赖 TraceId 的格式之外的诊断状态 |
| Kx.Diagnostics.OpenTelemetry → Core、Diagnostics | TelemetryExporter、Meter 接线和 OTLP/HTTP JSON 编码及确认，承接 DG-05 至 DG-07 的传输部分。HTTP 和目的地由宿主实现 IOtlpTransport | 主包只接应用显式传入的导出器，不发现收集器、不建 Meter、不向网络发送 |

单独引用探针包，传入 `new Probes(() => new Availability(true,true), clock, [])` 即可验证存活与就绪。三个项目均不引用 Boot、HTTP、Usage 或对方的内部成员。组合根独占路由映射、认证、清理预算和资源释放。导出失败不改变就绪状态，检查失败不补写指标或费用。两条路径共用同一宿主状态读取函数时，不能在健康检查内调用 Flush，也不能在导出器内调用健康端点。

### DG-09 · 存活、就绪和内部探针

[Actuator 的探针组](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/module/spring-boot-health/src/main/java/org/springframework/boot/health/autoconfigure/actuate/endpoint/AvailabilityProbesHealthEndpointGroups.java#L59-L89) 及[默认成员测试](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/module/spring-boot-health/src/test/java/org/springframework/boot/health/autoconfigure/actuate/endpoint/AvailabilityProbesHealthEndpointGroupsTests.java#L76-L111) 将存活与就绪分开。Kx.Diagnostics.Health 只增加下面的便携面，宿主组合根负责转译 [Boot](boot.md) 生命周期和 HTTP 输出。

```csharp
public enum Health { Up, Unknown, Down }
public sealed record Availability(bool Live, bool Ready);
public interface IReadinessCheck {
    string Name { get; }
    Task<Health> CheckAsync(KxContext context);
}
public sealed class Probes {
    public Probes(Func<Availability> state, IClock clock,
        IReadOnlyList<IReadinessCheck> checks, int budgetMs = 100);
    public Health Live();
    public Task<Health> ReadyAsync(KxContext context);
}
```

* `new Probes(ReadState, clock, [schemaCheck])`。ReadState 每次原子读取一次 host.State，Starting 和 Draining 映射 (true,false)，Ready 映射 (true,true)，Failed 和 Stopped 均为 (false,false)。未发布 host 时仅宿主可报告 Starting 或启动失败。Live 只投影本地状态，无 scope、锁库、模型或远端请求。无检查项时 Ready 只取 Ready 且 Live。无 Boot 时应用可直接提供相同状态函数。
* 仅显式加入最多 16 个只读就绪检查，名称沿用操作文法，重复构造失败。先检查状态，再按名称 ordinal 串行，在共同的 `context.Child(default, deadline)` 下调用，deadline 取父截止与当前加 budgetMs 的较早值，溢出饱和，预算 1..1000。Down 立即结束，未知枚举、异常和子预算超时记 Unknown，未超时可继续检查，优先级 Down 高于 Unknown 高于 Up。每项前后检查停止，外层取消透传，返回前状态变为非就绪时强制 Down。无定时能力的宿主仅可装配本地有界检查，禁止遗留未等待任务、重试或探测付费服务。
* 默认不映射任何路由。经内网入口和探针权限验证后才显式映射 GET /health/live 和 /health/ready，检查前拒绝未授权请求。仅 Up 返回 200，其余 503。正文仅 `{"status":"up"}`、down 或 unknown 对应的同形 JSON，禁止缓存、输出异常、版本、依赖名或配置。排空中不新开业务 scope。DG-09 在检查暂停时触发 Draining，仍须存活、拒绝新流量。

### DG-10 · 在一次就绪检查中定位失效依赖

值班人员在收到 503 时要判断是否正在排空、哪个依赖没有响应、哪些检查因短路未运行。参考 [Spring Boot 按可见性裁剪健康组件](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/module/spring-boot-health/src/main/java/org/springframework/boot/health/actuate/endpoint/HealthEndpointSupport.java#L97)。Kx 的公共响应始终维持 DG-09 的单一状态，另提供同一次运行的受信内部视图。

* 探针包增加 `public sealed record CheckStatus(string Name, Health? Status)`、`public sealed record ReadinessReport(Health Status, bool HostReady, bool BudgetExpired, IReadOnlyList<CheckStatus> Checks)` 与 Probes 的 `public Task<ReadinessReport> InspectReadyAsync(KxContext context)`。Name 只来自构造时校验并保存的静态表，Status 为 null 表示没有开始。返回报告逐项复制成有界只读列表。报告无依赖 URL、异常、租户和指标标签。默认不记录也不对外提供。
* 有独立探针运维权限的内部调用仅执行 `var report = await probes.InspectReadyAsync(context)` 一次，以 report.Status 投影响应，按需把报告交给内部工单。外部调用仍走 ReadyAsync。两个公开入口共用一次执行算法，各次调用相互独立，普通路径不分配明细表。不为取报告再调用 ReadyAsync，不在实例中保存“最近一次”结果，不提供自动注册的诊断端点。
* 先复查父停止，取一次宿主状态。初次读取的宿主状态非就绪立即 Down、HostReady=false、检查全部未运行。否则按 DG-09 的共同预算调用，外层取消或截止原样传播，无报告。仅子预算到达则 BudgetExpired=true，在途检查记 Unknown，尚未开始的保持 null。检查抛错或返回未知枚举也记 Unknown，但只在预算实际到达时置 BudgetExpired。Down 立即短路，已观察到的 Down 优先于后续超时。最后一次父停止与宿主状态复查决定是否允许交还结果，HostReady 取终态 Live 且 Ready，排空时即使所有检查已通过仍 Down。零检查时不启动子计时。

### DG-12 · 追踪一次并行履约

逻辑上的 Observability 由现有 Kx.Diagnostics 提供。应用在已核验入口启动 worker.invoke，实际分支分别登记 parallel.dispatch、queue.consume、d1.query、do.invoke、r2.get、model.call、api.call，拒绝、降级和补偿按受信目录登记 policy.reject、policy.degrade、job.recover。使用 DG-08 的 Observe.RunAsync 包住每次实际操作，包括枚举、尾片与释放。未发生的派发不造子 span。并行子任务分别借父级 Current，汇合后结束父项。父项 8 ms、两个并行子项 6 和 5 ms 可以同时成立，分项和 11 不能代替端到端时间或 CPU。

调用者只能在可信服务边界传播单个合法 traceparent。公共请求和第三方回调先重建上下文，忽略上游强制采样请求。跨队列、重放或长时间等待时，以新会话和新 span 表示本次消费。保存的父链只在已验证来源、同租户且唯一父级时可用。合批跨多个父级建立新根，逐租户再开各自会话，禁止把第一项 TraceId 当整批的父。关联索引由宿主持有，按域隔离保存 (AttemptId,TraceId,SpanId) 与有限失效时间，仅允许具备排障权限的主体在该域内查询。禁用、无 Current 或不保留跟踪时允许索引缺失。封存后不再延长保留，撤权立即拒读。计量主键、钱包、用户、任务键、对象路径、队列正文、令牌和 Logpush 标记均不进入 Entry、Meter、OTLP 或公开探针。

### DG-13、DG-14 · 读懂调用延迟和缺口

主包新增下列纯聚合面，供手装的 IExporter 消费一批数据，不注册全局状态。只按静态操作与结果分桶。示例 `var rows = Latency.Summarize(batch, ["worker.invoke","model.call"]);`。宿主把结果附在同一导出尝试的受限运维记录中，另存 Flush 报告。

```csharp
public sealed record LatencyRow(string Operation, Outcome Outcome, bool Overflow,
    int Samples, long? TotalMs, IReadOnlyList<int> Buckets);
public static class Latency {
    public static IReadOnlyList<LatencyRow> Summarize(IReadOnlyList<Entry> batch,
        IReadOnlyList<string> operations);
}
```

1. 每次传 0..32 项和同一会话的静态白名单。只消费 Duration，忽略其他信号。沿用构造时目录规则，未知名称折叠为 other。仅 Overflow=true 时使用 overflow 和 Ok 占位。非法列表、未知 Signal、Duration 负值或未知 Outcome、Overflow=true 却未带 overflow 与 Ok、Overflow=false 却使用 overflow抛 ArgumentException，不泄露输入值。仅返回有样本的行，按 Operation ordinal、Outcome 枚举序、Overflow 升序，列表及桶均为只读副本。桶边界为 1、10、100、1000 ms 和正无穷，非累计，命中第一个大于等于时长的上界。Samples 为这些桶之和，TotalMs 用 checked Int64，溢出则该行该列 null，仍保留桶和数量。
2. 调用者按会话和批序号仅合并一次，窗口固定取该次导出首次收取的 UTC 分钟，跨分钟的迟到批单列，不把收取时刻当作事件时刻。对同标签按列 checked 合并，任一未知维持未知，汇总计数越界则停止发布该窗口。Count 与 Duration 可能跨批或分别被丢，不配对猜测。额外展示累计 Dropped、Unknown、溢出桶数量和采样配置。拒绝部分批后不补发已记录的 Meter。禁用、无监听器或不完整窗口不宣称零错误。仅按完整桶分布累计上界估计分位，若落在末桶只报超过 1000 ms，禁止平均各实例的 P99。
3. 平台日志、跟踪与应用各自配置目的地、采样及保留期限，默认不外传。允许关闭、收紧采样或撤销目的地，下一会话按新配置，已开会话在每次外发前仍需复核出口授权。撤销即停止外发，按已有失败规则报告，禁止换目的地重试。导出异常不得改变业务、[资源尝试](usage.md)、并行预算、限流、已生效的商业账或探针。禁止用延迟、TraceId、抽样总数或 日志作扣款依据。

### 基础类型与规则

```csharp
public enum Outcome { Ok, Failed, Cancelled, Expired }
public enum Severity { Info, Warn, Error }
public enum Signal { Span, Log, Count, Duration }
public enum FlushState { Sent, Failed, Cancelled, Expired }
public sealed record Parent(string TraceId, string SpanId, bool Sampled);
public sealed record Entry(Signal Signal, string Name, long StartUnixMs, long EndUnixMs,
    string? TraceId, string? SpanId, string? ParentId, Severity? Level, Outcome Outcome,
    string? Code, long Value, bool Overflow);
public sealed record Report(FlushState State, int Sent, int Dropped, int Unknown);
public interface IExporter {
    Task ExportAsync(IReadOnlyList<Entry> batch, KxContext context);
}
public interface ISpan : IDisposable {
    Parent? Current { get; }
    void Log(Severity severity, string eventName, string? errorCode);
    void End(Outcome outcome, string? errorCode = null);
}
public interface IObservation {
    ISpan Start(string operation, Parent? parent, KxContext context);
    Task<Report> FlushAsync(KxContext context);
}
public static class Propagation {
    public static Parent? Parse(string? traceParent);
    public static string Format(Parent parent);
}
```

`Observation(IClock clock, IIdSource spanIds, IExporter exporter, IReadOnlyList<string> operations, IReadOnlyList<string> events, IReadOnlyList<string> errors, int samplePermille) : IObservation`。主包提供 `DisabledObservation.Instance`，返回无分配空句柄和空报告，调用方在构造额外数据前判断 Current。所有目录均为静态受信清单，按 ordinal 匹配，各至多 256 项且非重复，单项为 `[a-z][a-z0-9_.-]{0,63}`，other 和 overflow 为保留操作名。无效配置在构造时抛 ArgumentException。禁止自动把动态值加入清单。

## 传播与过滤

* [W3C traceparent](https://www.w3.org/TR/trace-context/) v00 子集。仅接收唯一、未拼接的 55 字符头，四段长度 2/32/16/2，全小写十六进制，trace、span 禁全零。读 flags 低位，写 00 或 01。空或非法返回 null，由入口重建 trace。Format 参数非法抛 ArgumentException。只在受信边界传入上游 Parent，不传播 baggage、tracestate、租户和身份。Header 不能决定授权或绕过采样上限。
* TraceId 始终取 context。parent.TraceId 不同或 parent 非法视为无父。受信父级未采样时不升采样。其余按 TraceId 最后 4 位十六进制值与 `floor(65536*samplePermille/1000)` 比较，小于阈值保留，samplePermille 取 0..1000。SpanId 来自独立注入的 16 位非零小写十六进制 ID 源，非法值或会话内重复值关闭该 span 的传播并计丢弃，不能替换业务结果。未采样仍传播 Sampled=false 且记录指标。父上下文只用来传播关联，TraceId 不可用于鉴权。
* ISpan.End 和 Log 负责在保存前按本会话冻结的错误目录做 ordinal 查找，null 保留为空，命中取目录内字符串，其他一律替换为 diagnostics.redacted。内部收尾用的 diagnostics.unfinished 由会话自己写入。任何未登记的传入值都不得暂存或进队。日志仅接收已登记的事件名、Severity、过滤后的错误码、关联 ID 和时刻。Level 为 Error 时 Outcome=Failed，其他 Ok。未知事件丢弃，未知错误码替换为 `diagnostics.redacted`，未知操作固定为 `other`。**绝不**接收 Error.Message、Exception.ToString、SQL、URL、请求体、工具参数、凭证、用户名或租户标识。标签仅允许静态 operation 与 Outcome，不得把 TraceId、SpanId 或错误文本做标签。
* Start 记录 IClock UTC 毫秒，End 记录墙钟延迟，负值或减法溢出钳为 0，EndUnixMs 同时调整到起点。墙钟延迟不代表 CPU。End 仅第一次有效，未显式 End 的 Dispose 以 Failed、`diagnostics.unfinished` 收尾。流式调用到枚举终止或 Dispose 后才 End。异常时保留业务原异常，取消优先于截止时间，不从异常文本提取字段。

## 容量、并发与失败

1. 每个会话累计最多 64 个有效 span 句柄，超过返回空句柄并增加 Dropped。若采样，每次 End 写 Span，每次 Log 写 Log。采样无关的指标每次 End 产生 Count=1 和 Duration=经过毫秒，Name 均为受控 operation。先按 (Name,Outcome) 分配最多 31 个标签组合，超额组合归入独立 `overflow` 桶、Outcome=Ok 占位、Overflow=true，导出只带溢出标签。重复旧组合仍用原桶，两个指标总和均不重复计入。指标 Entry 的关联字段和 Level 为空。
2. 事件队列最大 256 项，按完成顺序先入先出，超限丢新项并计 Dropped。采样命中的 Span 优先于它的两个指标入队。容量内只持有静态清单引用及已验证 ID、数值，不缓存输入对象。计数器在 int 最大值饱和。计数含义为未接纳的操作数或 Entry 数，未采样的正常省略不计。
3. 状态 Open → Sealed → Done。短临界区内完成 Start、Log、End 和首次 Flush 截止点的线性化，不跨 await 持锁。首次 Flush 自动结束未关闭句柄，按创建顺序记 unfinished，取一次快照。相同会话的其他 Flush 共享同一结果，禁止后续写入，后续 End、Log 无操作。导出器不得回调自身 Flush，使用独立的无埋点传输。
4. 每批最多 32 条，同一 Observation 最多一批在途，等待其全部子请求结束再发下一批。不同会话可以并发，同一 IExporter 实例不得以跨会话锁等待其他会话的 I/O。组合根共享的导出器、端点及传输须支持并发，缓冲、令牌和结果按调用隔离。每批前检查停止，取消/超时则剩余项记 Dropped 并返回对应状态。发送中异常含当前批全部记 Unknown，后面未发批记 Dropped。只统计 exporter 完整成功的批为 Sent。失败不重试，不递归发日志，不影响业务成功或异常。协作式导出器必须遵守截止预算和取消，由宿主负责中断进行中的 I/O，禁止通过悬空 Task 忽略导出。导出器由组合根拥有。

### 逐项填充与结算规则

* 每次请求创建独立 Observation。首次 Start 绑定 (TraceId,TenantId,SubjectId)，后来不匹配的 Start 返回空句柄并计一次 Dropped，不接受请求传入的另一个 TraceId 污染快照。Flush 可用同身份和 TraceId 的清理上下文，首个合法 Flush 固定导出预算。身份不匹配的调用不封存、不读出已有报告，返回 `Report(Failed,0,0,0)`。空会话与 DisabledObservation 返回 `Report(Sent,0,0,0)`；禁用句柄 Current=null。封存后 Start 也是空句柄，不再修改报告。Current 为只读 Parent 快照，End 后不能再用该句柄发日志。
* 每个被接纳的 Start 恰调用一次 IIdSource.NewId，异常、格式错、会话内重号或与当前父 SpanId 相同均不重取。此句柄 Current=null、丢一次关联、抑制 Span 和 Log，End 仍产两项无关联指标。未采样且 ID 正常时 Current 保留父链并带 Sampled=false，省略日志不算 Dropped。任何未登记的 operation 映射 other，未登记 event 在已采样活动句柄上丢一项。未知 Severity 丢弃，未知 Outcome 收束为 Failed 和 diagnostics.redacted。系统产生的 diagnostics.unfinished 和 diagnostics.redacted 无需用户登记。
* Span 的 Level=null、Value=0、Overflow=false，ParentId 只保留通过验证的父 SpanId。Log 的两个时间同为调用时刻，SpanId 为所属句柄，ParentId=null、Value=0、Overflow=false。Count 和 Duration 均使用所属 Span 调整后的起止时刻，Code=null，计数与时长均逐条入队，不做提前聚合，标签组合只限指标。超限时分别按未入队 Entry 计丢失。绝不在指标队列中放入原始动态操作名。
* 批前停止无 Unknown。在途发生异常，状态依次按首个合法 Flush 的 token 已取消、截止已到、其余失败判 Cancelled、Expired、Failed。当前批整体 Unknown。已成功返回的批保留 Sent，不因之后停止改判。最后一个批次成功即 Sent，包括先前已发生容量丢弃的情况。报告四个字段各自确定，禁止用 Sent 数替代操作成功数。
* 业务先取消而宿主仍允许清理时，保存业务原异常并显式 End(Cancelled)。宿主用 `new KxContext(original.TraceId, cleanupToken, cleanupDeadlineUnixMs)` 另建有界清理上下文，有身份时用 WithIdentity 绑定同一已核验主体与租户。不能用 Child 或 Link 清除原取消。该预算只供清理，禁止重启业务。等待 Flush 完成后在原 catch 内原样重抛。传入原已取消上下文时仍按批前停止处理。

## 可选 Kx.Diagnostics.OpenTelemetry

桥包引用 Core、Diagnostics。使用 TFM 的 System.Diagnostics.Metrics，`TelemetryExporter(Meter meter, IOtlpEndpoint endpoint, IClock clock) : IExporter` 借用三者，组合根传入与 Observation 相同的 IClock。组合根按 Meter 仅构造一个 exporter 并供多个请求共用，在构造时一次创建 `kx.operations` Counter<long>（单位 `{operation}`）与 `kx.duration` Histogram<long>（ms），以 operation、outcome 或仅 `otel.metric.overflow=true` 记录。桥只负责 [Meter 发布](https://learn.microsoft.com/en-us/dotnet/core/diagnostics/metrics-instrumentation)，由宿主监听并选择聚合与导出。无监听不代表数据已送达收集器。

桥包的公开传输和确认契约如下。组合根提供只负责单次原始 HTTP 交换的 IOtlpTransport，装配 `OtlpEndpoint(IOtlpTransport transport) : IOtlpEndpoint` 后交给 TelemetryExporter，借用对象的所有权不转移。

```csharp
public interface IOtlpEndpoint {
    Task PostAsync(string path, ReadOnlyMemory<byte> body, KxContext context);
}
public interface IOtlpTransport {
    Task<OtlpReply> PostAsync(string path, ReadOnlyMemory<byte> body, KxContext context);
}
public sealed record OtlpReply(int Status, string? ContentType, IOtlpBody Body);
public interface IOtlpBody : IAsyncDisposable {
    ValueTask<int> ReadAsync(Memory<byte> buffer, KxContext context);
}
```

`IOtlpEndpoint.PostAsync` 返回 Task，仅在 [OTLP/HTTP JSON](https://opentelemetry.io/docs/specs/otlp/) 200 且无拒绝项时完成，其他均失败。每批先投指标，再按 traces、logs 顺序跳过空组。静态编码 resourceSpans/scopeSpans/spans 与 resourceLogs/scopeLogs/logRecords，路径 `/v1/traces`、`/v1/logs`，scope.name 为 Kx.Diagnostics。保留原十六进制 ID、父子关系，Unix 毫秒 checked 乘 1000000 写十进制字符串。Span kind=1，Failed/Expired 的 status.code=2，其他为 0。Log body.stringValue=Name，severityNumber 为 9/13/17。只导出 outcome 和非空 error.type。不得事后补建改变 SpanId 的 Activity。NET/WASM 目标各自验证 Metrics、静态 JSON、可取消的 endpoint，桥失败时主包仍可接自定义 exporter。

## OTLP 投递、确认和版本

在投指标前以及每个非空子组调用 endpoint.PostAsync 前，桥均用首个合法 Flush 的 `context.ThrowIfStopped(clock)` 查预算。即使 traces 已确认，logs 前停止也不能调用第二次 PostAsync，异常交给会话把该批整体记为 Unknown，已投指标不回滚。传输对象只在请求完成前借用只读字节，异步延迟消费必须自存副本。JSON 使用 UTF-8、无 BOM 与尾 LF，字段顺序按 DG-06 字节向量。只发送静态标识，无需任意对象序列化。对根 Span 省略 parentSpanId，子 Span 在 spanId 后写 parentSpanId，缺省 Code 不产生 error.type。时间限制为 0..18446744073709 毫秒，用 UInt64 checked 乘法；超出时本批导出失败，不写回截断值。Outcome 写小写名称，Level 仅映射数值。日志以 Log 发生的 EndUnixMs 作为 timeUnixNano。桥内按首次出现顺序保留各信号的组内顺序。

传输只对上述固定路径发一次 application/json POST，不跟随重定向、不重试、不过滤状态码、不预读完整正文。透传状态和原始 Content-Type，交付响应前由传输清理失败请求。取得 OtlpReply 后，OtlpEndpoint 立即用 finally 确保对 Body 恰调用并等待一次 DisposeAsync，状态错误或取消也如此。传输及逐次 ReadAsync 均遵守同一 context 的取消与截止。读取至返回 0 才确认 EOF，每次最多请求 min(8192,65537−已读) 字节，读到第 65537 字节立即失败。状态、媒体类型或确认内容不合格抛带静态码 `diagnostics.otlp_rejected` 的 KxException，Retryable=false。传输、解析或释放异常均不写入日志，会话只交付 Report。

OtlpEndpoint 要求 HTTP 200、唯一 application/json 媒体类型（忽略大小写，允许单个 charset=utf-8 参数）和严格 UTF-8 JSON 对象。按对应路径读取 partialSuccess 的 rejectedSpans 或 rejectedLogRecords，缺省和零表示无拒绝，正数、重复键、非法计数、截断响应或空体均作为失败。OtlpEndpoint 将回复限制为 65536 字节、32 层，拒绝任何重复键，partialSuccess 如存在必须是对象。计数仅接受非负 Int64 十进制字符串或等值 JSON 整数，禁止小数、指数、符号或前导零。忽略未知扩展键，绝不记录服务端 errorMessage。若发生部分成功，整批按 Unknown 计，不能通过补投其他子组声称已确认。正常返回仅代表 exporter 处理完该批，Meter 本身不提供远程确认。

运行中不持久化会话或导出队列。升级时停止接收新会话，旧实例按原配置 Flush 一次，等结果或宿主截止后丢弃未确认项；已结束的 TraceId 与 SpanId 永不重写。新版本另建会话，已有计数器不得原名更改单位或聚合语义。破坏性修改使用新指标名，旧窗口保留旧名称，禁止在同一窗口把两种统计相加。

## 2026-12-23 证据与 TestSpec

* Micrometer [v1.18.1](https://github.com/micrometer-metrics/micrometer/tree/7febb8c35d04f729f22a222a84af172e6aa3bf0d) · [main `f04d05037072`](https://github.com/micrometer-metrics/micrometer/tree/f04d05037072b367736105ef74372ff048bf0bb6)（Apache-2.0）。[MeterFilter.java](https://github.com/micrometer-metrics/micrometer/blob/f04d05037072b367736105ef74372ff048bf0bb6/micrometer-core/src/main/java/io/micrometer/core/instrument/config/MeterFilter.java) 与 [MeterFilterTest.java](https://github.com/micrometer-metrics/micrometer/blob/f04d05037072b367736105ef74372ff048bf0bb6/micrometer-core/src/test/java/io/micrometer/core/instrument/MeterFilterTest.java) 的 maximumAllowableTags、maximumAllowableTagsWhenAlreadyInAllowableTagValuesShouldNotAffect → DG-02。吸收[注册前过滤](https://docs.micrometer.io/micrometer/reference/concepts/meter-filters.html)，指标受控降维，不做无限标签缓存。
* OpenTelemetry .NET [core-1.22.0](https://github.com/open-telemetry/opentelemetry-dotnet/tree/2563321301c8ddaed308a00add77ecfaaa341bf5) · [main `4401900eb36a`](https://github.com/open-telemetry/opentelemetry-dotnet/tree/4401900eb36acf667129ba82bebe8b70181c8105)（Apache-2.0）。[AggregatorStore.cs](https://github.com/open-telemetry/opentelemetry-dotnet/blob/4401900eb36acf667129ba82bebe8b70181c8105/src/OpenTelemetry/Metrics/AggregatorStore.cs) 的溢出点和 [MetricApiTests.cs](https://github.com/open-telemetry/opentelemetry-dotnet/blob/4401900eb36acf667129ba82bebe8b70181c8105/test/OpenTelemetry.Tests/Metrics/MetricApiTests.cs) 的重复注册、单位检查 → DG-02/05。[BatchExportProcessor.cs](https://github.com/open-telemetry/opentelemetry-dotnet/blob/4401900eb36acf667129ba82bebe8b70181c8105/src/OpenTelemetry/BatchExportProcessor.cs)、[BatchExportActivityProcessorTests.cs](https://github.com/open-telemetry/opentelemetry-dotnet/blob/4401900eb36acf667129ba82bebe8b70181c8105/test/OpenTelemetry.Tests/Trace/BatchExportActivityProcessorTests.cs) 的 CheckOnEndRacingShutdownIsAlwaysRejectedOrWaitedFor、CheckExportDrainsBatchOnFailure → DG-03/04。保留有界批次和收尾竞争检查，以显式 Flush 替代常驻线程。字段对照[日志模型](https://opentelemetry.io/docs/specs/otel/logs/data-model/)和[追踪 API](https://opentelemetry.io/docs/specs/otel/trace/api/)，不声明完整 SDK 等价。
