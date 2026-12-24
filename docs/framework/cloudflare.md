# Cloudflare · 按入口启用运行时绑定

运行时只接收当前调用可使用的绑定。[管理端](management.md)单独处理有权限的只读 REST 和固定 GraphQL 查询。两者互不回退。不存在必须加载所有宿主资源的 Kx.Cloudflare 总包。

## 用 Worker 模板接入订单回执 · CF16

以下为待交付模板。执行 `dotnet kx new Shop --starter worker`，进入 Shop 后依次运行 `dotnet tool restore`、`dotnet kx build`、`dotnet kx test-slice worker`、`dotnet kx explain --format json`。第一条业务路径按已验证租户查回执长度。业务作者只写 `OrderReceipts`，不持有 Env、Bucket、JS 句柄或服务容器。更换存储只改组合根。使用 [Boot](boot.md) 标准时钟和原有 KxProvide、KxExport，模板直接引用 Runtime、Providers、Providers.Cloudflare 和模板所需的 Core、Boot；[宿主工程](wasm.md) 才引用实际适配器。

```csharp
namespace Kx.Generated;

internal sealed record RequestResources(IProviderMap<IObjectStore> Stores);

internal sealed class OrderReceipts(ObjectClient objects, KxContext context)
{
    public async Task<long?> SizeAsync(string orderId)
    {
        var info = await objects.HeadAsync("orders/" + orderId, context);
        return info?.Size;
    }
}

[KxApplication, KxComposition("default"), UseStarter(typeof(StandardStarter))]
[KxBind("receipts", typeof(OrderReceipts), typeof(OrderReceipts), KxLife.Scoped)]
[KxExport("Receipts", typeof(OrderReceipts))]
[KxExport("Request", typeof(RequestResources))]
internal static partial class App
{
    [KxProvide("request", KxLife.Scoped)]
    internal static RequestResources Missing() =>
        throw new KxException(new KxError("core.input_missing", "Request resources required."));

    [KxProvide("objects", KxLife.Scoped)]
    internal static ObjectClient Objects(RequestResources request, IClock clock, KxContext context) =>
        new(request.Stores.Require("receipts", context), clock);
}
```

代码省略 using。App、OrderReceipts、RequestResources 与下列 WorkerEntry 均在 src/Shop/Business/ 的 Kx.Generated 命名空间。Shop 默认编译它们，Shop.Worker 使用 `<Compile Include="../Shop/Business/**/*.cs" Link="Business/%(RecursiveDir)%(Filename)%(Extension)" />`，不引用 Shop 或复制生成物。两个编译均直接引用 Kx.Core、Boot、Providers、Providers.Cloudflare、Cloudflare.Runtime 和私有 Generators，Shop.Worker 另含 SharpFlare.Sdk/0.2.1 和 Cloudflare.Runtime.SharpFlare。两个项目分别生成 App，Worker.cs 直接调用本程序集 internal 入口，不依赖切片友元。订单号只收 ASCII 字母、数字、下划线、连字符共 1..64 字符，入口校验一次并把同一值交给准入和调用。返回 null 表示该租户未找到对象，零表示找到了空对象。选用 [HTTP 控制器](http.md) 时直接注入 OrderReceipts，将相同的开域委托交给 DispatchAsync，不能再调用会新开作用域的 WorkerEntry.SizeAsync。

```csharp
internal static class WorkerEntry
{
    internal static async Task<long?> SizeAsync(KxApplicationHost host,
        RequestResources resources, string orderId, KxContext verified)
    {
        await using var scope = host.OpenScope(verified, App.RequestSlot, resources);
        return await App.Receipts(scope).SizeAsync(orderId);
    }
}
```

### 从绑定名到业务对象

1. 消费者静态写明 `OBJECTS → receipts → r2.head`。左列为 Wrangler 的 R2 binding，第二列为应用内唯一槽名和 IProviderMap 别名，最后一列只授予所需操作。部署目录按已验证租户给出互斥前缀，例如 A 对应 A/、B 对应 B/。不得用用户输入生成 bucket 名或拼租户前缀。启用 [对象读写](providers.md) 时才增加 get、put 等资格。模板工具只写可编辑 C#、Worker 工程和本地 Wrangler 配置，部署前逐项将配置里的名称与类型、实际导出、目标资格及权限对齐。应用的 explain 显示 request → objects → receipts 的依赖关系，宿主能力表另列操作、来源及拒绝原因。
2. 每个可复用的宿主实例只发布一个已 Ready 的 host。用匿名启动上下文调用 App.StartAsync，禁止借用首个 fetch 的取消令牌或凭据。若目标每次事件重新实例化，按新实例重建，不能假定根跨实例存活。每次 fetch 从 [CfEnv.GetBucket](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/CfEnv.cs#L136-L154) 取一次 `env.GetBucket("OBJECTS")`。登记同一对象引用和固定槽，例中为 `new RuntimeBindings(invocationId, [], [], [], [], [(bucket,"receipts")], policy)`。登记是借用，缺失或类型错误不得构造虚拟 bucket。按启动清单预检后才接收对应业务事件，每个事件仍核对实际绑定、版本和调用代。
3. 事件持有人调用 `bindings.R2(bucket)`。按部署目录为每个批准的租户建立 `new R2Store(port,tenantId,prefix,clock)`，作为 `(tenantId,"receipts")` 对应值交给 `ProviderMap<IObjectStore>`。创建 RequestResources 不触发远程 I/O。认证失败不建业务 scope。授权成功后，以 verified 打开唯一 scope 并按身份解析。测试事件只在专用切片里注入内存端口。若还选用 [Data](data.md)，把 DataRequest 和配置快照作为同一不可释放记录的额外成员，物理数据库句柄仍由事件持有人管理。相同对象的跨事件复用在第一次访问前拒绝。
4. 普通调用退出先关业务 scope。流式调用持续到枚举器、流、写出及待定任务全部结算。依次清理未移交的预开资源、RuntimeBindings 和事件自有 SDK 对象。宿主借入的 env 与 storage 不销毁。主错优先，清理失败单列。不同事件不可共享工厂闭包、请求体、分页游标或活动写入。队列消费按批次借用 Delivery，每项独立准入和开域，逐项 Ack 或 Retry。alarm 与 socket 事件分别重建资源，不从内存延续权限。
5. 默认模板只启用 fetch 对应的查询。所选能力不齐拒绝发布，运行时丢失绑定按 cloudflare.unsupported / NotSubmitted 处理，旧代访问报 cloudflare.expired。跨槽或明确拒绝的操作报 cloudflare.denied，未提供该操作或资格已失效报 cloudflare.unsupported。不因宿主不可达而启用测试替身。需要其他实现时在新部署显式替换资源映射和操作表，保留原业务构造器和切片断言。

### 让 web 订单服务读取本次事件的配置

在独立 web 扩展中保留 CF16 的业务源和启动方式，两个编译追加 Http 与 Configuration 及业务选用的 Security、Validation 和 RPC 包，宿主另装 Cloudflare.Http、Cloudflare.Configuration。为此次部署静态登记 env 槽的 env.variable 和请求正文槽的 body.read，允许变量仅 KX__SHOP__LIMIT。在 Business 中定义 `[ConfigRoot("shop")] public sealed record ShopSettings([SettingKey("limit")] int Limit);`。把 RequestResources 扩展为 `(IProviderMap<IObjectStore> Stores, ConfigSnapshot<ShopSettings> Settings)`，在 App 追加下列工厂，不对这个根使用 UseSettings 或单例预热。

```csharp
[KxProvide("requestSettings", KxLife.Scoped)]
internal static ConfigSnapshot<ShopSettings> Settings(RequestResources request)
    => request.Settings;
```

每次 fetch 先在匿名上下文准备。revision 来自本次已批准的部署，baseline 不含环境层，check 为批准的同一同步检查器。配置失败时不准入，未移交的请求体由宿主关闭。成功后只传不可变快照，不把 env、Store 或 Source 注入根。

```csharp
var input = new ConfigInput(revision, [new Setting("shop.limit","2")], [], []);
var sources = WorkerSources.Create(bindings.Environment(env), input,
    ["KX__SHOP__LIMIT"], [], host.Clock);
var store = new ConfigStore<ShopSettings>(sources.Config, new ShopSettingsBinder(),
    host.Clock, check);
var settings = await store.RefreshAsync(anonymous);
var resources = new RequestResources(stores, settings);
await CfHttpBridge.DispatchAsync(router, method, target, headers, body, output, anonymous,
    ctx => host.OpenScope(ctx, App.RequestSlot, resources), errorWriteContext);
```

Router 完成准入后才开一次 scope，Settings、验证器与业务共用该次快照。绑定只被本次事件借用到响应和全部回调结算。切换版本按 [CFG10](configuration.md) 发布更高 Revision，回退也须新 Revision。

### 可替换的实现

标准模板的替换清单为空。额外验证过期和取消时，将 `tests/worker/overrides.json` 改为 `{"schema":1,"replacements":[{"service":"Kx.Core/Kx.Core.IClock","key":null,"before":"clock","after":"eventClock"}]}`。漏登替换时 [Boot](boot.md) 退出 3，启动次数为零。仅此扩展夹具在 `#if KX_SLICE_WORKER` 内增加 `[KxBind("eventClock",typeof(IClock),typeof(EventClock),KxLife.Singleton)]`，EventClock 是切片自有、无参且转发到当前 SliceCase.Clock 的适配器，先绑定测试端口再 StartAsync，退出后解除。无键时钟只解析一次，StandardStarter 的 clock 在 explain 中应为 overridden。生产编译没有这个分支。替换对象存储时保持相同别名，由事件入口显式传入应用实现，例如以下测试接线。两个参数 storeA 和 storeB 已分别绑定租户，clock 为同一受控时钟。

```csharp
var stores = new ProviderMap<IObjectStore>(
    new Dictionary<(string TenantId, string Name), IObjectStore>
    {
        [("A", "receipts")] = storeA,
        [("B", "receipts")] = storeB
    }, clock);
var size = await WorkerEntry.SizeAsync(host, new RequestResources(stores), "o1", verified);
```

独立替身只验选择和业务反应。CF16 的集成路径仍须用两个真实 R2Store 配合事件级 ICfR2 替身，再把同一输入交给正式适配器。已命中映射的工厂失败不得尝试其他租户或降级成默认对象。

## 包与入口

* `Kx.Cloudflare.Abstractions` 和 `Kx.Cloudflare.SharpFlare` 的数据库部分归 [SQ-PORTS、SQ-BRIDGE](../sqlite/runtime/cloudflare.md#package-boundary)，本模块只消费通过验收的契约。已有 D1 和 DO SQLite 执行器不依赖新增 Runtime。
* `Kx.Cloudflare.Runtime` 独立面向 net10.0，只含 BCL 端口。使用 `Kx.Cloudflare.Runtime.SharpFlare` 接入真实 SharpFlare，后者只引用 Runtime 与上游 SharpFlare 0.2.1。两个运行时包均不引用数据库端口或数据库桥，只有同时启用数据库的宿主才在组合根增加 SQL 适配和相应桥。使用对应宿主资产，桌面不提供隐式模拟实现。具体业务桥归 Http、SignalR、Messaging、Execution、Cache、Configuration、AI 和 Providers。管理包归独立工作单元，不进入 Worker 图。
* 以下签名按单个绑定传递。禁止把整个 env 放进服务定位器。组合根从部署清单按固定的名称、资源类型和权限建立当前调用可用的端口。数据库句柄使用旧工厂。其余绑定由实现包的请求级 `RuntimeBindings` 实例提供工厂，名称与返回接口去掉 ICf 后一致，例如 `ICfQueue Queue(CfQueue queue)`、`ICfKv Kv(CfKvNamespace kv)`、`ICfAlarm Alarm(CfDurableObjectStorage storage)`、`ICfR2 R2(CfR2Bucket bucket)`。有多个同类资源时逐个调用工厂，不能按用户输入查 env。

实现包 `sealed class RuntimeBindings : IAsyncDisposable` 的构造函数接收 `(string invocationId, IReadOnlyList<string> variables, IReadOnlyList<string> secrets, IReadOnlyList<string> models, IReadOnlyList<string> gateways, IReadOnlyList<(object Binding, string Slot)> bindings, IRuntimePolicy policy)`。invocationId 由宿主入口分配，须在当前 Worker 实例内唯一。前四份清单只含允许的名称，逐项复制并拒绝空名、重复项以及变量与秘密交集。每次 fetch、queue、alarm、socket 事件各新建一个实例，所有响应流关闭且待定调用结束后释放。所有绑定均借用，入口在 RuntimeBindings.DisposeAsync 完成之后再释放原生对象。

宿主适配包的策略契约如下。

```csharp
public enum BindingDecision { Unsupported, Denied, Granted }
public interface IRuntimePolicy
{
    string? CurrentInvocationId { get; }
    BindingDecision Check(string slot, string operation, int version);
    BindingDecision CheckWorkflow(string slot, string binding, string operation, int version);
}
```

CurrentInvocationId 只读宿主当前正在执行的调用，不能回传包装的所有者。事件调度器在每次入口及异步续体恢复前按原调用标记进入，退出时在 finally 恢复前一标记，禁止以最后一次 fetch、租户或共享可变静态值代替。N 不假定 AsyncLocal 可用。并发实现必须能随调度恢复标记，否则按事件隔离实例，不能证明隔离时拒绝启用。七参构造、工厂、派发、读取派生句柄和消费者主动终止前先将当前值与 invocationId 按 Ordinal 比较，空、读取失败、不同或已关闭报 cloudflare.expired / NotSubmitted，Supports 为 false，不动原调用的状态。内部结算和最终清理由所有者调度，不能因另一事件在运行而丢失。六参空清单探针无可用包装，直接 unsupported。

CheckWorkflow 按部署中审核的 (Env 槽、Workflow 精确名、操作、版本) 查询。工厂先以 operation 为 `"workflow.bind"`、版本 1 调用，仅作名称与类型校验，不新增可派发能力。未登记、错类别或大小写不符返回 Denied。工厂固定名称，后续每次按真实 workflow.* 操作同时核对 Check 和 CheckWorkflow，均 Granted 方可使用。未开放桥或撤回资格仍按 Unsupported，异常与未知值同 Check。

模板在 Worker 入口用本次部署已审核的只读操作表构造局部 policy，捕获目标、清单代号和已选择的槽，只有实时资格可单向撤回。六参数构造器保留给空清单探针，等价于全部 Unsupported，禁止根据 SDK 对象推断权限。七参数的 policy 不可为 null。业务代码和可移植接口都不接触此类型。

每次派发前，先在登记表查精确槽与调用代，再用该槽、下表固定操作、版本 1 同步调用 Check，不访问网络。未列入清单、版本或资产不符、资格撤回、未知返回值和检查器异常按 Unsupported 处理。显式越权为 Denied。两者分别抛 cloudflare.unsupported、cloudflare.denied，观察均为 NotSubmitted。只有 Granted 可继续入参校验和派发。派生操作逐项核对必要能力，查询 Supports 时任一缺失仅返回 false。已派发调用的结算、取消和清理不因资格失效被跳过。新授权只对下一次创建的 RuntimeBindings 生效，旧包装不能获得更大权限。

可信入口按部署表固定名称取得本次借用的 SDK 对象，连同事件输入一起填入 bindings，立即按引用身份和 Ordinal 槽名复制双向索引。静态表只存元数据。空对象、空槽、重复槽、同一对象出现两次或类型不符，在注册前报 cloudflare.invalid。工厂只按引用查找，未登记报 cloudflare.denied，不读对象属性推测别名，不按调用次序分配。包装固定槽名、调用代与清单版本，每次派发再验该槽当前的版本、操作和目标资格，不能合并同类绑定的权限。Env 只登记一次，变量、秘密和 Workflow 名在该槽的静态子清单内复核。Ai 分别核验 model 与各索引实例，索引的登记槽须与别名一致。派生正文和上传继承父槽与租约，独立 Body 输入须先登记。释放时清空索引。

额外的公开工厂签名如下，均为实例方法。接口类型属于 Runtime，SDK 类型来自 SharpFlare 和 SharpFlare.Bindings。

```csharp
ICfEnvironment Environment(CfEnv env);
ICfDelivery Delivery(CfMessageBatch batch);
CronTick Scheduled(CfScheduledEvent scheduled);
ICfBody Body(CfBodyStream stream);
ICfService Service(CfServiceFetcher service);
ICfSocket Socket(string id, CfWebSocket socket);
ICfWorkflow Workflow(CfEnv env, string binding);
ICfAi Ai(CfAi? model, IReadOnlyDictionary<string,CfVectorizeIndex> indexes);
```

* Environment 分别调用 TryGetVar 和 TryGetSecret。Delivery 每条只读取一次 BodyBytes 并复制，null 不可退回文本，拒绝全批。先校验全部消息 ID、attempts 和总长度，再允许首个 Ack。Scheduled 用 ScheduledTime.ToUnixTimeMilliseconds()，不能用收到事件时的本地时间。Body 一次只读一个 ReadChunksAsync 块，切片不足以承接时保留当前块及偏移，先清空余量再 pull，跳过零长片段，提前释放才调用 CancelAsync。
* Socket 的 id 必须等于会话目录预留值，休眠恢复时比对附件与目录。重复 CloseAsync 只执行一次，关闭后的发送拒绝。Workflow 的 binding 仅允许部署生成表中的 Workflow 类别。SDK 无公开桥时工厂直接拒绝。薄桥不得通过反射获取 NativeHandle。Service 在固定虚拟 origin `https://kx.invalid` 上表达相对路径，仅交 CfServiceFetcher，禁止改用公网 fetch。
* [CfEnv](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/CfEnv.cs#L89-L116) 的变量和秘密读取共用底层调用，权限必须在入口检查。[CfMessageBatch](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/CfMessageBatch.cs) 与 [CfBodyStream](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Http/CfBodyStream.cs) 的逐条确认和逐块消费是 CF2/CF6 的原生对照。

## 可移植签名

```csharp
namespace Kx.Cloudflare.Runtime;

public enum Submission { NotSubmitted, SubmittedUnknown, Accepted }
public interface ICfBody : IAsyncDisposable {
    ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellation);
}
public interface ICfEnvironment {
    Task<string?> ReadVariableAsync(string name, CancellationToken cancellation);
    Task<string?> ReadSecretAsync(string name, CancellationToken cancellation);
}
public interface ICfKv {
    Task<byte[]?> GetAsync(string key, CancellationToken cancellation);
    Task PutAsync(string key, byte[] bytes, int expirationTtlSeconds, CancellationToken cancellation);
    Task DeleteAsync(string key, CancellationToken cancellation);
}
public interface ICfAi {
    Task<ICfBody> RunAsync(string model, ReadOnlyMemory<byte> json, string? gateway,
        CancellationToken cancellation);
    Task<ICfBody> QueryAsync(string index, ReadOnlyMemory<byte> json,
        CancellationToken cancellation);
}
public interface ICfQueue {
    Task<Submission> SendAsync(ReadOnlyMemory<byte> body, CancellationToken cancellation);
    Task<Submission> SendBatchAsync(IReadOnlyList<ReadOnlyMemory<byte>> bodies,
        CancellationToken cancellation);
}
public sealed record QueueItem(string Id, byte[] Body, int Attempts);
public interface ICfDelivery {
    string Queue { get; }
    IReadOnlyList<QueueItem> Items { get; }
    void Ack(QueueItem item);
    void Retry(QueueItem item, int delaySeconds);
}
public interface ICfAlarm {
    Task<long?> GetAsync();
    Task SetAsync(long dueUnixMs);
    Task DeleteAsync();
}
public sealed record CronTick(string Cron, long ScheduledUnixMs);
public interface ICfWorkflow {
    Task<Submission> StartAsync(string instanceId, byte[] payload);
    Task<string> GetStatusAsync(string instanceId);
    Task<Submission> TerminateAsync(string instanceId);
    Task<Submission> SendEventAsync(string instanceId, string type, byte[] payload);
}
public interface ICfSocket {
    string Id { get; }
    Task SendTextAsync(string text, CancellationToken cancellation);
    Task CloseAsync(int code, string reason);
    void SaveAttachment(byte[] bytes);
    byte[]? LoadAttachment();
}
public interface ICfService {
    Task<CfReply> FetchAsync(string method, string pathAndQuery,
        IReadOnlyList<KeyValuePair<string,string>> headers, ICfBody? body,
        CancellationToken cancellation);
}
public sealed record CfReply(int Status, IReadOnlyList<KeyValuePair<string,string>> Headers,
    ICfBody Body);
public sealed record CfObject(string Key, string ETag, long Size);
public sealed record CfRead(CfObject Info, ICfBody? Body);
public sealed record CfPage(IReadOnlyList<CfObject> Items, bool Truncated, string? Cursor);
public interface ICfUpload : IAsyncDisposable {
    Task WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken cancellation);
    Task<CfObject?> CompleteAsync(CancellationToken cancellation);
    Task AbortAsync();
}
public interface ICfR2 {
    bool Supports(string operation);
    Task<CfObject?> HeadAsync(string key, CancellationToken cancellation);
    Task<CfRead?> GetAsync(string key, long? offset, long? length,
        string? ifMatch, CancellationToken cancellation);
    Task<ICfUpload> BeginAsync(string key, long length, string? ifMatch,
        CancellationToken cancellation);
    Task DeleteAsync(string key, CancellationToken cancellation);
    Task<CfPage> ListAsync(string prefix, int limit, string? cursor,
        CancellationToken cancellation);
}
public interface ICfR2Create : ICfR2 {
    Task<ICfUpload> BeginCreateAsync(string key, long length, CancellationToken cancellation);
}
public sealed class CfPortException(string code, Submission submission) : Exception(code) {
    public string Code { get; } = code;
    public Submission Observation { get; } = submission;
}
```

**对象端口。** 上述声明只在 Runtime 定义，云模块实现桥，[Providers](providers.md) 消费。Supports 按 Ordinal 精确识别 `range`、`section`、`conditional_read`、`conditional_write`、`paging`、`strong_read_after_write`、`abort_before_commit`、`create_only`、`multipart`，其他值为 false，查询不派发。创建另需 ICfR2Create 和 put、abort_before_commit。Head/Get 的 null 只表示缺失，条件不符返回 CfRead(全长元数据,null)，命中交出调用方独占释放的非空 body。仅在同一次 Get 已排除缺失与条件失败并确证请求区间与对象无交集时抛 `CfPortException("cloudflare.range", Submission.NotSubmitted)`。不得 HEAD 探测或解析错误文本，桥不能区分时关闭 range。尾部可截短，Size 始终是全长。List 只在 Truncated 为真时给出非空原生 Cursor。

GetAsync 和 BeginAsync 的 ifMatch=null 为无条件，非空严格采用 CF17 的无引号标签语法，星号、空串等非法值在派发前报 cloudflare.invalid / NotSubmitted，通过后原样传 etagMatches，BeginCreateAsync 要求同一次 put 的 If-None-Match: *。上传交给调用方串行写入并释放。每次写入非空且至多 65536 字节，累计不能超过声明长度。首个非尾片启动 put 并等待写入背压，**保留恰好达到声明长度的整片副本**，仅在 Complete 时送尾、关闭并等待该 put。单片与零长度的 put 也推迟至 Complete。长度不符拒绝完成。Open 退出用 Abort 丢尾、中止并等待已有 put，Dispose 兜底且不重复中止。成功返回对象元数据。

**失败通道。** 运行时错误码固定为 `cloudflare.unsupported`、`cloudflare.invalid`、`cloudflare.expired`、`cloudflare.overlap`、`cloudflare.denied`、`cloudflare.malformed`、`cloudflare.transport`、`cloudflare.precondition_failed`、`cloudflare.range`、`cloudflare.rate_limited`。按缺能力、参数错误、租约过期、重叠、权限、返回结构、传输、已确认的 R2 写入条件拒绝、范围无交集、已确认的 AI 限流分类。调用前取消抛原 token 的 OperationCanceledException。写入已发出则等待真实 settlement。明确拒绝且确认未执行归 NotSubmitted，成功响应归 Accepted，失联或不明归 SubmittedUnknown。返回 Submission 的 API 对已发送且结论不明直接返回该值，其他方法抛 CfPortException。未获得成功响应不能宣称操作完成。数据库仍使用六态 [CloudflareObservation](../sqlite/runtime/cloudflare.md#failure-evidence)。

**AI 限流。** ICfAi.RunAsync 和 QueryAsync 仅凭同次调用的可信结构化 429 状态抛 `CfPortException("cloudflare.rate_limited", observation)`。明确未受理取 NotSubmitted，否则取 SubmittedUnknown。无状态的已发断线即使消息含 429 也只报 cloudflare.transport / SubmittedUnknown。取得错误响应先关闭一次，零重发、零换路。缺状态证据的 SDK 不授予此项资格。管理端与 ICfService 保留各自的状态通道。

**R2 提前拒绝。** 仅限带 ifMatch 的 BeginAsync、BeginCreateAsync 以及由两者返回的 ICfUpload.WriteAsync。若同一宿主 put 已明确返回条件不成立且未写入，桥抛 `CfPortException("cloudflare.precondition_failed", Submission.NotSubmitted)`。NotSubmitted 描述未发生写入，实际已派发的 put 仍计入 BridgeStats。Begin 尚未交出句柄时桥负责清理。首片才启动 put 的实现不会在 Begin 收到宿主条件结论，此处保留给能在 Begin 确证同一次 put 结果的实现及独立端口替身，禁止额外探测。Write 阶段若 writer 先报错，桥先终止本次写流以解除阻塞并等待同一 put 的结论，不得仅凭 writer 关闭、异常文本或独立 HEAD 推测条件失败。已发出但无可靠结论时抛 `CfPortException("cloudflare.transport", Submission.SubmittedUnknown)`。已进入 CompleteAsync 才确认条件失败时仍返回 null。AbortAsync 和 DisposeAsync 只清理，不触发提交、不补发、不充当结果查询。

## 资源与差异处理

1. SDK 包装按调用创建，登记 `(generation, invocation, handle, owner, state)`。Pending → Open → Closing → Closed。执行前验证调用归属、有效代和权限，逸出对象的再次调用直接失败。最后一个待定调用结算后逆序释放自有资源，借用者不释放底层 DO storage 或原始 env。清理失败不覆盖首个故障。仅保留调用不变的静态配置和生成表，禁止共享当前用户、绑定对象、Promise 或 IO 流。
2. 每个 body 单读者，非空缓冲，单次未完成读取上限 1，0 表示 EOF。取消或 DisposeAsync 关闭底层 reader 一次。请求体由调用方持有直到发送结束，响应体转交调用方。服务绑定只接收以 / 起始的相对路径，拒绝双斜线、反斜线、换行及任意目标主机，头字段保留顺序和重复项，不自动透传认证字段。R2、大响应和 AI 流不得在适配器内聚合整包。
3. Vars 和 Secrets 按互斥静态清单区分，合法缺失返回 null，错类别拒绝。KV 读空数组与缺失分离，TTL 最少 60 秒，过期和失效只声明最终一致。模型、Gateway 和向量索引使用部署名白名单，消息负载只携带业务数据。实现包的 `RuntimeBindings.Ai(CfAi? model, IReadOnlyDictionary<string,CfVectorizeIndex> indexes)` 返回 `ICfAi`，复制按 ordinal 唯一的索引映射，借用绑定且只活到本次调用结束。RunAsync 仅使用模型绑定，QueryAsync 仅按精确别名选取 Vectorize 绑定。请求的绑定缺失直接报 cloudflare.unsupported，别名不在清单则报 cloudflare.denied。[CfAi 公开方法](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Bindings/CfAi.cs#L68-L155) 不接受 Gateway 选项。gateway 非 null 时必须验证带 Gateway 参数的宿主桥已启用，否则在模型调用前报 cloudflare.unsupported，不能忽略配置改走直连。未开放的检索、Hyperdrive、TCP、AI Search、邮件及多媒体操作无默认绑定、无隐式公网替代。新增提供者以单独 operation、版本和能力测试进入。
4. 队列按 bytes 精确快照。单条可复用 SharpFlare SendBytesAsync。批次需证明原始字节语义，不能把 RawJsonBody 当二进制；不满足时用单次 sendBatch 的薄桥，禁止改为多次发送。首投 Attempts=1，逐条仅允许 Open → Ack 或 Retry。每个原生批次只建一次投递状态和只读 Items 快照，重复取包装共享同一状态。Id 原样供 [Messaging](messaging.md) 作 ReceiptId，拒绝重复 ID、非严格 UTF-8、长度不在 1..512 字节或含 NUL 的 ID 及 Attempts<1。决定只收本批发布的 QueueItem 原引用，用 ReferenceEquals 找到原生项，不按 ID 或 record 值相等查找。先验归属、Open 和延时 0..min(86400,宿主上限)，失败报 cloudflare.invalid / NotSubmitted，状态不变。通过后原子占用决定再调用宿主一次，异常也不重新开放，立即中止批处理。返回成功前逐条决定，不依赖整批隐式 ack。Cron 时间来自事件，DO 只有一个 Alarm，设置替换旧值，缺失返回 null，唤醒后重新读取持久化任务。
5. Workflow 的 Start、Status、Terminate、SendEvent 分别绑定 create、get 后 status、terminate、sendEvent。payload 传 `{v:1,base64:<标准带填充编码>}`，工作流定义必须显式接受该 schema，拒绝未知版本、重复字段、非规范填充或包含空白的编码，状态返回原字符串，未知状态按不可推进处理。不把 Worker 函数伪装成 [WorkflowEntrypoint](https://developers.cloudflare.com/workflows/build/workers-api/)。未证实桥存在时四项关闭。DO socket 使用休眠 API，保存最多 1024 字节的版本化会话引用。缺少 attachment 方法时仅允许专用宿主桥，经持久化与真实唤醒测试再开启。唤醒始终重新授权。
6. SharpFlare 已有的公开方法优先。薄桥仅补绑定缺口，通过输入清单裁剪并以 `kx_cf_runtime_v1_` 前缀隔离导出。共享同一 Worker 时，与原数据库 companion 各注册一次，通过入口统一组合，禁止两方分别重写 shim。ABI、导出或能力不匹配即在调用前拒绝。[当前工具链](wasm.md) 逐能力复测。

### CF17 已知版本的回执分段读取

客户暂停后继续下载订单回执时，不能把两次上传的内容拼接。只授予读权限的 Worker 可单独提供以下端口，不改变 ICfR2 既有方法。

```csharp
public interface ICfR2Section : ICfR2
{
    Task<CfRead?> GetSectionAsync(CfObject expected, long offset, long length,
        CancellationToken cancellation);
}
```

* RuntimeBindings.R2 仍返回 ICfR2。`Supports("section")` 为真要求目标实现 ICfR2Section，槽已通过 `r2.get`、`r2.conditional_read`、`r2.section` 和同槽 `body.read` 四项资格。依现有顺序校验租约和权限。expected 为同一槽刚取得的受信元数据，Key 含完整前缀，Size、offset、length 是精确 JS 安全整数，`0 <= offset < Size` 且 `1 <= length <= Size - offset`。仅接受不含引号的原始 ETag，1..256 个可见 ASCII 字符，禁空格、双引号、星号与反斜线。参数越界报 cloudflare.invalid，NotSubmitted，不进入 SDK。
* 在同一个 [R2 get](https://developers.cloudflare.com/r2/api/workers/workers-api-reference/) 中同时传 `{onlyIf:{etagMatches:expected.ETag},range:{offset,length}}`。SDK 不暴露原始选项或响应区间时由宿主薄桥在本次调用内完成。缺对象返回 null。已返回元数据且无 body 表示条件不成立，须核准键和有效元数据、确认标签已变，否则报 cloudflare.malformed。命中先逐项比对原始键、全长、标签和响应区间的 offset、length，再交给消费者唯一的 body。即使字节数正确也不能接受起点错误。错位、缺区间、缺元数据、同标签不同大小一律先关 body 再报 cloudflare.malformed。
* 通用 `range` 依然要求能分辨任意合法请求的不相交结果。`section` 只接版本内的有效区间，两项不相互推导。未能取得结构化状态的已发异常按 cloudflare.transport / SubmittedUnknown 处理。禁止按文案将异常映射成越界、标签变化或缺失，禁止补 Head、改成整件下载或重发。资格失效只关闭依赖该操作的入口，基础回执元数据查询照常工作。

### CF18 单个业务对象内的命令与回执

配额池和钱包各有自己的 DO 类、命名空间及命令格式。例如应用在部署清单分别登记 GOVERNANCE、CREDITS，只给受信的调用 Worker 相应的私有命名空间。需要哪项就装哪项。两种业务都要在**同一对象的一次同步事务**内查重、更新本地记录、写回执。Runtime 只提供下列可移植端口，不解释键的业务含义。普通 Worker 和只用 alarm 的对象无需安装事务桥。

```csharp
namespace Kx.Cloudflare.Runtime;

public interface ICfObjectRoute
{
    Task<byte[]> InvokeAsync(string objectName, ReadOnlyMemory<byte> command,
        CancellationToken cancellation);
}
public interface ICfAtomicObject
{
    byte[] Transact(Func<ICfAtomicTransaction, byte[]> apply,
        CancellationToken cancellation);
}
public interface ICfAtomicTransaction
{
    long NowUnixMs { get; }
    byte[]? Get(string key);
    void Put(string key, ReadOnlyMemory<byte> value);
    void Delete(string key);
}
```

宿主在 RuntimeBindings 增加两个 public 实例工厂 `ICfObjectRoute ObjectRoute(CfDurableObjectNamespace ns, string? locationHint = null)` 和 `ICfAtomicObject AtomicObject(CfDurableObjectStorage storage)`，沿用原七参登记、引用身份与调用代。前者只借调用 Worker 的命名空间，后者只借当前 DO 的 State.Storage。DO 仅用 [SQLite 后端的同步 KV](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)，不暴露 SQL、表、异步事务或数据库租约，不依赖 SQ-BRIDGE。每类独占其存储，不给同一存储注册第二个写入协议。Worker 不可远程取得存储实例。

**路由。** `do.route` 和同槽 `body.read` 均须授权。objectName 和每个事务 key 分别匹配整串 ASCII `[A-Za-z0-9._:/-]{1,256}`，区分大小写，不当 URL 路径用。应用由已验证身份、域和固定分区规则生成对象名。command 与成功响应均为 0..262144 字节，含应用封套。调用端先复制有效切片，按审核的命名空间执行一次 GetByName，向该 stub 的固定 `https://kx.internal/v1/command` 发送 POST，CfFetchInit.BytesBody 传二进制，Content-Type 为 application/octet-stream。不跟随跳转，不透传外部 URL、头或凭据。DO 的 FetchAsync 只从授权的私有绑定接收，先查方法、目标、类型与长度，应用重新校验封套的来源、身份、授权、期限、版本、分区及操作标识。无法证明来源的共享入口不得启用。两端读流均有 262144 上限和一字节 EOF 探针。成功只收 200 和同一媒体类型，复制回复后关流并释放 response、stub。业务冲突、拒绝、重放由应用回执区分。未派发按原错误表，提交后断线、超限、截断、畸形或其他状态一律 CfPortException 加 SubmittedUnknown，结构错误用 cloudflare.malformed，其余用 cloudflare.transport。原命令不可盲发，业务用同对象同操作号强读核对。

**事务。** `do.atomic` 只允许同步的 `storage.transactionSync` 包住一次 apply。入口先验调用代、资格、取消和非空委托。进入事务时采样一次宿主 Date.now()，要求 0..253402300799999 的精确整数，作为此次 NowUnixMs。绝不取客户端时钟，跨事务不承诺单调，业务按自身规则处理回拨。Get/Put/Delete 对应 `storage.kv.get/put/delete`，Get 缺失为 null，空值是非 null 的空数组，Put 当场复制字节，Get 返回独立副本，读己写，Delete 缺失无副作用。单值 0..65536 字节。每次最多 128 个读写删除操作，Get 命中与 Put 的值长度合计至多 1048576 字节，重复计入，键和回执另算。缺失读取和删除仍各占一次。使用 checked 计数。返回值非 null，按路由上限在退出前校验并复制。

* 不准嵌套、并发、挂起、网络、闹钟或捕获 tx 延后使用。进入时登记子租约，返回或异常时立即清空。重入为 cloudflare.overlap，逸出为 cloudflare.expired。参数和额度越界为 cloudflare.invalid，宿主值类型或时间错误为 cloudflare.malformed。回调内部任一端口故障均标记本轮失败，即使业务捕获也令宿主回调抛出。退出前再验停止和资格。已证实回滚才给 NotSubmitted，保留原委托异常或原取消令牌。没能证明回滚、提交或应答时为 cloudflare.transport / SubmittedUnknown。业务拒绝若正常返回会提交之前的写入，故应先判定后写，需放弃写入就抛错。
* Transact 返回只表示同步事务已正常退出。宿主将该结果直接封装为 CfResponse.Bytes，等待平台输出门放行，禁止在确认前另起外部副作用。调用 Worker 只有拿到有效应答才认定成功。实例被逐出后重开同名对象，恢复只读持久记录；跨对象、消息和对象存储的提交互不担保。
* SharpFlare 0.2.1 已有 [GetByName](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Bindings/CfDurableObject.cs#L87-L103) 和 [FetchAsync](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Bindings/CfDurableObject.cs#L243-L264)，缺公开同步 KV 和事务方法。仅在宿主适配内使用现有 storage.Handle，补受裁剪的同步导入及一次回调导出，必须通过 [W10](wasm.md)。不能以 BlockConcurrencyWhileAsync、多个异步 Put 或进程锁代替。

以下是对象内的独立测试命令，固定操作号 op/1。两次调用都得 01，第一次只写两行，第二次不写。生产命令还须按所属模块核对完整命令是否相同。

```csharp
static byte[] ApplyOnce(ICfAtomicObject cell, CancellationToken stop) =>
    cell.Transact(tx =>
    {
        if (tx.Get("op/1") is byte[] saved) return saved;
        byte[] value = [1];
        tx.Put("v", value);
        tx.Put("op/1", value);
        return value;
    }, stop);
```

### CF19 部署位置和扩容边界

locationHint 为 null 时复用 GetByName。非空只接受部署表中为该槽选定的一个小写值，首版取 [平台位置提示](https://developers.cloudflare.com/durable-objects/reference/data-location/) 中 wnam、enam、sam、weur、eeur、apac、apac-ne、apac-se、oc、afr、me 与当前目标实测支持项的交集。禁止外部请求指定。宿主另需 `do.location_hint`，工厂和每次调用在 Check 之外按槽检查静态值，非法字符串报 invalid，偏离部署表报 denied，未验证或缺方法报 unsupported，均在取 stub 前终止。SDK 无双参重载，仅为缺口补 `ns.get(ns.idFromName(name), {locationHint})`。清单不得自动改成无提示调用。提示仅影响首次定位尝试，不能据成功推断所在地、迁移或隔离。

司法辖区限制属于不同命名空间和数据边界。若部署要求受限辖区，必须有该命名空间及全部下游资源的独立资格，当前接口不合成辖区，无法证明就拒绝部署。不得以 NewUniqueId、换提示或读取入口机房来满足硬约束。更换命名空间即换数据身份，先停写、核清在途、迁移并比对后才可切换。Cloudflare 负责实例调度与自动扩容。应用可限制待发数、每批条数、每对象争用和总预算；同名命令始终进同一逻辑对象，不能借多副本并发写，也不许承诺物理同机、固定核心数或指定机房。

### CF20 队列的二进制边界

沿用 ICfQueue、ICfDelivery 和 [Messaging](messaging.md) 的限制。生产端每条最多 120000 字节，批次 1..100 条、合计最多 240000 字节，与 [实际绑定上限](https://developers.cloudflare.com/queues/platform/limits/) 取小值。业务层空批直接返回，直接端口空批或超限为 invalid，零派发。首个 await 前逐项检查并复制有效切片，单发用 SendBytesAsync，批发一次 `sendBatch`，每项 `{body: Uint8Array, contentType:"bytes"}`。不得以裸 ArrayBuffer、普通数组或 RawJsonBody 代替发送视图。缺二进制批桥仅关闭 send_batch，单发不变。

消费端先证明原消息正文为二进制及原生 id、attempts 有效，再以 SDK 取字节及逐项 Ack、Retry。0.2.1 的宿主脚本会把字符串或 JSON 转为 BodyBytes 并为缺失 attempts 补 1。只看该 getter 不足以证明线型和首投。必要时在已登记的原生消息 Handle 做只读类型和元数据检查，消费正文接受 ArrayBuffer 或 Uint8Array 的有效区间。缺少此证据禁用该消费入口。业务坏帧交给隔离逻辑，宿主元数据不合法则整批失败。重投、乱序和批次部分确认均不能用静态内存去重。发送被受理不代表业务已执行；未确认时不自动再发。计量按 [Usage](usage.md) 的独立证据处理。

### CF21 可跨事件恢复的 R2 分片

下列扩展归 Runtime。原 R2 工厂不变，`Supports("multipart")` 只在实现此接口且同槽四项写资格全部有效时返回 true。各次操作另验对应权限。既有 ICfUpload 仍为一次固定长度的 put，不使用 multipart 模拟条件创建。

```csharp
namespace Kx.Cloudflare.Runtime;

public sealed record CfMultipart(string Key, string UploadId, long Length);
public sealed record CfPart(int Number, int Length, string ETag);
public interface ICfR2Multipart : ICfR2
{
    Task<CfMultipart> CreateMultipartAsync(string key, long length, CancellationToken cancellation);
    Task<CfPart> UploadPartAsync(CfMultipart upload, int number,
        ReadOnlyMemory<byte> bytes, CancellationToken cancellation);
    Task<CfObject> CompleteMultipartAsync(CfMultipart upload, IReadOnlyList<CfPart> parts,
        CancellationToken cancellation);
    Task AbortMultipartAsync(CfMultipart upload, CancellationToken cancellation);
}
```

* `r2.multipart_create` 调 createMultipartUpload。Key 是完整物理键，含互斥前缀，UTF-8 1..1024 字节。总长 1..52428800000。UploadId 是 1..4096 严格 UTF-8 字节的不透明字符串，不含 NUL，按 Ordinal 比对。其余三项每次先用本次桶和原 key、uploadId 调 resumeMultipartUpload，仅重建临时包装，不据此判断会话存在。用后释放，不能保存 JS 句柄或把 UploadId 写入日志。
* `r2.multipart_part` 调 uploadPart。片号 1..ceil(Length/5242880)，最多 10000 片。非末片恰 5242880 字节，末片为剩余 1..5242880 字节，首个 await 前只复制有效切片。接收原片号与精确标签，长度取本次已确认输入。每次最多一个在途片，不聚合全文件。标签与 CF17 语法一致，不能推断正文哈希。
* `r2.multipart_complete` 只传一次完整且已按 1..N 连续升序排列的 `{partNumber,etag}` 数组，先快照并核对每片长度、总和及标签，不补排、不合并。返回值须与原键及总长相同且标签有效。`r2.multipart_abort` 只 abort 原会话，禁止 Delete 键。每次提交前的结构错误为 invalid / NotSubmitted，已发后损坏回执为 malformed / SubmittedUnknown，无法确证结果的异常为 transport / SubmittedUnknown。无条件 complete 可能覆盖同键对象，禁止将本能力当成 create_only。
* 0.2.1 缺分片方法，只有以已有桶 Handle 补齐四项并在 N 和 C 分别通过 [P11、P12](providers.md) 才授予对应资格。服务端自动中止期限由部署生命周期决定，不能依赖默认天数恢复。原生 [分片约束](https://developers.cloudflare.com/r2/objects/upload-objects/#multipart-upload-details) 允许更大分片，首版为约束单次内存只开放上述尺寸。

## 能力清单与入口裁决

组合根在部署时生成只读表。按 `(plane, resourceSlot, operation, version, target)` 唯一，列为所需绑定种类、只读或写权限、SDK 成员或薄桥符号、宿主限制、实测资格和证据摘要。resourceSlot 是静态资源别名，target 为 [WASM](wasm.md) 的完整能力键。此表只接收 runtime。管理清单独立生成，混入其他平面直接拒绝。版本为正整数，首版为 1。名称按 Ordinal 比较，重复键、同槽混入不同资源种类、同符号不同签名在装配前拒绝。部署表不保存账号原值、令牌、会话或句柄。

| 平面 | operation 命名和入口 | 必须独立证明的边界 |
|---|---|---|
| runtime | `env.variable`、`env.secret`、`kv.get/put/delete`、`service.fetch`、`body.read` | 斜线分隔同组不同方法，如 kv.get 与 kv.put。只读 KV 不产生写权限。body.read 控制读取，不阻断清理 |
| runtime | `queue.send/send_batch/deliver/ack/retry`、`cron.tick`、`alarm.get/set/delete`、`workflow.start/status/terminate/event` | 投递和消费分别验收。整批发送是一项 Submission，不能拆成逐条提交证据。消费入口必须同时具备 deliver、ack、retry |
| runtime | `do.route/atomic/location_hint`、`r2.multipart_create/multipart_part/multipart_complete/multipart_abort` | 路由需要同槽 body.read。事务仅在对象内。multipart 是四项操作的汇总能力，不单独派发 |
| runtime | `socket.send/close/save/load`、`ai.run/gateway/query` | 休眠另需 save 与 load 及真实唤醒证据。Gateway 同时需要 run 与 gateway。query 只证明 Vectorize |
| runtime | `r2.head/get/put/delete/list`，外加上述对象端口除 multipart 外每个 Supports 键前缀 `r2.` | `r2.create_only` 另需 ICfR2Create、put 和 abort_before_commit。条件读、条件写和仅创建逐项独立。数据库沿用原能力矩阵 |

生成入口清单时，对 do.route、r2.get（含区间及条件读取）、service.fetch、ai.run、ai.query 分别追加**父槽** body.read，独立请求流则使用其自身登记槽。预检校验全部声明，发起父操作前再验，因而缺项不会先取得未授权的正文。Supports 中依赖读取的 range、conditional_read、section 也受同槽约束。派生正文每次读重验原操作和 body.read。中途撤权拒绝后续读，已取得资源仍应关闭一次。只取 Head 或仅写入不要求正文权限。

入口先校验调用代和取消，再以可信上下文选取已授权资源槽，检查操作、精确版本、实际资产与当前环境的资格，最后验证入参。替身只能由测试组合根显式注入。真实环境首次资格试验只在单独的受控测试部署中直连被测操作，不给业务入口预先开放权限。缺资格、版本、桥或绑定在派发前报 cloudflare.unsupported，权限或别名越界为 cloudflare.denied。运行时用 CfPortException 和 NotSubmitted，不重试。仅在所有必要操作合格时注册组合入口。资格下降即停止新调用，已提交操作独立收尾。

### CF-Assets · 只部署入口实际需要的绑定

只从已注册的入口展开依赖。每个入口在生成时提交一组静态的槽、操作、版本和所需事件。按槽与资格表取交集，缺失必需项时拒绝该入口并报告缺项。实例化前的生成物为按事件、槽、操作和版本顺序排序去重的运行时清单。权限粒度保持到每个槽。被移除的入口不得靠其他槽、服务发现或历史构建残留重新出现。

| 选装项 | 交付内容 | 不能出现的 Kx 资产 |
| --- | --- | --- |
| 纯端口和桌面替身 | 仅 Runtime 与测试自身的端口实现 | 所有 SDK、JS、数据库与管理资产 |
| 只读 KV 的 fetch | Runtime、Runtime.SharpFlare、上游 SharpFlare、fetch 与 kv.get 所需绑定 | 队列、DO、D1、R2、模型的入口与薄桥 |
| 回执取长度 | CF16 的 fetch、对象适配与 r2.head | 条件写、数据库、队列、定时器、Hub |
| 只用数据库 | SQ-PORTS、SQ-BRIDGE 和 SQL 适配，按需打开 D1 或 DO | Runtime 两包、对象与管理客户端 |
| 回执与数据库并存 | 前两种业务所需 Kx 资产的并集，数据库租约与 RuntimeBindings 分别由入口释放 | 两份同名导出、重复宿主初始化、未选择的处理器 |

按 [W8](wasm.md) 分别验证实际包、Kx 新增互操作符号、注册的事件和绑定。上游 SDK 固有文件记录在同版本最小空入口基线，SDK 文件里存在某个函数名不算运行时绑定已授权。新增薄桥由各自适配包的 buildTransitive 清单提供，宿主汇总时仅接受选中操作对应项。清单逐行含目标、操作、符号、方向、签名和资产摘要。相同符号仅允许完全相同的同所有者声明合并，跨所有者冲突拒绝。合并不修改数据库包源码或其清单。始终以本次还原和构建输出为准。管理面使用[独立的只读客户端](management.md)，Worker 永不加载管理授权表或凭据。

### 未开放的绑定与职责

[AI Search](ai.md) 的检索请求和返回契约归 AI，ICfAi.QueryAsync 仅处理 Vectorize。Workflows 只通过 ICfWorkflow 接入已部署定义，调度和恢复归 [Execution](execution.md)。Hyperdrive 只记录部署能力缺口，不读取连接串、不提供数据库驱动、不让 Sqlite 模拟远程 SQL。邮件、媒体、转码、图像和文档处理属于独立外部提供者，当前不开放调用，Integration 只路由显式注册的连接器。上述未实现能力在派发前报 cloudflare.unsupported，管理端不得代替运行绑定。不得以云平台存在某产品推断当前 SDK、账号或 NetWasm 已可使用。

### 薄桥计量

实现包增加 `RuntimeBindings.Snapshot() → IReadOnlyList<BridgeStats>`。不可变 `BridgeStats(string Operation, long Dispatches, long Completions, long Unknown, long BytesIn, long BytesOut, long Copies, long LiveHandles, bool Overflow)` 按静态 operation 名 ordinal 排序。每个请求内按操作合计，非用户可控名称。可在 DisposeAsync 后读取最终快照。计数饱和到 long.MaxValue 后置 Overflow。派发前失败不计提交，实际调用宿主时 Dispatches 加一。每次已派发操作首次终止时计一次 Completions，包含失败，无法确认提交者另计 Unknown。重复回调不得加计。字节只含跨边界的数据区，入站为宿主到托管，出站为托管到宿主，字符串以 UTF-8 计算，不计协议头和句柄。Copies 只统计薄桥显式执行的缓冲复制次数，不推断 SDK 内部开销。LiveHandles 只跟踪本次拥有的资源，最终为零。

快照是性能证据，不是计费输入。[Usage](usage.md) 的实测值只由组合根根据供应方已验证计量记录写入，使用原始事件 ID 和时间戳。同批消息的单次 Dispatches 不等于消息条数，网络耗时不等于 CPU。没有可核验的计费项即保持缺测。诊断事件只保留静态 operation、计数和错误码，禁止原始别名、游标、账号、模型提示和凭据。两种消费均不增加宿主包依赖。

F10 与 E26 的独立组合宿主按 [US-14、US-15](usage.md) 另装 Usage、Usage.Cloudflare 及其直接依赖。每次调用独立登记，使用一次专用日志标记关联获准的 workers_trace_events.CPUTimeMs。N 验证登记、缺测和回放，C 必须用同一候选的真实完成事件。共用一批的 CPU 不重复分给各项。缺失、重复或无法归属按该模块核对，不给 Runtime、宿主适配器或普通业务包增加反向依赖。

## 研究基线 · 2026-12-23

* SharpFlare [0.2.1](https://github.com/sebastienros/SharpFlare/tree/88b9809fc8d9d5eebc8f53dede2d2a9756c38941)，主线 [CfQueue](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Bindings/CfQueue.cs#L136-L178) 和 [DesktopTestingFakesTests](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/tests/SharpFlare.Tests/DesktopTestingFakesTests.cs#L34-L203) 的 Vars、AckRetry、Alarm 对应 CF1/2/3。假实现只验证参数和路由。
* workerd v1.20261221.1 [queue/calls](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/tests/queue/calls.js) 的 bytesBodies、bufferDetachment、delaySeconds、responseErrors 对应 CF2。结合 [逐条确认规则](https://developers.cloudflare.com/queues/configuration/batching-retries/) 和 [DO WebSocket](https://developers.cloudflare.com/durable-objects/best-practices/websockets/) 区分默认宿主行为和框架的严格状态检查。
