# Kx.Diagnostics · 有界追踪、结构化日志和指标

只依赖 [Core](core.md)。每次调用显式持有一个观测会话，横切入口负责终止。禁止将日志当作 [Usage](usage.md) 的消费记录、权限判断依据或持久审计证明。业务模块无需引用本包，组合根用装饰器接入。本包无常驻线程、后台定时器、全局当前请求或静态租户缓存。

## 公开面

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
* 日志仅接收已登记的事件名、Severity、已登记错误码、关联 ID 和时刻。Level 为 Error 时 Outcome=Failed，其他 Ok。未知事件丢弃，未知错误码替换为 `diagnostics.redacted`，未知操作固定为 `other`。**绝不**接收 Error.Message、Exception.ToString、SQL、URL、请求体、工具参数、凭证、用户名或租户标识。标签仅允许静态 operation 与 Outcome，不得把 TraceId、SpanId 或错误文本做标签。
* Start 记录 IClock UTC 毫秒，End 记录墙钟延迟，负值或减法溢出钳为 0，EndUnixMs 同时调整到起点。墙钟延迟不代表 CPU。End 仅第一次有效，未显式 End 的 Dispose 以 Failed、`diagnostics.unfinished` 收尾。流式调用到枚举终止或 Dispose 后才 End。异常时保留业务原异常，取消优先于截止时间，不从异常文本提取字段。

## 容量、并发与失败

1. 每个会话累计最多 64 个有效 span 句柄，超过返回空句柄并增加 Dropped。若采样，每次 End 写 Span，每次 Log 写 Log。采样无关的指标每次 End 产生 Count=1 和 Duration=经过毫秒，Name 均为受控 operation。先按 (Name,Outcome) 分配最多 31 个标签组合，超额组合归入独立 `overflow` 桶、Outcome=Ok 占位、Overflow=true，导出只带溢出标签。重复旧组合仍用原桶，两个指标总和均不重复计入。指标 Entry 的关联字段和 Level 为空。
2. 事件队列最大 256 项，按完成顺序先入先出，超限丢新项并计 Dropped。采样命中的 Span 优先于它的两个指标入队。容量内只持有静态清单引用及已验证 ID、数值，不缓存输入对象。计数器在 int 最大值饱和。计数含义为未接纳的操作数或 Entry 数，未采样的正常省略不计。
3. 状态 Open → Sealed → Done。短临界区内完成 Start、Log、End 和首次 Flush 截止点的线性化，不跨 await 持锁。首次 Flush 自动结束未关闭句柄，按创建顺序记 unfinished，取一次快照。相同会话的其他 Flush 共享同一结果，禁止后续写入，后续 End、Log 无操作。导出器不得回调自身 Flush，使用独立的无埋点传输。
4. 每批最多 32 条，串行调用。每批前检查停止，取消/超时则剩余项记 Dropped 并返回对应状态。发送中异常含当前批全部记 Unknown，后面未发批记 Dropped。只统计 exporter 完整成功的批为 Sent。失败不重试，不递归发日志，不影响业务成功或异常。协作式导出器必须遵守截止预算和取消，由宿主负责中断进行中的 I/O，禁止通过悬空 Task 忽略导出。导出器由组合根拥有。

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
