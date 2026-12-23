# Kx.Http · 路由、请求生命周期与流式响应

## 从空项目到订单接口 · H-Orders

以下是拟交付的消费面。在 `dotnet kx new Shop --starter web` 的业务程序集里，模板负责启动、时钟、入口策略及静态装配。最小读取操作只写控制器、路由、访问声明和一个返回业务值的方法。这里加一个提交操作，展示 [订单正文](serialization.md) 与自动验证。示例的 Orders 由应用实现，IOrders 与控制器同为 public。

```csharp
public interface IOrders
{
    Task<OrderDraft> FindAsync(long id, string? term, KxContext context);
    Task SubmitAsync(OrderDraft input, KxContext context);
}

[HttpController("/orders"), AccessSurface]
public sealed class OrdersController(IOrders orders)
{
    [HttpEndpoint("GET", "/{id}", "orders.find")]
    [RequireAccess("orders.find", "orders.read", ResourceRequired = true, ResourceMember = "id")]
    public Task<OrderDraft> Find(long id, string? term, KxContext context)
        => orders.FindAsync(id, term, context);

    [HttpEndpoint("POST", "", "orders.submit")]
    [RequireAccess("orders.submit", "orders.write")]
    public Task Submit(OrderDraft input, KxContext context)
        => orders.SubmitAsync(input, context);
}
```

模板在 `Kx.Generated.App` 的 [组合声明](generators.md) 放置 `[KxBind("orders",typeof(OrdersController),typeof(OrdersController),KxLife.Scoped)]` 与 `[KxExport("Orders",typeof(OrdersController))]`。以 `[KxBind("orders.service",typeof(IOrders),typeof(Orders),KxLife.Scoped)]` 绑定业务实现，移除 minimal 的旧 orders 绑定和 Lookup 导出。宿主启动后执行 `var routes = App.CreateHttpRoutes(host, App.OrdersSlot);`，将 `OrdersControllerAccessRules.Export()`、资源读端及实际路由一次配对，成功才 `new HttpRouter(routes, admit, host.Clock)`。手写应用可传自己的 root、槽与准入表。声明 PublicAccess 也要过表。控制器无需接触 Body、写出器、服务定位器或宿主 SDK。

### 声明如何落入一张表

* Kx.Http 增加 public sealed、单次、不继承的类特性 `HttpControllerAttribute(string prefix)` 与形参特性 `FromRouteAttribute(string name)`、`FromQueryAttribute(string name)`、`FromHeaderAttribute(string name)`、`FromBodyAttribute()`，参数对应同名首字母大写只读属性。仍由 HttpEndpoint 选择方法，只有标记类内的 public 实例普通方法走此分支。类为顶层 sealed 非泛型，禁继承业务基类、重载、泛型、可变参数、ref 和未知可空性。prefix 为空或不带末尾斜杠的字面绝对路径，方法模板为空或以 / 开头，直接拼接，再执行原模板检查。空后缀与 / 不同。操作名必须唯一且与访问声明一致。
* 生成器将原静态方法和每个实例方法的适配函数一起放入 `(Http,@assembly)` 单元的 Routes，按现有键统一排序、判冲突。仅含静态方法时保留 `Create()`。含控制器时只发 `Create(KxRoot root,IClock clock,KxSlot<C1> slot1,…)`，每类一槽，按完整类型名 Ordinal 顺序，拒绝非 Scoped 槽。返回完整 HttpRoute[]，不能以无参入口漏挂部分方法。与 RPC、手写条目合并后由同一个 Router 再检查，任何冲突都不发布。手写静态 HttpHandler 签名和 KXHTTP003 不变。
* 同一生成类提供 `static string? Resource(string operation,HttpCall call)`，针对有资源的实例方法，仅从已选 Route 提取同名必需 string、int、long，整数规范化后交给准入。无绑定返回 null，未知 operation 拒绝。绑定与授权使用同一转换，禁止从查询或 DTO 替换路径 ID。入口开放前核对 [Security](security.md) 的资源描述符。未配 Security 的独立包仍需手写 HttpAdmission，禁用无条件默认放行。
* 先识别可选末位 KxContext 或 CancellationToken，最多一个，从准入上下文注入。剩余形参显式特性优先，否则与模板名精确相同取路径，非路径标量或 string[] 取查询，唯一非空记录取正文。只允许 POST、PUT、PATCH 有记录正文。每个占位符恰好绑定一次，同源同名不得绑定两次，Header 按 ASCII 忽略大小写。头名为 HTTP token，禁止绑定 Authorization、Cookie、Host、Content-Length、Transfer-Encoding。额外查询键拒绝，其他头忽略。string[] 仅用于重复查询，保序、缺省为空数组、不拆逗号。标量 string、bool、int、long，后两者按规范十进制，拒绝加号、负零、前导零、溢出。bool 仅 true/false。缺省依次取显式同类型常量默认值、可空的 null，否则 400。路径不允许默认值或 null。空字符串与缺失分开处理，标量重复或转换失败均为 400 http.bad_request。
* 正文推导 application/json，其他请求 Consumes=null。输入读取采用 [Serialization](serialization.md) 的闭合 DTO 规则。未标记时在 Routes 内由共用值模型发私有静态读写方法，标记时强类型调用 DTO.JsonCodec。声明 [ValidateObject] 时自动调用同编译的 `<DTO>Validator(clock).Validate(input, context)`，错误按原顺序抛 HttpValidationException。跨程序集的内部验证器由声明方公开门面转接。显式覆盖用 HttpRoutes.Create 重载，末尾仅为需验证的记录按 operation 排序追加委托，整体替换默认分支。无请求依赖可用原 `Func<T,KxContext,Task>`。另一重载统一接收 `Func<T,KxScope,KxContext,Task>`，在绑定后、解析控制器前传 input、当前 scope 和 scope.Context。按 [VAL09](validation.md) 有请求级检查时只发带 scope 的验证重载；无可见验证器时不发省略委托的重载。无验证参数时只发一个 Create。同编译直接调用的 codec 和验证器登记 Requires，禁读取生成树。同操作验证和 Gate 由入口独占，禁止 Aop 再登记。裸包不引用 Validation、Serialization、Security。
* 请求体必需且非 null，外部格式失败 400，构造器、getter 和结果编码失败 500。T、Task&lt;T&gt;、ValueTask&lt;T&gt; 返回非空闭合记录或标量，默认 200 JSON，字符串显式指定 text/plain 才写严格 UTF-8 原文。Task、ValueTask 无结果返回 204、零正文。需选状态时用 Kx.Http 的 `public sealed record HttpResult<T>(int Status,T Value,string? Location = null)`，仅允许 200、201、202 和非空值，Location 只许 201 的同源绝对路径，拒绝双斜杠开头、反斜杠、控制字符及非法段。其他状态走已有 problem 映射，非法结果视为 500。输出先受限编码至 1 MiB，再结束作用域，复查停止后 Start 和 Write。实现条件写、原始上传、批次或自定义媒体继续用静态 handler。
* 流可直接返回 `IAsyncEnumerable<T>`、`IAsyncEnumerable<StreamEvent<T>>` 或 `IRecoverableStream<T>`，仅 GET。三者分别调用 [StreamPump.Events](streaming.md)、原样转交、校验唯一 Last-Event-ID 后 ReadAfter。由 SseWriter 六参重载唯一守护并在 beforeEnd 关闭作用域。HEAD 回退仍不调方法。流默认 text/event-stream，按命名参数是否实际出现区分推导和显式覆盖。媒体与形状不符报 KXHTTP005，缺失 Http.Sse 或 Streaming 报 KXGEN002 并阻断生成，禁止退成 JSON 数组。
* 源码定位到形参的 KXHTTP004 表示来源冲突、占位符或缺省错误，KXHTTP005 定位结果、媒体或 DTO 形状，KXHTTP006 定位重复 operation 或验证线名不一致，AccessSurface 的资源声明错误归 KXSECURITY001。类型和方法不合法沿用 003。缺少目标签名遵循 KXGEN002。生成 `HttpRoutes.OpenApiJson() → string`，只含强类型操作，按 [RPC 的导出规则](rpc.md) 写出路径、操作名、真实参数位置、必需位、默认值、数组重复键、请求、各允许成功状态、problem 和流扩展。无结果不得声称有 JSON 正文。静态原始端点由应用另给文档，合并前拒绝路径方法或 operationId 冲突，不能从 handler 猜 schema。

**Boot 接线。** 选择该入口时由根 Core/Composition 生成 `internal static HttpRoute[] CreateHttpRoutes(KxApplicationHost host,KxSlot<OrdersController> slot1)`。多控制器按 Create 的槽序展开，只有静态时只收 host。根 Requires 本编译的 Routes、实际使用的验证及安全单元。web 切片从所选实例槽、按 Operation 的检查链、准入及显式请求输入展开，包含 Orders 的 IOrders，不激活其他业务。工厂在编译时按 [VAL09](validation.md) 的 (Operation,业务形参原序号,DTO) 选择 App.ValidateHttp_N 并按 Create 所需顺序传入带 scope 的重载。普通用户无需导出检查链或手填同型委托。声明库的内部验证器由该库公开 IValidator 门面，在应用以 Operation 为键绑定，缺失 KXDI001。手装重载保留。

启用 [SEC10](security.md) 时根按所选声明和 AccessRules.Export() 构建 expected。实际生成的路由同时登记原方法常量和实际读端。在 Routes 角色生成 `internal static (string Method, Delegate? Reader) Describe(HttpRoute route)`，对照本表已冻结的 (Method,Template,Operation) 和适配器身份逐项识别，返回 SEC10 的原方法标识及静态委托，未知或错配抛 ArgumentException。只读声明元数据，不在静态表持有路由、租户或调用状态。根用路由引用配对旁表，按发布的路由逐项以实际 Operation 查同一导出，生成 AccessBinding，Transport 为 http。有资源的 Reader 为 `(Func<string,HttpCall,string?>)HttpRoutes.Resource`，无资源给 null。用 AccessManifest.Check 核对后固定路由与旁表，准入直接调用已核对的读端。替换路由、漏登记或克隆资源描述符均须失败，保留旧表。独立 Http 无 Security 引用，业务检查后才解析控制器。

**无标记正文。** 顶层 public sealed record class 的单一公开构造器参数与 public get/init 属性同名同类型。只允许 string、bool、int、long、decimal、double、可空类型、嵌套闭合记录及一维数组，拒绝循环、直接数组套数组、字典、object、异常和自定义转换器。线名默认为属性原名，仅 JsonPropertyName 可改，启用验证时改名须同值 FieldName。线名 1..48 个 UTF-16 单元，无控制字符，解转义后按 Ordinal 判重并排序。每项必需，含有默认值的项，仅可空项收 null。按构造器顺序一次构造，输出各属性只取一次。

* int 只收范围内 JSON 十进制整数，bool 只收 true/false。long 与 decimal 为带引号的最短不变十进制，禁止正号、前导零、指数、负零和小数尾零。decimal 小数位 0..28，系数至多 79228162514264337593543950335，必须无损重写原串。double 只收有限 JSON 数，禁止非零下溢为零，正负零写 0。
* 严格 UTF-8 单值，无 BOM、注释、尾逗号、孤立代理项和尾随值。根深度 1，最大 16，每数组 1024 项、每对象 256 个键、每字符串 65536 个 UTF-16 单元，总量 1048576 字节。未知字段仍检查内部重名、结构与限额才跳过。紧凑 Utf8JsonWriter 默认转义，无末尾 LF。

### 调用过滤、业务错误和事件输入

新增 `HttpRouter(routes,admit,clock,IReadOnlyList<IHttpFilter> filters)`，旧构造等价空表。Kx.Http 的 public interface IHttpFilter 声明 `Task EnterAsync(string operation,KxContext context)`、`Task LeaveAsync(string operation,string? failureCode,KxContext context)`。启动复制组合顺序，空项拒绝。准入成功后依次 Enter，只有成功项在 handler 结束或出错后逆序 Leave 一次，未提交时也须退出，Leave 失败只作诊断。Enter 抛现有受控限流错误可拒绝请求。无 next、无 Body、无输出句柄，不可替换身份或重入。SSE 包围一次订阅，逐写重验仍属 Router。OPTIONS、拒绝、隐式 SSE HEAD 无 handler 因而不进入过滤器。业务服务将确定的版本冲突显式转 KxException 的 http.conflict，Router 统一映射 409。未知异常只给 http.internal，Leave 也仅见白名单码，成功见 null。

新增五参 `DispatchAsync(HttpInput input,IHttpOutput output,KxContext context,Func<KxContext,KxScope> openScope,KxContext? errorWriteContext)`，CfHttpBridge 对应在末个 errorWriteContext 前增加相同委托的重载，两个末参均必传。Router 只在准入后交给实际 handler 的 HttpCall 上开放只读 `Func<KxContext,KxScope>? OpenScope`，普通构造和准入视图均为 null。宿主用 `ctx => host.OpenScope(ctx, App.RequestSlot, resources)` 借出当次门面。控制器与 RPC 生成代码在准入后、绑定前执行 `call.OpenScope is { } open ? open(context) : root.OpenScope(context)`，一次调用一个新 scope，复核其 Context，验证成功才 Get 控制器。finally 覆盖绑定失败、取消和流中断，委托抛错、返回 null 或上下文不一致直接失败，不回退。Router、表、过滤器与 Singleton 禁止保存本次资源。无委托的旧重载仍使用 root。调用前后复查 ThrowIfStopped，已停止时不访问下一依赖。

## 编译与运行边界

**H-Isolation · 按终点选择能力。** 只返回 JSON、纯文本、空响应或按范围下载时，最小运行集合为 Http 和 Core。文件下载通过应用闭包适配同版本的 IHttpBody，源可以是内存或任意对象仓库。Web 模板中的 Boot、Security、Validation 和生成器按声明额外安装。独立应用手写 HttpAdmission 后可直接构造 HttpRouter。标记控制器返回流才要求 Http.Sse 与 Streaming，应用采用 SSE 无需安装 Worker。反向组合也成立，Worker 上普通 GET 直接装 Cloudflare.Http 加 Runtime，不注册 SSE writer。选择两者才组合原始宿主输出和 SSE 编码，帧只编码一次。RPC 的 POST 流路由由 Rpc.Http.Sse 显式产生，普通控制器的 GET 限制不放宽。

手写 HttpHandler 直接提供路由，不触发生成器。控制器生成只读 G09 字段模型和本次端点集合，缺流桥停发整个 (Http,@assembly) 路由表，不能删除单个方法后发布残表。恢复桥时重新生成同一 operation 和媒体类型，注册流程仍先检查冲突与准入。只安装一个包不增加任何路由。

`Kx.Http` 只依赖 Core。独立 `Kx.Http.Sse` 引用 Core、Http、Streaming。独立 `Kx.Cloudflare.Http` 引用 Core、Http、Cloudflare.Runtime，通过宿主端口对接 Worker。三个包均不传递 ASP.NET Core、Security 或 RPC。可以只用普通 HTTP 端点。以下是公开签名，`Kx.Http` 命名空间，省略实现。HttpEndpointAttribute 构造参数对应同名 PascalCase 只读属性。

```csharp
public readonly record struct HttpField(string Name, string Value);
public interface IHttpBody : IAsyncDisposable
{
    ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellation);
}
public sealed record HttpInput(string Method, string Target,
    IReadOnlyList<HttpField> Headers, IHttpBody Body);
public sealed record HttpCall(HttpInput Input, IReadOnlyDictionary<string,string> Route,
    IReadOnlyList<HttpField> Query)
{
    public Func<KxContext,KxScope>? OpenScope { get; internal init; }
}
public interface IHttpOutput
{
    bool Started { get; }
    Task StartAsync(int status, IReadOnlyList<HttpField> headers, KxContext context);
    Task WriteAsync(ReadOnlyMemory<byte> data, KxContext context);
    Task FinishAsync(KxContext context);
    Task AbortAsync(string code);
}
public delegate Task HttpHandler(HttpCall call, IHttpOutput output, KxContext context);
public delegate Task<KxContext> HttpAdmission(string operation, HttpCall call, KxContext context);
public sealed record HttpRoute(string Method, string Template, string Operation,
    string? Consumes, string Produces, HttpHandler Handler);
public sealed class HttpRouter
{
    public HttpRouter(IReadOnlyList<HttpRoute> routes, HttpAdmission admit, IClock clock);
    public Task DispatchAsync(HttpInput input, IHttpOutput output, KxContext context,
        KxContext? errorWriteContext = null);
    public Task DispatchAsync(HttpInput input, IHttpOutput output, KxContext context,
        Func<KxContext,KxScope> openScope, KxContext? errorWriteContext);
}
public sealed class HttpEndpointAttribute : Attribute
{
    public HttpEndpointAttribute(string method, string template, string operation);
    public string? Consumes { get; init; }
    public string Produces { get; init; } // application/json
}
```

宿主提供已完成 HTTP 解析的 origin-form Target（路径和原始查询），单读 Body，非空缓冲读到 0 表示 EOF，读后释放。头按 ASCII 忽略大小写，多值保序，Set-Cookie 逐条转交。Output 由宿主管理，WriteAsync 完成前借用缓冲。原始 Endpoint 标记应用在与 HttpHandler 同签名的可访问静态方法，每方法一个。以生成器角色 Routes、所有者 @assembly 在纯静态场景增量生成 `Kx.Generated.HttpRoutes.Create()` 返回按模板、方法、操作名 ordinal 排列的 HttpRoute[]，仅引用标记的方法。手写列表经同一建表规则。静态检查冲突，运行期只在构造时复制表和建只读段树，每次请求不做程序集搜索。

## 路由和内容决策

DTO 成员检查按符号逐级遍历基类，拒绝 `System.Exception` 及其派生类型，包含自定义的 KxException 子类。仅通过本模块的静态失败投影返回允许的字段，禁止序列化异常对象。由当前声明的编译单元报 KXHTTP005。

1. 检查 Method 为大小写敏感的 HTTP token。输入头总计上限 32768 UTF-8 字节（每对名称和值加 4），超过为 431。原始目标上限 8192 字节，超过为 414。非法控制字符、重复 Authorization/Content-Type、互相矛盾的长度、非法 UTF-8、错误转义或片段符 `#` 返回 400。宿主负责线路帧完整性，适配器记录已规范化的输入边界。
2. 模板仅支持根路径、ASCII 字面段 `[A-Za-z0-9._~-]+`、完整的 `{name}` 非空段，name 为 ASCII 标识符且同模板唯一。路径先按斜杠分段，逐段严格百分号解码一次，禁止解码后的斜杠、反斜杠、NUL、控制符和点段。保留大小写及尾斜杠差异，连续空段不折叠。查询以 & 分项，在首个 = 拆分，`+` 保持加号。最多 128 项，超出为 400，重复键保留次序。需要单值的标量重复则 400。
3. 仅选完整匹配，按从左到右首个差异处字面量胜参数，再挑方法。无候选 404，同模板形状同方法重复为 KXHTTP001，即使形参名、媒体类型不同也不允许。非法模板和方法为 KXHTTP002，错误处理器签名为 KXHTTP003。手写表对应 `http.conflict`、`http.template`，null 参数按 BCL 处理。
4. 支持 GET、HEAD、PUT、POST、PATCH、DELETE。OPTIONS 由路由器直接返回 204 和 Allow，按 ordinal 排序，包含 OPTIONS，仅在允许 GET 时补隐式 HEAD。未命中方法为 405 并带同一 Allow。显式 HEAD 优先，回退 GET 时保留响应元信息但禁止传出正文，不枚举 SSE。跨站授权头仅由显式入口策略添加，OPTIONS 不自动授权。
5. Consumes=null 表示无请求体，非空为 400。指定时仅接受匹配的单一 type/subtype，JSON 字符集缺省或 UTF-8，失败 415。Produces 为单一媒体类型。Accept 缺省视为 `*/*`，按精确、`type/*`、`*/*` 的具体性选中最高层，再取同层最高 q。最高层 q=0 或无匹配为 406，非法 q 为 400。仅支持无参数或 UTF-8 字符集媒体声明及 q，额外约束不匹配。设置 `Vary: Accept`。
6. 由组合根注入 HttpAdmission，不能省略。按操作名、可信路由资源及宿主凭据调用 Security，得到已验证上下文。公共操作也须显式标识。批次的每一项和受保护流的每次写入前，由组合根使用当前 TraceId、Cancellation、DeadlineUnixMs 创建匿名上下文重新核验，并确认主体和租户未改变。拒绝后不调用 handler。Webhook 校验由此层对上限 1 MiB 原始字节执行，使用已验证的外部库；需要重读时只交给 handler 一次只读副本。JSON 端点先以一次受限读取构造不可变缓冲，为授权与实际 handler 各提供单读视图，避免二次读取宿主。普通 JSON 读取累计上限 1 MiB，声明超限立即 413，未知长度在读到 1048577 时停止。原始流式上传仅对显式 `application/octet-stream` 开启，累计上限 64 MiB，获准后逐块写入暂存，核实 EOF 前不发布对象。
7. 绑定后执行 Validation，再按组合根顺序进入服务，端点只调用 Start 和 Write。Router 拥有 Finish/Abort 及 Body.DisposeAsync。批处理为显式 POST 端点，JSON 数组 1..32 项，整体仍限 1 MiB。只允许单一已声明操作的同型输入，逐项重新授权、验证和串行调用。有业务错误仍按输入顺序返回 200 的 `[{status,value},{status,error}]`，外层解析或授权失败整批拒绝。不承诺跨项事务。默认不重试 POST、PATCH 或 Webhook，不代签请求。

### H-Product 浏览器恢复下载订单回执

给 `GET /orders/{id}/receipt` 开启 `application/octet-stream`，应用选择普通静态 HttpHandler。授权后以同一身份取得版本元数据，缺失为 404。存在时交给 Kx.Http 中的 `public static class HttpFiles`，不引入存储包。版本元数据只取可信源，不接受查询参数给出的大小或标签。若启用 [P10](providers.md)，应用只在同一目标的 Head 和条件分段资格都通过后注册此路由。

```csharp
public static Task SendAsync(HttpCall call, IHttpOutput output, long size, string etag,
    Func<long,long,KxContext,Task<IHttpBody?>> open, IClock clock, KxContext context);
```

* 仅用于已准入的 GET 和 HEAD。size 取 0..9007199254740991，etag 为强验证器内部值，1..256 个可见 ASCII，禁空格、引号、星号、反斜线。应用须保证字节改变时标签改变，不满足时不得注册。写头添加一对双引号。先按 [RFC 9110 §13.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.2) 处理 If-Match 强比较和 If-None-Match 弱比较，支持星号及逗号列表。按引号内外解析分隔符，重复字段按原序合并，星号混列表或标签畸形为 400。前者未命中 412，后者命中 304。没有修改时间，日期条件忽略。HEAD 忽略 Range。以上均不开正文。
* 仅剩余 GET 参与区间选择。If-Range 存在时，只有单个、强标签且与当前标签精确相等才解析 Range。弱标签、日期、重复或旧值都忽略 Range，返回完整的当前版本。没有 If-Range 也可请求单区间。只处理单个 `bytes=a-b`、`bytes=a-`、`bytes=-n`，单位按 ASCII 忽略大小写，允许字段外围空格。其他单位、多段、重复 Range、畸形值、负号以外的符号、b 小于 a、整数超出 Int64 均忽略并取全件。不做多段拼接。合法请求若 size 为 0、a 不小于 size 或后缀 n 为 0，返回 416 和 `Content-Range: bytes */{size}`，零正文。其余自 a 至 min(b,size−1) 或最后 min(n,size) 个字节返回 206，`Content-Range: bytes {start}-{end}/{size}`。完整响应为 200，零长完整响应不打开源。
* 200、206、304 都发 ETag、Vary: Accept、Cache-Control: private, max-age=0, must-revalidate。200、206 发 Accept-Ranges: bytes、Content-Type 和准确 Content-Length，HEAD 只发相应头。禁止压缩变换。416 取 no-store。需要字节时，先以 (offset,length,context) 打开一次**同版本**的 body，返回 null 表示版本已失效，提交前抛 http.conflict。Router 仅发一次 409 application/problem+json（title=Conflict，code=http.conflict，no-store），零文件字节，不得带旧 ETag、Content-Range 或文件长度。不得在流中换版本。使用单个 8192 字节缓冲，先成功取得第一片再 Start，写完一片才读下一片。末片保留到额外一字节探针确认 EOF，短读或多读为失败。每次读写前后复查停止。finally 关闭 body 一次，原异常优先。Router 独占 Finish、Abort 和错误响应。提交后遇错只 Abort。

## 响应状态与错误

宿主 Start 至多一次，正常返回且未尝试提交时补 204（上传须已核实 EOF）。已提交后不得改状态或头，204、304 禁止写体。HEAD 在适配器处丢弃体且不能伪造 Content-Length。以进入原始宿主 Start 调用为界。此后失败只中断并记录已确认的字节数。仅在尝试前且仍可写时发 [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html) `application/problem+json`，字段 type=about:blank、title=固定原因短语、数值 status、code 与 traceId。Validation 仅额外给出路径和规则码。不发送原始异常或用户令牌。错误默认 Cache-Control: no-store。

| 条件 | HTTP 裁定 |
| --- | --- |
| 路由或内容失败 | 沿用上节数字，code 按 400/404/405/406/413/414/415/431 依次取 http.bad_request、http.not_found、http.method、http.accept、http.too_large、http.target、http.media、http.headers |
| security.unauthenticated / security.forbidden / security.unavailable 或 validation.unavailable | 401 并附受信任的 WWW-Authenticate 挑战（默认 Bearer，失效凭据另带 error="invalid_token"）/ 403 / 503 |
| validation.invalid 或 rpc.payload / streaming.cursor 或 unsupported / streaming.expired | 400 / 400 / 410 |
| core.deadline_exceeded / 断线取消 / 其余异常 | 本地预算耗尽且符合下文独立写条件时 503，显式 `http.gateway_timeout` 归 504；断线只 Abort；未知错误 500 http.internal |
| 条件写失败 / 资源冲突 / 限流 | 412 http.precondition / 409 http.conflict / 429 http.throttled |

默认所有输出 no-store。显式支持缓存的 GET 或 HEAD 由 handler 返回 ETag 和 private, max-age=0, must-revalidate。只对授权后的同一表示做 If-None-Match 弱比较，匹配返回 304，保留 ETag、Vary 与缓存头。写入端 If-Match 仅强匹配，须把版本条件带进同一原子写，条件不满足 412。若存储能力缺失，禁用该写端点的注册，禁止先读后无条件写。参见 [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html) 和 [RFC 9111](https://www.rfc-editor.org/rfc/rfc9111.html)。

## SSE 与 Worker 桥

`Kx.Http.Sse.SseWriter.WriteAsync<T>(IAsyncEnumerable<StreamEvent<T>> source, Func<T,string> format, IHttpOutput output, IClock clock, KxContext context) → Task` 为静态方法。format 返回一份 JSON 值，校验单一完整值，拒绝裸换行。先通过 StreamPump.Guard 取首项并编码，空流也启动 200。发 text/event-stream; charset=utf-8、Cache-Control: no-store。每项采用下列格式，LF 分行，空行提交，无 Cursor 则省略 id。sequence 是无前导零的十进制字符串。单帧上限 65536 字节，包含头和分隔符。逐次 await 写出再 Move，默认不发送探活。收到上游注释探活时不改变游标，不计业务项。正常结束追加 `event: kx.end\ndata: {}\n\n`，保留该 Kind 且禁止业务使用。客户端收到后主动关闭，缺少该标记的 EOF 视为中断。已发送后出错抛给 Router 执行 Abort，不伪造尾帧。写失败时先保存主错，再显式等待 Guard 关闭；清理失败不得覆盖主错。Last-Event-ID 只传给显式恢复端点，缺省或空值按首次请求，其余调用 ReadAfter，普通端点拒绝恢复。

```text
event: item
id: c7
data: {"sequence":"1","value":{"s":"A\nB"}}

```

同一静态 WriteAsync 方法另有六参重载，在 context 后追加 `Func<ValueTask> beforeEnd`。五参重载使用已完成的空回调。正常耗尽（含空流）并成功关闭 Guard 后，复查停止条件，调用并等待 beforeEnd 一次，再复查停止条件，经 Router 重验后写唯一的 kx.end。调用方在此回调中关闭业务作用域。回调抛错时不写尾帧，保留原错交给 Router。读写、取消或 Guard 清理先失败时跳过回调，调用方负责关闭尚未交出的资源。

`Kx.Http.Sse.SseReader.ReadAsync<T>(IHttpBody body, Func<string,T> parse, KxContext context) → IAsyncEnumerable<StreamEvent<T>>` 读取相同约定，parse 仅接收 value 的 JSON。按 [WHATWG SSE](https://html.spec.whatwg.org/multipage/server-sent-events.html) 处理跨块 UTF-8、起始 BOM、CR/LF/CRLF、注释、多行 data、id 持续和空值重置。按 64 KiB 限制单事件，未结束帧不交付。仅交付有 data 的业务项，禁用自动重连，读错报 `http.sse`，结束后释放 body。通用 EventSource 可消费服务端输出，此 reader 专用于 Kx 的事件内容约定。

`Kx.Cloudflare.Http.CfHttpBridge.DispatchAsync(HttpRouter router, string method, string target, IReadOnlyList<HttpField> headers, ICfBody body, IHttpOutput output, KxContext context, KxContext? errorWriteContext = null) → Task` 静态包装 ICfBody，原样转交两个上下文，Router 关闭包装体时底层只释放一次。实际 SharpFlare 宿主入口转发请求方法、URL 中可见的路径和查询，保留重复值，基于 [CfBodyStream](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Http/CfBodyStream.cs) 异步读。仅在宿主层使用 [Streams](https://developers.cloudflare.com/workers/runtime-apis/streams/)。Start 先让宿主取得可返回的 Response 与 readable，再由 producer 逐片等待 writable，避免等到流完才返回首字节。若只有 [CfResponse.ServerSentEvents](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Http/CfResponse.cs) 的结构化 writer，则在宿主逐帧拆为 event/id/data 一次输入，禁止二次格式化完整帧。未通过原始流输出测试时仅声明已验证的单次与 SSE 能力。

## 上游核读 · 2026-12-23

Spring Framework 稳定 [v7.1.1](https://github.com/spring-projects/spring-framework/tree/e800fef560027f0508e7c82af2115d7efa446e13)，主线 [WebFlux handleNoMatch](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-webflux/src/main/java/org/springframework/web/reactive/result/method/RequestMappingInfoHandlerMapping.java) 分层匹配方法、输入与输出类型。Kx 收紧路径段边界，不支持 Ant glob 和 matrix 参数。[SSE writer](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-web/src/main/java/org/springframework/http/codec/ServerSentEventHttpMessageWriter.java) 使用逐项刷新，Kx 用每帧一次 WriteAsync 对应。SharpFlare 稳定 [v0.2.1](https://github.com/sebastienros/SharpFlare/releases/tag/v0.2.1)，上文源码为主线 1563d5d，主线 API 必须在实际锁定包重新核实。

## 编码边界和终止判定

**入站。** 按 UTF-8 字节计量，禁用替换字符回退。普通 JSON 不接受 BOM，Content-Encoding 仅允许缺省或 identity，错误为 415。宿主只能提供已解压的数据时必须同时移除旧编码及长度，基于可见字节重新限额。声明内容长度与可见正文不一致为 400。准入前统一检查头部、声明长度上限和宿主可见的 framing。JSON 与 Webhook 先受限缓冲并核实 EOF，无正文端点先核实空体。流上传按下文分阶段检查。未授权请求不进入业务 DTO 解码器。资源授权必须提前抽取字段时只运行固定字段读取器，拒绝重复 ID 或不同编码的等价重复键。路径与查询中的百分号解码器不把 `+` 变为空格。禁止跨 Webhook、RPC、SSE 或普通端点共享按请求可变的序列化配置。

**单读上传。** 超过 67108864 的声明直接 413。admit 只用可信路由与凭据，其 Body 视图的 ReadAsync 抛 InvalidOperationException，不触碰宿主。获准后 handler 借用 Router 的限长 Body，串行读非空缓冲，每次至多取 8192、调用方容量、剩余额度加一、有声明时声明剩余加一中的最小值。累计越过上限先报 413 http.too_large，否则超出声明或读到 0 时少于声明均为 400 http.bad_request。出错后锁存失败，不能吞错再读或提交。恰好到限仍须读到 0，只有已核实的 EOF 才向 handler 返回 0。handler 逐块暂存，见 0 后复查停止和发布条件，再提交对象、Start。提前正常退出或提前 Start 记作 500 http.internal。Router 在 handler 返回时先取锁存的首次失败，再检查 EOF，禁止吞错后补 204。错误 problem 由 Router 直接发出，不经过上传成功条件。未提交对象在失败、取消、提前退出时由 handler 在 finally 撤销一次，已提交或提交结果不明不重发，Router 始终关闭宿主 Body。

**出站。** handler 或 SseWriter 先编码首项。包装器完成状态、头部、授权和停止检查后，将私有状态从可提交改为已尝试，再调用原始 `IHttpOutput.StartAsync`。宿主接受后 Started=true，正常返回才允许 Write。即使 Started=false，进入原始 Start 后同步抛错或异步失败都视作结果不明，只 Abort 一次。合法响应最后一次 Write 结算后复查停止再 Finish。宿主 Finish 正常返回表示已确认完成，抛错表示未确认，后者尽力 Abort 一次。已确认完成后不再 Abort，宿主后续清理失败只记诊断。提交尝试前格式化失败用预制的安全 500 problem。problem 不走业务输出重验，发出失败只 Abort 一次。错误实例示例为 `{"type":"about:blank","title":"Bad Request","status":400,"code":"rpc.payload","traceId":"11111111111111111111111111111111"}`。就算用户输入含换行或引号也不得出现在 title。验证失败附加 `errors:[{"path":"/a~1b~0c/2","code":"required"}]` ，截断位仅供内部观测。

**SSE 读取分两层。** 底层按行处理，UTF-8 BOM 只接受流头一次。将首个冒号后至多一个 ASCII 空格移除，多段 data 之间补 LF，注释不产生 data，空行提交。id 缺失沿用上次，空 id 重置，包含 NUL 的 id 行按标准忽略。上层读取业务事件时要求显式 event，data 仅含一个对象，必须各有一个 sequence 和 value，拒绝未知、重复及错类型字段。继承的 id 若重复上个业务游标由 Streaming 拒绝，不能当作新持久位置。遇 kx.end 只接受空 JSON 对象，不调用业务 parse，不推进序号和游标，立即结束读取并释放。SseReader 只解帧，调用侧统一包一层 StreamPump.Guard 检查业务顺序。无尾帧 EOF、无效 UTF-8、截断 JSON、超长和传输中断报 `http.sse`。在 RPC 客户端，前述错误映射为 `rpc.interrupted`，已交付项保持原样。

| 容量控制 | 计数单位及释放点 |
| --- | --- |
| 请求体 | 限额包含 JSON 中的空白。按 8192 字节分块读取，最后一次至多取剩余额度加 1，检测越界后先停止读取再释放。START 前未完成的超限上传撤销临时对象 |
| 单个 SSE 帧 | 从前一空行结束后第一个字节至本次空行的最后一字节，包括换行、注释、id、event 和 data。流首 BOM 单独消耗。越界立即中止，不等到下一个 LF。跨块仅保留一条受限帧和至多 3 字节未完 UTF-8 前缀 |
| 单帧生产 | 先验证 Kind 与 Cursor，再调用一次 format，使用严格 UTF-8 对完整帧计长。嵌入 JSON 字符串的换行用反斜杠加 n，不得输出原始 LF。额度不足不得写半帧。生产首项超限时发 500 http.internal，后续超限时只 Abort |

## 调用边界和失败收口

* 一次请求只选择最优路径形状。该形状没有目标方法就返回 405，禁止退回权限不同的参数路由。空查询串零项，非空串逐项严格解码，空键或空项拒绝，缺等号视为空值。预检由宿主在已登记的 Origin、方法、请求头白名单内回答，动态返回 Origin 时合并 Vary: Origin，未登记不得给跨域许可。普通 OPTIONS 只返回能力。实际方法 HEAD 且回退到 GET 时保留 HttpInput.Method=HEAD。普通 GET 仍执行，输出抑制正文。若 Produces 为 text/event-stream，入口一次准入成功即由 Router 直接回 200、声明媒体和 no-store，不创建 SSE 包装器，不调用 handler。显式 HEAD 必须自行提供元数据。
* JSON 只在入口读取宿主一次。每次 admit 用同一不可变输入的新只读视图，退出即关闭视图。上传入口授权只使用可信路由参数，禁止读取上传字节。实际执行 SSE 的请求在入口准入后由 Router 包装输出，首次 Start 前、每次 Write 前独立重验，包括尾帧。使用同一身份与累计最早截止，交给底层写入前再次检查停止。凭据来自宿主，不能从上次已绑定身份推导。任一次身份变化或拒绝即停止。SseWriter 负责 Start、Write、释放枚举器和等待尾帧前的回调，失败抛给 Router。全程只能由 Router 启动一次终结流程，Finish 本身失败且宿主未确认完成时尽力 Abort 一次，禁止补响应。请求体释放失败不覆盖最初异常，不改已完成响应。
* 宿主在链接业务取消前独立构造 `new KxContext(context.TraceId, disconnectToken, writeDeadlineUnixMs)`。仅在同 TraceId、匿名、Cancellation.CanBeCanceled 且写截止非空时接受为 errorWriteContext，缺失或不合条件视为不可用。该参数只用于未尝试提交且已确认业务超时的固定 503 core.deadline_exceeded，绝不传给 admit、handler 或源。断线或业务显式取消优先，只 Abort。按业务上下文 ThrowIfStopped 得到 core.deadline_exceeded 才确认超时。宿主定时中断 I/O 时保留独立的超时来源，在适配边界核实到期并转换为该错误，不能由合并 token 推断原因。只得到来源不明的取消时 Abort。用独立上下文在 Start、Write（HEAD 省略）、Finish 各自之前 ThrowIfStopped，任何一步失效或失败只 Abort 一次，无重试。
* 批处理由显式 handler 在外层获准后先解析全数组，逐项预检资源权限，任意拒绝整批无副作用。执行前逐项复验以处理撤权，已开始执行后的单项拒绝或验证失败仅生成该项的 status 和 error（值为公开错误码），继续下一项。成功项包含 status 与 value，空结果为 null。断线、全局预算耗尽或未知提交结果终止整批，不自动继续。
* 普通 HTTP 验证器由应用映射为 `public sealed record HttpValidationIssue(string Path,string Code)` 和 `public sealed class HttpValidationException : Exception`，后者构造 `HttpValidationException(IReadOnlyList<HttpValidationIssue> errors,bool truncated)`，同名首字母大写只读属性，复制 1..32 项，truncated 为真要求 32 项。路径与码按 [Validation](validation.md) 的 RFC 6901、2048 单元和 ASCII 全串 `[a-z][a-z0-9_]{0,47}` 规则复核，非法构造抛 ArgumentException。Router 仅对该异常投影 400 validation.invalid 与 errors。完整 problem 编码上限 16384 字节，超出从末尾移除完整错误至符合限制，记录截断，不返回原值。普通 validation.invalid 无明细，validation.fault 统一 500 http.internal。Bearer 语法错误在入 Gate 前报 400，缺凭据与凭据失效均为 401，只有后者附 invalid_token。
