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

`ResiliencePipeline(Options options,IClock clock,IResilienceTimer timer,IJitter jitter)` 按实例注入。装配要求 Attempts 1..16，所有正时长 1..86400000 毫秒，BaseDelayMs≤MaxDelayMs，AttemptMs≤TotalMs；Concurrency 1..1024，PerTenant 1..Concurrency，QueueSize 0..1024，与 QueueWaitMs 同为 0 或同为正，Minimum 1..Window≤4096，FailPercent 1..100。错误报 `resilience.invalid_policy`。禁止把策略名或租户 ID 映射到无界静态字典。ProviderKey 要求经验证的目标按同一非空键抑制重复且去重时长覆盖总预算，能力由装配者绑定，调用方传入 StableKey 缺失、变更或未绑定直接拒绝。无能力时只允许 Never 或无副作用读取。

### 顺序、取消和结果

1. `ThrowIfStopped` 在入队、获准、每次调用及延迟后运行。以入口时钟取 `min(TotalMs, DeadlineUnixMs - now)`，把本地剩余时间锚定到单调 ElapsedMs，计算前先比较绝对时间，差值与加法按 long 饱和，每次重算取历史最小剩余、单调剩余与当前绝对截止的最小值。向后调整时钟不得增加预算。倒退的单调源报 `resilience.clock_invalid`。无可用计时器或链接能力在进入回调前拒绝。计时器来自宿主异步机制，禁止 Thread.Sleep、阻塞信号量或全局轮询线程。
2. 顺序固定为总预算 → 有界准入 → 熔断许可 → 重试循环 → 每次预算 → 用户委托。将一次逻辑调用（含退避）作为一个并发槽和一个统计样本，半开探针永远只调用一次。退避期间不释放槽，减少持续故障时新增流量。跨服务组合先选一层所有者，Analyzer 对可见的 RunAsync 内再套多次策略报 `KXRESILIENCE001`，对声明为 Never 却对 Unknown 显式再次调用同一写操作的分支报 `KXRESILIENCE002`。纯可重试委托直接注入，无反射代理。
3. 每次通过 `timer.Arm(min(AttemptMs,remaining))` 及 `context.Link(timerToken,absoluteDeadline)` 传入子上下文，计时器只负责取消。始终等待本次回调真正结束，逆序释放 Link 和计时器后才可能再次进入。不承诺硬中断忽略取消的 I/O。超时后迟到的已确认结果保留 Confirmed 与原值，记录超时，不再重试。未确认的超时返回 `resilience.timeout`、Unknown。父取消优先于超时，抛带父 token 的 OperationCanceledException；已确认写入必须在供应商适配层独立记录，取消不能证明未写。没有证据的外部调用按 Unknown 核对。用户抛出的未分类异常保持原异常，不自动重试。
4. 成功要求 Error=null 且 Confirmed。确认的终态错误不重试。其余仅当 Error.Retryable=true、未到尝试上限、未取消且符合下表时再试。失败 Attempt 不得携带有所有权的 Value，适配器先释放失败响应。RetryAfterMs 负数报 `resilience.invalid_result`。

| 安全类别 | NotSubmitted | Unknown |
| --- | --- | --- |
| Never | 允许（须证明尚未提交） | 停止，记录未决 |
| ReadOnly | 允许 | 允许 |
| ProviderKey | 允许 | 保持原键并验证剩余去重窗口后允许 |

第 i 次失败（从 1 计）取 `cap=min(MaxDelayMs,BaseDelayMs×2^(i-1))`，采用饱和乘法。取 `max(jitter.Next(cap+1),RetryAfterMs??0)`，不缩短供应商等待指示。超出 MaxDelayMs 或不小于剩余预算直接交回最后结果；零延迟不调计时器。重试前重新检查同一稳定键。无流式重放，一旦交出流即把释放权交给消费者，本模块只包装建立连接阶段；禁止在已输出第一帧后重新调用。

### 准入与熔断

实例内短同步区只保护计数、队列和状态，不跨 await、不在锁内执行委托或唤醒回调。空租户共享匿名桶。按租户 FIFO、多租户按首次进入顺序循环，每次释放从下一个有资格桶取一项，不越过同租户队首。满载且无等待位返回 `resilience.busy`，排队超时返回 `resilience.queue_timeout`，均为 NotSubmitted，不计样本。撤销、超时和授权竞争对同一等待项只允许一次状态转换，取消已获槽项仍必须归还。空桶立即删除，桶数最多 Concurrency+QueueSize。此限流只保护本实例。

Closed 保留最近 Window 个完成样本，成功记 0，暂时故障、超时、未分类上游异常记 1。无关的调用方错误、主动取消、准入拒绝不采样。样本数达到 Minimum 且 `100*failed >= FailPercent*sampled` 时切 Open，记录单调时间及递增代数，拒绝排队剩余与新入调用 `resilience.open`。达到 OpenMs 后由第一个调用转 HalfOpen 并获得唯一探针，其他调用立即拒绝。探针成功清空窗口转 Closed，失败转 Open 重新计时；探针取消或不采样则释放资格保持 HalfOpen。每次切换增代，旧代完成仅归还槽，不再更改窗口。释放顺序为记录结果、退还探针和槽、出队、锁外唤醒。Inspect 返回一致只读副本。

## 状态的持久化边界

Snapshot 只供当前实例观察。禁止序列化许可、等待者、取消源、单调时间、重试委托或熔断环形缓冲。实例重造时 Closed，Generation=0、样本与并发计数均零。应用配置只绑定 Options 的具名整数，同名重复或未知字段拒绝，缺项按签名默认值。没有 Resilience 私有网络帧。跨实例重试由 Execution 保存绝对到期时刻与已消耗次数，由 Reliability 保留原始意图与可重放证据。旧版无法解释的重放类别统一停发，不映射为 ReadOnly。适配器必须把真正的提交状态显式转换为 Observation，禁止按其他模块枚举序号强转。例如 Messaging 的 Accepted=2 只证明入队，应用回执仍可能是 Unknown。

## 装配证明与失败裁决

运行库声明 `[assembly: AssemblyMetadata("Kx.Generation", "1")]`。四参构造器默认禁用 ProviderKey。增加五参重载，末参为 `IReplayEvidence evidence`，唯一方法 `long? ValidUntilUnixMs(string key,KxContext context)`。它由固定上游绑定提供，同步查询已经核实的原始授权和去重范围，返回该租户、目标及原操作键的排他截止。无证明返回 null，禁止临时生成或续期。StableKey 只允许 ProviderKey 使用，1..128 个 ASCII 字符 `[A-Za-z0-9_.~-]`。前置验证要求有效截止严格大于 now+总剩余毫秒，失败报 `resilience.replay_unavailable` 且不入队。每次发送前按原始截止与现证明取较早值，并以单调时间限制初始剩余窗口。排队后首发条件不再满足返回同码 NotSubmitted。已有尝试则交回最后的累积证据。适配器须按原键发送完全相同请求，无法固定请求或保证期限内接纳时选择 Never。

- 计次从 1 开始。未知枚举、无 Error 却未 Confirmed、失败带非默认 Value、成功带 RetryAfterMs 均报 `resilience.invalid_result`，不启动下一次。非法 jitter 值报 `resilience.invalid_jitter`。重试时任何一次 Unknown 持续有效，此后某一次 NotSubmitted 不能抵消它。仅同一操作已 Confirmed 才清除不确定性，否则返回最后错误与 Unknown，异常退出由持久调用方保留未决记录。
- 入队到期取 QueueWaitMs 与总剩余较小者，等时先父取消、再总限、再队列限、最后发槽。总限在首发前耗尽返回 timeout 和 NotSubmitted，重试等待中耗尽则交回已累积结果。busy、queue_timeout、open 和 timeout 的 Error.Retryable=true，重试资格仍须另判。其余配置或协议错误抛 KxException，不采样。回调 OCE 只有父取消或子计时器实际到期才归因，否则保留原异常。
- 每次逻辑调用只以最终结果计样。迟到 Confirmed 仍返回原值，但本次记超时失败。及时成功记成功，Retryable 故障或未分类异常记失败，及时非 Retryable 业务拒绝不采样。Open 拒绝在队列和并发额度判定前短路，不入等待队列。半开无样本时探针位释放，代数不变，下一调用仍可成为唯一探针。

## 研究对照

2026-12-23 读取 Polly 稳定 [8.9.1](https://github.com/App-vNext/Polly/tree/8c62032728ca06347daea183d1b45792cbf47216) 及 main，[RetryResilienceStrategy.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/src/Polly.Core/Retry/RetryResilienceStrategy.cs)、[RetryResilienceStrategyTests.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/test/Polly.Core.Tests/Retry/RetryResilienceStrategyTests.cs) 和 [TimeoutResilienceStrategyTests.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/test/Polly.Core.Tests/Timeout/TimeoutResilienceStrategyTests.cs) 抽查同版。`ExecuteAsync_CanceledDuringDelay_EnsureNotExecutedAgain`、`Execute_CallerCancellation_EnsureExceptionCarriesCallerToken` 对应 RS03/04。[RetryHelperTests.cs](https://github.com/App-vNext/Polly/blob/2f2627dd1dc7e28d3112aef375ad55f4152c45fb/test/Polly.Core.Tests/Retry/RetryHelperTests.cs) 的溢出与最大延迟对照 RS02。这里使用有界全抖动，未复刻 Polly 的具体随机分布。

Resilience4j 稳定 [v2.4.0](https://github.com/resilience4j/resilience4j/tree/f1c3be8e79d09c70d457b2f89c3f89d03f1b5720)。master [CircuitBreakerStateMachine.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-circuitbreaker/src/main/java/io/github/resilience4j/circuitbreaker/internal/CircuitBreakerStateMachine.java) 与 [CircuitBreakerStateMachineTest.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-circuitbreaker/src/test/java/io/github/resilience4j/circuitbreaker/internal/CircuitBreakerStateMachineTest.java) 的 `shouldTransitionToHalfOpenAfterWaitDuration` 映射 RS05；[SemaphoreBulkhead.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/internal/SemaphoreBulkhead.java) 和 [SemaphoreBulkheadTest.java](https://github.com/resilience4j/resilience4j/blob/2671d78c7b9852f9947199a932b26e050c0c6d65/resilience4j-bulkhead/src/test/java/io/github/resilience4j/bulkhead/internal/SemaphoreBulkheadTest.java) 的异步 FIFO 与 `shouldSkipCancelledPermissionAsyncWhenGranting` 来自 master 新增路径，未在上述稳定标签中发现，作为 RS06 场景依据。WASM 使用有界异步等待，不移植 JVM 线程池。
