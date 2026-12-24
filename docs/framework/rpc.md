# Kx.Rpc · 一个服务接口，两个标准入口

`Kx.Rpc → Kx.Core` 只含服务标记、描述符和静态编解码端口。普通调用分别选 `Kx.Rpc.Http → Core, Rpc, Http` 和 `Kx.Rpc.SignalR → Core, Rpc, SignalR`。流式桥单独安装。均指同名前缀 Kx 的包。服务接口程序集可独立发布，仅声明流方法才需引用 Streaming。生成按消费端显式选择。传输桥拥有 HTTP 或 Hub 的状态机，服务端不接受客户端序列化过来的 KxContext。

## 订单客户端与服务端 · R-Orders

Shop 把接口和 [OrderDraft](serialization.md) 放进契约项目。以下例子为服务开两种入口。HTTP 和 Hub 消费项目各自只写需要的 assembly 标记。仅需 HTTP 调用时不必开发 Hub 或维护请求构造器。示例省略 using，契约命名空间为 Shop。

```csharp
[RpcService("orders",1), AccessSurface]
public interface IOrderService
{
    [RpcOperation("find","GET",ResourceMember="Id")]
    [RequireAccess("orders.v1.find","orders.read",ResourceRequired=true)]
    Task<OrderDraft> FindAsync(OrderKey key, KxContext context);

    [RpcOperation("submit","POST")]
    [RequireAccess("orders.v1.submit","orders.write")]
    Task SubmitAsync(OrderDraft input, KxContext context);
}
public sealed record OrderKey(long Id);
```

```csharp
[assembly: RpcGenerate(typeof(Shop.IOrderService), RpcBinding.Http)]
```

```csharp
IOrderService orders = new Shop.KxGenerated.IOrderServiceHttpClient(channel);
var order = await orders.FindAsync(new OrderKey(7), context);
await orders.SubmitAsync(order, context);
```

生成客户端可在 App 的 `[KxProvide("ordersClient",KxLife.Scoped)]` 静态工厂中返回 IOrderService，通过构造器注入。声明库按 SEC10 生成公开 IOrderServiceAccessRules.Export()，内部验证器用声明库公开 IValidator 门面在消费根按 Operation 绑定。服务端在独立的 App 上声明 `[KxBind("orderService",typeof(IOrderService),typeof(OrderService),KxLife.Scoped)]` 和 `[KxExport("OrderService",typeof(IOrderService))]`。HTTP 调 `App.CreateIOrderServiceHttpServer(host,App.OrderServiceSlot).Routes()`，Hub 调 `App.CreateIOrderServiceSignalRServer(host,App.OrderServiceSlot).Methods()`。两个入口分别选择 RpcGenerate。

选择 Boot 且服务接口已绑定并导出时，根 Core/Composition 为选中的非 ClientOnly 绑定发 `internal static Shop.KxGenerated.IOrderServiceHttpServer CreateIOrderServiceHttpServer(KxApplicationHost host,KxSlot<IOrderService> slot)`，Hub 替换 HttpServer 为 SignalRServer。按实际接口名与命名空间展开，冲突报 KXGEN003。根 Requires 相应 server 及所用本编译授权和验证单元。web 切片从接口槽、准入、请求输入、按 Operation 的校验链展开。两工厂直接传 host.Root、slot、host.Clock 和根生成的带 scope 回调 App.ValidateRpc。回调按 [VAL09](validation.md) 的 Operation、业务形参序号 0 和 DTO 生成显式类型分支，无规则也校验类型后跳过，未知或错型抛 InvalidOperationException。每次只取当前 scope 的一条链，失败投影 RpcValidationException。禁止 Aop 重复验证。缺外部验证器报 KXDI001。手装保留显式 validate。仅默认本地对象验证器全部可见且无请求依赖时另发三参构造，直接调用本地验证器。ValidateCall 或需请求级检查只发带 scope 构造。两端在准入后通过 [HttpCall.OpenScope](http.md) 或 [HubCall.OpenScope](signalr.md) 取本次 scope 工厂，未提供时使用 root.OpenScope。取消、失败、关流均先等待资源释放。

### 仅代理既有 REST 服务

为避免外部系统迁就 RPC 路径，在 RpcGenerateAttribute 增加 `bool ClientOnly { get; init; }`，默认 false，在 RpcOperationAttribute 增加可空 `string? HttpPath { get; init; }`，默认 null。显式选择 `[assembly: RpcGenerate(typeof(IShopApi), RpcBinding.Http, ClientOnly=true)]` 只发 HTTP 绑定所需的 Contract、Codec、HttpClient，不生成服务入口或隐式访问规则。可直接调用上面既有 RPC 接口，或为 [OrdersController](http.md) 写下列仅客户端接口。

```csharp
[RpcService("shop",1)]
public interface IShopApi
{
    [RpcOperation("find","GET",HttpPath="/orders/{id}")]
    Task<OrderDraft> FindAsync(Search input, KxContext context);

    [RpcOperation("submit","POST",HttpPath="/orders")]
    Task SubmitAsync(OrderDraft input, KxContext context);
}
public sealed record Search(
    [property: JsonPropertyName("id")] long Id,
    [property: JsonPropertyName("term")] string Term);
```

* HttpPath 只允许 HTTP ClientOnly，不能同时生成对侧绑定。GET 按 [HTTP 模板](http.md) 精确消耗同名线字段，剩余字段形成有序查询，空集无问号。路径先按单段规则拒绝空、点段、斜杠、反斜杠及控制符，再做一次百分号编码。POST 只允许字面路径和单一 JSON 正文。禁止整 URL、查询片段、重复或缺失占位符，定位 HttpPath 报 KXRPC007。ClientOnly 只能用于 HTTP，指定到 SignalR 报 KXRPC007。普通双向绑定的固定路径和 GET 必需标量约定不变。代理不注册路由，不接受 HTTP 201 等契约外成功状态。不符合该子集的第三方 API 使用应用专用 channel 和显式适配。
* 组合根在启动时选定具名 channel，固定可信基址，调用时从当前宿主取凭据。默认禁跨源跳转、隐式重发和把上次请求的认证头存入共享 client。拦截用已有 IRpcHttpChannel 装饰，外层计时、内层传输，Clock 透传，调用一次。以原始失败优先，先检查本地取消，再按下文的 status、媒体、正文规则判定。Unary 成功但空正文或 null 均为 rpc.payload。流在首次 Move 才发起，取消从上下文传到读取和网络请求。
* 编译期由同一个方法值模型生成目标、调用、文档。消费工具显式调用 `IOrderServiceContract.OpenApiJson()` 和 `IOrderServiceContract.TypeScript()`。ClientOnly 按实际模板导出 path、query 与 body，标明客户端契约，禁止并入已发布的服务器路径表。导出按 operation 再按字段 Ordinal 排序，采用共享 DTO schema。兼容检查把删除操作、移动参数位置、改变状态、线名、可空性、额外必填项和数值表示列为破坏性差异，禁止原版本覆盖发布。迁移时两个具名 channel 显式路由 v1、v2，回退不重放未知结果写入。

## 公开契约与输入语法

```csharp
// Kx.Rpc
public enum RpcBinding { Http, SignalR }
public enum RpcShape { Void, Unary, Stream }
public sealed record RpcMethod(string Operation, string Verb, string Path,
    string Target, RpcShape Shape)
{
    public string? ResourceMember { get; init; }
}
public sealed class RpcServiceAttribute : Attribute
{
    public RpcServiceAttribute(string name, int major);
}
public sealed class RpcOperationAttribute : Attribute
{
    public RpcOperationAttribute(string name, string verb);
    public string? ResourceMember { get; init; }
    public string? HttpPath { get; init; }
}
public sealed class RpcGenerateAttribute : Attribute
{
    public RpcGenerateAttribute(Type contract, RpcBinding binding);
    public bool ClientOnly { get; init; }
}
public interface IRpcJson<T>
{
    T Read(string json);
    string Write(T value);
}
```

前两项标记分别位于接口与方法。RpcGenerate 位于消费程序集，允许重复但每对 (contract,binding) 只能出现一次。构造参数对应同名 PascalCase 只读属性，Type 参数只供编译期读取。所有声明都来自本次用户源码或明确引用的程序集元数据。形状如下。

```csharp
[RpcService("catalog", 1)]
public interface ICatalog
{
    [RpcOperation("find", "GET", ResourceMember="Id")]
    Task<Item> FindAsync(Find request, KxContext context);

    [RpcOperation("submit", "POST")]
    Task SubmitAsync(Change request, KxContext context);

    [RpcOperation("watch", "POST")]
    IAsyncEnumerable<StreamEvent<Change>> WatchAsync(Watch request, KxContext context);
}
```

此例对应 `catalog.v1.find`、`GET /rpc/v1/catalog/find` 和同名 Hub target。安全清单必须另由应用声明 PublicAccess 或 RequireAccess，或显式手写等价清单。服务和操作名匹配 `[a-z][a-z0-9_]{0,47}`，major 为 1..65535。operation 与 Hub target 固定为 `{service}.v{major}.{name}`，path 固定为 `/rpc/v{major}/{service}/{name}`。同服务多版本以不同 CLR 接口名声明。

| 限制 | 编译诊断 |
| --- | --- |
| 顶层公开、非泛型、无继承的接口。只允许公开抽象实例方法，不允许默认实现、重载、泛型、ref、out、可选参数、可变参数或属性 | KXRPC001 |
| 恰好一个非空 request DTO 与末尾 KxContext，返回 Task、Task&lt;T&gt; 或 IAsyncEnumerable&lt;StreamEvent&lt;T&gt;&gt;，不接受内嵌流或通用 object | KXRPC002 |
| 非法名称、动词、版本，或忽略大小写后重复操作、端点、目标及生成请求 | KXRPC003 |
| DTO 图非法、递归、字段重名、GET 复合字段或非 GET/POST 输入 | KXRPC004 |
| 缺少目标桥、流程序集、请求的契约不可见或遗漏操作标记 | KXRPC005 |
| Validation 的 FieldName 与 JsonPropertyName 或缺省线名不一致，或调用入口所需资源绑定与实际 DTO 名称不符 | KXRPC006 |
| ClientOnly 选择或 HttpPath 语法、位置、绑定不合法 | KXRPC007 |

### R-Isolation · 按选中接口的返回形状装配

按每个 RpcGenerate 的接口和绑定生成。先完成接口与 DTO 检查，再对该接口全部 operation 求形状并集，不检查其他接口、项目里的任意 IAsyncEnumerable 或程序集加载顺序。RpcShape.Stream 枚举值本身不引入流依赖。没有自动探测或降级。

| 返回形状 | 安装包与公开输入 | 成功产物 |
| --- | --- | --- |
| 仅 Task、Task&lt;T&gt;，HTTP | Rpc.Http，IRpcHttpChannel | 普通路由与客户端，ClientOnly 省略路由 |
| 仅 Task、Task&lt;T&gt;，Hub | Rpc.SignalR，IRpcHubUnaryChannel | Invocation 与 Completion，调用方无 StreamAsync 实现义务 |
| 含 Stream，HTTP | Rpc.Http.Sse，直接依赖 Core、Rpc、Http、Rpc.Http、Http.Sse、Streaming | 同一个 HTTP 客户端与路由表内增加 POST 和 SSE 映射 |
| 含 Stream，Hub | Rpc.SignalR.Streaming，直接依赖 Core、Rpc、SignalR、Rpc.SignalR、Streaming | 同一个 Hub 客户端和方法表内增加 StreamInvocation 与 StreamItem |

两列流包各自包含该传输的普通调用能力。对同一接口只为明确请求的绑定出代码。业务需要独立发布查询与订阅时，把两者声明为不同的服务接口并分别选择绑定。既有混合接口保持所有方法和路径。给同一 major 直接改变方法返回形状仍属破坏性变更。缺目标包或下列桥签名报 KXRPC005，定位请求该绑定的 RpcGenerate，不要求未选择的另一传输。遵守 [Generators](generators.md) 的单元规则，同编译同接口只有一个 UnitKey，任一请求失败则停发该接口全部角色，不能生成半份契约。其他独立接口的生成结果不变。手写路径可直接调用桥。

下列 public static 方法归相应扩展包。命名空间与包名一致。T 为事件 Value，codec 使用 Rpc 已有闭合 IRpcJson，生成器仅选择调用位置。客户端参数 bodyJson 为 POST DTO，argumentsJson 为单元素数组。每个 WriteAsync 接收尚未 Guard 的源。

```csharp
// Kx.Rpc.Http.Sse
public static class RpcSse {
    public static IAsyncEnumerable<StreamEvent<T>> Read<T>(IRpcHttpChannel channel,
        string target, string bodyJson, IRpcJson<T> codec, KxContext context);
    public static Task WriteAsync<T>(IAsyncEnumerable<StreamEvent<T>> source,
        IRpcJson<T> codec, IHttpOutput output, IClock clock, KxContext context,
        Func<ValueTask> beforeEnd);
}
// Kx.Rpc.SignalR.Streaming
public static class RpcHubStreams {
    public static IAsyncEnumerable<StreamEvent<T>> Read<T>(IRpcHubChannel channel,
        string target, string argumentsJson, IRpcJson<T> codec, KxContext context);
    public static Task WriteAsync<T>(IAsyncEnumerable<StreamEvent<T>> source,
        IRpcJson<T> codec, IHubExchange exchange, IClock clock, KxContext context);
}
```

RpcSse.Read 和 RpcHubStreams.Read 按下文的状态与错误契约分别实现一次惰性订阅。HTTP 写委托 SseWriter 的六参重载。Hub 写包装一次 Guard，每项编码后等待 YieldAsync，只负责项及其枚举器。完成帧仍由 HubSession 在调用方关闭 scope 后写出。扩展包不自行开域或重试，取消、断线、游标与清理责任沿用下文。无流方法时不生成对这些类型的任何引用。即使应用因其他入口装有流包，也不改变单次调用的代码或 schema。

## 生成输出和数据

1. Rpc 特性按完整接口元数据名和绑定类型分别增量处理。按 [Generators](generators.md) 角色 Contract、Codec、HttpClient、HttpServer、SignalRClient、SignalRServer 划分文件，每个角色的所有者均为接口完整元数据名，Codec 文件内类名以接口名作前缀。每个接口生成一份共用、按 operation ordinal 排列的只读 `RpcMethod` 清单及每个 DTO 的封闭 `IRpcJson<T>`。默认按绑定生成 `<Interface>HttpClient`、`<Interface>HttpServer`、`<Interface>SignalRClient`、`<Interface>SignalRServer`，位于接口命名空间下 `.KxGenerated`，类型均 internal sealed，方法 public。两绑定同时启用不能重复发射共用代码。生成和编译诊断不得读取其他生成器的输出。手写调用者可直接构造 RpcMethod、实现 IRpcJson、装配 HttpRoute 或 HubMethod。
2. DTO 使用公开 sealed record class，单个公开构造器与同名可读 init 属性一一对应。闭合支持 string、bool、int、long、decimal、double、对应可空类型、嵌套 DTO、一维数组，不允许 object、反射多态或用户转换器。顶层 T 可为上述非空标量、数组或 DTO。字段名默认保持原名，显式重命名只接受 JsonPropertyName，配合 Validation 时须有相同 FieldName。名称为 1..48 个有效 UTF-16 单元，无控制字符。不依赖受运行时选项影响的命名规则。
3. 直接生成 Utf8JsonReader 属性分支、构造器调用和 Utf8JsonWriter 代码，不反射，不依赖另一轮 JsonSerializable 扫描。每个属性单次取值，按线名 ordinal 输出。跨语言使用十进制字符串表示 Int64 与 decimal，long 最短有符号十进制，decimal 非指数、无多余尾零、小数点固定为点，零统一为 "0"。读取必须能无损转回并按同规则重写得到原串。int 用 JSON 整数，double 仅接受有限数。保持 null 与缺失语义，所有声明属性必须出现，可空属性允许显式 null。缺字段、重名、尾随字符、非法 UTF-8、孤立代理项、注释、溢出、非法标量形状一律拒绝 `rpc.payload`，未知附加字段在校验深度与重名后跳过，除非 GET 查询。默认最大深度 16、数组 1024、字符串 65536 UTF-16 单元，字节总量受更小的传输上限约束。整数测试比较精确文本与类型，不经 double。
4. 生成服务器构造参数为 `KxRoot root, KxSlot<TService> slot, IClock clock, Func<string,object,KxContext,Task> validate`。此重载限无请求依赖。HTTP 与 Hub 另发末参为 `Func<string,object,KxScope,KxContext,Task> validate` 的重载，按 [VAL09](validation.md) 有请求级检查或 ValidateCall 时只发此构造器。绑定后传固定 operation、DTO 引用、当前 scope 与 scope.Context，组合根按 operation 静态转型、从该 scope 取得链，禁止动态解析类型。无校验操作也须有显式空分支，未知操作拒绝。失败抛 validation.invalid 或 validation.unavailable，结构化错误通过调用级输出适配器提供，禁止静态共享。HTTP server 暴露 `HttpRoute[] Routes()`，SignalR server 暴露 `HubMethod[] Methods()`。传输入口先授权，生成层开 scope、绑定和验证、调用 scope.Get(slot)。验证时未触发服务构造。对流保持 scope 到最后一次 DisposeAsync。Aop 已有同名入口绑定时只执行一次。HTTP 通过 RpcSse 把原始序列和关闭 scope 的回调交给 SseWriter。Hub 由生成 handler 调用 RpcHubStreams.WriteAsync，后者枚举一次 Guard 并逐项 await YieldAsync，清理成功后才正常返回给 HubSession。显式保存首个调用、写入或取消错误，依次等待枚举器（含内部链接）、scope 关闭，再由入口释放调用 lease。每步均须尝试，有主错时清理错误单独诊断；仅清理失败时不得报告成功，已提交的输出遵守传输边界。
5. 服务器资源权限若依赖 DTO 字段，先检查大小和语法，用同一生成读取器提取规范 ID。HttpAdmission 在请求内接收可重读的有界字节副本，HubAdmission 接收 HubCall；最终方法复核资源和执行 DTO 一致性。跨租户入口禁止使用客户端提供的上下文或 TraceId 代替身份校验。重启订阅建立新入口，取消订阅不取消持久任务。

## 客户端与桥接

DTO 成员检查按符号逐级遍历基类，拒绝 `System.Exception` 及其派生类型，包含自定义的 KxException 子类。仅通过本模块的静态失败投影返回允许的字段，禁止序列化异常对象。由当前声明的编译单元报 KXRPC004。

两个 client 均实现原接口，构造参数分别为下表的唯一 channel。每个命名空间下接口均 public。channel 在应用边缘实现，HTTP 采用目标宿主 fetch 或托管 HttpClient，Hub 采用官方 HubConnection。生成客户端只依赖以下端口，协议中不增加通用信封。channel 显式暴露 `IClock Clock { get; }`，用于请求停止检查以及客户端 StreamPump.Guard。

| 命名空间与类型 | 公开成员 |
| --- | --- |
| Kx.Rpc.Http.IRpcHttpChannel | `Task<RpcResponse> SendAsync(string verb, string target, string? bodyJson, string accept, KxContext context)` |
| Kx.Rpc.Http.RpcResponse | `sealed record RpcResponse(int Status, string? ContentType, IHttpBody Body)` |
| Kx.Rpc.SignalR.IRpcHubUnaryChannel | `Task<string?> InvokeAsync(string target, string argumentsJson, KxContext context)` |
| Kx.Rpc.SignalR.IRpcHubChannel | 继承 IRpcHubUnaryChannel 并增加 `IAsyncEnumerable<string> StreamAsync(string target, string argumentsJson, KxContext context)`。沿用 BCL 形状。采用显式接口实现时，把 Clock 和 InvokeAsync 的限定类型改为 IRpcHubUnaryChannel，StreamAsync 仍在 IRpcHubChannel |

* GET 仅允许 Unary，request 必须是非空、扁平、不可空标量属性 DTO，无请求体。字段按线名 ordinal，键值均以 UTF-8 对 RFC3986 非 unreserved 字节做大写百分号编码。bool 为 true/false，double 为 invariant round-trip，string 保持原值。拒绝额外字段、重复键、缺失键与非法标量，禁止隐含 query/body 合并。POST 使用单一 JSON 对象，Content-Type application/json，禁止携带查询参数。无自动重试。响应为 Unary 200 JSON、Void 204、Stream 200 text/event-stream，Stream 只用 POST 加 fetch reader，浏览器原生 EventSource 仅用于普通 HTTP GET 流。SSE 映射见 [HTTP](http.md)。此版 RPC 恢复位置由请求 DTO 显式提供，不另接受 Last-Event-ID，避免双重位置。
* Hub 调用使用标准 Invocation 或 StreamInvocation，arguments 为仅含一个 DTO 的数组，context 不计入参数。Completion 缺 result 表示 Void，有结果必须符合声明。流式走 StreamItem，item 形如 `{"sequence":"1","kind":"item","value":{},"cursor":null}`，Cursor 为 null 时也保留键。对应 SSE 的 sequence、event、value、id。跨两种映射共用 StreamPump.Guard，同一侧仅包一次。Kx.SignalR 的独立上传流和反向调用不伪装成 HTTP 操作。
* 客户端先验证 HTTP 状态与媒体类型。错误响应读取有界 problem code，白名单之外按 `rpc.remote` 处理；缺方法 HTTP 404 http.not_found/Hub signalr.unknown 统一为 `rpc.unknown`。绑定错误 HTTP 400（code=rpc.payload）或 Hub error=rpc.payload；验证失败 HTTP 400 或 Hub error=validation.invalid。授权与可用性遵循 [Security](security.md)。服务端响应已提交的中断归 `rpc.interrupted`，不得误报普通成功。HTTP 正文由客户端 finally 释放，流体所有权转给 SseReader；提前停止必须取消底层请求或 Hub 订阅。取消与截止沿用 Core，未知结果禁止自动重试。
* 生成的静态 `<Interface>Contract` 除 `IReadOnlyList<RpcMethod> Methods` 还提供 `string OpenApiJson()` 和 `string TypeScript()`，只在消费程序集显式请求 HTTP 绑定时发射后两项。OpenAPI 3.1.0 固定 operationId、参数、body、媒体类型、上述响应与 JSON Schema，Int64/decimal 使用 string，流使用 text/event-stream 并提供事件值 schema 扩展 x-kx-event。TS 生成 DTO 类型与 fetch 方法签名，Hub 客户端使用官方 SDK。生成器只添加 C# 源，文档消费程序调用这两个方法导出 UTF-8 LF 文件，不在编译期间写任意文件。
* 更名、改类型、增加必需字段、改变权限与动词、修改返回形状均需提升 major。新旧客户端在迁移期分别引用旧路径与旧 Hub target，双方都通过后才停旧入口。不修改 Core 来承载协议细节。

**HTTP 错误读取的桥签名。** 仅在 Kx.Rpc.Http 公开下列类型，Errors 列表无项时返回空集合。签名按闭合参数、返回类型与可见性校验，缺失时 KXRPC005。

```csharp
public sealed record RpcProblem(string Code, IReadOnlyList<RpcValidationIssue> Errors);
public static class RpcHttpProblem
{
    public static Task<RpcProblem> ReadAsync(RpcResponse response, IClock clock,
        KxContext context);
}
```

解析器只借 Body，按 16384 字节硬限读取一次，恰满须探测 EOF。每次读取前后检查停止，取消和截止原样传播。只认 application/problem+json（可附 UTF-8 charset），外层必需字段为数值整数 status 和字符串 code，按本页失败配对归一化（404 特例转 rpc.unknown）。非法响应统一返回 rpc.remote 与空表。errors 仅允许 400 validation.invalid，桥校验下述条目语法并交出独立只读副本。生成的 HttpClient 按 DTO 形状区分非法索引或越过标量（rpc.remote）与合法未知成员（保留原码、不通知），两个客户端重载共用一次解析。只有生成客户端 finally 释放响应体。

### R-Product 在订单表单中定位远程字段错误

浏览器保存失败时需要精确标记 Note 输入框，不能依赖远端异常文字。保留所有服务接口和双参数调用。对 HTTP 的非流式方法，生成的具体 HttpClient 另发同名三参重载。前两个参数、返回值与原方法相同，末参为必需的 `Action<IReadOnlyList<RpcValidationIssue>> onInvalid`。示例为 `await client.SubmitAsync(order,context,issues => form.Show(issues))`。这里的 client 是 IOrderServiceHttpClient 的实例。原接口方法与重载共用一次请求实现，不改 Operation、OpenAPI 或 SignalR 方法表。明确传 null 在派发前抛 ArgumentNullException。回调只保存在本次调用中，禁止在共享 channel 或客户端实例中写入最后一次错误。

1. HTTP 失败只读一次受限 problem，按原有 status/code 白名单分类。只有 400、application/problem+json、status=400、code=validation.invalid 且 errors 合法非空才通知。外层必需字段缺失或错配、超限、非法 JSON 或任意对象解码后重名一律 rpc.remote，不通知。缺 errors 合法，此时仍报 validation.invalid。未知合法顶层扩展完整消费并丢弃，禁止转交 title、detail、原值或 traceId。
2. errors 若存在必须是 1..32 个仅含字符串 path 和 code 的对象，按下列规则逐一复核。RpcValidationException 构造和远端解析均要求 code 全串 ASCII `[a-z][a-z0-9_]{0,47}`，换行也不允许。Path 为不超过 2048 个 UTF-16 单元的 RFC 6901 字符串，空根或以 / 开头，~ 只许 ~0、~1，拒绝控制字符和孤立代理项。构造非法抛 ArgumentException，远端非法 rpc.remote、零通知，Rpc 不依赖 Validation。生成器以请求 DTO 的最终线名检查路径。根允许空，数组索引只收 0 或无前导零的十进制数 1..1023，禁止越过标量继续。句法非法或形状错误整份 rpc.remote。句法正确但路径不属本次声明时整份不通知，仍保留 validation.invalid，不暴露未识别的字段。错误条目按序复制到只读集合，不暗示服务端未截断。
3. 完成解码并在 finally 释放 Body 后复查停止。未停止则同步通知一次，再抛原 validation.invalid。释放失败仅记受控诊断并保留已确定的失败，回调异常只记受控诊断，不能改写失败、再通知或重发。并发提交互相隔离。Hub 错误 Completion 只能给错误码，不能合成字段列表。

## 参考与取舍 · 2026-12-23

Spring Framework [稳定 7.1.1](https://github.com/spring-projects/spring-framework/tree/e800fef560027f0508e7c82af2115d7efa446e13) 的 [HTTP Service Clients](https://docs.spring.io/spring-framework/reference/integration/rest-clients.html#rest-http-interface) 以及主线 [HttpServiceMethod](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-web/src/main/java/org/springframework/web/service/invoker/HttpServiceMethod.java) 分离参数解析、请求建模、响应选择。[HttpServiceProxyFactory](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-web/src/main/java/org/springframework/web/service/invoker/HttpServiceProxyFactory.java) 的适配扩展移至显式 channel。泛型形状在生成时决议，避免运行时 Method、代理和阻塞等待。Hub 以 [微软协议](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/docs/specs/HubProtocol.md) 的 invocationId、arguments、result 与 stream 区别约束。生成输出、BCL 及 JSON AOT 能力按每个目标实际发布验证。

## 序列化组合规则

**无额外包的路径。** ICatalog 示例的输入与输出类型固定为 `Find(long Id)`、`Item(long Id, string Name)`、`Change(decimal Amount, long Id, string?[] Tags)` 和 `Watch(string? Cursor)`，均为 public sealed record class。消费方声明 `[assembly: RpcGenerate(typeof(ICatalog), RpcBinding.Http)]`，Hub 另声明一次对应绑定。生成器从声明或已编译元数据构造相同的 DTO 值模型，自带每个未标记 DTO 的静态 IRpcJson 实现。请求和响应不得先转换成 dictionary 或 JsonElement 再推断类型。整个图只允许受支持的闭合类型，数组嵌套及引用环在生成时拒绝。

**选择独立 Serialization 时。** `[KxJson(typeId, version)]` 声明为 public sealed partial record class。Kx.Serialization 的 `IJsonCodec<T>` 拥有 TypeId、Version、Encode 和 Decode。适配写方向取 Encode 的无 BOM UTF-8 字节严格转成 string，读方向把 string 以严格 UTF-8 编码后传给 Decode。TypeId 与 Version 必须等于声明值，只用于装配校验，不在 JSON 外添加版本信封，也不替代服务 major。RPC 的运行时包和桥不引用 Kx.Serialization。

* 同一编译时仅根据用户的 KxJson 标记与 DTO 声明决定分支。Serialization 生成 DTO.JsonCodec，Rpc 只为该类型生成消费侧适配调用，不能为已标记类型再发射另一套属性编码逻辑。该调用由应用程序集编译时绑定，不能在生成器里读取另一个生成器的输出符号。仅元数据引用时，要求公共静态 `IJsonCodec<T> JsonCodec { get; }` 已存在且签名吻合。缺少已编译成员或成员签名不符报 KXGEN002，协议版本不匹配报 KXGEN001。同编译源码在 Rpc 单元的 Requires 中登记直接依赖的 `(Serialization,DTO 完整元数据名)`。未登记所需上游单元时由直接依赖者报 KXGEN002；上游已登记但声明非法或输出冲突时仅报源错误。按依赖传递停发受影响接口的整组输出，保留独立接口，不读取生成树，不切换编码。
* 域生成器共用一份只读值模型。共享一份程序集内的 codec 适配实例，复用前提为无状态。嵌套 DTO 独立按标记决定归属，外层先检查整个 JSON 的深度、重复名和限制，进入子编解码器不能重新获得完整的外层预算。序列化模块错误按方向转换，读入外部请求失败仅报 rpc.payload，服务结果写出失败只报告内部错误。取消与 deadline 保留原意。
* 编码为紧凑 UTF-8，无 BOM、缩进、尾 LF。属性按解码后的线名 .NET Ordinal 排序。采用 Utf8JsonWriter 默认转义，包括非 ASCII 的大写十六进制 `\uXXXX` 及补充平面的代理对。读入接受等价的原始 UTF-8 和合法 JSON 转义，拒绝替换字符回退。重名校验在解码转义后逐对象进行，大小写敏感，不做文化或 Unicode 归一化。未知子树也要走键唯一性与深度检查。仅以同一版本 Kx 写出侧为字节金样，第三方客户端按解析值比较。

### 端到端映射

| 操作 | 发送与接受的表示 | 客户端拒绝条件 |
| --- | --- | --- |
| FindAsync(7) | `GET /rpc/v1/catalog/find?Id=7` 或 Hub target catalog.v1.find，arguments 为 `[{"Id":"7"}]`。结果为 `{"Id":"7","Name":"\u6708"}`，Hub 直接嵌入 result 对象 | 数字型 Id、重复键、无 result、204、204 携带正文、跨媒体类型返回均失败 |
| SubmitAsync | POST JSON 为 `{"Amount":"1.23","Id":"9007199254740993","Tags":["x",null]}`，同一对象是 Hub 唯一参数。正常为 204 或不带 result 的 Completion | Hub 的 result:null 不能替代无 result。客户端禁止将 DTO 字符串作为首个参数再次序列化 |
| WatchAsync | POST body 为 `{"Cursor":null}`，Accept 为 text/event-stream，Hub 使用 type=4。每项的 sequence 均为字符串，value 使用上行 Change 对象 | HTTP 200 JSON 数组、Hub type=1 调流、普通 result 代替流终态均失败。取消后不得推进持久位置 |

HTTP 普通成功正文上限 1048576 UTF-8 字节，problem 上限 16384，SSE 帧上限 65536。Hub 以整条记录除 RS 后的 32768 为限，包含 target、ID 和 arguments。若载荷在 HTTP 合法而超出 Hub 限额，Hub 明确拒绝，禁止隐式拆分为多次调用或切换传输。客户端本地编码、对端成功帧类型错误、语法正确但 DTO 值不合要求统一为 `rpc.payload`。HTTP 响应错误且 problem 缺省、格式异常、超限、status 不符或 code 未知时为 `rpc.remote`，不可传播任意服务端文字。未知操作仅对 HTTP 404 携带 http.not_found 或已识别的 Hub 错误映射 `rpc.unknown`。不得把业务自行返回的 404 误认为缺方法。

## 组合根接线与真实客户端

**资源和校验。** 示例为 `[RpcOperation("find","GET", ResourceMember="Id")]`。值是顶层**线名**，只允许不可空类型 string、int、long，数值转规范十进制文本。无绑定返回 null。生成的两种 server 分别提供 `public static Task<string?> ResourceAsync(string operation,HttpCall call,KxContext context)` 和 `public static string? Resource(string operation,HubCall call)`，组合根据此注册 [Security](security.md) 选择表。读取器先按下文匹配固定路径和方法，或检查 target 与 operation 一致，再从规范查询、一次 JSON 视图或唯一 Hub 实参中抽取。错误形状或重复 ID 为 rpc.payload。只做语法与资源抽取，授权后才构造 DTO，实际执行从相同不可变输入解析，ID 必须与选择器一致。不可空性、字段名或类型不符报 KXRPC006。

* 生成及手写清单都在 RpcMethod.ResourceMember 写入最终线名，无绑定为 null，保留五参数构造。发布分两步。第一步由组合根按 Operation 配对唯一的 RpcMethod 和规则，要求 `rule.ResourceRequired == (method.ResourceMember != null)`。规则缺失、歧义或该条件不成立时抛 InvalidOperationException，不进入第二步。
* 第二步核对实际分发表。根在声明方 IOrderServiceAccessRules.Export() 中按方法取唯一的 AccessDeclaration，Method 为程序集简单名、斜线及 Roslyn 原方法 GetDocumentationCommentId()。expected 由选定声明和绑定独立投影。两种 server 各提供实例方法 `internal (string Method, Delegate? Reader) Describe(HttpRoute route)` 或 `internal (string Method, Delegate? Reader) Describe(HubMethod method)`，只认本实例构建的分发项，核对引用、Operation 和完整绑定形状，未知或错配抛 ArgumentException。建表时由根按实际 HttpRoute 或 HubMethod 引用关联 Describe 返回的原方法常量与实际静态读端，按最终表的 Operation、路径与方法或 target 核对，生成实际的 AccessBinding。http 读端为 `(Func<string,HttpCall,KxContext,Task<string?>>)IOrderServiceHttpServer.ResourceAsync`，hub 为 `(Func<string,HubCall,string?>)IOrderServiceSignalRServer.Resource`，无资源用 null。AccessManifest.Check 通过才发布冻结表，准入直接使用已核对的 Reader。组合根对同一闭合业务方法只登记一条规则，资源描述符由声明方静态导出，固定 Operation、最终线名和规范化规则。HTTP 的 ResourceAsync 与 Hub 的 Resource 是这份描述符的两个读端，各自只绑定本传输。Security 按选中的绑定逐一核对方法、Operation、描述符引用及读端归属。遗漏、重复、错绑或换成同值的另一描述符均抛 ArgumentException。无资源时描述符与读端均不登记。全程禁止试调读端或工厂。任一步失败都不发布候选路由或 target，更新时保留原版。
* HTTP 资源读取与执行绑定共用同一判定。先核对已选路由、路径与 operation，方法相同或**选中 GET Unary 且实际为 HEAD** 才接受。后者沿用 GET 的查询、准入和表示元信息，保留 HttpInput.Method=HEAD，由 Router 抑制全部正文（含 problem）。显式 HEAD 优先，POST 无此回退。

`Kx.Rpc` 增加 `public sealed record RpcValidationIssue(string Path,string Code)` 和 `public sealed class RpcValidationException : Exception`，构造 `RpcValidationException(IReadOnlyList<RpcValidationIssue> errors,bool truncated)`，同名首字母大写只读属性，按 [Validation](validation.md) 复核路径与规则码并复制 1..32 项，truncated 为真要求 32 项，非法输入抛 ArgumentException。validate 回调投影后抛此异常，HTTP server 按原序映射为 HttpValidationException，Hub server 仅将 validation.invalid 交给 Completion。无共享状态，其他故障不得伪装成字段错误。

**HTTP 服务端。** 流 handler 调用 SseWriter 的六参重载，最后一参为本次的 `Func<ValueTask> beforeEnd`。回调在第一次进入时先标记已接管清理，再等待 scope.DisposeAsync。异常照原样传播，不重试。若在回调前失败，handler 在退出时自行等待 scope 关闭。两个分支合计只释放一次。调用 lease 和 Router 的准入资源独立保留至输出终结，尾帧重验不用已关闭的业务 scope。

**HTTP 客户端。** 生成客户端以 channel.Clock 复查停止。普通响应取得后在 finally 关闭 Body。流式请求在 Guard 首次 Move 内才 Send，状态或媒体错误由接收方释放，成功后由外层迭代器保留所有权直至 SseReader 开始读取，交接后由 reader 释放。以一次性关闭门处理读前取消与释放竞争。[Blazor WebAssembly](https://learn.microsoft.com/en-us/aspnet/core/blazor/call-web-api?view=aspnetcore-11.0) 应用保留浏览器响应流，使用 `HttpClient.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,token)` 和异步 ReadAsStreamAsync，Body 释放时关闭流及 response。JS 使用 fetch、AbortController、response.body.getReader()，取消时 abort 并在 finally 释放 reader 锁。都由组件在交互阶段发起订阅，组件卸载取消并等待读取退出，预渲染阶段不打开第二份订阅。禁止对无限流先调用 text、json 或整流缓冲。

**Hub。** 官方 SDK 的依赖留在应用端。先把 argumentsJson 解析为长度 1 的数组。Blazor 取唯一 JsonElement.Clone() 放入 `object?[] args`，调用 [InvokeCoreAsync](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/csharp/Client.Core/src/HubConnection.cs#L486-L490) 并传 typeof(JsonElement) 和调用 token。无结果时 channel 返回 null 引用，显式 JSON null 返回字符串 "null"，实际 JsonElement 用 GetRawText。字段存在性按下文协议记录核对。流改用 [StreamAsyncCore<JsonElement>](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/csharp/Client.Core/src/HubConnection.cs#L958-L984)，逐项转文本，提前退出取消 token 并释放枚举器。[JS invoke](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/ts/signalr/src/HubConnection.ts#L489-L506) 用 `connection.invoke(target,dto)`，undefined 表示缺失，null 仍是值。用 `connection.stream(target,dto).subscribe(observer)` 订阅并保存 disposable，离开时 dispose。所有 SDK 仅负责标准传输，数值字符串不可转 JS Number。SDK 可能先解析、合并重复键或缓存待消费项，原始帧的重名检测和峰值缓存须另用协议夹具和真实客户端分别测量，不能把 Kx 队列上限归给 SDK。

**Hub 终态。** 应用在官方连接的 JSON 协议外包一层 IHubProtocol，保留 JSON 协商和标准帧。应用以 RpcMethod.Target 为键装入形状表，仅跟踪表内 RPC。发送时从具有 ID 的 type=1/4 登记连接代次、ID 与调用形状。接收时在 [.NET TryParseMessage 分派前](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/csharp/Client.Core/src/HubConnection.cs#L1964) 和 [JS parseMessages](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/ts/signalr/src/HubConnection.ts#L682) 内按同一 ID 检查原始 Completion 的字段存在位、类型与重复。仅看 [JS subject.complete()](https://github.com/dotnet/aspnetcore/blob/eaa350d1b3433cb72cdc1c80529274914e73374e/src/SignalR/clients/ts/signalr/src/HubConnection.ts#L419-L424) 无法判断 result 是否存在。

* type=4 只允许无 result、无 error 正常结束。只有合法 error 则按下文映射。出现 result（含 null）、两者共存或非法 error 均为 KxException（rpc.payload）。type=1 成功按声明区分 Void 缺字段和 Unary 有值。对含 result 的非法流终态，协议包装器只向 SDK 交付同 ID 的本地错误完成，channel 抛 rpc.payload，不能向线路发送替代帧。按记录顺序先交付同一批已解析项，避免整批抛错吞掉首项。
* 每个订阅只进入一次终态，未见终态的断线为 rpc.interrupted，本地取消按 Core，均保留已交付项。完成、断线、取消时注销登记并释放订阅一次。IRpcHubChannel.StreamAsync 签名不变。若 SDK 组合无法在丢失字段存在性之前检查，流能力不通过，协议双桩不能替代客户端记录。

**失败。** HTTP 仅放行 status/code 配对 400 的 rpc.payload、validation.invalid、streaming.cursor、streaming.unsupported，401 的 security.unauthenticated，403 的 security.forbidden，410 的 streaming.expired，503 的 security.unavailable、validation.unavailable、core.deadline_exceeded，以及前述未知操作特例。Hub 仅精确匹配对应码与 signalr.unknown，不截取异常字符串的片段。未知远端错误归 rpc.remote，传输丢失且缺少终态归 rpc.interrupted，本地停止按 Core 优先裁定。
