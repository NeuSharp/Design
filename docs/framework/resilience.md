# Kx.Resilience · 单次调用的时间、并发与重试

只引用 [Core](core.md)。应用按上游服务和已知操作注册策略实例，所有配置在装配时冻结。实例生命周期即统计边界。持久任务由 [Execution](execution.md) 负责延迟重新调度，[Reliability](reliability.md) 负责不确定副作用核对。二者在一次租约内使用 MaxAttempts=1，避免把瞬时重试与持久重投次数相乘。

## 公开 API

```csharp
public enum ReplaySafety { Never, ReadOnly, ProviderKey }
public enum Observation { Unknown, NotSubmitted, Confirmed }
public enum BreakerState { Closed, Open, HalfOpen }
public sealed record Attempt<T>(T? Value, KxError? Error, Observation Observation,
    int? RetryAfterMs = null);
public sealed record CallSpec(ReplaySafety Safety, string? StableKey);
public sealed record Options(int MaxAttempts = 3, int TotalMs = 3000,
    int AttemptMs = 1000, int BaseDelayMs = 100, int MaxDelayMs = 1000,
    int Concurrency = 8, int QueueSize = 0, int QueueWaitMs = 0,
    int Window = 20, int Minimum = 10, int FailPercent = 50,
    int OpenMs = 30000, int PerTenant = 4);
public sealed record Snapshot(BreakerState State, int Active, int Waiting,
    int Sampled, int Failed, long Generation);
public interface IResilienceTimer {
    long ElapsedMs { get; }
    Task DelayAsync(int milliseconds, CancellationToken cancellation);
    IDeadline Arm(int milliseconds);
}
public interface IDeadline : IDisposable { CancellationToken Token { get; } }
public interface IJitter { int Next(int exclusiveUpperBound); }
public interface IResiliencePipeline {
    Snapshot Inspect();
    Task<Attempt<T>> RunAsync<T>(CallSpec spec,
        Func<int,KxContext,Task<Attempt<T>>> invoke, KxContext context);
}
```

公开密封类 `ResiliencePipeline(Options options,IClock clock,IResilienceTimer timer,IJitter jitter) : IResiliencePipeline` 按实例注入。具体类另提供宿主管理方法 `public void StopAccepting()`，不要求业务调用方管理生命周期。装配要求 MaxAttempts 1..16，所有正时长 1..86400000 毫秒，BaseDelayMs≤MaxDelayMs，AttemptMs≤TotalMs；Concurrency 1..1024，PerTenant 1..Concurrency，QueueSize 0..1024，与 QueueWaitMs 同为 0 或同为正，Minimum 1..Window≤4096，FailPercent 1..100。错误报 `resilience.invalid_policy`。禁止把策略名或租户 ID 映射到无界静态字典。ProviderKey 要求经验证的目标按同一非空键抑制重复且去重时长覆盖总预算，能力由装配者绑定，调用方传入 StableKey 缺失、变更或未绑定直接拒绝。无能力时只允许 Never 或无副作用读取。

### 顺序、取消和结果

1. `ThrowIfStopped` 在入队、获准、每次调用及延迟后运行。每次逻辑调用保存最早单调截止 D，入口初始化为 `sat(m0 + TotalMs)`。每次成对采样 `(m=timer.ElapsedMs,u=clock.UtcNowUnixMs)`，若有父截止 p，先比较 p 与 u，令 `a = p <= u ? 0 : sat(p-u)`，更新 `D=min(D,sat(m+a))`。无父截止跳过更新。所有队列授权、证明复核、Arm、回调结算与退避决策都按 `remaining = D <= m ? 0 : sat(D-m)` 计算，sat 为 long 饱和运算。UTC 回拨不可放宽已收紧的 D。倒退的单调源报 `resilience.clock_invalid`。无可用计时器或链接能力在进入回调前拒绝。计时器来自宿主异步机制，禁止 Thread.Sleep、阻塞信号量或全局轮询线程。
2. 顺序固定为总预算及重放证明 → 停收与熔断短路 → 同步取得准入槽和熔断许可 → 重试循环 → 每次预算 → 用户委托。将一次逻辑调用（含退避）作为一个并发槽和一个统计样本，半开探针永远只调用一次。退避期间不释放槽，减少持续故障时新增流量。跨服务组合先选一层所有者，Analyzer 仅对可静态证明内外两层 MaxAttempts 都大于 1 的 RunAsync 嵌套在内层调用处报 `KXRESILIENCE001`，对声明为 Never 却对 Unknown 显式再次调用同一写操作的分支报 `KXRESILIENCE002`。纯可重试委托直接注入，无反射代理。
3. 每次取 `span=min(AttemptMs,remaining)`，仅在 span>0 时通过 `timer.Arm(span)` 及 `context.Link(timerToken,sat(u+span))` 传入子上下文，计时器只负责取消。始终等待本次回调真正结束，逆序释放 Link 和计时器后才可能再次进入。不承诺硬中断忽略取消的 I/O。超时后迟到的已确认结果保留 Confirmed 与原值，记录超时，不再重试。未确认的超时返回 `resilience.timeout`、Unknown。父取消优先于超时，抛带父 token 的 OperationCanceledException；已确认写入必须在供应商适配层独立记录，取消不能证明未写。没有证据的外部调用按 Unknown 核对。用户抛出的未分类异常保持原异常，不自动重试。
4. 成功要求 Error=null 且 Confirmed。确认的终态错误不重试。其余仅当 Error.Retryable=true、未到尝试上限、未取消且符合下表时再试。失败 Attempt 不得携带有所有权的 Value，适配器先释放失败响应。RetryAfterMs 负数报 `resilience.invalid_result`。

| 安全类别 | NotSubmitted | Unknown |
| --- | --- | --- |
| Never | 允许（须证明尚未提交） | 停止，记录未决 |
| ReadOnly | 允许 | 允许 |
| ProviderKey | 允许 | 保持原键并验证剩余去重窗口后允许 |

第 i 次失败（从 1 计）取 `cap=min(MaxDelayMs,BaseDelayMs×2^(i-1))`，采用饱和乘法。取 `max(jitter.Next(cap+1),RetryAfterMs??0)`，不缩短供应商等待指示。超出 MaxDelayMs 或不小于剩余预算直接交回最后结果；零延迟不调计时器。重试前重新检查同一稳定键。流只包装建连，不重放已交付流。invoke 的子上下文和计时器仅供建连。返回 Confirmed 前，适配器须结算所有依赖子令牌的操作并解除注册。消费者以原父上下文独立控制后续读取和截止，先清理流，再释放其作用域和父租约。无法脱离建连子令牌的流交宿主在此管道之外管理整个生命周期。未交付的流由适配层在退出前释放。

### 准入与熔断

实例内短同步区只保护计数、队列和状态，不跨 await、不在锁内执行委托或唤醒回调。空租户共享匿名桶。按租户 FIFO、多租户按首次进入顺序循环，每次释放从下一个有资格桶取一项，不越过同租户队首。满载且无等待位返回 `resilience.busy`，排队超时返回 `resilience.queue_timeout`，均为 NotSubmitted，不计样本。撤销、超时和授权竞争对同一等待项只允许一次状态转换，取消已获槽项仍必须归还。空桶立即删除，桶数最多 Concurrency+QueueSize。此限流只保护本实例。

Closed 保留最近 Window 个完成样本，成功记 0，暂时故障、超时、未分类上游异常记 1。无关的调用方错误、主动取消、准入拒绝不采样。样本数达到 Minimum 且 `100*failed >= FailPercent*sampled` 时切 Open，记录单调时间及递增代数，拒绝排队剩余与新入调用 `resilience.open`。在同一准入锁内，未到期 Open 或已有探针的 HalfOpen 在检查并发槽和队列之前一律返回 retryable 的 resilience.open、NotSubmitted，不排队、不采样。Open 到期或 HalfOpen 空闲时，仅在取得可用槽时原子授予唯一探针，Open 同步转 HalfOpen。若旧代仍占满槽或租户额度，本次立即 busy，不占探针也不排队。探针成功清空窗口转 Closed，失败转 Open 重新计时；探针取消或不采样则释放资格保持 HalfOpen。每次切换增代，旧代完成仅归还槽，不再更改窗口。释放顺序为记录结果、退还探针和槽、出队、锁外唤醒。Inspect 返回一致只读副本。

### 在线替换

宿主校验新实例后停止向旧实例路由，调用旧实例的幂等 StopAccepting。该方法在准入锁内永久关闭新准入，摘除尚在等待的项，清空等待桶。抢先取得槽的调用按原预算运行至结算，不能取消已提交操作。出队、取消、超时与停收按同一等待项的首次终态转换判胜。锁外撤销等待计时和注册，唤醒被摘除者，统一返回 `resilience.stopped`、Retryable=false、NotSubmitted，既不计样本也不转移到新队列。后到旧实例的有效请求在判熔断前返回同一拒绝。StopAccepting 不阻塞等待活跃调用，宿主须等待所有旧 RunAsync（含被拒等待者）结算再释放依赖。进程崩溃时没有清队回调，重启只重建实例，未决写另由持久层核对。

## RS16 · 只有一个重试所有者

Resilience 只依赖 Core，提供有限调用内的准入、时间预算和结果观察，直接注入无需代理、Boot 或存储。调用方在接入端按以下表格固定所有权。连接器适配负责翻译结果，主包不引用 Messaging、Execution、Reliability、Integration 或任何云库。

| 边界 | 调用内选择 | 下一次推进的所有者 |
| --- | --- | --- |
| 纯只读服务调用 | ReadOnly，默认 Options | 本次 pipeline 在预算内决定 |
| 单条消息提交 | 默认直接调用，显式要求准入时 Never 且 MaxAttempts=1 | 调用方保留原 Id 核对，禁止隐式重发 |
| 具有未决外部效果的步骤、Outbox 中继 | 步骤统一 Never 且 MaxAttempts=1，中继只按一次 Sink 调用 | 各自已确认的 Job 或 Relay 记录，单独核对后再判定 |
| 可靠路由和组扫描 | 路由只包一次 ReadOnly 强读，扫描复用 Job 的一次预算 | 同域 CAS 争用重读由路由负责，过期由扫描作业负责 |

同一调用嵌套时只有最外一层拥有尝试次数。纯读适配器在已受控步骤内不再安装第二条多次策略。入队确认只可映射为该次提交的 Confirmed，业务结果仍单独判定。取消、超时和无证据故障不能据此制造 NotSubmitted。何时释放槽以实际回调结束为准，迟到的已确认结果仍要交给上层核对。

## 状态的持久化边界

Snapshot 只供当前实例观察。禁止序列化许可、等待者、取消源、单调时间、重试委托或熔断环形缓冲。实例重造时 Closed，Generation=0、样本与并发计数均零。应用配置只绑定 Options 的具名整数，同名重复或未知字段拒绝，缺项按签名默认值。没有 Resilience 私有网络帧。跨实例重试由 Execution 保存绝对到期时刻与已消耗次数，由 Reliability 保留原始意图与可重放证据。旧版无法解释的重放类别统一停发，不映射为 ReadOnly。适配器必须把真正的提交状态显式转换为 Observation，禁止按其他模块枚举序号强转。例如 Messaging 的 Accepted=2 只证明入队，应用回执仍可能是 Unknown。

## 装配证明与失败裁决

运行库声明 `[assembly: AssemblyMetadata("Kx.Generation", "1")]`。四参构造器默认禁用 ProviderKey。增加五参重载，末参为 `IReplayEvidence evidence`，唯一方法 `long? ValidUntilUnixMs(string key,KxContext context)`。它由固定上游绑定提供，同步查询已经核实的原始授权和去重范围，返回该租户、目标及原操作键的排他截止。无证明返回 null，禁止临时生成或续期。StableKey 只允许 ProviderKey 使用，1..128 个 ASCII 字符 `[A-Za-z0-9_.~-]`。前置验证要求有效截止严格大于 now+总剩余毫秒，失败报 `resilience.replay_unavailable` 且不入队。每次发送前按原始截止与现证明取较早值，并以单调时间限制初始剩余窗口。排队后首发条件不再满足返回同码 NotSubmitted。已有尝试则交回最后的累积证据。适配器须按原键发送完全相同请求，无法固定请求或保证期限内接纳时选择 Never。

- 计次从 1 开始。未知枚举、无 Error 却未 Confirmed、失败带非默认 Value、成功带 RetryAfterMs 均报 `resilience.invalid_result`，不启动下一次。非法 jitter 值报 `resilience.invalid_jitter`。重试时任何一次 Unknown 持续有效，此后某一次 NotSubmitted 不能抵消它。仅同一操作已 Confirmed 才清除不确定性，否则返回最后错误与 Unknown，异常退出由持久调用方保留未决记录。
- 入队到期取 QueueWaitMs 与总剩余较小者，等时先父取消、再总限、再队列限、最后发槽。总限在首发前耗尽返回 timeout 和 NotSubmitted，重试等待中耗尽则交回已累积结果。busy、queue_timeout、open 和 timeout 的 Error.Retryable=true，重试资格仍须另判。停收返回 stopped/false，不得映射为满载、兜底或重试。其余配置或协议错误抛 KxException，不采样。回调 OCE 只有父取消或子计时器实际到期才归因，否则保留原异常。
- 每次逻辑调用只以最终结果计样。迟到 Confirmed 仍返回原值，但本次记超时失败。及时成功记成功，Retryable 故障或未分类异常记失败，及时非 Retryable 业务拒绝不采样。未到期 Open 与已有探针的 HalfOpen 在队列和并发额度判定前短路，不入等待队列。半开无样本时探针位释放，代数不变，下一调用仍可成为唯一探针。

## RS14 在上游接口选择具名策略

在 [Boot](boot.md) 模板的 Kx.Generated 命名空间内替换示例根。此例由 F02 组合工程编译，应用引用 Core、Aop、Boot、Resilience 和 PrivateAssets=all 的 Generators。KxComposition、KxProvide、KxBind、KxExport、KxLife 取 [Generators](generators.md) 注入的 Kx.Generated 声明，KxProxy、KxReplaySafe 与 IKxAsyncAdvice 取 Kx.Aop，Options 与 Resilient 取 Kx.Resilience。由标准 Starter 提供 IClock，宿主绑定 IResilienceTimer 和 IJitter，三者均要求无键且唯一的单例。计时能力须能服务并发调用且不保存请求句柄。以下 PricesClient 只执行一次传输尝试，将提交观察值转换为现有 Attempt。业务方用一次调用取得最终结果。

```csharp
[KxProxy("upstream")]
public interface IPricesClient {
    [KxReplaySafe, Resilient("pricing", ReplaySafety.ReadOnly)]
    Task<Attempt<int>> Fetch(long id, KxContext context);
}

[Kx.Boot.KxApplication, KxComposition("default")]
[Kx.Boot.UseStarter(typeof(Kx.Boot.StandardStarter))]
[Kx.Boot.UseService(typeof(IPricesClient), typeof(PricesClient))]
[KxBind("timer", typeof(IResilienceTimer), typeof(HostTimer), KxLife.Singleton)]
[KxBind("jitter", typeof(IJitter), typeof(HostJitter), KxLife.Singleton)]
[KxExport("Prices", typeof(IPricesClient))]
internal static partial class App {
    [KxProvide("pricing", KxLife.Singleton, Key="pricing", Profile="default")]
    internal static Options Pricing() => new(MaxAttempts: 2, TotalMs: 900, AttemptMs: 300);
}
```

```csharp
var result = await App.Prices(scope).Fetch(7, scope.Context);
if (result.Error is { } error) throw new KxException(error);
return result.Value;
```

- Resilience 声明 `public sealed ResilientAttribute(string name, ReplaySafety safety)`，只读 Name、Safety，方法上一次且不可继承。名称采用 DI Key 语法，类别必须显式选择。首版自动路径只收闭合 KxProxy 异步单值 `Task<Attempt<R>>`，一个输入和末位 KxContext。ReadOnly 需要 KxReplaySafe 且由声明者保证无副作用。Never 使用单次策略，不接受 KxReplaySafe。ProviderKey 需要逐调用原键与去重证明，使用前述五参构造器和显式 RunAsync；禁止直接用特性猜测这些信息。禁止将同一方法交给 Cacheable 或第二个重试所有者。
- 生成由 Boot 与 Aop 读取原始方法声明完成，Resilience 仍无独立生成特性。未被同编译 UseService 选中、非法形状/名称/类别、安全声明冲突、显式 KxUse(Resilience,…) 重复均报 KXBOOT005。原有静态误用诊断保留。按 Name 选择同 Key 的唯一单例 Options，未提供时 ReadOnly 使用 `new Options()`，Never 使用 `new Options(MaxAttempts:1)`。同一个名称只对应一个目标操作和安全类别；重复归属报 KXBOOT005。显式 Options 整体替换默认值，按 KxComposition 筛选 Profile。需要动态配置时用手写生命周期在部署预热阶段复制已验证整数并安装管道，禁止把请求快照注入单例。缺所需宿主能力的注册报 KXDI001，歧义 KXDI002。
- Boot 在启动生命周期校验 Options，构造每个名称的唯一 ResiliencePipeline，Never 若 MaxAttempts 不为 1 即 resilience.invalid_policy，整批不就绪。生成的槽在使用前已准备完成；关闭时按 Boot 排空顺序调用 StopAccepting，在线切换仍按上文先停止旧实例准入。不同 host 不共享计数。需要调用级计时器、外部持有的管道或不同策略替换协议时，撤下方法特性，以手工 KxUse 绑定完整闭合策略，不强制引入 Boot。
- 代理内生成 internal sealed `Resilience_Fetch(IResiliencePipeline pipeline)`，实现 `IKxAsyncAdvice<long,Attempt<int>>`，阶段 Resilience、Order=0，按完整元数据名参与构造器排序。实现 [Aop](aop.md) 约定的 `public Task<Attempt<int>> InvokeAsync(KxCall<long> call,KxNextAsync<Attempt<int>> next)`，调用一次 `pipeline.RunAsync<int>(new CallSpec(ReplaySafety.ReadOnly,null), (i, child) => next(child.Cancellation, child.DeadlineUnixMs), call.Context)`。每次尝试只进入剩余步骤。已调用 next 的终态保留完整 Attempt；准入短路时 **没有** next，因 Aop 不允许本阶段正常短路，代理抛带原 Error 的 KxException，保证目标调用 0 次。要求取得首发前 NotSubmitted 结构时直接调用 RunAsync。业务错误、取消与未决写不做默认值降级，是否提供只读兜底由外层显式决定。

### RS15 · 明示只读兜底与失败来源

报价页可以在上游繁忙时显示预先授权的参考价，同时保留失败原因。扣费和库存写入不能使用此入口。主包增加静态类 `ReadFallback`，方法 `Task<ReadResult<T>> RunAsync<T>(IResiliencePipeline pipeline,Func<int,KxContext,Task<Attempt<T>>> read,Func<T> local,IClock clock,KxContext context)`。返回 `sealed record ReadResult<T>(Attempt<T> Original,bool UsedFallback,T? Display)`，泛型均声明 `where T : notnull`，T 为不可变、无释放责任的业务值，local 返回 null 报 resilience.invalid_result。调用 `await ReadFallback.RunAsync<int>(pricing, fetchOnce, () => 90, clock, verified)`。fetchOnce 是单次只读传输，禁止传已带 Resilient 的代理或写操作。手工入口与 RS14 二选一，调用方声明每个委托只读，框架无法静态证明任意委托的外部行为。

1. 仅调用一次 `pipeline.RunAsync(new CallSpec(ReplaySafety.ReadOnly,null),read,context)`。成功返回 Original、false、原 Value。仅当 Error.Code 为 resilience.open、resilience.busy 或 resilience.queue_timeout 且 Observation=NotSubmitted 时，在槽释放后再次 ThrowIfStopped，调用 local 一次，再检查停止条件。返回原 Attempt、true、local 的值。Original 保留原错误和 RetryAfterMs，不能用替代值填回或视为上游确认。
2. local 只读取已按当前租户和权限核准的本地常量或快照，不做 I/O、不重入管道、不回填权威缓存。其他失败返回 Original、false、default，展示端先查 Error 与 UsedFallback，禁止把整数默认值当作合法报价。因停收摘除的等待项和停收后到达的请求均保留 stopped，不读 local，不通过 Inspect 反推失败原因。父取消、委托异常原样传播，local 抛错不重试。统计分别保留原管道样本与展示层采用替代值次数，不使用业务字段作标签。

参照 [Resilience4j Spring FallbackExecutor.execute](https://github.com/resilience4j/resilience4j/blob/f1c3be8e79d09c70d457b2f89c3f89d03f1b5720/resilience4j-spring6/src/main/java/io/github/resilience4j/spring6/fallback/FallbackExecutor.java#L24-L40) 及 [testPrimaryMethodExecutionWithFallback](https://github.com/resilience4j/resilience4j/blob/f1c3be8e79d09c70d457b2f89c3f89d03f1b5720/resilience4j-spring6/src/test/java/io/github/resilience4j/spring6/fallback/FallbackExecutorTest.java#L26-L42)。保留显式选用兜底的体验，静态泛型委托取代按名反射，保留原管道回执。

## RS17 · 在共享执行槽内做一次传输

[Governance](governance.md) 的池跨入口保留租户计数、分区和已分配资源。这里的管道只负责一个进程内的调用。普通只读用户继续直接调用 RunAsync。需要在共享分片上应用熔断时，由应用组合两个独立接口，Resilience 仍只引用 Core，不能从 Snapshot、熔断代数或本地排队长度推断整个池有空位。

1. 在任何本地许可之外申请分布式容量，等待时零 RunAsync、零回调、零本地队列。只有拿到唯一启动回执才进入本地管道。先核实平台预算、剩余时间和父取消。该路径的上游策略为 `new Options(MaxAttempts: 1, QueueSize: 0, QueueWaitMs: 0)` 与 `new CallSpec(ReplaySafety.Never, null)`。每租户的本地保护值仍生效。不得在本地槽里等另一个池，也不能在本地再排一条等待队列。
2. 若开路、繁忙或停止接收，调用方取得 NotSubmitted，无业务回调，已成功启动的容量在证实未向目标派发后按原票结束。已确认的上游拒绝只按适配器证据判断是否提交。遇到可信的资源限流且证实没有受理，可返回 Retryable=true、NotSubmitted 和非负 RetryAfterMs。携带相同 HTTP 状态却没有这份证据时保持 Unknown。管道均不睡眠、不替换目标、不开第二次尝试。外部持久所有者先核对再决定延期，下一次物理尝试仍使用原业务幂等键。
3. 本地计时器响起只触发取消，在途回调未退出前保持本地槽。传输返回后可以交回本地槽。若远端任务仍在运行或停止证据缺失，跨入口容量继续占用，即使本地 Active 已为零。确认所有受控工作停止后由授权核对事件归还一次。未决商业效果另行保留，不从槽的释放推断是否要扣费。应用不以重建本地实例、换区或开启只读兜底抵消这项占用。
4. 一次本地授权期间若授权主体或租户不匹配，必须在派发前终止。传输不能把调用子上下文保存给后继事件，后继事件重新验证并受原业务截止约束。队列的确认与再投归持久层。关停时依次停收新工作、处理已授权调用、保存核对记录、清理本地管道和依赖，未确认停止的占位保留。

## 研究对照

2026-12-23 读取 Polly 稳定 [8.9.1](https://github.com/App-vNext/Polly/tree/8c62032728ca06347daea183d1b45792cbf47216) 及 main，[RetryResilienceStrategy.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/src/Polly.Core/Retry/RetryResilienceStrategy.cs)、[RetryResilienceStrategyTests.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/test/Polly.Core.Tests/Retry/RetryResilienceStrategyTests.cs) 和 [TimeoutResilienceStrategyTests.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/test/Polly.Core.Tests/Timeout/TimeoutResilienceStrategyTests.cs) 抽查同版。`ExecuteAsync_CanceledDuringDelay_EnsureNotExecutedAgain`、`Execute_CallerCancellation_EnsureExceptionCarriesCallerToken` 对应 RS03/04。[RetryHelperTests.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/test/Polly.Core.Tests/Retry/RetryHelperTests.cs) 的溢出与最大延迟对照 RS02。这里使用有界全抖动，未复刻 Polly 的具体随机分布。

Resilience4j 稳定 [v2.4.0](https://github.com/resilience4j/resilience4j/tree/f1c3be8e79d09c70d457b2f89c3f89d03f1b5720)。master [CircuitBreakerStateMachine.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-circuitbreaker/src/main/java/io/github/resilience4j/circuitbreaker/internal/CircuitBreakerStateMachine.java) 与 [CircuitBreakerStateMachineTest.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-circuitbreaker/src/test/java/io/github/resilience4j/circuitbreaker/internal/CircuitBreakerStateMachineTest.java) 的 `shouldTransitionToHalfOpenAfterWaitDuration` 映射 RS05；[SemaphoreBulkhead.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/internal/SemaphoreBulkhead.java) 和 [SemaphoreBulkheadTest.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-bulkhead/src/test/java/io/github/resilience4j/bulkhead/internal/SemaphoreBulkheadTest.java) 的异步 FIFO 与 `shouldSkipCancelledPermissionAsyncWhenGranting` 来自 master 新增路径，未在上述稳定标签中发现，作为 RS06 场景依据。WASM 使用有界异步等待，不移植 JVM 线程池。

- [Resilience4j 的 Spring 配置](https://resilience4j.readme.io/docs/getting-started-3) 的业务入口参照 [RetryAspect.retryAroundAdvice](https://github.com/resilience4j/resilience4j/blob/f1c3be8e79d09c70d457b2f89c3f89d03f1b5720/resilience4j-spring6/src/main/java/io/github/resilience4j/spring6/retry/configure/RetryAspect.java#L104-L119) 与 [RetryConfigurationSpringTest.testAllCircuitBreakerConfigurationBeansOverridden](https://github.com/resilience4j/resilience4j/blob/f1c3be8e79d09c70d457b2f89c3f89d03f1b5720/resilience4j-spring6/src/test/java/io/github/resilience4j/spring6/retry/configure/RetryConfigurationSpringTest.java#L52-L88)。具名策略取自闭合装配图，方法只接一个重试所有者，用户 Options 覆盖默认。RS14 验收时，默认最多三次，显式两次，开路后零次。
