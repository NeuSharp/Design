# Kx.Aop · 静态接口代理与调用管道

`Kx.Aop → Kx.Core`，双目标 net10.0 和 net11.0。支持手写管道和可选的 [Generators](generators.md) 代理。代理无反射、无 IL 重写、无运行时表达式编译。只拦截通过代理实例发生的接口调用。目标内部 this、直接 new、原对象调用均绕过代理，授权边界必须由入口持有并只暴露代理。作用域由入口管理，代理不拥有被注入的目标、策略或时钟。

## 稳定签名

程序集 `Kx.Aop` 声明 `[assembly: System.Reflection.AssemblyMetadata("Kx.Generation","1")]`，命名空间同名。下列为公开签名。所有策略可独立用手写类实现。T 是请求，R 是结果或单个流元素。无参数、void 及非泛型 Task 使用默认值 KxUnit。

```csharp
public readonly record struct KxUnit;
public readonly record struct KxCall<T>(string Operation, T Input, int Attempt, KxContext Context);
public enum KxPhase { Trace = 10, Security = 20, Validate = 30, Idempotency = 40,
    Cache = 50, Resilience = 60, Transaction = 70, User = 80 }
public enum KxEnd { Completed = 0, Failed = 1, Canceled = 2, Abandoned = 3 }

public delegate R KxNext<R>(CancellationToken additional = default, long? deadlineUnixMs = null);
public delegate Task<R> KxNextAsync<R>(CancellationToken additional = default, long? deadlineUnixMs = null);
public interface IKxAdvice<T,R> { R Invoke(KxCall<T> call, KxNext<R> next); }
public interface IKxSyncTransaction<T,R> : IKxAdvice<T,R> { bool IsAvailable { get; } }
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
    public static IAsyncEnumerable<R> Stream<T,R>(string operation, T input, IClock clock,
        IReadOnlyList<KxStep<IKxStreamAdvice<T,R>>> steps,
        Func<T,KxContext,IAsyncEnumerable<R>> target, KxContext context,
        Action<string,string,string> report);
}
```

手写调用方交付已按 `(Phase, Order)` 升序排列的只读序列，管道在首次使用前校验并快照。生成代理在构造时冻结每个方法的步骤，跨调用仅复用不可变部分。未知阶段、同阶段同序号、空项、未排序、多个 Resilience 或 Transaction、超过 32 项均在启动前拒绝 `aop.invalid_chain`。Operation 是稳定、非空的入口标识；跨模块协议名由调用方显式传入。KxCall 初始 Attempt=1，Input 只读传递，管道不复制对象图，策略不得原地改写鉴权与幂等输入。

### A17 只装一个报价策略

独立夹具 `Samples.Quotes` 中的报价服务 IQuote 的方法为 `int Read(int id, KxContext context)`。手写入口只直接引用 `Kx.Aop`、`Kx.Core`，本地实现 `Positive : IKxAdvice<int,int>`，非正数抛 ArgumentOutOfRangeException，否则只调一次 next。为 `quote.Read` 构建一个 User、order 0 的步骤，以 replaySafe=false 调 Invoke。目标进入时递增计数并返回 42。阶段枚举是排序与合法性协议，单独出现 Validate、Cache 等阶段名不会自动安装验证器、缓存客户端、授权或事务实现。

选择静态代理时仅在接口所在项目直接加入私有 `Kx.Generators`，在 IQuote 加 `[KxProxy("quote")]`、在 Read 加 `[KxUse(KxPhase.User, typeof(Positive))]`，入口用 `new IQuoteProxy(target, clock, positive)`。这条路径没有 KxComposition、UseService、Boot、Analyzers 或领域包要求。代理声明、调用次序与停止检查由 Aop 负责，订单规则和外部资源由注入的策略与入口负责。若要自动装配才显式选择 Boot 和对应领域声明。移除某策略时重建链或代理，不能修改运行中的链，也不能在选定策略缺失时把其余调用静默改成直通。

## 编译期声明

使用 `Kx.Aop` 中的三个 sealed Attribute，Inherited=false。每个构造参数对应同名首字母大写的 public 只读属性。类名下列均省略 Attribute 后缀。

- `[KxProxy(string operationPrefix)]` 作用于顶层非泛型接口，一次。前缀匹配 ASCII `[a-z][a-z0-9_.]*`，不得有空段或尾点。独立方法的 Operation 为前缀、点、C# 方法名，区分大小写。拼接后须匹配 Security 使用的 ASCII `[A-Za-z][A-Za-z0-9_.-]{0,127}`。该代理不决定 HTTP 路由和 Hub 名。一个编译单元内标识不能重复。若接口同时标有 RpcService，前缀必须为 `{service}.v{major}`，后缀取该方法 RpcOperation 的 name。按 [RPC](rpc.md) 的原始声明逐字比较，保留服务名和操作名中的下划线。例如 `order_api` 版本 1 的 FindAsync 标记 find 时使用 `order_api.v1.find`。若存在 PublicAccess 或 RequireAccess，标记的 Operation 必须一致。跨域标记只读原始声明的构造参数，不引用其他特性输出。
- `[KxUse(KxPhase phase, Type advice, int order = 0)]` 可多次标在方法，指定实现对应闭合策略接口的可见、非抽象类。校验可空性、请求和返回类型，无隐式转换。无特性的成员仍由代理转发并检查停止条件。属性在构建时解析，运行时不读取 Type。
- `[KxReplaySafe]` 标在已具备幂等证明的单值方法。它只允许一次调用中发起多个串行尝试。重放仍由 Resilience 策略依据运行时请求和副作用证据决定。领域适配器将 RunAsync 每次提供的子上下文的 Cancellation 和 DeadlineUnixMs 传给 next，已确认结果保持 Confirmed；未知外部副作用无重放证据时禁止再调。没有该属性时第一次调用后禁止再次进入。

接口只能声明普通抽象实例方法，名称唯一，末参必须为非空 KxContext，前面为零个或一个值参数。多个输入使用具名 DTO。无继承、默认实现、属性、事件、重载、泛型方法、引用参数、指针或 ref-like 类型。支持 `void/R/Task/Task<R>/ValueTask/ValueTask<R>/IAsyncEnumerable<R>`；不支持嵌套任务、Task 包流、async void 和自定义 awaitable。ValueTask 只消费一次，桥到 Task 管道再包装返回。可空普通返回值保留可空性。流中禁止 ReplaySafe、Idempotency、Cache、Resilience、Transaction。异步方法禁止 Transaction，单次 D1 batch 放在服务内部。同步 Transaction 槽必须实现精确闭合的 `IKxSyncTransaction<T,R>`。普通同步 advice 放在此槽时生成器在 typeof 报 KXAOP003。若方法为异步或流，先对禁止阶段报 KXAOP005，不再检查该项的策略类型。手写和生成路径每次同步 Invoke 在结构检查后、进入第一步前验证接口和 IsAvailable，缺接口或返回 false 抛 `aop.invalid_chain`，零进入、零写入。IsAvailable 只读当前宿主具备的同步事务能力，无 I/O。实际 Invoke 在每次尝试内取得真实事务，拿不到不得调用 next，目标失败必须回滚并保留原异常。禁止外部 I/O。静态检查无法证明任意目标内部的副作用，须用真实宿主回滚测试约束。

生成同命名空间 `internal sealed <接口名>Proxy : <接口名>`，role 为 Proxy。代理只有该直接接口，在类上生成 `[global::System.CodeDom.Compiler.GeneratedCode("Kx.Generators.Aop.Proxy", "1")]`。这是 BCL 特性，供 N03、N14 通过类型符号核验本接口代理，其他业务实现没有该标记。生成方法采用 public 隐式接口实现。公开构造参数顺序固定为接口目标、IClock、去重后的各策略具体类型。以 SymbolEqualityComparer.Default 对闭合符号去重，不折叠同一定义的不同实参。先比定义的完整元数据名（命名空间、嵌套 +、元数），再按从外到内、从左到右的实参位置递归比较相同键。数组排在命名类型之后，先比秩再比元素键。形状相同时按相同遍历次序比较每个定义的程序集完整标识，字符串均按 Ordinal。此序同时约束发射器和手写公开工厂，方法重排不改变参数。含流方法时另发一个构造器，前述参数之后追加 `Action<string,string,string> report`，转交每个流调用。原构造器和原 Stream 签名均转交静态空接收器。显式传 null 抛 ArgumentNullException。组合夹具及生产流工厂显式注入接收器。以下是无流示例。

```csharp
[KxProxy("catalog")]
public interface ILookup {
    [KxUse(KxPhase.Security, typeof(CheckRead))]
    [KxUse(KxPhase.Cache, typeof(ReadCache))]
    Task<Row> Read(Key key, KxContext context);
}
```

生成 `ILookupProxy(ILookup target, IClock clock, CheckRead advice0, ReadCache advice1)`。以构造器直接调用或装配根中手写的显式工厂接入。编译期 DI 声明不能引用尚未生成类型，工厂声明只使用已有接口和具体目标类型，工厂体直接构造代理。代理内部的构造器不会被另一个生成步骤扫描。internal 代理只在声明接口的程序集产生。跨程序集使用时，声明方提供手写公开工厂，例如 `public static ILookup Create(ILookup target, IClock clock, CheckRead check, ReadCache cache)`，参数类型均 public。方法体直接构造 ILookupProxy，消费者只见 ILookup。不得在引用方再次生成同一代理或依赖 InternalsVisibleTo。若契约库要求不引用 Aop，则该接口不加代理标记，由应用自己声明本地代理接口及适配器。

| 诊断（均为 Error） | 定位与处理 |
| --- | --- |
| KXAOP001 | 非法接口或操作标识，定位接口或重复标识 |
| KXAOP002 | 不支持的签名、重载或参数，定位第一个违规成员 |
| KXAOP003 | 策略不实现匹配的闭合接口（含同步事务专用接口）、类型不可见或抽象，定位 typeof |
| KXAOP004 | 阶段、重复顺序、单例槽或容量冲突，定位冲突特性 |
| KXAOP005 | 异步事务、流上受禁阶段或重放声明，定位该特性 |
| KXAOP006 | 代理名称冲突，定位接口 |
| KXAOP007 | Aop 前缀与合法 RPC 服务版本或已声明授权操作不一致，定位冲突的 KxProxy 或入口特性 |

上述错误由生成器唯一报告，失败接口不发代理。只有合法的跨域输入才做 007 比对。已由 KXRPC 或 KXSECURITY 报告的非法输入不重复报 007。静态调用误用由 [Analyzers](analyzers.md) 单独报告。不得重复发同一条语义错误。

**A08 联合声明的独立输入。** 引用夹具按程序集简单名匹配，命名空间同名，均带唯一 Kx.Generation=1。各 Attribute 为 public sealed，构造器公开，参数对应同名首字母大写只读属性，不继承。直接读 AttributeData，禁止调用另一特性的发射器或通过已生成表反推合法性。

- Kx.Rpc 提供接口 `RpcServiceAttribute(string name,int major)`、方法 `RpcOperationAttribute(string name,string verb)`，均一次。后者另有可选 init 属性 string? ResourceMember、HttpPath。消费程序集按需重复标记 `RpcGenerateAttribute(Type contract,RpcBinding binding)`，可选 init 属性 bool ClientOnly 默认 false，枚举 Http=0、SignalR=1。服务和操作名分别为全串 ASCII `[a-z][a-z0-9_]{0,47}`，major 1..65535，verb 仅 GET、POST，大小写精确。顶层 public 非泛型接口、普通抽象唯一方法，一个不可空 DTO 和末位 KxContext，返回 Task、Task<R> 或协议流。A08 使用仅含必需 long Id 的公开密封记录和 Task 返回，GET 无复合字段。
- Kx.Security 提供接口 `AccessSurfaceAttribute()`，方法 `PublicAccessAttribute(string operation)` 或 `RequireAccessAttribute(string operation,params string[] permissions)`，显式入口二选一。RequireAccess 的命名属性 bool TenantRequired、ResourceRequired 默认 false，Match Match 默认 All，可选 string? ResourceMember 默认 null。operation 和各权限用上文 Security 标识语法，受保护入口 1..16 个不重复权限，Match 只能 All 或 Any，显式指定资源成员必须要求资源。A08 只取无资源样本。无显式安全清单时只比较实际提供的声明，不推断手写表。
- 使用驱动共享的纯声明投影，按方法保留 RPC 与安全各自的存在位、原始合法位及规范 operation。原始合法位来自各域对用户符号的局部声明检查（含重名、签名、字段和标记参数），不含操作间相等性比较。非法原始输入不进入 007 比较，独立 Aop 夹具按相同输入提交手写规范值，真实 RPC、Security 各自报告其结构错误。两域合法时先比 RPC 前缀，错则仅在 KxProxy 报 007，前缀正确才逐方法比授权 operation，错则在对应授权特性报 007；不存在 RPC 时按独立方法名拼接。不得当作第二个权限表冲突再报。源错误修复后重算该接口，不借用上轮结果。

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

**流的结束点是枚举终态。** Stream 返回时不取目标，不开启策略。每个返回值仅允许一次枚举，重复报 `aop.consumed`。首次 Move 用 `context.Link(enumeratorToken,null)` 建内部 lease，以 lease.Context 停止检查并逐个 Enter，把已成功的非空 exit 压栈，最后执行 `target(input,lease.Context).GetAsyncEnumerator(lease.Context.Cancellation)`。源在 Move 内只等枚举令牌时，父取消和调用方取消都必须能唤醒它。只把原枚举令牌交给源会丢失父取消。Move 前后检查取消和预算，禁止并发 Move 或并发释放（`aop.busy`），每次最多拉一项，不缓冲。未开始就 Dispose 不触发 Enter。耗尽、失败、取消、主动 break 分别为 Completed、Failed、Canceled、Abandoned，预算耗尽为 Failed。取源、Current 或 Enter 抛错时也退出已经进入的栈。先释放源，再逆序 await 所有 ExitAsync，最后释放 lease。失败时保留第一主错，后续清理异常只交诊断适配器，单独清理失败则整次失败并向外层报告 Failed。完成后的 Dispose 幂等，关闭后再次 Move 返回 false，Current 在没有已交付项时抛 InvalidOperationException。scope 由入口在整个枚举结束后关闭。

流清理依次尝试源 DisposeAsync、每层 ExitAsync 和内部 lease.Dispose。没有主错时首个失败成为主错，之后未退出的外层收到 Failed 和同一异常。已确定的取消保留其异常及 Canceled。每个被主错压住的清理异常在执行下一项前同步调用一次 `report(operation, context.TraceId, classification)`，按来源分别使用 `aop.source_dispose_failed`、`aop.exit_failed`、`aop.lease_dispose_failed`。不传异常、消息或输入，不对主错额外报告。接收器抛错就地忽略，禁止递归、重试或改变终态。重复 Dispose 不重复报告。外部 scope 的释放仍由入口处理。

### 单值调用的可观察边界

手写和生成入口复用同一链校验。只允许同步链使用 Transaction。异步链或流违规均在 InvokeAsync 或 Stream 调用时拒绝 aop.invalid_chain，流仍延迟到首次 Move 才执行 Enter。流步骤快照在返回可枚举对象前完成，后续修改源列表不起作用。无特性成员走空链，同样执行停止检查和流的单枚举约束。操作名为空、超长或格式不符同样拒绝，不依赖安装编译期插件。

每一层有独立的开放位、已调用次数和当前在途记录。调用 next 在短同步区内检查开放位、重放许可和在途记录并占位，区外再进入 Link 与目标。占位必须先于目标的同步前缀。目标同步抛错、取消、建立链接失败、异步结束都在 finally 释放自建资源后才完成该记录。外层结束先关闭入口，再等待已占位的调用。禁止在同步区内运行用户代码或等待任务。同步 next 只允许发起同步调用的线程在当前栈使用，禁止投递给线程池。单事件循环仍检查在途占位。

- 外层返回时若内层仍在运行，先等到内层清理完成。外层已有异常则保留该对象，否则报 aop.unjoined，迟到的内层错误单独观测。外层直接返回 next 的 Task 属于正常汇合。若内层 Task 早已完成，管道无法从 Task 反推调用方是否实际 await。此时按完成处理，直接丢弃语法交给 KXANA005。使用屏障区分这两个断言，禁止按延时猜测。
- Resilience 层和更外层见到 Attempt=1。只有其 next 第 k 次合法占位才让之后的步骤读到 Attempt=k。两次尝试都从本层原始 Context 派生，不能串联上次已取消的令牌或更短的局部截止。目标签名本身没有 Attempt 参数，计数由内层 User 步骤记录。同步事务测试用同步、确定次数的测试策略，不能把异步 RunAsync 阻塞在同步事务里。
- 手写、返回普通业务值的异步桥按操作静态绑定 CallSpec。无 ReplaySafe 时 MaxAttempts 必须为 1。只读操作的正常返回映射为 Confirmed，已登记的瞬态读取错误映射为 Unknown 和原 KxError，未分类异常原样抛出。写操作须由资源适配器提供派发证明，无证明时记 Unknown，禁止单凭 Retryable 判为 NotSubmitted。最终失败时若错误来自目标，保留最近一次对应的原异常。准入或熔断拒绝时没有 next，桥抛返回的 KxError 所对应的 KxException，不产生 aop.missing_next。
- 流只在已链接令牌确已取消且收到携带该令牌的取消时判 Canceled。无关 OperationCanceledException 判 Failed。取到 true 后在同一次 Move 内读取源 Current 一次再检查预算并发布快照，外部多次读取 Current 不重复调用源。源或某层清理第一次失败令尚未退出的所有外层收到 Failed 和该异常。成功退出的层不重入，已有主错或已确定的取消不会被清理异常覆盖。

## 从业务接口调用到静态入口

A15 的最小消费者只用 Core、Aop 和可选生成器。策略不保存 next，作用域内的不同调用各自持有上下文。代理构造器和手写路径使用同一策略类型。

```csharp
[KxProxy("orders")]
internal interface IFind {
    [KxUse(KxPhase.Validate, typeof(Positive))]
    Task<int> Read(int id, KxContext context);
}
internal sealed class Positive : IKxAsyncAdvice<int,int> {
    public Task<int> InvokeAsync(KxCall<int> call, KxNextAsync<int> next) =>
        call.Input > 0 ? next() : Task.FromException<int>(
            new KxException(new KxError("orders.invalid_id", "Invalid order id.")));
}
internal sealed class Find : IFind {
    public Task<int> Read(int id, KxContext context) => Task.FromResult(id);
}
```

有生成器时按 `IFind service = new IFindProxy(new Find(), clock, new Positive());` 构造，再 `await service.Read(42, context)`。无插件时令 `var target = new Find();`，把同一个目标的方法组 传入 `KxPipeline.InvokeAsync<int,int>("orders.Read", id, clock, steps, target.Read, false, context)`，steps 只有一个 `new KxStep<IKxAsyncAdvice<int,int>>(KxPhase.Validate, 0, new Positive())`。默认不重放。传 0 时返回原业务错，目标零调用。

使用 [Boot](boot.md) 可在 App 加 `[UseService(typeof(IFind),typeof(Find))]`、`[KxBind("positive",typeof(Positive),typeof(Positive),KxLife.Scoped)]` 和 `[KxExport("Find",typeof(IFind))]`，时钟取标准 Starter，调用 `App.Find(scope).Read(42, scope.Context)`。Boot 只接线。显式 KxUse 与同阶段同顺序的自动策略冲突须修正声明，不能执行两次。ValidateCall 已有入口所有者时代理不再生成校验。Security 在进入 scope 前执行。

同编译 UseService 的策略形状由原始接口特性确定。Validate、Cache、Resilience 的隐式类按需在代理内各发一个 `internal sealed` 嵌套类型，依次取 `Validate_<方法名>(ValidationChain<T> chain)`、`Cache_<方法名>(ICache<V> cache)`、`Resilience_<方法名>(IResiliencePipeline pipeline)`，均为公开构造，order=0。V 为读取方法缓存的值类型，失效方法复用该类型且构造器为 `Cache_<方法名>(ICache<V> cache, ICacheEvictionSink sink)`。按代理元数据名、加号和嵌套名参与原有构造器排序。调用链和策略语义归领域，装配图显式连到上述输入服务。合成类不成为可查找的运行时服务。阶段不合法由 KXAOP005 优先，显式链本身冲突归 KXAOP004，自动策略和显式声明冲突归 KXBOOT005。

**A06 自动策略的 v1 调用面。** 三组都由同一驱动投影被 UseService 选中的原始声明，按实际触达的类型逐一核对 public 成员、参数顺序、返回值和可空性。各类型所在程序集和命名空间与下列包名相同，均须唯一 Kx.Generation=1。只有代理或组合根的生成代码引用下列符号，Aop 运行库无新增包依赖。特性均为 public sealed、不继承、单次。

- Kx.Validation 的方法 ValidateCallAttribute() 优先于 DTO 上的 ValidateObjectAttribute()。自动代理只支持单 DTO 的 Task 或 Task<R>，无传输验证所有者时在 Validate 阶段调用 `Task<ValidationResult> ValidationChain<T>.ValidateAsync(T value,KxContext context)`，读取 `bool ValidationResult.IsValid`。无效抛 `new InputValidationException(result)`，有效才 await next()。链公开构造器 `ValidationChain(IValidator<T> local,IReadOnlyList<IAsyncValidator<T>> checks,IClock clock)` 由根调用，调用模式、默认 local 与 VAL09 的选择一致。
- Kx.Cache 方法 CacheableAttribute(string region,int ttlSeconds) 的可选 Schema 默认 1、Scope 默认 CacheScope.Subject。CacheEvictAttribute(string region) 复用同 Region 唯一查询的键类型、值类型和范围。键类型带 CacheIdAttribute(params string[] members)。此处 V : notnull，查询 Task<V>，失效 Task。以 `new CacheKey<V>(region,schema,PriceKeyCacheId.Create(call.Input),scope)` 创建一次键，替换实际类型名，Proxy Requires 对应 CacheId 单元。不加载其他特性源码。若 `ICache<V>` 支持 `ILoadingCache<V>`，用 `Task<V> GetOrLoadAsync(CacheKey<V> key,int ttlSeconds,Func<KxContext,Task<V>> load,KxContext context)`，load 只调用本次 next。否则依次 `Task<CacheRead<V>> GetAsync(CacheKey<V> key,KxContext context)`、检查 bool Found（命中取 V? Value）、未命中 await next()，正常成功才 `Task PutAsync(CacheKey<V> key,V value,int ttlSeconds,KxContext context)`。失效时先等 next 成功，再 `Task RemoveAsync(CacheKey<V> key,KxContext context)`。删除失败依 CA11 只调用一次 `void ICacheEvictionSink.Record(string code)`，接收器失败仍保留原提交结果。
- Kx.Resilience 的 ResilientAttribute(string name,ReplaySafety safety) 仅用于单输入、末位 KxContext、返回 Task<Attempt<R>>。ReadOnly 必有 KxReplaySafe，Never 不可标且限单次，ProviderKey 留给显式管道。闭合策略实现 IKxAsyncAdvice<T,Attempt<R>>。调用 `Task<Attempt<R>> IResiliencePipeline.RunAsync<R>(CallSpec spec,Func<int,KxContext,Task<Attempt<R>>> invoke,KxContext context)`，传 `new CallSpec(safety,null)`（第二参数 string? StableKey）、`(i,child) => next(child.Cancellation,child.DeadlineUnixMs)` 和 call.Context。已进入 next 时返回完整 Attempt<R>，保留原 Observation 和 KxError? Error，不套第二层 Attempt。零次进入时以返回的非空 Error 抛 KxException，禁止吞作成功或触发 missing_next。此分支与上文手写业务值桥分开。

[ReflectiveMethodInvocation.proceed](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-aop/src/main/java/org/springframework/aop/framework/ReflectiveMethodInvocation.java#L144) 和 [oneAdvisedObjectCallsAnother](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/test/java/org/springframework/aop/framework/AbstractAopProxyTests.java#L236) 导出嵌套调用验证，A15 要求两个代理显式传递同一 Context，内层失败后外层保留本次操作号，不使用线程局部代理。

## A16 把已有服务的一次内部调用移到受检查的入口

已有订单服务在 `Preview` 内调用 `Read`。业务要求非法编号在到达存储前被 Positive 拒绝，两个公开入口结果相同。只有代理收到调用才执行声明的策略。即使把 this 强转成接口，调用对象仍是原服务。禁止用全局当前代理、线程局部值或注入自己绕过构造闭环。

```csharp
// 复用 A15 的 IFind、Find、Positive，应用调用它持有的代理接口。
internal sealed class Preview(IFind checkedFind) {
    public Task<int> Run(int id, KxContext context) => checkedFind.Read(id, context);
}
```

保留原业务服务的外部签名，把查询实现拆到 Find，在同一请求向 Preview 构造器交付 `new IFindProxy(new Find(), clock, new Positive())`。静态装配时复用 A15 的代理槽，另加 Preview 的 Scoped 绑定和导出。原目标只用来建立代理，不能作为上层快捷入口。手写路径由应用的 IFind 包装类使用 A15 的 InvokeAsync 与同一 Positive。策略只执行一遍。跨程序集时依上文公开工厂构造，代理仍留在声明程序集。

对照 [JdkDynamicAopProxy](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-aop/src/main/java/org/springframework/aop/framework/JdkDynamicAopProxy.java#L207-L208) 和 [AbstractAopProxyTests](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/test/java/org/springframework/aop/framework/AbstractAopProxyTests.java#L316-L324) 的 this 与代理调用计数。Kx 不提供当前代理定位入口。显式直接强转也按 [N14](analyzers.md) 定位。未装分析器时同样要以目标调用次数防止装配回归。

## 上游实读 · 2026-12-23

- Spring Framework [v7.1.1](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.1) 及 main [ReflectiveMethodInvocation.proceed](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-aop/src/main/java/org/springframework/aop/framework/ReflectiveMethodInvocation.java) 体现逐层推进和克隆调用栈。[AbstractAopProxyTests](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/aop/framework/AbstractAopProxyTests.java) 的 reentrance、cloneInvocationToProceedThreeTimes 对应 A03、A04。Kx 只在受控重试槽复制内链，采用显式代理，按[自调用限制](https://docs.spring.io/spring-framework/reference/core/aop/proxying.html)保留绕过负例。
- ASP.NET Core [11.0.1](https://www.nuget.org/packages/Microsoft.AspNetCore.App.Ref/11.0.1) 和 main [IHubFilter](https://github.com/dotnet/aspnetcore/blob/115002ae995bb61bf4e25b725a6be81e88355207/src/SignalR/server/Core/src/IHubFilter.cs)、[HubFilterTests](https://github.com/dotnet/aspnetcore/blob/115002ae995bb61bf4e25b725a6be81e88355207/src/SignalR/server/SignalR/test/Microsoft.AspNetCore.SignalR.Tests/HubFilterTests.cs) 中 GlobalFiltersRunInOrder、FilterCanSkipCallingHubMethod、InstanceFiltersWithIAsyncDisposableAreNotDisposed → A02、A05、A06。采纳顺序和所有权区分，限制短路并扩展流终止语义，不引入 Hub 依赖。
