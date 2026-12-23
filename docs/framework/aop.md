# Kx.Aop · 静态接口代理与调用管道

`Kx.Aop → Kx.Core`，双目标 net10.0 和 net11.0。支持手写管道和可选的 [Generators](generators.md) 代理。代理无反射、无 IL 重写、无运行时表达式编译。只拦截通过代理实例发生的接口调用。目标内部 this、直接 new、原对象调用均绕过代理，授权边界必须由入口持有并只暴露代理。作用域由入口管理，代理不拥有被注入的目标、策略或时钟。

## 稳定签名

下列为 `Kx.Aop` 公开签名。所有策略可独立用手写类实现。T 是请求，R 是结果或单个流元素。无参数、void 及非泛型 Task 使用默认值 KxUnit。

```csharp
public readonly record struct KxUnit;
public readonly record struct KxCall<T>(string Operation, T Input, int Attempt, KxContext Context);
public enum KxPhase { Trace = 10, Security = 20, Validate = 30, Idempotency = 40,
    Cache = 50, Resilience = 60, Transaction = 70, User = 80 }
public enum KxEnd { Completed = 0, Failed = 1, Canceled = 2, Abandoned = 3 }

public delegate R KxNext<R>(CancellationToken additional = default, long? deadlineUnixMs = null);
public delegate Task<R> KxNextAsync<R>(CancellationToken additional = default, long? deadlineUnixMs = null);
public interface IKxAdvice<T,R> { R Invoke(KxCall<T> call, KxNext<R> next); }
public interface IKxAsyncAdvice<T,R> { Task<R> InvokeAsync(KxCall<T> call, KxNextAsync<R> next); }
public interface IKxStreamAdvice<T,R> {
    Task<IKxStreamExit> EnterAsync(KxCall<T> call);
}
public interface IKxStreamExit { Task ExitAsync(KxEnd end, Exception? error); }

public readonly record struct KxStep<A>(KxPhase Phase, int Order, A Advice) where A : class;
public static class KxPipeline {
    public static R Invoke<T,R>(string operation, T input, IClock clock,
        IReadOnlyList<KxStep<IKxAdvice<T,R>>> steps, Func<T,KxContext,R> target,
        bool replaySafe, KxContext context);
    public static Task<R> InvokeAsync<T,R>(string operation, T input, IClock clock,
        IReadOnlyList<KxStep<IKxAsyncAdvice<T,R>>> steps, Func<T,KxContext,Task<R>> target,
        bool replaySafe, KxContext context);
    public static IAsyncEnumerable<R> Stream<T,R>(string operation, T input, IClock clock,
        IReadOnlyList<KxStep<IKxStreamAdvice<T,R>>> steps,
        Func<T,KxContext,IAsyncEnumerable<R>> target, KxContext context);
}
```

手写调用方交付已按 `(Phase, Order)` 升序排列的只读序列，管道在首次使用前校验并快照。生成代理在构造时冻结每个方法的步骤，跨调用仅复用不可变部分。未知阶段、同阶段同序号、空项、未排序、多个 Resilience 或 Transaction、超过 32 项均在启动前拒绝 `aop.invalid_chain`。Operation 是稳定、非空的入口标识；跨模块协议名由调用方显式传入。KxCall 初始 Attempt=1，Input 只读传递，管道不复制对象图，策略不得原地改写鉴权与幂等输入。

## 编译期声明

使用 `Kx.Aop` 中的三个 sealed Attribute，Inherited=false。每个构造参数对应同名首字母大写的 public 只读属性。类名下列均省略 Attribute 后缀。

- `[KxProxy(string operationPrefix)]` 作用于顶层非泛型接口，一次。前缀匹配 ASCII `[a-z][a-z0-9_.]*`，不得有空段或尾点。独立方法的 Operation 为前缀、点、C# 方法名，区分大小写。拼接后须匹配 Security 使用的 ASCII `[A-Za-z][A-Za-z0-9_.-]{0,127}`。该代理不决定 HTTP 路由和 Hub 名。一个编译单元内标识不能重复。若接口同时标有 RpcService，前缀必须为 `{service}.v{major}`，后缀取该方法 RpcOperation 的 name。按 [RPC](rpc.md) 的原始声明逐字比较，保留服务名和操作名中的下划线。例如 `order_api` 版本 1 的 FindAsync 标记 find 时使用 `order_api.v1.find`。若存在 PublicAccess 或 RequireAccess，标记的 Operation 必须一致。跨域标记只读原始声明的构造参数，不引用其他特性输出。
- `[KxUse(KxPhase phase, Type advice, int order = 0)]` 可多次标在方法，指定实现对应闭合策略接口的可见、非抽象类。校验可空性、请求和返回类型，无隐式转换。无特性的成员仍由代理转发并检查停止条件。属性在构建时解析，运行时不读取 Type。
- `[KxReplaySafe]` 标在已具备幂等证明的单值方法。它只允许一次调用中发起多个串行尝试。重放仍由 Resilience 策略依据运行时请求和副作用证据决定。领域适配器将 RunAsync 每次提供的子上下文的 Cancellation 和 DeadlineUnixMs 传给 next，已确认结果保持 Confirmed；未知外部副作用无重放证据时禁止再调。没有该属性时第一次调用后禁止再次进入。

接口只能声明普通抽象实例方法，名称唯一，末参必须为非空 KxContext，前面为零个或一个值参数。多个输入使用具名 DTO。无继承、默认实现、属性、事件、重载、泛型方法、引用参数、指针或 ref-like 类型。支持 `void/R/Task/Task<R>/ValueTask/ValueTask<R>/IAsyncEnumerable<R>`；不支持嵌套任务、Task 包流、async void 和自定义 awaitable。ValueTask 只消费一次，桥到 Task 管道再包装返回。可空普通返回值保留可空性。流中禁止 ReplaySafe、Idempotency、Cache、Resilience、Transaction。异步方法禁止 Transaction，单次 D1 batch 放在服务内部。同步 Transaction 只接受声明为同步的实际事务适配器，禁止外部 I/O。静态检查无法证明任意目标内部的副作用，须用真实宿主回滚测试约束。

生成同命名空间 `internal sealed <接口名>Proxy : <接口名>`，role 为 Proxy。公开构造参数顺序固定为接口目标、IClock、去重后的各策略具体类型（完整 metadata name 按 Ordinal 排序）。例如以下显式声明。

```csharp
[KxProxy("catalog")]
public interface ILookup {
    [KxUse(KxPhase.Security, typeof(CheckRead))]
    [KxUse(KxPhase.Cache, typeof(ReadCache))]
    Task<Row> Read(Key key, KxContext context);
}
```

生成 `ILookupProxy(ILookup target, IClock clock, CheckRead advice0, ReadCache advice1)`。以构造器直接调用或装配根中手写的显式工厂接入。编译期 DI 声明不能引用尚未生成类型，工厂声明只使用已有接口和具体目标类型，工厂体直接构造代理。代理内部的构造器不会被另一个生成步骤扫描。

| 诊断（均为 Error） | 定位与处理 |
| --- | --- |
| KXAOP001 | 非法接口或操作标识，定位接口或重复标识 |
| KXAOP002 | 不支持的签名、重载或参数，定位第一个违规成员 |
| KXAOP003 | 策略不实现匹配的闭合接口、类型不可见或抽象，定位 typeof |
| KXAOP004 | 阶段、重复顺序、单例槽或容量冲突，定位冲突特性 |
| KXAOP005 | 异步事务、流上受禁阶段或重放声明，定位该特性 |
| KXAOP006 | 代理名称冲突，定位接口 |
| KXAOP007 | Aop 前缀与合法 RPC 服务版本或已声明授权操作不一致，定位冲突的 KxProxy 或入口特性 |

上述错误由生成器唯一报告，失败接口不发代理。只有合法的跨域输入才做 007 比对。已由 KXRPC 或 KXSECURITY 报告的非法输入不重复报 007。静态调用误用由 [Analyzers](analyzers.md) 单独报告。不得重复发同一条语义错误。

## 调用、恢复和资源协议

| 外到内 | 运行约束 |
| --- | --- |
| Trace | 首先启动一次，finally 关闭。只保留安全标识、阶段与分类。失败不能掩盖原异常 |
| Security | 凭证核验在装配已绑定上下文之前完成。此处做入口授权或验证已核准的决策，拒绝时零缓存读取。入口已调用相同安全门则不重复挂载，同样适用于验证 |
| Validate | 验证实际输入；失败不进入幂等、缓存或目标 |
| Idempotency | 验证键、租户与输入一致；重复返回已存结果。和写入同一真实事务的记录由目标在事务内提交，外围不能模拟原子性 |
| Cache | 命中短路；未命中只在成功返回且事务确认后发布，禁止失败和跨租户复用 |
| Resilience | 超时、并发和重试只交给一个所有者。每次重试创建新的内层状态，重新进入事务，退出后才允许下一次 |
| Transaction | 同步宿主事务内运行余下同步步骤，抛错回滚后向外传播。拒绝用异步等待模拟同步事务 |
| User | 内层业务装饰后调目标，成功或抛错均逆序退出 |

应用入口先开请求 Trace，再由 SecurityGate 核验匿名上下文，获得授权后打开 scope。此路径下外层已消费 Trace、Security 两阶段，代理直接从 Validate 开始，不在带身份的上下文上重复 EnterAsync。独立调用方若使用全部阶段，Security 步骤核对的是当前授权决定，不能在 advice 内替换身份。

### 审计和用量

组合根给最外层 Trace 的所有者注入技术审计回调 `Action<string, string, KxEnd>`，参数依次为 Operation、TraceId 和终态。入口与独立代理二选一挂载，回调独立于诊断采样。每次进入该层后在 finally 或流的 ExitAsync 调用一次。授权拒绝和校验错误记 Failed，幂等复用和缓存命中记 Completed，内部重试只报最终状态。尚未进入任何步骤即释放的独立流无回调。回调抛错只向诊断端报告固定分类，不重调、不覆盖主结果。此钩子不提供持久审计保证，需要随提交持久保存的业务事实由应用在真实事务中写入。

组合根另在实际资源适配器上接 [Usage](usage.md) 的 `IUsageSink.RecordAsync`。同一次调用可有多次派发。每次物理派发由适配器分配独立 EventId，同一观测重送保留 EventId、时间和全部字段。多个计量维度按 Meter 分开。未触及目标供应商时该供应商无派发观测，认证与缓存自身的资源另计。已派发但供应商用量缺测时 Quantity 为 null。禁止把 Trace、审计回调、Attempt 次数或返回成功当作计费依据。记录失败标记来源快照不完整，禁止因此重试业务操作。同步事务中不得等待异步采集。两种钩子均不增加 Aop 的 NuGet 依赖或阶段。

### 调用和流终态

每次进入步骤、调用 next 和目标前检查 ThrowIfStopped。拒绝访问时抛相应领域错误，正常短路只允许 Idempotency 和 Cache。其他步骤正常返回却未调 next 抛 `aop.missing_next`。策略是受信任的应用代码，管道不能抵御策略自行调用目标。目标异常保持原始异常对象，异步等待到实际终态，不在目标成功后以超时重写已提交结果。

代理传给每一步的 next 绑定当前输入和身份，仅能通过 Link 缩短预算和增加取消来源，内层结束后释放 lease。默认只能调用一次，只有 replaySafe 且位于 Resilience 的 next 可按 1、2、3…顺序重用，次数上界、退避和瞬态分类归 Resilience。每个异步调用跟踪实际进行中的内层 Task；并发重入、越界重放、外层已退出后延迟调用一律拒绝 `aop.invalid_next`。外层返回而内层仍运行时先禁止新调用，等待已启动任务清理，若另有主错保留主错，否则报 `aop.unjoined`。不得以不同线程或未 await 的 Task 脱离调用。捕获 continuations 的状态必须属于本次调用，不能缓存在策略单例内。同步重入和单线程 WASM 上的嵌套回调遵守相同检查。

**流的结束点是枚举终态。** Stream 返回时不取目标，不开启策略。每个返回值仅允许一次枚举，重复报 `aop.consumed`。首次 Move 以枚举器 token 和 Context 建 lease，逐个 Enter，把已成功的非空 exit 压栈，然后才取得目标枚举器。Move 前后检查取消和预算，禁止并发 Move 或并发释放（`aop.busy`），每次最多拉一项，不缓冲。未开始就 Dispose 不触发 Enter。耗尽、失败、取消、主动 break 分别为 Completed、Failed、Canceled、Abandoned，预算耗尽为 Failed。取源、Current 或 Enter 抛错时也退出已经进入的栈。先释放源，再逆序 await 所有 ExitAsync，最后释放 lease。失败时保留第一主错，后续清理异常只交诊断适配器，单独清理失败则整次失败并向外层报告 Failed。完成后的 Dispose 幂等。scope 由入口在整个枚举结束后关闭。

## 上游实读 · 2026-12-23

- Spring Framework [v7.1.1](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.1) 及 main [ReflectiveMethodInvocation.proceed](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-aop/src/main/java/org/springframework/aop/framework/ReflectiveMethodInvocation.java) 体现逐层推进和克隆调用栈。[AbstractAopProxyTests](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/aop/framework/AbstractAopProxyTests.java) 的 reentrance、cloneInvocationToProceedThreeTimes 对应 A03、A04。Kx 只在受控重试槽复制内链，采用显式代理，按[自调用限制](https://docs.spring.io/spring-framework/reference/core/aop/proxying.html)保留绕过负例。
- ASP.NET Core [11.0.1](https://www.nuget.org/packages/Microsoft.AspNetCore.App.Ref/11.0.1) 和 main [IHubFilter](https://github.com/dotnet/aspnetcore/blob/115002ae995bb61bf4e25b725a6be81e88355207/src/SignalR/server/Core/src/IHubFilter.cs)、[HubFilterTests](https://github.com/dotnet/aspnetcore/blob/115002ae995bb61bf4e25b725a6be81e88355207/src/SignalR/server/SignalR/test/Microsoft.AspNetCore.SignalR.Tests/HubFilterTests.cs) 中 GlobalFiltersRunInOrder、FilterCanSkipCallingHubMethod、InstanceFiltersWithIAsyncDisposableAreNotDisposed → A02、A05、A06。采纳顺序和所有权区分，限制短路并扩展流终止语义，不引入 Hub 依赖。
