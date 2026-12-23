# Kx.Http · 路由、请求生命周期与流式响应

## 编译与运行边界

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
    IReadOnlyList<HttpField> Query);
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
    public Task DispatchAsync(HttpInput input, IHttpOutput output, KxContext context);
}
public sealed class HttpEndpointAttribute : Attribute
{
    public HttpEndpointAttribute(string method, string template, string operation);
    public string? Consumes { get; init; }
    public string Produces { get; init; } // application/json
}
```

宿主提供已完成 HTTP 解析的 origin-form Target（路径和原始查询），单读 Body，非空缓冲读到 0 表示 EOF，读后释放。头按 ASCII 忽略大小写，多值保序，Set-Cookie 逐条转交。Output 由宿主管理，WriteAsync 完成前借用缓冲。Endpoint 标记应用在与 HttpHandler 同签名的可访问静态方法，每方法一个。以生成器角色 Routes、所有者 @assembly 增量生成 `Kx.Generated.HttpRoutes.Create()` 返回按模板、方法、操作名 ordinal 排列的 HttpRoute[]，仅引用标记的方法。手写列表经同一建表规则。静态检查冲突，运行期只在构造时复制表和建只读段树，每次请求不做程序集搜索。

## 路由和内容决策

1. 检查 Method 为大小写敏感的 HTTP token。输入头总计上限 32768 UTF-8 字节（每对名称和值加 4），超过为 431。原始目标上限 8192 字节，超过为 414。非法控制字符、重复 Authorization/Content-Type、互相矛盾的长度、非法 UTF-8、错误转义或片段符 `#` 返回 400。宿主负责线路帧完整性，适配器记录已规范化的输入边界。
2. 模板仅支持根路径、ASCII 字面段 `[A-Za-z0-9._~-]+`、完整的 `{name}` 非空段，name 为 ASCII 标识符且同模板唯一。路径先按斜杠分段，逐段严格百分号解码一次，禁止解码后的斜杠、反斜杠、NUL、控制符和点段。保留大小写及尾斜杠差异，连续空段不折叠。查询以 & 分项，在首个 = 拆分，`+` 保持加号。最多 128 项，超出为 400，重复键保留次序。需要单值的标量重复则 400。
3. 仅选完整匹配，按从左到右首个差异处字面量胜参数，再挑方法。无候选 404，同模板形状同方法重复为 KXHTTP001，即使形参名、媒体类型不同也不允许。非法模板和方法为 KXHTTP002，错误处理器签名为 KXHTTP003。手写表对应 `http.conflict`、`http.template`，null 参数按 BCL 处理。
4. 支持 GET、HEAD、PUT、POST、PATCH、DELETE。OPTIONS 由路由器直接返回 204 和 Allow，按 ordinal 排序，包含 OPTIONS，仅在允许 GET 时补隐式 HEAD。未命中方法为 405 并带同一 Allow。显式 HEAD 优先，回退 GET 时保留响应元信息但禁止传出正文，不枚举 SSE。跨站授权头仅由显式入口策略添加，OPTIONS 不自动授权。
5. Consumes=null 表示无请求体，非空为 400。指定时仅接受匹配的单一 type/subtype，JSON 字符集缺省或 UTF-8，失败 415。Produces 为单一媒体类型。Accept 缺省视为 `*/*`，按精确、`type/*`、`*/*` 的具体性选中最高层，再取同层最高 q。最高层 q=0 或无匹配为 406，非法 q 为 400。仅支持无参数或 UTF-8 字符集媒体声明及 q，额外约束不匹配。设置 `Vary: Accept`。
6. 由组合根注入 HttpAdmission，不能省略。按操作名、可信路由资源及宿主凭据调用 Security，得到已验证上下文。公共操作也须显式标识。批次的每一项和受保护流的每次写入前，由组合根使用当前 TraceId、Cancellation、DeadlineUnixMs 创建匿名上下文重新核验，并确认主体和租户未改变。拒绝后不调用 handler。Webhook 校验由此层对上限 1 MiB 原始字节执行，使用已验证的外部库；需要重读时只交给 handler 一次只读副本。JSON 端点先以一次受限读取构造不可变缓冲，为授权与实际 handler 各提供单读视图，避免二次读取宿主。普通 JSON 读取累计上限 1 MiB，声明超限立即 413，未知长度在读到 1048577 时停止。原始流式上传仅对显式 `application/octet-stream` 开启，累计上限 64 MiB，逐块转发，超限必须撤销暂存，完成前不发布对象。
7. 绑定后执行 Validation，再按组合根顺序进入服务，端点只调用 Start 和 Write。Router 拥有 Finish/Abort 及 Body.DisposeAsync。批处理为显式 POST 端点，JSON 数组 1..32 项，整体仍限 1 MiB。只允许单一已声明操作的同型输入，逐项重新授权、验证和串行调用。有业务错误仍按输入顺序返回 200 的 `[{status,value},{status,error}]`，外层解析或授权失败整批拒绝。不承诺跨项事务。默认不重试 POST、PATCH 或 Webhook，不代签请求。

## 响应状态与错误

Start 恰好一次，未启动就正常返回补 204。已提交后不得改状态或头，204、304 禁止写体。HEAD 在适配器处丢弃体且不能伪造 Content-Length。失败前后分界取决于 Started，已启动一律中断并记录已发字节数，未启动写 [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html) `application/problem+json`，字段 type=about:blank、title=固定原因短语、数值 status、code 与 traceId。Validation 仅额外给出路径和规则码。不发送原始异常或用户令牌。错误默认 Cache-Control: no-store。

| 条件 | HTTP 裁定 |
| --- | --- |
| 路由或内容失败 | 沿用上节数字，code 按 400/404/405/406/413/414/415/431 依次取 http.bad_request、http.not_found、http.method、http.accept、http.too_large、http.target、http.media、http.headers |
| security.unauthenticated / security.forbidden / security.unavailable 或 validation.unavailable | 401 并附受信任的 WWW-Authenticate 挑战（默认 Bearer，失效凭据另带 error="invalid_token"）/ 403 / 503 |
| validation.invalid 或 rpc.payload / streaming.cursor 或 unsupported / streaming.expired | 400 / 400 / 410 |
| core.deadline_exceeded / 断线取消 / 其余异常 | 本地预算耗尽 503，显式 `http.gateway_timeout` 归 504；断线只 Abort；未知错误 500 http.internal |
| 条件写失败 / 资源冲突 / 限流 | 412 http.precondition / 409 http.conflict / 429 http.throttled |

默认所有输出 no-store。显式支持缓存的 GET 或 HEAD 由 handler 返回 ETag 和 private, max-age=0, must-revalidate。只对授权后的同一表示做 If-None-Match 弱比较，匹配返回 304，保留 ETag、Vary 与缓存头。写入端 If-Match 仅强匹配，须把版本条件带进同一原子写，条件不满足 412。若存储能力缺失，禁用该写端点的注册，禁止先读后无条件写。参见 [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html) 和 [RFC 9111](https://www.rfc-editor.org/rfc/rfc9111.html)。

## SSE 与 Worker 桥

`Kx.Http.Sse.SseWriter.WriteAsync<T>(IAsyncEnumerable<StreamEvent<T>> source, Func<T,string> format, IHttpOutput output, IClock clock, KxContext context) → Task` 为静态方法。format 返回一份 JSON 值，校验单一完整值，拒绝裸换行。先通过 StreamPump.Guard 取首项并编码，空流也启动 200。发 text/event-stream; charset=utf-8、Cache-Control: no-store。每项采用下列格式，LF 分行，空行提交，无 Cursor 则省略 id。sequence 是无前导零的十进制字符串。单帧上限 65536 字节，包含头和分隔符。逐次 await 写出再 Move，默认不发送探活。收到上游注释探活时不改变游标，不计业务项。正常结束追加 `event: kx.end\ndata: {}\n\n`，保留该 Kind 且禁止业务使用。客户端收到后主动关闭，缺少该标记的 EOF 视为中断。已发送后出错直接 Abort，不伪造尾帧。Last-Event-ID 只传给显式恢复端点，缺省或空值按首次请求，其余调用 ReadAfter，普通端点拒绝恢复。

```text
event: item
id: c7
data: {"sequence":"1","value":{"s":"A\nB"}}

```

`Kx.Http.Sse.SseReader.ReadAsync<T>(IHttpBody body, Func<string,T> parse, KxContext context) → IAsyncEnumerable<StreamEvent<T>>` 读取相同约定，parse 仅接收 value 的 JSON。按 [WHATWG SSE](https://html.spec.whatwg.org/multipage/server-sent-events.html) 处理跨块 UTF-8、起始 BOM、CR/LF/CRLF、注释、多行 data、id 持续和空值重置。按 64 KiB 限制单事件，未结束帧不交付。仅交付有 data 的业务项，禁用自动重连，读错报 `http.sse`，结束后释放 body。通用 EventSource 可消费服务端输出，此 reader 专用于 Kx 的事件内容约定。

`Kx.Cloudflare.Http.CfHttpBridge.DispatchAsync(HttpRouter router, string method, string target, IReadOnlyList<HttpField> headers, ICfBody body, IHttpOutput output, KxContext context) → Task` 静态包装 ICfBody。实际 SharpFlare 宿主入口转发请求方法、URL 中可见的路径和查询，保留重复值，基于 [CfBodyStream](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Http/CfBodyStream.cs) 异步读。仅在宿主层使用 [Streams](https://developers.cloudflare.com/workers/runtime-apis/streams/)。Start 先让宿主取得可返回的 Response 与 readable，再由 producer 逐片等待 writable，避免等到流完才返回首字节。若只有 [CfResponse.ServerSentEvents](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Http/CfResponse.cs) 的结构化 writer，则在宿主逐帧拆为 event/id/data 一次输入，禁止二次格式化完整帧。未通过原始流输出测试时仅声明已验证的单次与 SSE 能力。

## 上游核读 · 2026-12-23

Spring Framework 稳定 [v7.1.1](https://github.com/spring-projects/spring-framework/tree/e800fef560027f0508e7c82af2115d7efa446e13)，主线 [WebFlux handleNoMatch](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-webflux/src/main/java/org/springframework/web/reactive/result/method/RequestMappingInfoHandlerMapping.java) 分层匹配方法、输入与输出类型。Kx 收紧路径段边界，不支持 Ant glob 和 matrix 参数。[SSE writer](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-web/src/main/java/org/springframework/http/codec/ServerSentEventHttpMessageWriter.java) 使用逐项刷新，Kx 用每帧一次 WriteAsync 对应。SharpFlare 稳定 [v0.2.1](https://github.com/sebastienros/SharpFlare/releases/tag/v0.2.1)，上文源码为主线 1563d5d，主线 API 必须在实际锁定包重新核实。

## 编码边界和终止判定

**入站。** 按 UTF-8 字节计量，禁用替换字符回退。普通 JSON 不接受 BOM，Content-Encoding 仅允许缺省或 identity，错误为 415。宿主只能提供已解压的数据时必须同时移除旧编码及长度，基于可见字节重新限额。声明内容长度与可见正文不一致为 400。先做大小和 framing 检查，再执行授权；未授权请求不进入业务 DTO 解码器。资源授权必须提前抽取字段时只运行固定字段读取器，拒绝重复 ID 或不同编码的等价重复键。路径与查询中的百分号解码器不把 `+` 变为空格。禁止跨 Webhook、RPC、SSE 或普通端点共享按请求可变的序列化配置。

**出站。** `IHttpOutput.StartAsync` 提交状态和头，Started 由 false 变 true 的时刻是宿主接受此提交的时刻。写入前格式错误仍可回确定错误响应。提交结果不明则只能 Abort，不能尝试发第二个响应。只在状态和正文都合法且未断开时 Finish。输出未提交且不能格式化服务结果时用预制的安全 500 problem，若连预制体也不能写则 Abort 一次。错误实例示例为 `{"type":"about:blank","title":"Bad Request","status":400,"code":"rpc.payload","traceId":"11111111111111111111111111111111"}`。就算用户输入含换行或引号也不得出现在 title。验证失败附加 `errors:[{"path":"/a~1b~0c/2","code":"required"}]` ，截断位仅供内部观测。

**SSE 读取分两层。** 底层按行处理，UTF-8 BOM 只接受流头一次。将首个冒号后至多一个 ASCII 空格移除，多段 data 之间补 LF，注释不产生 data，空行提交。id 缺失沿用上次，空 id 重置，包含 NUL 的 id 行按标准忽略。上层读取业务事件时要求显式 event，data 仅含一个对象，必须各有一个 sequence 和 value，拒绝未知、重复及错类型字段。继承的 id 若重复上个业务游标由 Streaming 拒绝，不能当作新持久位置。遇 kx.end 只接受空 JSON 对象，不调用业务 parse，不推进序号和游标，立即结束读取并释放。SseReader 只解帧，调用侧统一包一层 StreamPump.Guard 检查业务顺序。无尾帧 EOF、无效 UTF-8、截断 JSON、超长和传输中断报 `http.sse`。在 RPC 客户端，前述错误映射为 `rpc.interrupted`，已交付项保持原样。

| 容量控制 | 计数单位及释放点 |
| --- | --- |
| 请求体 | 限额包含 JSON 中的空白。按 8192 字节分块读取，最后一次至多取剩余额度加 1，检测越界后先停止读取再释放。START 前未完成的超限上传撤销临时对象 |
| 单个 SSE 帧 | 从前一空行结束后第一个字节至本次空行的最后一字节，包括换行、注释、id、event 和 data。流首 BOM 单独消耗。越界立即中止，不等到下一个 LF。跨块仅保留一条受限帧和至多 3 字节未完 UTF-8 前缀 |
| 单帧生产 | 先验证 Kind 与 Cursor，再调用一次 format，使用严格 UTF-8 对完整帧计长。嵌入 JSON 字符串的换行用反斜杠加 n，不得输出原始 LF。额度不足不得写半帧。生产首项超限时发 500 http.internal，后续超限时只 Abort |

## 调用边界和失败收口

* 一次请求只选择最优路径形状。该形状没有目标方法就返回 405，禁止退回权限不同的参数路由。空查询串零项，非空串逐项严格解码，空键或空项拒绝，缺等号视为空值。预检由宿主在已登记的 Origin、方法、请求头白名单内回答，动态返回 Origin 时合并 Vary: Origin，未登记不得给跨域许可。普通 OPTIONS 只返回能力。GET 回退 HEAD 时，text/event-stream 在授权成功后由 Router 直接回 200、声明媒体和 no-store，handler 调用零次。显式 HEAD 必须自行提供元数据。
* JSON 只在入口读取宿主一次。每次 admit 用同一不可变输入的新只读视图，退出即关闭视图。上传入口授权只使用可信路由参数，禁止读取上传字节。对 SSE，Router 包装输出，首次 Start 前、每次 Write 前重验，包括尾帧。凭据来自宿主，不能从上次已绑定身份推导。任一次身份变化或拒绝即停止。SseWriter 只负责 Start、Write 和释放枚举器，失败抛给 Router。全程只能由 Router 启动一次终结流程，Finish 本身失败且宿主未确认完成时尽力 Abort 一次，禁止补响应。断开或传输取消只 Abort；仅业务预算耗尽且尚未提交时，使用仍有效的宿主写预算和断线 token 发送固定 503，不能重开业务预算。无独立可用写预算时只 Abort。请求体释放失败不覆盖最初异常，不改已完成响应。
* 批处理由显式 handler 在外层获准后先解析全数组，逐项预检资源权限，任意拒绝整批无副作用。执行前逐项复验以处理撤权，已开始执行后的单项拒绝或验证失败仅生成该项的 status 和 error（值为公开错误码），继续下一项。成功项包含 status 与 value，空结果为 null。断线、全局预算耗尽或未知提交结果终止整批，不自动继续。
* 普通 HTTP 验证器由应用映射为 `public sealed record HttpValidationIssue(string Path,string Code)` 和 `public sealed class HttpValidationException : Exception`，后者构造 `HttpValidationException(IReadOnlyList<HttpValidationIssue> errors,bool truncated)`，同名首字母大写只读属性，复制 1..32 项，truncated 为真要求 32 项。路径与码按 [Validation](validation.md) 的 RFC 6901、2048 单元和 48 字符规则复核，非法构造抛 ArgumentException。Router 仅对该异常投影 400 validation.invalid 与 errors。完整 problem 编码上限 16384 字节，超出从末尾移除完整错误至符合限制，记录截断，不返回原值。普通 validation.invalid 无明细，validation.fault 统一 500 http.internal。Bearer 语法错误在入 Gate 前报 400，缺凭据与凭据失效均为 401，只有后者附 invalid_token。
