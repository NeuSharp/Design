# Kx.SignalR · JSON Hub 协议与可休眠连接

## 订单 Hub 从业务方法开始 · H17

在 Shop 的实时入口复用 [OrderDraft](serialization.md)。同一应用选择 REST 与 Hub 时，在 [HTTP](http.md) 示例的 public IOrders 上补 `IAsyncEnumerable<OrderDraft> Follow(KxContext context);`，同一 Scoped 实现供两个控制器注入。方法来自不同入口时使用各自 operation。要把一个接口同时作为两种传输提供，请直接选择 [RPC](rpc.md)，同一 target 只注册一次。

```csharp
[HubController("orders"), AccessSurface]
public sealed class OrdersHub(IOrders orders)
{
    [HubEndpoint("submit", "orders.hub.submit")]
    [RequireAccess("orders.hub.submit", "orders.write")]
    public Task Submit(OrderDraft input, KxContext context)
        => orders.SubmitAsync(input, context);

    [HubEndpoint("follow", "orders.hub.follow")]
    [RequireAccess("orders.hub.follow", "orders.read")]
    public IAsyncEnumerable<OrderDraft> Follow(KxContext context)
        => orders.Follow(context);
}
```

用户在 App 绑定 Scoped 的 OrdersHub 并以 `[KxExport("OrderHub",typeof(OrdersHub))]` 导出，宿主启动时调用 `App.CreateHubMethods(host,App.OrderHubSlot)`。合并 OrdersHubAccessRules.Export()，按 operation 核对权限与资源，再创建 HubSession。已连接的 JS 官方客户端通过 `await connection.invoke("orders.submit",{Amount:"1.23",Id:"9007199254740993",Note:"月+"})` 调用，订阅用 `const sub = connection.stream("orders.follow").subscribe(observer)`，离开组件执行 `sub.dispose()`。observer 收到的 item 由 sequence、kind、value 和 cursor 构成。订阅关闭不会自动取消业务作业。

* Kx.SignalR 增加 public sealed、单次、不继承的类标记 `HubControllerAttribute(string prefix)`，Prefix 只读，非空且用 target 字符集，不得以点开头或结尾。继续按 HubEndpoint 选择方法。仅标记的顶层非泛型 sealed 类的 public 非泛型、非重载、非静态普通方法允许实例分支。展开为 prefix + 点 + 局部 target，检查整个名称和忽略大小写的冲突。静态 handler 的 target 保持原样。一个 HubMethods 角色与 @assembly 所有者，合并成同一份 HubMethod[]。无实例时保留 Create()，混合时只发 `Create(KxRoot root,IClock clock,KxSlot<C1> slot1,…)`，按完整类型名 Ordinal 排列，每个槽须 Scoped。
* 方法接零或一个必需记录，其后可有 0..4 个 `IAsyncEnumerable<T>` 上传，末尾可选一个 KxContext 或 CancellationToken。禁止 ref、可选或可变参数。arguments 只含普通记录，数目精确。编译期推导 uploadCount 和 streams，显式指定须吻合。按序关联 streamIds 到 `exchange.Upload(id,context)`，以当前取消 token 逐项解码和验证，禁止预取和重复枚举。上传坏项锁存为本次失败，即使业务捕获也不能返回成功。结束时未读完的流走只丢弃路由。参数形状或值错误为 signalr.arguments，验证失败只给 validation.invalid。上传失败不能承诺撤销已提交的业务写。
* Task、ValueTask 映射无 result，Task&lt;T&gt;、ValueTask&lt;T&gt; 返回非空记录或标量，直接嵌入一次编码值。返回 IAsyncEnumerable&lt;T&gt; 先走 [StreamPump.Events](streaming.md)，已是 StreamEvent 不包第二次。两者都只用一次 Guard 和逐项 YieldAsync，最终返回 null 引用。仅该流分支需要消费端显式引用 Streaming。命名、签名错误沿用 KXSIGNALR001/002。数量、结果形状与显式声明冲突报 KXSIGNALR003，DTO 图或验证线名不符报 KXSIGNALR004，AccessSurface 的资源声明错误归 KXSECURITY001，缺少依赖签名报 KXGEN002。生成类另给 `static string ContractJson()`，按 target Ordinal 输出强类型操作、参数 schema、各上传元素、结果形状和流元素，省略上下文和身份，采用 [公共字段模型](serialization.md)。
* 有 ResourceRequired 时，`HubMethods.Resource(string operation,HubCall call) → string?` 核对 target 后从唯一记录抽取 ResourceMember 指定的顶层非空 string、int、long 线字段，数字规范化，拒绝重复或错形状。无资源返回 null，未知操作拒绝。不得用上传项替代资源。实际业务读取复核同一 ID。静态 codec 与 ValidateObject 规则同 [HTTP](http.md)，Requires 由 SignalR 声明。只为需验证的记录及上传元素按操作名、再按形参顺序在 Create 重载末尾追加委托。原 `Func<T,KxContext,Task>` 限无请求依赖，另一重载统一接收 `Func<T,KxScope,KxContext,Task>`，按 [VAL09](validation.md) 有请求级检查时只发后者。传入绑定值、当前调用 scope 和 scope.Context。普通参数在解析 Hub 前检查，上传元素在同一调用 scope 内逐项检查后才交付业务。跨程序集 internal 验证器由应用显式转接，缺少可见验证器时不发省略委托的重载。无验证参数时不重复发射。局部形状错不调用业务，构造、输出和未知故障为 signalr.internal，通知没有错误回帧。
* 增加 `ReceiveAsync(ReadOnlyMemory<byte> textUtf8,IHubOutput eventOutput,KxContext context,Func<KxContext,KxScope> openScope)`。只有完成一条记录的事件能提供这次调用的工厂，残帧只留字节。准入、目录、重验和队列中的 HubCall 均不带工厂。领取 lease 后交给 handler 的副本提供只读 `Func<KxContext,KxScope>? OpenScope`。控制器和 RPC 使用 `call.OpenScope is { } open ? open(context) : root.OpenScope(context)`，校验 Context，验证成功后才 Get 槽。事件宿主传 `ctx => host.OpenScope(ctx,App.RequestSlot,resources)`，每个调用独立开域。旧重载走 root。工厂异常、返回 null 或上下文不一致直接失败，禁止跨事件缓存或写入附件。先清理源和 scope，再由 Session 处理 lease 和 Completion。活动调用不得休眠，断线等待协作收尾。

选用 Boot 时，Core/Composition 为所选入口生成 `internal static HubMethod[] CreateHubMethods(KxApplicationHost host,KxSlot<OrdersHub> slot1)`，多槽同 Create 顺序，仅静态时只收 host。web 切片保留所选 Hub 槽、IOrders、各业务形参和上传元素的校验链、准入及请求输入。根 Requires HubMethods 和实际依赖的本编译单元，按 VAL09 的 (Operation,业务形参原序号,DTO) 关联 App.ValidateHub_N，按 Create 形参顺序传给带 scope 重载，应用不手填同型委托。同一操作两个相同 DTO 共用链槽，分别校验。跨程序集采用声明方公开的 IValidator 门面和同键绑定，缺失报 KXDI001。手装路径仍可显式传委托。

有 Security 时，根按声明方 Export() 和所选操作生成期望。HubMethods 提供 `internal static (string Method, Delegate? Reader) Describe(HubMethod method)`，按完整 target、Operation、上传和流形状及适配器身份识别，未知或错配抛 ArgumentException，返回 SEC10 原方法标识和实际静态委托。根建表时按 HubMethod 引用登记，按实际 target 和 Operation 取导出规则与原资源，投影 Transport=hub 的 AccessBinding。Reader 为 `(Func<string,HubCall,string?>)HubMethods.Resource`，无资源为 null。AccessManifest.Check 通过才固定实际表和准入读端，失败不替换旧表。传输运行包不引用 Security 或 Boot。

## 兼容范围与证据

`Kx.SignalR → Kx.Core`。支持标准 [Hub Protocol](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/docs/specs/HubProtocol.md) 的 JSON v1，WebSocket Text，服务端和客户端均可调用、返回单值或错误，支持服务端流、客户端上传流、通知、组播、取消和普通重连。Kx.Http 的 SSE 是独立端点。明确拒绝 MessagePack、Hub 的 SSE/Long Polling 降级、stateful reconnect、Ack/Sequence 和连接内刷新认证扩展。这些能力没有被隐式协商。独立部署可只开放 WebSockets 直连。默认也提供 [negotiate v1](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/docs/specs/TransportProtocols.md)。

2026-12-23 核对 [NuGet Client 11.0.1](https://www.nuget.org/packages/Microsoft.AspNetCore.SignalR.Client/11.0.1) 与 [npm 11.0.0](https://www.npmjs.com/package/@microsoft/signalr/v/11.0.0)。GitHub Releases 的 latest 标记指向维护版 10.0.16，本轮稳定 .NET 依据 NuGet 与 [v11.0.1 tag](https://github.com/dotnet/aspnetcore/tree/eaa350d1b3433cb72cdc1c80529274914e73374e)。[JS](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/ts/signalr/src/HubConnection.ts#L249-L259) 与 [.NET](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/csharp/Client.Core/src/HubConnection.cs#L535-L548) 在关闭 stateful reconnect 时使用握手 v1。不能只看 JsonHubProtocol.version 常量。主线 [JSON parser](https://github.com/dotnet/aspnetcore/blob/115002ae995bb61bf4e25b725a6be81e88355207/src/SignalR/common/Protocols.Json/src/Protocol/JsonHubProtocol.cs) 比稳定 tag 多重名属性检查，Kx 固定拒绝重名。参考 [DefaultHubDispatcher](https://github.com/dotnet/aspnetcore/blob/115002ae995bb61bf4e25b725a6be81e88355207/src/SignalR/server/Core/src/Internal/DefaultHubDispatcher.cs) 追踪可取消调用，不能推断所有旧客户端都会发送单次调用取消帧。

## 公开签名和边界

**Hub-Isolation · 四种责任。** SignalR 拥有握手、帧、调用号、上传、反向调用及当前会话的关闭，手写 HubHandler 只借用 IHubExchange，逐项出站只需 YieldAsync。BCL 上传流与 Hub 原生流不引入 Kx.Streaming。只把实例方法的返回序列映射为带序号的事件时，应用显式选装 Streaming 并由 HubMethods 生成一次 Guard，缺失报 KXGEN002。普通 Task 与 Task&lt;T&gt; 不生成任何流依赖。Rpc.SignalR 和 Rpc.SignalR.Streaming 只为服务接口产生映射，不接管连接、握手或 Completion。HTTP 升级在宿主处理，选择 Cloudflare.SignalR 只增加运行时套接字端口和休眠适配，服务端不包含官方客户端或部署 SDK。将会话恢复与用户目录持久化分开验收，未通过重新认证的旧连接不得重用写端。

DTO 成员检查按符号逐级遍历基类，拒绝 `System.Exception` 及其派生类型，包含自定义的 KxException 子类。仅通过本模块的静态失败投影返回允许的字段，禁止序列化异常对象。由当前声明的编译单元报 KXSIGNALR004。

命名空间 Kx.SignalR。argumentsJson 为完整 JSON 数组，itemJson/resultJson 各为单一 JSON 值，null 引用表示没有 result，字符串 `"null"` 表示 JSON null。宿主端负责 HTTP 升级与实际凭据。Kx.SignalR 不引用任何 HTTP、Cloudflare、Streaming 或 ASP.NET 包。

```csharp
public sealed record HubCall(string ConnectionId, string Target, string? InvocationId,
    string ArgumentsJson, IReadOnlyList<string> StreamIds)
{
    public Func<KxContext,KxScope>? OpenScope { get; internal init; }
}
public interface IHubOutput
{
    Task SendAsync(string record, KxContext context);
    Task CloseAsync(int code, string reason);
}
public interface IHubExchange
{
    IAsyncEnumerable<string> Upload(string streamId, KxContext context);
    Task YieldAsync(string itemJson, KxContext context);
}
public delegate Task<string?> HubHandler(HubCall call, IHubExchange exchange, KxContext context);
public delegate Task<KxContext> HubAdmission(HubCall call, string operation,
    KxContext context);
public sealed record HubMethod(string Target, string Operation, bool Streams,
    int UploadCount, HubHandler Handler);
public enum HubHeartbeatMode { Resident, Hibernating }
public interface IHubDirectory
{
    Task<bool> ReserveAsync(string connectionId, string id, KxContext context);
    Task<bool> TryClaimCompletionIdAsync(string connectionId, string id, KxContext connection);
    Task SetMembershipAsync(string connectionId, string group, bool member, KxContext context);
    Task<IReadOnlyList<string>> MembersAsync(string group, KxContext context);
    Task RemoveAsync(string connectionId, KxContext context);
}
public sealed class HubSession : IAsyncDisposable
{
    public HubSession(string connectionId, IReadOnlyList<HubMethod> methods,
        HubAdmission admit, IHubDirectory directory, IHubOutput output, IClock clock);
    public HubSession(string connectionId, IReadOnlyList<HubMethod> methods,
        HubAdmission admit, IHubDirectory directory, IHubOutput output, IClock clock,
        HubHeartbeatMode heartbeatMode, IReadOnlyList<string> outboundTargets);
    public Task ReceiveAsync(ReadOnlyMemory<byte> textUtf8, KxContext context);
    public Task ReceiveAsync(ReadOnlyMemory<byte> textUtf8, IHubOutput eventOutput, KxContext context);
    public Task ReceiveAsync(ReadOnlyMemory<byte> textUtf8, IHubOutput eventOutput,
        KxContext context, Func<KxContext,KxScope> openScope);
    public Task TickAsync(KxContext context);
    public Task TickAsync(IHubOutput eventOutput, KxContext context);
    public Task NotifyAsync(string target, string argumentsJson, KxContext context);
    public Task NotifyGroupMemberAsync(string group, string target, string argumentsJson,
        KxContext context);
    public Task<string?> InvokeClientAsync(string target, string argumentsJson, KxContext context);
    public byte[] Snapshot();
    public void Restore(ReadOnlyMemory<byte> snapshot);
    public ValueTask DisposeAsync();
}
```

六参构造等同于传入 HubHeartbeatMode.Resident 和空出站表。休眠宿主显式传 Hibernating，两种模式均可用事件出口，禁止据重载推断模式。按 Ordinal 复制 outboundTargets 为只读集合，非法枚举、重复或不符合 target 语法的名字拒绝构造（ArgumentException）。入站只查 HubMethod。主动出站的 context 由宿主提供，必须是接收方的 connection。组播由应用遍历目录，再对每个目标会话调用 NotifyGroupMemberAsync，额外保存该逻辑组名用于出队复验。

### 连接上下文与调用上下文

1. 各 ReceiveAsync 与 TickAsync 的 context 都由宿主在升级或唤醒复验后提供，记为 connection。宿主按受控连接记录绑定 connectionId、Hub 路径、SubjectId 与 TenantId，每次事件在交给会话前核对归属和有效期。主体必需，单租户部署未指定租户时 null 也参与精确比对。上下文缺少绑定或与受控记录不符时关闭 1008，零占号、零分派。connection 只供目录分区、连接级控制写入及本次调用的预算和归属校验，不能直接交给 Gate 或业务。
2. 仅对入站 Invocation、StreamInvocation 新声明的调用 ID 和上传 ID 分别调用 `directory.ReserveAsync(connectionId,id,connection)`。目录按受信记录核对主体与租户，将检查和占号放在同一原子操作。归属不匹配抛 security.forbidden 并关闭 1008。重复才返回 false。无 ID 的通知跳过调用 ID 占号，仍执行准入。受理调用后即使核验失败，已用 ID 也只在 RemoveAsync 或会话过期后释放。
3. 调用前分别构造 `new KxContext(connection.TraceId,connection.Cancellation,connection.DeadlineUnixMs)`，将这个匿名上下文交给 HubAdmission。组合根按 HubCall.ConnectionId 取得当前受控会话，按操作清单调用 [Security](security.md) 的 EnterAsync。受保护操作独立创建 CredentialBinding，RequestedTenant 使用连接的可信租户，入场结束在 finally 等待释放短租约。Gate 返回后核对停止条件、身份有效期和策略版本。按 Ordinal 比较返回的 SubjectId、TenantId 与 connection 两个字段，缺少主体、主体变化或租户变化均为 security.forbidden，即使新主体具备相同权限也拒绝。带 ID 时给该 ID 一个错误 Completion，无 ID 时仅留脱敏诊断。拒绝时不创建 scope、不调用业务、不更改目录归属。
4. 只有静态声明的公开操作可以返回匿名上下文。组合根对此向 Gate 传空凭据、空资源和空租户，业务保持匿名，不继承连接身份。受保护操作禁止降级到此路径。HubAdmission 返回的上下文保留原 TraceId、Cancellation，截止只能收紧。随后用 Link 叠加已登记的调用取消 token，复查停止后才用 lease.Context 开 scope。若准入期间已收到取消，则不进入业务。
5. 逐项写流、入组及出站消息都对目标连接重复匿名入场和归属比较。对流使用当前调用已链接的取消及已收紧的截止，主体、租户须同时匹配原调用与连接。发生漂移时不写该项，清理已有 scope，以仍有效的连接写令牌发送一次错误终态。恢复时发现身份漂移直接拒绝恢复，不等首个业务调用再检查。

目录禁止跨租户查询。组键为已验证租户、Hub 路径、逻辑组名的长度前缀组合。每次加入、组播均重新授权，幂等移除；最多 32 组/连接、256 成员/组，超限拒绝 `signalr.capacity`。枚举复制排序快照，逐连接校验仍在组且仍有权限后串行 NotifyGroupMemberAsync，单连接失败独立记录，不能据此重发整组。通知只保证宿主接受写操作。

显式 HubMethod[] 是运行时注册面。可选源生成用 `HubEndpointAttribute(string target, string operation, bool streams = false, int uploadCount = 0)` 标记静态 HubHandler 同签名方法。特性为 public sealed，只标一次，构造参数对应同名 PascalCase 只读属性。纯静态场景以角色 HubMethods、所有者 @assembly 生成 `Kx.Generated.HubMethods.Create() → HubMethod[]`。重复 target 忽略 ASCII 大小写报 KXSIGNALR001，签名、命名和上传数错误报 KXSIGNALR002。target 为 1..128 个 ASCII 字母、数字、点、下划线和连字符。执行按原名 ordinal 匹配。RPC 直接生成 HubMethod，无需再次扫描生成文件。

### H18 订单状态更新推送到本人各个终端

同一用户在浏览器和客户端同时查看订单时，应用只调用 `await users.NotifySelfAsync("orders.changed","[{\"Id\":\"7\"}]",context)`。借鉴 Spring 的定向发送。首版精确限制在已核验调用者自己的租户和主体内，不能把查询值拼成推送地址。其他用户、持久订阅及可靠投递继续使用显式业务授权和独立通道。

```csharp
public sealed record HubPeer(string ConnectionId, HubSession Session, KxContext Connection);
public interface IHubUserIndex
{
    Task<IReadOnlyList<HubPeer>> CurrentAsync(KxContext caller);
}
public sealed record HubDelivery(int Accepted, int Denied, int Unavailable);
public sealed class HubUsers
{
    public HubUsers(IHubUserIndex index, IClock clock);
    public Task<HubDelivery> NotifySelfAsync(string target, string argumentsJson, KxContext caller);
}
```

* 仅在常驻连接可主动推送时启用。宿主提供请求级 index，键为固定 Hub 路径加可信 (TenantId,SubjectId)，各部分按 Ordinal 独立比较。握手成功后登记，关闭时按连接 ID 移除，重连使用新 ID。CurrentAsync 返回本次调用借用的快照，取最多 33 条以识别超限，旧连接和新连接即使主体相同也不得互换输出。不能把事件内的短期句柄放到索引或根中。休眠入口不注册这个门面。
* 调用前要求 caller 未停止、已通过本操作授权且两项身份均非空，缺身份报 security.forbidden。target 必须满足既有语法，argumentsJson 为一组合法 Hub 参数。先在本地核对序列化后的通知帧上限、再查一次索引。超过 32 条报 signalr.capacity。按 ConnectionId 去重前先检查每个条目 ID 与 Session 内部 ID 相符、身份与 caller 相符。完全相同的条目去重，重复 ID 对应不同记录或任一错配报 security.forbidden。全部预检成功才可发送，任何预检失败整体零写。
* 按 ID 的 Ordinal 顺序串行调用每个会话的 NotifyAsync。每项用目标 connection 链接 caller 的取消与最早截止，保留接收者的凭据来源和 TraceId，finally 释放链接。NotifyAsync 使用已有出站目标清单和队列内外两次复验。成功只计 Accepted，授权失效计 Denied，目标自身已关闭、暂停或其写入失败计 Unavailable，继续核对下一连接。调用者停止优先传播，未知内部异常直接终止，已经写出的不得重发。失败不输出连接标识或原消息。离线零连接返回 (0,0,0)。Accepted 仅指写端接受，不保证用户已读。

## 连接与调用状态机

1. **升级**。先校验 Origin 与显式应用允许列表，原生非浏览器客户端允许缺省 Origin，使用独立受信任凭据。浏览器遵循[官方选项](https://learn.microsoft.com/aspnet/core/signalr/configuration)并仅在 TLS 的目标 WebSocket 路径读取 `access_token`，绝不写查询到日志。POST /hub/negotiate?negotiateVersion=1 先认证，返回 no-store 的 `{"negotiateVersion":1,"connectionId":"…","connectionToken":"…","availableTransports":[{"transport":"WebSockets","transferFormats":["Text"]}]}`。请求版本 >1 降至 1，缺省或 0 返回 200 的 error 对象。宿主用经过验证的安全随机源签发独立一次性连接句柄，30 秒有效，存储绑定到主体、租户与路径。GET /hub?id=… 原子消费句柄并复验身份，重放、超期、归属错误统一 404。无 id 的直连按新连接验权。禁用隐式从错误句柄降级直连。缺少升级头返回 426。过期需新连接。
2. **AwaitHandshake**。15 秒内仅接受 `{"protocol":"json","version":1}` 后接单字节 RS=0x1e。成功回 `{}<RS>`，错误回 `{"error":"signalr.handshake"}<RS>` 后关 1002。文本按 RS 切，残帧保留至下次输入，握手限 4096 字节、其余每记录 32768 字节，均不含 RS，单次输入最多 256 KiB，记录总数至多 64。每记录严格 UTF-8、单个对象、最大深度 32。字段可调序，拒绝重复协议字段、非法必需字段或未知 type，额外 JSON 属性跳过，headers 仅接受字符串字典且不用作身份。超限 1009，二进制 1003，协议错误 1002，非法 UTF-8 1007。
3. **Open**。一条连接最多 8 个活动调用。type=1 Invocation 要求 target 和 arguments，invocationId 可缺，缺即通知且不回 Completion。type=4 StreamInvocation 必有 ID。每个来自调用方的 ID 为非空可打印 ASCII，至多 64 字节，连同 streamIds 占本方向 ID 空间。先 ReserveAsync，重复为协议错误。入站历史允许累计 4096 个 ID，再多才主动发 Close 允许重连。反方向调用单独编号，服务器使用 s 加递增十进制计数。未注册目标、返回形态错误、参数错误、过载分别为 `signalr.unknown`、`signalr.shape`、`signalr.arguments`、`signalr.capacity`。映射为该 ID 的 type=3 错误，无 ID 仅记脱敏诊断。
4. **分派**。按上节规定占号、匿名入场、核对归属并链接调用取消。独立 scope 覆盖整个调用与流。HubSession 持有调用 lease，手写或生成 handler 开一个 scope，显式等待枚举器（含内部链接）、scope 逐一关闭，HubSession 再释放调用 lease。每步即使失败也执行下一步，原调用异常或取消优先，其余清理错进脱敏诊断，只有清理失败时不得回成功。输入接收只串行解析和登记，不能跨业务 await 持锁。将已开始的任务纳入当前 ReceiveAsync 返回任务，先解析同批后续控制记录再等待任务，后来的 ReceiveAsync 也能推进取消、上传和客户端结果。禁止 fire-and-forget。按记录顺序保留 ID，业务可以并发完成，每方向每连接仅一个实际 writer。等待发送至多 16 帧和 65536 字节，任一溢出关闭 1013。每次向受保护流写项之前，从当前 TraceId、Cancellation、DeadlineUnixMs 重建匿名上下文，经同一 HubAdmission 重新授权，比较主体和租户，拒绝身份切换，保留当前预算上限。仅传入已检查语法的 HubCall，资源标识的绑定必须与执行共用。客户端结果需要宿主支持重入事件，不具备时在调用前报 `signalr.unsupported`。
5. **流与完成**。type=2 StreamItem 每次一项，type=3 Completion 中 result 与 error 互斥，流完成二者皆无或只有 error。普通结果由 HubHandler 返回，流式 handler 只可 YieldAsync 且最终返回 null 引用。上传 streamIds 次序对应声明顺序，最多 4 条，每条至多 16 项且 65536 字节，超过任一上限才取消所属操作，报 `signalr.overflow`，不阻塞控制帧。入站 2/3 必须对应上传或服务器发出的客户端调用。客户端返回 error 只暴露 `signalr.client_error`。客户端结果等待上限 30 秒或更短父预算，超时终止该连接，防止把迟到结果归给新调用。双向表按方向和消息角色分开，服务器发出的 s 前缀与上传 ID 可能冲突，上传注册与反向选号共用下文目录中的 Completion 历史，活跃路由移除后仍不得复用。
6. **取消**。type=5 未知 ID 忽略，已知则标记 cancelling、触发一次取消、丢弃未交给宿主的待发项，等待清理。非流调用以 Handler 正常返回确认结果（含无 result 的 null 引用），不得在返回后按令牌改判。收到 type=5 且尚未提交时，协作终止须抛携带本次已取消调用令牌的 OperationCanceledException，此时才回 error=signalr.cancelled。尚未调用 handler 就被取消时由 Session 同样终止。异源令牌异常不伪装成这次取消。已提交的业务应正常返回真实结果，无法确认者沿用失败路径，不自动重发。流取消回无错误 Completion。竞争完成与取消用单个终态门，Completion 用仍有效的连接写令牌，不复用已取消的调用令牌。断开后不再写。业务 KxException 仅透传公开白名单码，其他为 signalr.internal。已交给宿主的字节无法撤回。
7. **活跃与关闭**。type=6 Ping 不进业务，常驻模式收到 Ping 不立即回复，空闲写满 15 秒由 Tick 发 Ping，收到任意合法帧刷新读时钟，读空闲达 30 秒关闭。宿主每秒 TickAsync 推进时间条件。type=7 Close 或断线进入 Closing，取消在途、等待释放，移除目录，幂等进入 Closed。协议/权限错误不允许重连，暂时性关闭发 allowReconnect=true。断线重连必须使用新 connectionId、新授权和重新加入组，不重放调用。可恢复流通过业务游标重开。

## Cloudflare Hibernation

`Kx.Cloudflare.SignalR` 引用 Core、SignalR、Cloudflare.Runtime。静态 `CfHubBridge.Attach(ICfSocket socket) → IHubOutput`，`Save(ICfSocket socket, HubSession session) → void`，`Restore(ICfSocket socket, HubSession session) → void`。通过 ICfSocket.SendTextAsync/CloseAsync/SaveAttachment/LoadAttachment 转接，不跨事件复用 Worker 请求对象。组合根的会话目录须支持原子预留、持久组映射和会话到期清扫，按房间或租户路由同一 DO，不在 SignalR 引入数据库依赖。

* 使用 DO.acceptWebSocket 与 getWebSockets。SharpFlare [v0.2.1](https://github.com/sebastienros/SharpFlare/releases/tag/v0.2.1) 后的 [主线 State](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Bindings/CfDurableObject.cs) 和 [CfWebSocket](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/CfWebSocket.cs) 可见接受、枚举和发送，后者没有公开 attachment 方法。由宿主桥补齐并在真实 Worker 验证。失败禁用休眠，不能拿普通 Accept 替代。
* 仅在 Open、无残帧、无在途调用、无等待写入时 Snapshot。忙则 `signalr.busy`，不得挂起正在运行的调用。进入忙态前先使旧快照失效。快照为 UTF-8 JSON，字段 v=2、connectionId、protocol=1、nextServerId、reservedCount、expiresUnixMs、lastWriteUnixMs。成功握手首次写入，之后每次宿主 SendAsync 确认返回才以当前 IClock 毫秒值更新 lastWriteUnixMs，入队不能更新时间。上限 1024 字节，不保存 token、授权结论、Scope、任务、真实用户内容。expiresUnixMs 固定连接创建后 1 小时，身份过期或撤销更早生效。Load 后核对版本、连接、存活目录与有效期，重新取受控会话；恢复失败关闭要求新握手，不执行之前的副作用。新匿名上下文和逐次授权是恢复必经路径。
* 休眠仅在空闲 Open 暂停 Tick，不保持定时器。使用独立 DO，客户端 Ping 到达后由已握手会话应答一次 type=6。此举会唤醒 DO。未在握手前启用 [DO 全局 auto-response](https://developers.cloudflare.com/durable-objects/api/state/#setwebsocketautoresponse)，避免把无效首帧当合法 Ping。自动响应仅作独立计费对照探针，不默认启用。客户端持续单向发送而无 Ping 时，收到合法非 Ping 记录且自上次确认写满 15000 ms 即补一条 Ping，同一次检查不重复排入补发帧。客户端 Ping 回复与此补发分支互斥。空闲时依赖客户端超时与下次事件清扫，不保证服务端精确 30 秒清理。
* [休眠附件](https://developers.cloudflare.com/durable-objects/best-practices/websockets/#extended-methods) 只随健康连接存续。[关闭约定](https://developers.cloudflare.com/workers/runtime-apis/websockets/#close-behavior) 要求休眠 socket 在收到对端 Close 时完成应答；1006 不回送。合法关闭原因至多 123 UTF-8 字节。宿主 send 返回不证明对端收到，无法对 WebSocket 流提供持久交付。

## JSON 与 Hub 的双重约束

协议解码器只识别控制字段。按 UTF-8 原字节分 RS，统计的是未转义前在线路上实际出现的字节。完整记录再用严格读取器校验，单个有效 JSON 对象，不接受 BOM、尾随第二个对象、注释、重复控制键或大小写替代。必须按解码后的字段名判断重复。字符串中的 `\u001E` 是六个 ASCII 字节，不是 RS。解析时保存 arguments、item、result 的原始字节范围，完成结构和 ID 检查后再交给对应 handler 绑定。不得把 `string ArgumentsJson` 整体作为 JSON 字符串写入。仅在跨 await 保存输入时复制有效范围，不保留对宿主缓冲的引用。来自独立 Serialization 的适配只处理 payload，不参与握手、Hub 头、ID 或 WebSocket 帧解析。

| 类型 | 入站严格要求 | 出站协议结果 |
| --- | --- | --- |
| 1、4 | target 是非空字符串，arguments 是数组，streamIds 缺省或一组互异字符串。4 必须有 ID。1 不带 ID 才是通知 | 无 ID 的失败不回 Completion。已识别的调用参数个数或 DTO 错误只影响当前调用；缺少 arguments 之类的帧错关闭 |
| 2 | 必须有 ID 和 item，显式 null 交给目标可空性判断。严格检查上传所属调用是否仍活跃 | 每个结果一个独立 StreamItem，禁止以 result 数组替代多项 |
| 3 | ID 必需，error 必须是非空字符串。以字段存在位区分 null 和缺失。result 与 error 不得同时出现，即使 result 为 null | Void 或正常流终止均无 result；已发流项后再收带 result 的 Completion 是协议错 |
| 5、6、7 | 5 必须有 ID，6 只有 type，7 的 error 为可选字符串、allowReconnect 为可选 bool | 协议错误不会触发自动重试。保留的其他消息类型不在本次兼容范围 |

已知字段出现在不适用的帧时拒绝；扩展属性在通过结构与重名检查后忽略。Hub 顶层结构错误为 1002，DTO 字段在语法有效但类型错误、越界或重复时由绑定层给出对应错误 Completion。通知不发错误响应。外发统一先校验完整记录，再一次性追加 RS。超限时若尚能安全发送小帧，给当前 ID 回 error=signalr.capacity，不能再发送超大原值，控制帧也不可发送时关闭 1009。发送成功是宿主接受写入的观察值，不能计作消费确认。

**休眠期间的事件归属。** 连接 ID、方法表和快照可复用。ICfSocket 仅在当前宿主事件的借用期可用，IHubOutput 为按事件绑定的转发器。入站解析和取消表绑定会话，待处理调用各自拥有原事件的写出能力。其他事件可触发取消标记，不得替另一事件使用旧句柄写入。所有在途处理完成后才允许保存新快照。旧快照失效使用零长度附件，Restore 遇到零长度必须拒绝。缺少事件内重入或句柄重取能力时，受影响的实时能力在该宿主关闭。

## 客户端、目录和宿主接线

* 协商入口归应用宿主，在创建 HubSession 前完成。只对 /hub/negotiate 读取 negotiateVersion，只对 /hub 升级读取 id 和适用的 access_token。重复或空的保留参数拒绝 400，未知附加参数不得影响认证。禁用 stateful reconnect 且不返回 useStatefulReconnect。句柄的过期判断用 now >= issued + 30000，校验和消费一个原子操作。仅在成功升级后创建会话。直连模式 SDK 可能不报告 connectionId，以服务端目录证明重连换号。
* 入站按调用 ID、streamIds 数组顺序登记。先判整组能否容纳，累计 4096 个可用，再多一个请求发 type=7、allowReconnect=true 并关闭，不分派新调用。目录拒绝重复时关闭 1002，部分成功的保留随整个连接清理。登记后 DTO 或业务失败不返还 ID。响应、取消与流项只查现有路由，不再 ReserveAsync。
* 另设连接级 Completion 历史。每个上传 ID 在 ReserveAsync 成功后、发布路由前再调用 TryClaimCompletionIdAsync。目录对同一连接原子核对归属并插入，归属错关闭 1008，返回 false 表示已经使用，上传碰撞关闭 1002，尚未分派。普通入站调用 ID 无需第二步。反向调用从 s1 开始，在短同步段取出候选并递增，锁外只做 TryClaimCompletionIdAsync，false 则试下一号，nextServerId 保存下个候选数字。试号与反向号都不增加入站 reservedCount。只有成功占号后才可发布路由，失败、结束或休眠不删除历史，两份历史都随 RemoveAsync 或连接到期清除。目录可用连续前缀压缩反向历史，不能遗忘已占号的候选。选号、准入和等待反向结果期间均算忙。
* 上传操作提前结束时，未结束的上传 ID 留作只丢弃的路由，直到其 Completion 或断线。只丢弃所属流迟到的 type=2，不能影响其他调用。重复终态和无路由的 2/3 关闭 1002。待丢弃路由也算忙，30 秒仍未收尾则关闭并允许重连。
* NotifyAsync、NotifyGroupMemberAsync 和 InvokeClientAsync 在选号、准入、登记之前先查 outboundTargets。未列名即抛 KxException（security.forbidden），不能借用同名入站方法。命中后 operation 固定为 target，反向调用先占号，再构造 HubCall（InvocationId 取本次选号，通知为 null，StreamIds 为空），由 HubAdmission 核验对应操作和实际接收人，核验失败不登记等待者、不入队。结果等待表必须先登记再发送，写失败清除等待者。出站通知使用无 ID 的 type=1，反向调用使用带 ID 的 type=1。关闭时令所有等待者失败，禁止将断开解释为空结果。
* 入站错误可公开的业务码只限 security.unauthenticated、security.forbidden、security.unavailable、validation.invalid、validation.unavailable、rpc.payload、streaming.cursor、streaming.expired、streaming.unsupported、core.deadline_exceeded。内部异常统一 signalr.internal，不反射客户端传来的错误文字。
* 通知、反向请求和 StreamItem 在入队前及出队占有唯一写权后分别重验。队列项持有不可变 HubCall、operation、原出口、所属调用、已核对身份与最早截止，组播项还带组名。每次用当前取消和累计截止构造匿名上下文重新准入，等待短租约释放，核对原主体、租户（显式公开流始终匿名）。组播使用目标 connection 调 MembersAsync 复查本连接仍在同租户同组。收紧截止并保留至后续项，复查停止和调用终态门才调用 SendAsync。此间不得占用输入登记锁。准入失败沿用原错误，成员消失或主体漂移为 security.forbidden。拒绝时不发送该项，只令其等待任务失败，反向请求移除等待者。写泵释放写权继续处理队列，禁止在泵内等待本队列上的终态写。流的 YieldAsync 失败由原调用清理后竞争一次错误 Completion。控制帧和终态由有效连接出口发送，不递归触发业务准入。
* 常驻模式默认使用构造器输出。对短借用期的 socket，宿主传入不保存句柄的默认转发器，接收时调用 ReceiveAsync 三参数重载，需要请求门面时改用四参数重载，计时回调调用 TickAsync 双参数重载，分别传入本事件 CfHubBridge.Attach(socket) 的结果。事件出口只随本工作项入队。调用的 StreamItem、Completion 捕获原始调用事件的出口，即使取消信号来自后续事件。握手、独立 Ping 回复、超时 Close 与本事件协议错误由触发事件的出口发送。连接共用一条 FIFO 队列和同一发送额度，写泵从每个工作项读取对应的出口，绝不替换会话全局出口。事件返回前等待所属写入结算，其他事件可继续解析控制输入。某出口失效时终止本连接并唤醒所有排队等待者，禁止改投另一个事件的出口。默认出口仅能通过宿主按当前事件重新取得有效写能力，做不到则拒绝主动通知、反向调用和无事件出口的定时写，禁止回用首事件句柄。保存快照前必须无任何引用事件出口的工作项。
* 恢复只对新建、尚无输入的会话执行一次。宿主先异步查目录、核验连接及凭据，再同步 Restore 校验严格快照形状、connectionId、protocol、v、reservedCount 范围 0..4096、nextServerId 正整数和原始截止时间。仅接受 v2，lastWriteUnixMs 必须是从连接创建到当前时刻的整数毫秒，原值恢复，不以唤醒时间重置。v1、缺字段、任一目录历史丢失均拒绝恢复。失败关闭，不能改走普通新握手。恢复成功转 Open，不回第二次握手；首个输入前清空旧附件。预留历史以目录为准，快照只延续容量计数。目录缺失或计数矛盾时关闭。每次从休眠重建均沿用最初到期点，禁止每次续一小时。
