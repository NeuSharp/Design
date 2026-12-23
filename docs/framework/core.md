# Kx.Core · 显式调用上下文和静态装配

Core 单独发布为 `Kx.Core`，目标 `net10.0;net11.0`，仅依赖 BCL。无宿主启动器、后台线程、动态服务定位或自动扫描。可以只用上下文，也可以直接用手写装配。生成的装配和手写装配落在同一套槽、缓存与所有权规则上。编译期图检查归 [Generators](generators.md)，静态误用归 [Analyzers](analyzers.md)，横切拦截归 [Aop](aop.md)。任何领域包、SharpFlare、ASP.NET Core、Roslyn 均不得成为运行时依赖。

## 公开签名

Kx.Core 仅以 BCL 的 `[assembly: System.Reflection.AssemblyMetadata("Kx.Generation","1")]` 声明公开面版本，恰好一条。手写路径无条件可用，声明不会带入任何编译器或上层依赖。

下表采用 C# 签名记法。命名空间 `Kx.Core`，类型与列出的成员为 public，除 KxException 允许派生外 class 均 sealed，属性仅 get，无隐含公开构造函数。

| 类型 | 构造与成员 |
| --- | --- |
| `class KxContext` | `KxContext(string traceId, CancellationToken cancellation = default, long? deadlineUnixMs = null)`，`string TraceId`，`string? SubjectId`，`string? TenantId`，`CancellationToken Cancellation`，`long? DeadlineUnixMs` |
| 同上 | `KxContext WithIdentity(string subjectId, string? tenantId)`，`KxContext Child(CancellationToken cancellation, long? deadlineUnixMs)`，`KxContextLease Link(CancellationToken additional, long? deadlineUnixMs)`，`void ThrowIfStopped(IClock clock)` |
| `class KxContextLease : IDisposable` | `KxContext Context`，`void Dispose()` |
| `interface IClock`，`interface IIdSource` | 分别为 `long UtcNowUnixMs` 和 `string NewId()`。ID 是非空、不透明的技术 ID，唯一性范围由适配器标明。TraceId 使用单独的格式校验 |
| `sealed record KxError(string Code, string Message, bool Retryable = false)` | 保留位置构造参数名、默认值、解构与结构相等，显式声明三个同名仅 get 属性并以相应构造参数初始化。Code、Message 为 null 时分别在构造期间抛 ArgumentNullException，参数名保留大小写。禁止由编译器生成公开 init。`Code` 由模块持有，按小写 `module.reason` 登记。Message 只放静态安全消息，绝不含凭证、原始 SQL 或用户输入 |
| `class KxException : Exception` | `KxException(KxError error)`，`KxError Error`（只读、非 virtual），基类 Message 取 error.Message。领域可派生 sealed 异常并增加只读结果。外部错误映射限白名单，缺省隐藏全文。Retryable 是瞬态提示，重试还须满足剩余预算和幂等条件 |
| `enum KxLifetime` | `Singleton = 0, Scoped = 1, Transient = 2` |
| `delegate T KxFactory<T>(KxResolver resolver) where T : class` | 必须同步返回非空服务。异步预热归宿主 |
| `class KxSlot<T> where T : class` | `KxSlot(string id, KxLifetime lifetime, KxFactory<T> factory)`，`string Id`，`KxLifetime Lifetime`。不可变，factory 不公开 |
| `readonly ref struct KxResolver` | `KxContext Context`，`T Get<T>(KxSlot<T> slot) where T : class`。仅在同步工厂栈帧有效，默认值访问抛 InvalidOperationException |
| `class KxRoot : IAsyncDisposable` | `KxRoot()`，`KxScope OpenScope(KxContext context)`，`KxScope OpenScope<T>(KxContext context, KxSlot<T> input, T value) where T : class`，`ValueTask DrainAsync()`，`ValueTask DisposeAsync()`。根不开放直接解析 |
| `class KxScope : IAsyncDisposable` | `KxContext Context`，`T Get<T>(KxSlot<T> slot) where T : class`，`ValueTask DisposeAsync()` |

公共非空引用参数传空抛 ArgumentNullException。非法 ID、未定义枚举抛 ArgumentException。KxSlot.Id 适用下文非空主体标识规则，拒绝未配对的 UTF-16 代理项，原样保存，不要求同根唯一。KxError 作为值对象不验证外部协议格式，序列化边界拒绝未登记的码。Core 自有 `core.*` 错误都抛带同码静态消息、Retryable=false 的 KxException。工厂用户异常照原样传播。释放后访问 scope 或 lease 的 Context、解析或开子作用域抛 ObjectDisposedException。

### C15 单独使用上下文的价格库

已有类库 PriceBook 只在入口给报价附上截止时间。包级依赖只有 `Kx.Core`，源码只用 `KxContext` 和 `IClock`。应用的时钟由调用者传入，库只调用 `context.ThrowIfStopped(clock)`，通过后才读取报价。禁止为上下文访问创建 Root、Scope、代理、宿主、后台定时器或任意进程全局状态。Context 与槽共用一个 BCL 运行库，类型可以静态裁剪。拆出第二份上下文或在各域重定义接口会破坏同一次调用内的类型和对象身份。

第二个独立消费者 PriceHost 用手写 `KxSlot<PriceBook>` 接入同一二进制库，先用 Scoped 工厂，再改为 Singleton 工厂。两种工厂都只构造无状态 PriceBook，逐次把当前 scope.Context 传入报价方法，不把请求保存到实例。无 Boot 时由入口创建和等待释放 Scope 与 Root。后续采用声明式装配只改宿主，库和公开方法不变。安装库不添加 SDK target、分析器、自动注册、框架引用或宿主适配器，库不替调用者处理超时重试。

## 上下文的不可变条件

1. TraceId 为非全零 32 位小写十六进制，按 [W3C Trace Context](https://www.w3.org/TR/trace-context/#trace-id) 检查。无效外部头由入口重建，Core 拒绝格式错误。跨任务只传递明确的关联字段，恢复时由宿主重建上下文。不能序列化令牌、服务实例、未核验租户或宿主句柄。
2. 构造时主体与租户都为空。只有认证适配器核验完主体与租户关系后才可调用 WithIdentity，返回新对象。非空标识不得为空白、含控制字符或有首尾空白，按 Ordinal 比较，不改写或归一化。已绑定时任何二次赋值（含同值、补租户）均失败 `core.identity_bound`。此 API 不是权限证明，进程内调用者可自行构造上下文，受保护入口仍须验证凭证和策略。任务恢复和长连接再认证均开新上下文与新作用域。
3. 子预算取父子所有非空绝对截止值的最小值，全空表示不限制。接受过去的截止时间，按 UTC Unix 毫秒直接比较，避免减法溢出。Child 保留 TraceId 和身份。父令牌不可取消时可传新 token，父可取消时传 default 表示继承、同一令牌复用、不同可取消令牌拒绝 `core.link_required`。不得用默认值消除取消。
4. Link 对单一有效来源或相同来源复用 Child。两个不同有效来源用 `CancellationTokenSource.CreateLinkedTokenSource(parent, additional)`，预取消时也成功返回 lease，取消立即可见。仅在显式 ThrowIfStopped 时抛出携带 Context.Cancellation 的 OperationCanceledException，不读时钟。运行时不支持时将 NotSupportedException 映射为 `core.link_unsupported`，不启动业务；缺少符号导致编译或链接失败时该目标整体不合格。lease 只释放自建链接源，Dispose 幂等且不主动取消父子。使用方在最后一次 await、流终止和清理完成后释放。以链接上下文开 scope 时，逐项尝试释放枚举器、scope、该外层 lease，再释放父源。枚举器自己另建的内部链接随其自身关闭，不得返回悬空 Context。
5. ThrowIfStopped 先调用 `Cancellation.ThrowIfCancellationRequested()`，再检查 `now >= deadline` 抛 `core.deadline_exceeded`。每次启动 I/O、重试和下一步前检查。已提交的外部写入不得因之后超时改判未执行。Core 没有后台计时器，正在进行的 I/O 由具备定时能力的宿主用 Link 或原生超时停止。

## 装配算法和所有权

- 服务键由编译期确定。运行时用不可变槽的**对象身份**作缓存键，Id 只用于诊断。手写者为每条绑定创建一次槽并复用引用。不同槽即便同名也不共享，禁止每次请求动态创建根槽。工厂只能通过传入的 resolver 读取依赖，不得捕获外部 scope 或跨 root 调用。手写例子如下。

```csharp
var clock = new KxSlot<IClock>("clock", KxLifetime.Singleton, static _ => new HostClock());
var worker = new KxSlot<Handler>("handler", KxLifetime.Scoped,
    r => new Handler(r.Get(clock), r.Context));
var root = new KxRoot();
KxScope? scope = null;
var errors = new List<Exception>();
try {
    scope = root.OpenScope(verified);
    await scope.Get(worker).RunAsync(verified);
} catch (Exception e) { errors.Add(e); }
try { if (scope != null) await scope.DisposeAsync(); }
catch (Exception e) { errors.Add(e); }
try { await root.DisposeAsync(); }
catch (Exception e) { errors.Add(e); }
if (errors.Count == 1)
    System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(errors[0]).Throw();
if (errors.Count > 1) throw new AggregateException(errors);
```

- 每个 root 只有一个私有对象门闩。开关作用域、完整同步构造链、缓存发布与释放快照在该门闩内串行。只允许 resolver 嵌套解析，门闩可重入，根上构造深度非零时外部 OpenScope、Get 和 DisposeAsync 拒绝 `core.reentrant`。禁止等待其他线程、执行 I/O 或同步等待 Task。释放动作在门闩外串行 await。WASM 单事件循环仍检查重入和状态，不能把锁当作跨 await 的保护。
- 每个调用 OpenScope 一次，不支持隐式子作用域。Singleton 的缓存和释放栈归 root，Scoped 归 scope。Transient 每次构造，归当前构造方所有者。进入 Singleton 后连同其瞬态依赖改用 root 所有者，此时解析 Scoped 或读取 Context 抛 `core.captive_scope`，即便另一个请求已缓存该 Scoped 也不得返回。Singleton 不得持有当前身份或宿主请求句柄。可复用验证器、策略和 Handler 均须明确并发语义。
- 单次解析先查所有者约束，再查缓存；未命中时把槽压入当前构造路径。路径内重复槽抛 `core.cycle`，含工厂和瞬态边。成功后先按引用登记 IDisposable 或 IAsyncDisposable，再发布完成的实例。空结果报 `core.null_service`。无论结果如何 finally 弹栈，失败不缓存；已成功的依赖仍存活至所有者释放。接收外部实例时只能由宿主包一层不拥有该实例的门面，禁止从不同所有者共享同一可释放实例。活跃图内用 root 的引用身份表检查重复登记，同一所有者保留第一次位置，跨所有者拒绝 `core.owner_conflict`。释放结束清除表项。构造函数抛错前自己获得的未返回资源由构造函数清理。
- Open → Closing → Closed。root 在有未关闭 scope 时关闭失败 `core.scopes_active`，保持此前的 Open 或 Draining。进入 Closing 后拒绝新解析，同时第二次 DisposeAsync 抛 `core.closing`。只按成功登记的逆序释放，双接口只调异步版本，异步失败仍处理后续项。单错保留原异常，多错按发生顺序 AggregateException。finally 清缓存、注销所有权、关闭并将活动数减一次。Closed 再次释放为空操作。宿主保留首个调用结果，独立 DI 容器示例中操作和释放同时失败时以操作异常在前聚合。流或宿主协议有明确主错优先规则时，边界保持原主错，清理错误交受控诊断。
- 费用按根缓存槽、当前活跃 scope、活跃释放记录和当前构造深度计。只对可释放项维护所有权表，普通 transient 不进入长期集合。图记录和字符串服务索引不随请求复制，不创建进程级容器。无生成器时仍执行上述运行时防线。

| 宿主 | root 生存期 | scope 生存期和失败边界 |
| --- | --- | --- |
| Worker / 本地服务 | 每个实际托管实例一个 | 每次请求到响应体停止读取及清理完成，流消费期间不能提前释放 |
| Durable Object | 每次激活一个 | 每个事件一次，休眠唤醒不得依赖上次内存或 Dispose 已执行 |
| WebSocket | 复用对应实例 | 每次 Invocation，连接只保留可恢复元数据，不保留 I/O 句柄之外的请求上下文 |
| 队列、任务、Agent | 每次承载实例 | 每个消息或可恢复步骤独立，持久性依靠提交记录，不依赖作用域退出 |

## 作用域的调用者责任

一次调用以验证通过的上下文打开一个 scope，所有使用者结束后才关闭。根不解析服务。按槽实例辨认绑定，Singleton 属于根，Scoped 属于作用域，Transient 属于解析者的实际所有者。根所有者经任何链访问请求身份或 Scoped 均报 core.captive_scope。同步工厂不可重入外层入口，禁止等待与 I/O。环、空结果、跨所有者复用可释放对象分别报 core.cycle、core.null_service、core.owner_conflict。失败不缓存，成功依赖仍由原所有者释放。

按登记逆序逐项等待释放，双接口只走异步，单错原样、多错依次聚合。活跃 scope 阻止根关闭。关闭中的重复关闭报 core.closing，完全关闭后重复释放无操作。同一请求的枚举器、使用其外层链接的 scope、外层 lease 按此顺序清理，任一失败仍尝试后续清理。不得在释放器仍使用上下文时切断链接。

## 上层复用时不能跨越的边界

- Rpc、手写入口和代理可持有同一 KxSlot，但只能在当前 scope 内解析。只取槽不触发构造或创建 scope。KxSlot 是引用身份对象，导出端不得把槽的 Id、闭合 CLR 类型或委托序列化为重放指令。
- 持久步骤仅保存版本化输入、关联 ID 和已批准恢复信息。重放先重新核验，再建立新 scope。恢复时不从 DTO 填入 SubjectId、TenantId、DeadlineUnixMs。旧截止值若有业务效力须与新调用预算取最小值，绝对不能放宽。
- Core 无 JSON 依赖。KxContext、KxRoot、KxScope、KxContextLease、KxSlot、KxResolver、KxException 及其所有派生类型均不得作为可交换 DTO 字段。跨协议失败由传输模块从 KxError 显式映射白名单字段，不调用通用异常序列化器。

### C14 已有宿主继续持有自己的服务

产品要求。给已有应用的一条订单路径逐步接入 Core，其他入口保留原本的容器和启动顺序。主机拥有的长寿命客户端不会在请求结束、Kx 根停机或接入回退时被意外关闭。只引用 Kx.Core，禁止将原容器、请求定位器或宿主关闭权暴露给业务服务。

1. 宿主启动时先创建线程安全的共享客户端，再按根创建一次下列槽。只读门面没有 Dispose、原始客户端 getter 或可转移的租约。其闭包只引用宿主长寿命客户端。每次请求新建的身份和资源按 C13 注入，不捕获在共享门面或工厂中。

```csharp
// hostClient 由当前宿主传入，ReadOnlyCatalog 是应用类，只暴露查价。
var catalog = new KxSlot<ICatalog>("catalog", KxLifetime.Singleton,
    _ => new ReadOnlyCatalog(hostClient));
var lookup = new KxSlot<Lookup>("lookup", KxLifetime.Scoped,
    r => new Lookup(r.Get(catalog), r.Context));
```

2. 宿主先停止新请求，等待旧流和调用清理，按 DrainAsync → DisposeAsync 关闭本根。共享客户端还供旧入口工作，等所有借用根和旧入口停止后才由宿主关闭一次。中途撤回 Kx 路径仅执行到本根释放。若把可释放的原客户端直接从工厂返回，Core 按真实对象登记所有权，即使静态类型只声明查询操作也会释放它。这是接入错误，验收要实际捕获它。
3. 业务异常支持细分。例如领域可声明 `sealed class BadOrder : KxException`，经基类构造传入固定 `KxError`，另附自己的只读业务结果。通用边界只读静态类型 KxException.Error，外部输出只允许按登记码重新映射。除显式领域投影外，禁止复制派生属性、Message、Data 或堆栈。运行时保留原异常对象，既有消费者仍能捕获 KxException。Core 不引用任何领域结果类型。

Spring 的 [DefaultSingletonBeanRegistry](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-beans/src/main/java/org/springframework/beans/factory/support/DefaultSingletonBeanRegistry.java#L556) 与 [DefaultSingletonBeanRegistryTests](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-beans/src/test/java/org/springframework/beans/factory/support/DefaultSingletonBeanRegistryTests.java#L58-L72) 分开登记已有对象和销毁权。这里用无释放接口的应用门面保留外部所有权，避免新增容器适配依赖。

## 一个请求中三个不同的所有者

设同一根有两个作用域 A、B。服务 D 是可释放的 Transient，S 是依赖 D 的 Singleton，H 是依赖 S、D 和 Context 的 Scoped。按构造器参数从左到右解析。A 首次取 H，完成次序为 D1、S、D2、HA。S 的工厂结束时必须恢复上一个所有者，故 D1 归根，D2 归 A。B 首次取 H 命中 S，再登记 D3、HB。关闭 A 后 B 仍可使用 S 和 D1。关闭 B 后根才可依次释放 S、D1。这里的顺序只约束同一所有者内的释放，两个作用域没有互相等待的边。

实现时每个同步构造帧保存槽引用、实际所有者及前帧。读取 Context 依据**当前帧**，不能依据最初发起解析的请求。工厂抛错、环、空结果或所有权冲突走同一 finally 恢复前帧。若 S 在创建 D1 后失败，D1 仍由根释放，外层捕获后能继续解析 D2 与 Context。若 S 成功但 HA 失败，重试 HA 复用 S，先前已登记的 D2 不得被新 D 覆盖。没有可释放对象时不创建释放记录。相同槽在一次主动 Get 完成后才允许另一个顶层调用，竞争者等候门闩，只有同步栈内的违规再入报 core.reentrant。

关闭与解析以取得根门闩为先后界。关闭先进入 Closing，随后 Get 即使缓存命中也抛 ObjectDisposedException。Get 先进入，完成登记才允许关闭取快照。返回实例不附加引用计数，**入口必须先汇合使用该实例的工作，再关闭 scope**。关闭中的异步释放器可以启动另一个独立请求，但不能重新打开原 scope。直至最后一项释放结束该 scope 仍计为活跃，同一可释放对象在此窗口被另一所有者登记仍报 core.owner_conflict。不得对冲突对象进行第二次释放。

传输和任务的字段长度、ASCII 限制归各自协议。Core 的标识符比较完全按 UTF-16 码元，WithIdentity 对不成对的代理项抛 ArgumentException，入口在使用 UTF-8 作为存储键之前同样拒绝这种输入，不能用替换字符使两名主体映射到同一键。Core 不据 TraceId 建立请求唯一性或共享 scope。配置快照和观测端通过普通槽显式注入，裸上下文路径不初始化它们。

## 手写业务入口的请求资源和停机

C13 仅消费 Core。无宿主资源时继续用单参 OpenScope。下例的 RequestResources 是宿主在本次事件内持有的只读门面。业务对象只取依赖，不持有 scope，也不替宿主关闭连接。两个静态槽在应用装配时各建一次。

```csharp
static readonly KxSlot<RequestResources> Request = new("request", KxLifetime.Scoped,
    static _ => throw new KxException(new KxError("core.input_missing", "Request resources required.")));
static readonly KxSlot<Orders> Handler = new("orders", KxLifetime.Scoped,
    static r => new Orders(r.Get(Request), r.Context));

static async Task<string> ReadAsync(KxRoot root, KxContext verified, RequestResources resources)
{
    await using var scope = root.OpenScope(verified, Request, resources);
    return await scope.Get(Handler).FindAsync(42);
}
```

- 三参 OpenScope 只对本次新 scope 的一个 Scoped 槽设置初值。多个资源放入同一只读门面。不在 Root 或 Context 存放该值。传空按通用规则拒绝。其他寿命、值实际实现 IDisposable 或 IAsyncDisposable 时抛 core.invalid_input。门闩内先验证，再建立新缓存并按引用 TryAdd，重复键报 core.invalid_input，成功后才增加活动数。没有事后追加、替换和多次注入 API。不同 scope 可用同一静态槽；相同 Id 的新槽不能命中。单参路径调用原工厂，core.input_missing 由上述缺省工厂给出。所有者检查仍在缓存命中前。门面不登记释放，scope 结束清空引用。
- DrainAsync 是可选的单向停止接单操作。门闩内 Open → Draining，拒绝两种新 OpenScope，抛 ObjectDisposedException。原有 scope 继续 Get。首次调用在活动数为零时立即完成，否则保存一次完成信号。重复调用等待同一信号，禁止同步阻塞。最后一个关闭者在 finally 减数，锁外完成信号，释放错误仍交给原关闭者。关闭中或已关闭的根无需再排空，返回已完成值。构造中调用报 core.reentrant。DrainAsync 不释放根，调用者不得在自己尚持有的 scope 内等待排空。直接 DisposeAsync 的既有规则保持。禁止在业务 A、B 共享的根上按请求调用 DrainAsync。
- 示例展示正常路径。SDK 11.0.101 独立实验用两个 Task.Yield 后抛异常的释放器包围失败业务，内外依次清理，最终只有外层异常且无 InnerException。需要保留主错的入口采用前文显式汇合。[DefaultSingletonBeanRegistry](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-beans/src/main/java/org/springframework/beans/factory/support/DefaultSingletonBeanRegistry.java#L727) 和 [disposableBean](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-beans/src/test/java/org/springframework/beans/factory/support/DefaultSingletonBeanRegistryTests.java#L57) 约束已登记对象的销毁，Kx 另用 C13 断言借用值永远不被销毁。

## 上游核对与反向约束 · 2026-12-23

下文链接锁定研究时的开发分支。另将 [Spring 稳定提交](https://github.com/spring-projects/spring-framework/commit/e800fef560027f0508e7c82af2115d7efa446e13) 的 DefaultSingletonBeanRegistry.java、[.NET 11.0.1](https://github.com/dotnet/runtime/commit/ee358105ac01d75539f3b08a5afd8230664af4ff) 的 ServiceProviderValidationTests.cs、ServiceProviderEngineScopeTests.cs 和 CircularDependencyTests.cs 分别与所列主线文件对比，四份均字节一致。稳定版号来自发布页或 NuGet，测试方法映射为待实现用例，不表示稳定包已有主干全部行为。

| 参照 | 核对与处置 |
| --- | --- |
| Spring Framework [v7.1.1](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.1)，main [DefaultSingletonBeanRegistry](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-beans/src/main/java/org/springframework/beans/factory/support/DefaultSingletonBeanRegistry.java) 和 [测试](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-beans/src/test/java/org/springframework/beans/factory/support/DefaultSingletonBeanRegistryTests.java) | `singletons`、`dependentRegistration` → C04/C06。采纳所有权与依赖先建后销，拒绝早期暴露半成品和循环引用 |
| Microsoft DI [11.0.1](https://www.nuget.org/packages/Microsoft.Extensions.DependencyInjection/11.0.1)，main [CallSiteValidator](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/Microsoft.Extensions.DependencyInjection/src/ServiceLookup/CallSiteValidator.cs)、[校验测试](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/Microsoft.Extensions.DependencyInjection/tests/DI.Tests/ServiceProviderValidationTests.cs)、[释放测试](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/Microsoft.Extensions.DependencyInjection/tests/DI.Tests/ServiceProviderEngineScopeTests.cs) | `GetService_Throws_WhenScopedIsInjectedIntoSingletonThroughTransient` → C05，`SharedSingletonIsDisposedAfterDependents`、`DisposeAsync_TwoServicesThrows_DisposesAllAndThrowsAggregateException` → C06/C07。工厂内部边在静态声明之外仍需运行时检查 |
| [Pure.DI 2.5.11](https://www.nuget.org/packages/Pure.DI/2.5.11)，master [生命周期访问器](https://github.com/DevTeam/Pure.DI/blob/c97a46673b2db8168d4757627b24ce33e65c53bb/src/Pure.DI.Core/Core/LifetimesValidatorVisitor.cs)、[测试](https://github.com/DevTeam/Pure.DI/blob/c97a46673b2db8168d4757627b24ce33e65c53bb/tests/Pure.DI.IntegrationTests/LifetimesTests.cs) | 借鉴图中实际所有者路径检查；`ShouldSupportSingletonScopedPerResolveInEnumerable` → C04/G03，集合元素逐条校验，不新增第四种寿命 |
| NetWasm [v0.17.1](https://github.com/zion-sati/NetWasm/releases/tag/v0.17.1)，HEAD [Cancellation](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/src/NetWasm.CoreLib/Threading/Cancellation.cs)、[Monitor](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/src/NetWasm.CoreLib/Threading/Monitor.cs) | 发现单 reactor 下 Monitor 重入及双 token 链接实现，遂加入 C03/C08，仍需发布产物验证。发布目标 N 以 [WASM](wasm.md) 的当前 NetWasm 锁为准。替换编译器时用同一公开面重新证明这些能力 |

流式、任务和授权场景促使 Core 明确租户只绑定一次、链接令牌的归属、截止值单向缩短和关闭时机；不把权限系统、可恢复游标、消息回执、配置快照或业务数据加入 Context。
