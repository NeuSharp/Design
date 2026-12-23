# Kx.Testing · 可复现实验与兼容性证据

框架测试分成两个边界。`Kx.Testing` 是仅供测试消费者引用的小包，只依赖 [Core](core.md)。每个领域的 Fake、编译失败输入、协议驱动和宿主资源工厂与该模块的测试一起维护。产品代码不能反向引用 Testing，测试辅助 API 也不能把 Cloudflare、数据库、MSTest、Roslyn 或上层 DTO 传入 Core。文档 CI 的职责见 [ci.md](ci.md)。

## 公开契约与时序规则

以下是拟定的 C# 公共面，命名空间 Kx.Testing，普通多目标库，方法体省略。

```csharp
public sealed class ManualClock : IClock {
    public ManualClock(long startUnixMs);
    public long UtcNowUnixMs { get; }
    public void Advance(long milliseconds);
    public void SetWallTime(long unixMs);
    public long ElapsedMs { get; }
}
public sealed class ScriptedIds : IIdSource {
    public ScriptedIds(IReadOnlyList<string> values);
    public string NewId();
    public int Remaining { get; }
}
public enum Fault { Fail, Pause, LoseReply }
public sealed record Cut(string Point, int Occurrence, Fault Fault);
public sealed record Visit(long Order, string Point, int Occurrence);
public sealed class Scenario : IAsyncDisposable {
    public Scenario(IReadOnlyList<Cut> cuts, int maxVisits = 4096);
    public IReadOnlyList<Visit> Snapshot();
    public Task ReachAsync(string point, KxContext context);
    public void Resume(string point, int occurrence);
    public void AssertComplete();
    public ValueTask DisposeAsync();
}
```

* 时钟起点接受 signed Int64，ElapsedMs 从零开始。Advance 只接受非负值，checked 预计算两列后同一同步区提交，溢出或非法参数两列均不变。SetWallTime 可倒退，只改变 UTC。读取不推进时钟。Deadline 观察 UTC，重试计时用 ElapsedMs。测试驱动显式调用 Advance 再放行 Pause，不模拟操作系统计时器。普通宿主可用 FakeTimeProvider 做第二个独立对照。
* ScriptedIds 构造时按索引复制，允许有意重复，拒绝 null 和空白项。每次成功只消费一项，耗尽抛 InvalidOperationException。TraceId 使用符合 Core 格式的独立列表，不从业务字段拼接。
* Scenario 不保留 context、payload 或租户身份。Point 只允许 ASCII 小写字母开头的 1..64 位字母、数字、点、下划线。Occurrence 为该点从 1 起的访问次序。maxVisits 为 1..1000000，重复计划键、未定义 Fault、非法名、越界序号、过多计划项在构造时拒绝。LoseReply 只准 `*.after_commit`。每个同步区只登记、迁移状态或取快照，任何回调和等待都在区外。Snapshot 是有序不可变副本。
* ReachAsync 先查释放和调用取消，预取消不消耗序号。每次合法访问按进入临界区的顺序递增全局 Order 和本点次序，再按精确二元键匹配一次。超额拒绝且保留既有记录。无匹配直接完成。Fail 与 LoseReply 分别抛 KxException `testing.failure` 和 `testing.reply_lost`，均不可自动重试。前者在操作前调用，后者只能由测试提供者在真实提交返回后替换回执。真实终止进程后从磁盘恢复必须另测。
* Pause 先登记等待者，再注册取消并检查竞态。Pending → Resumed / Cancelled / Disposed 由第一个在临界区取走等待者的人决定。取消以 OperationCanceledException 结束，释放导致 ObjectDisposedException。晚到的回调空操作，提前、重复或找不到目标的 Resume 抛 InvalidOperationException。每次路径至多完成一次，注销 token，异步完成不得在锁内触发 continuation。AssertComplete 要求所有计划已消费且零等待者，遗漏列出键。DisposeAsync 幂等，清掉等待者后拒绝新操作，保留 Snapshot 供失败报告。通过条件必须在释放前验证，释放不代表完成。
* 不复用可变 fixture。可复用编译产物，缓存键为源摘要、工具链、目标、编译标志、静态输入和锁摘要。实际运行用独立的 run/case/attempt 命名空间，结束按流、lease、scope、root、绑定、存储逆序销毁。只有显式恢复测试复用同一持久命名空间且必须创建新实例。测试 API 本身在目标不支持时移到进程外驱动，不向发布包注入替身。

## 从成熟实现提取验收机制 · 2026-12-23

| 上游发布基线和核读的开发快照 | 采纳与差异 |
| --- | --- |
| [Spring Framework 7.1.1](https://docs.spring.io/spring-framework/reference/testing/testcontext-framework/ctx-management/caching.html)，[DefaultContextCache](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-test/src/main/java/org/springframework/test/context/cache/DefaultContextCache.java) 与 [LruContextCacheTests](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-test/src/test/java/org/springframework/test/context/cache/LruContextCacheTests.java) | clearClosesContextHierarchyBottomUp、ensureEvictedContextsAreClosed → T04。复用编译输出，拒绝进程级共享身份和未关闭资源 |
| [dotnet/extensions 11.1.0](https://github.com/dotnet/extensions/releases/tag/v11.1.0)，[FakeTimeProvider](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/src/Libraries/Microsoft.Extensions.TimeProvider.Testing/FakeTimeProvider.cs) 和 [测试](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/test/Libraries/Microsoft.Extensions.TimeProvider.Testing.Tests/FakeTimeProviderTests.cs) | Advance_Backwards_ThrowsArgumentOutOfRangeException、TimerCallback_AdjustTimeBackwards_Works → T01。拆开 UTC 和单调经过时间，显式调度替代真实睡眠 |
| [Workers Vitest 1.13.2](https://www.npmjs.com/package/@cloudflare/vitest-plugin/v/1.13.2)，[isolation.test.ts](https://github.com/cloudflare/workers-sdk/blob/ba7384c8d0f4706e5e7ef8543994bd258884ee2f/packages/vitest-plugin/test/isolation.test.ts) 与 [官方隔离范围](https://developers.cloudflare.com/workers/testing/vitest-integration/isolation-and-concurrency/) | 单 Worker 与多 Worker 的独立存储测试 → T04/T05。同文件的测试可能共享存储，按用例隔离键并在下一例开始前证明确实清理 |

## 证据分层与性能裁定

按 [WASM 能力键](wasm.md) 分开记录普通托管、NativeAOT、NetWasm N/N+、官方 WASI W、workerd、真实供应商。每行包含仓库提交、Design 锁、用例 ID、输入指纹、前置状态、期望、观察值、事件顺序、目标和工具链、清理结果、产物指纹。未运行、环境阻塞、预期拒绝命中、通过、失败、语义不适用分开；负例通过不把目标改为可用。任何版本或输入漂移都产生新行。云端实验只在专用隔离资源和明确预算下执行，未配置时保持未验证。默认所有文档检查零外部服务消费。

性能比较只在正确性全部匹配后进行。固定同硬件、宿主、区域、版本、输入、并发数和 I/O，手写直调与模块实现交替 AB/BA，另与最近获准的同配置模块版本比较。独立消费者包括空入口、仅主包、主包与单桥、完整使用。每组 5 对，冷启动每对 30 个新实例，热路径每对预热 100 次再记录 1000 次，模块更大的固定批次以模块值为准。吞吐按有效完成数，延迟用升序 nearest-rank 的 p50/p95/p99，CPU 与等待分列。报告每对原始样本及中位相对变化，不能把不可观测的 GC 或内存填成 0。

初始工程门槛为设计值。功能偏差、超宿主限额、未释放句柄、私有数据串租户、声明可裁剪路径新增未处置的 [AOT 警告](https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/fixing-warnings) 一律阻断。相同配置有已接受基线时，压缩产物增加同时超过 5% 和 8 KiB，或 CPU/热 p95/峰值内存中位增长超过 10%、吞吐下降超过 10%，在独立重跑仍超限则阻止该配置发布。基线为零时要求新值也为零，压缩体积只用绝对门槛。首版记录直调增量和工程基线，不虚报回归率。不可观测项保留原因及替代计数，缺失目标必须的证据时禁止给出该项性能承诺。
