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
    public Task DispatchAsync(HttpInput input, IHttpOutput output, KxContext context,
        KxContext? errorWriteContext = null);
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
6. 由组合根注入 HttpAdmission，不能省略。按操作名、可信路由资源及宿主凭据调用 Security，得到已验证上下文。公共操作也须显式标识。批次的每一项和受保护流的每次写入前，由组合根使用当前 TraceId、Cancellation、DeadlineUnixMs 创建匿名上下文重新核验，并确认主体和租户未改变。拒绝后不调用 handler。Webhook 校验由此层对上限 1 MiB 原始字节执行，使用已验证的外部库；需要重读时只交给 handler 一次只读副本。JSON 端点先以一次受限读取构造不可变缓冲，为授权与实际 handler 各提供单读视图，避免二次读取宿主。普通 JSON 读取累计上限 1 MiB，声明超限立即 413，未知长度在读到 1048577 时停止。原始流式上传仅对显式 `application/octet-stream` 开启，累计上限 64 MiB，获准后逐块写入暂存，核实 EOF 前不发布对象。
7. 绑定后执行 Validation，再按组合根顺序进入服务，端点只调用 Start 和 Write。Router 拥有 Finish/Abort 及 Body.DisposeAsync。批处理为显式 POST 端点，JSON 数组 1..32 项，整体仍限 1 MiB。只允许单一已声明操作的同型输入，逐项重新授权、验证和串行调用。有业务错误仍按输入顺序返回 200 的 `[{status,value},{status,error}]`，外层解析或授权失败整批拒绝。不承诺跨项事务。默认不重试 POST、PATCH 或 Webhook，不代签请求。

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
* 普通 HTTP 验证器由应用映射为 `public sealed record HttpValidationIssue(string Path,string Code)` 和 `public sealed class HttpValidationException : Exception`，后者构造 `HttpValidationException(IReadOnlyList<HttpValidationIssue> errors,bool truncated)`，同名首字母大写只读属性，复制 1..32 项，truncated 为真要求 32 项。路径与码按 [Validation](validation.md) 的 RFC 6901、2048 单元和 48 字符规则复核，非法构造抛 ArgumentException。Router 仅对该异常投影 400 validation.invalid 与 errors。完整 problem 编码上限 16384 字节，超出从末尾移除完整错误至符合限制，记录截断，不返回原值。普通 validation.invalid 无明细，validation.fault 统一 500 http.internal。Bearer 语法错误在入 Gate 前报 400，缺凭据与凭据失效均为 401，只有后者附 invalid_token。
