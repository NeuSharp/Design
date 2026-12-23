# Cloudflare · 运行时绑定和管理客户端

运行时只接收当前调用可使用的绑定。管理端单独处理有权限的 REST 请求。两者互不回退。不存在必须加载所有宿主资源的 Kx.Cloudflare 总包。

## 包与入口

* `Kx.Cloudflare.Abstractions` 和 `Kx.Cloudflare.SharpFlare` 的数据库部分归 [SQ-PORTS、SQ-BRIDGE](../sqlite/runtime/cloudflare.md#package-boundary)，本模块只消费通过验收的契约。已有 D1 和 DO SQLite 执行器不依赖新增 Runtime。
* `Kx.Cloudflare.Runtime` 引用 Abstractions，net10.0，只含 BCL 端口。使用 `Kx.Cloudflare.Runtime.SharpFlare` 接入真实 SharpFlare，后者引用 Runtime 与既有 Cloudflare.SharpFlare。使用对应宿主资产，桌面不提供隐式模拟实现。具体业务桥归 Http、SignalR、Messaging、Execution、Cache、Configuration、AI 和 Providers。管理包只引用 Core，不进入 Worker 默认图。
* 以下签名按单个绑定传递。禁止把整个 env 放进服务定位器。组合根从部署清单按固定的名称、资源类型和权限建立当前调用可用的端口。数据库句柄使用旧工厂。其余绑定由实现包的请求级 `RuntimeBindings` 实例提供工厂，名称与返回接口去掉 ICf 后一致，例如 `ICfQueue Queue(CfQueue queue)`、`ICfKv Kv(CfKvNamespace kv)`、`ICfAlarm Alarm(CfDurableObjectStorage storage)`、`ICfR2 R2(CfR2Bucket bucket)`。有多个同类资源时逐个调用工厂，不能按用户输入查 env。

实现包 `sealed class RuntimeBindings : IAsyncDisposable` 的构造函数接收 `(string invocationId, IReadOnlyList<string> variables, IReadOnlyList<string> secrets, IReadOnlyList<string> models, IReadOnlyList<string> gateways)`。invocationId 由宿主入口分配，须在当前 Worker 实例内唯一。四份清单只含允许的名称，逐项复制并拒绝空名、重复项以及变量与秘密交集。每次 fetch、queue、alarm、socket 事件各新建一个实例，所有响应流关闭且待定调用结束后释放。所有绑定均借用，入口在 RuntimeBindings.DisposeAsync 完成之后再释放原生对象。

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
    void Ack(string id);
    void Retry(string id, int delaySeconds);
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
public sealed class CfPortException(string code, Submission submission) : Exception(code) {
    public string Code { get; } = code;
    public Submission Observation { get; } = submission;
}
```

[对象端口 ICfR2](providers.md) 也在 Runtime，Providers 模块只实现消费端，云团队拥有端口和 SDK 桥。拒绝理由固定为 `cloudflare.unsupported`、`cloudflare.invalid`、`cloudflare.expired`、`cloudflare.overlap`、`cloudflare.denied`、`cloudflare.malformed`、`cloudflare.transport`。按缺能力、参数错误、租约过期、重叠、权限、返回结构、传输分类。调用前取消抛原 token 的 OperationCanceledException。写入已发出则等待真实 settlement。明确拒绝且确认未执行归 NotSubmitted，成功响应归 Accepted，失联或不明归 SubmittedUnknown。返回 Submission 的 API 对已发送且结论不明直接返回该值，其他方法抛 CfPortException。未获得成功响应不能宣称操作完成。数据库仍使用六态 [CloudflareObservation](../sqlite/runtime/cloudflare.md#failure-evidence)。

## 资源与差异处理

1. SDK 包装按调用创建，登记 `(generation, invocation, handle, owner, state)`。Pending → Open → Closing → Closed。执行前验证调用归属、有效代和权限，逸出对象的再次调用直接失败。最后一个待定调用结算后逆序释放自有资源，借用者不释放底层 DO storage 或原始 env。清理失败不覆盖首个故障。仅保留调用不变的静态配置和生成表，禁止共享当前用户、绑定对象、Promise 或 IO 流。
2. 每个 body 单读者，非空缓冲，单次未完成读取上限 1，0 表示 EOF。取消或 DisposeAsync 关闭底层 reader 一次。请求体由调用方持有直到发送结束，响应体转交调用方。服务绑定只接收以 / 起始的相对路径，拒绝双斜线、反斜线、换行及任意目标主机，头字段保留顺序和重复项，不自动透传认证字段。R2、大响应和 AI 流不得在适配器内聚合整包。
3. Vars 和 Secrets 按互斥静态清单区分，合法缺失返回 null，错类别拒绝。KV 读空数组与缺失分离，TTL 最少 60 秒，过期和失效只声明最终一致。模型、Gateway 和向量索引使用部署名白名单，消息负载只携带业务数据。实现包的 `RuntimeBindings.Ai(CfAi? model, IReadOnlyDictionary<string,CfVectorizeIndex> indexes)` 返回 `ICfAi`，复制按 ordinal 唯一的索引映射，借用绑定且只活到本次调用结束。RunAsync 仅使用模型绑定，QueryAsync 仅按精确别名选取 Vectorize 绑定。请求的绑定缺失直接报 cloudflare.unsupported，别名不在清单则报 cloudflare.denied。[CfAi 公开方法](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Bindings/CfAi.cs#L68-L155) 不接受 Gateway 选项。gateway 非 null 时必须验证带 Gateway 参数的宿主桥已启用，否则在模型调用前报 cloudflare.unsupported，不能忽略配置改走直连。未开放的检索、Hyperdrive、TCP、AI Search、邮件及多媒体操作无默认绑定、无隐式公网替代。新增提供者以单独 operation、版本和能力测试进入。
4. 队列按 bytes 精确快照。单条可复用 SharpFlare SendBytesAsync。批次需证明原始字节语义，不能把 RawJsonBody 当二进制；不满足时用单次 sendBatch 的薄桥，禁止改为多次发送。首投 Attempts=1，逐条仅允许 Open → Ack 或 Retry。重复决定、未知 ID 和交叉批次失败。返回成功前逐条决定，不依赖整批隐式 ack。Cron 时间来自事件，DO 只有一个 Alarm，设置替换旧值，缺失返回 null，唤醒后重新读取持久化任务。
5. Workflow 的 Start、Status、Terminate、SendEvent 分别绑定 create、get 后 status、terminate、sendEvent。payload 传 `{v:1,base64:<标准带填充编码>}`，工作流定义必须显式接受该 schema，拒绝未知版本、重复字段、非规范填充或包含空白的编码，状态返回原字符串，未知状态按不可推进处理。不把 Worker 函数伪装成 [WorkflowEntrypoint](https://developers.cloudflare.com/workflows/build/workers-api/)。未证实桥存在时四项关闭。DO socket 使用休眠 API，保存最多 1024 字节的版本化会话引用。缺少 attachment 方法时仅允许专用宿主桥，经持久化与真实唤醒测试再开启。唤醒始终重新授权。
6. SharpFlare 已有的公开方法优先。薄桥仅补绑定缺口，通过输入清单裁剪并以 `kx_cf_runtime_v1_` 前缀隔离导出。共享同一 Worker 时，与原数据库 companion 各注册一次，通过入口统一组合，禁止两方分别重写 shim。ABI、导出或能力不匹配即在调用前拒绝。[双工具链](wasm.md) 逐能力复测。

## 管理端

`Kx.Cloudflare.Management` 首批固定 R2 bucket 分页清单。其余 API 按同一公开 schema 生成机制逐个加入，不发布“所有 API 已支持”的总开关。

```csharp
public sealed record Bucket(string Name, string? Location, string? StorageClass);
public sealed record BucketPage(IReadOnlyList<Bucket> Items, string? Cursor);
public interface IBucketAdmin {
    Task<BucketPage> ListAsync(string accountId, string? cursor, int limit, KxContext context);
}
public interface IManagementTransport {
    Task<ManagementReply> GetAsync(string pathAndQuery, KxContext context);
}
public sealed record ManagementReply(int Status, string? RetryAfter, ReadOnlyMemory<byte> Json);
```

`BucketAdmin(IManagementTransport transport, IClock clock)` 先检查截止，限制 1..100、32 位十六进制 accountId，cursor 逐字节 UTF-8 编码一次。固定 [GET /accounts/{account_id}/r2/buckets](https://developers.cloudflare.com/api/r2/buckets/methods/list/) 和查询 per_page、可选 cursor。传输层只连配置好的 Cloudflare client/v4 根，采用仅清单读取权限的令牌，禁止重定向和记录凭据。仅消费 success=true 且有 result.buckets 的响应，下一页读 result_info.cursor。若宣称有更多但无新游标则失败。管理端错误抛 `ManagementException(KxError error, int? retryAfterMs) : Exception(error.Message)`，公开只读 Error 和 RetryAfterMs。429 错误码为 `cloudflare.rate_limited`，Retry-After 取十进制秒乘 1000 或 HTTP-date 减 clock 当前 UTC 毫秒并截到非负数，正值溢出饱和到 int.MaxValue。仅在等待值合法时设 Retryable=true。缺失或解析失败返回 null 并禁止自动重放。应用组合根使用 [Resilience](resilience.md) 时，先释放失败响应，再以 ReadOnly 调用规约返回 `new Attempt<BucketPage>(null, ex.Error, Observation.Unknown, ex.RetryAfterMs)`。仅允许在预算内重试 GET，Management 不引用 Resilience，客户端默认不重试。401/403 不重放，未知字段忽略，缺少 name 或非法响应报 malformed。管理端错误映射 KxError，绝不进入绑定的 Submission 通道。

### 管理响应的线格式

固定 API 路径版本 v4，客户端本地契约 `r2.buckets.list/1`。版本来自入口及请求清单，不要求服务端添加 Kx 字段。后续 incompatible 形状用独立解码器和消费测试。禁止通过试错调用下一版本。请求使用无 body 的 GET，Accept 为 application/json，传输层每次从受信配置获取只读 Bearer 凭据，路径前缀 `/accounts/`，accountId 规范为小写，后缀 `/r2/buckets?per_page={十进制}`。cursor 缺省时省略，存在时附加 `&cursor=` 和不含加号替代的 RFC 3986 组件编码，仅 ASCII 字母、数字、负号、点、下划线、波浪号保留，其他字节为大写百分号转义。只支持默认 jurisdiction，不请求跨辖区合并。

1. 按状态优先分类。200 以外的 2xx、重定向为 cloudflare.malformed，401/403 为 denied，429 按上节处理，其余 4xx 为 invalid，5xx 或无响应为 transport。失败响应不反序列化供应商 message，不把错误正文带入 Exception。取消按 Core 处理。仅 200 进入数据解析。
2. 传输端在解压后限 1,048,576 字节，在超过上限的首字节立即关闭响应，不能无上界缓冲后判长。用严格 UTF-8 的 Utf8JsonReader 单次前向读取，深度上限 32，不接受 BOM、注释、末尾逗号、尾部第二个值、无效代理项和相同对象内任何解码后重名的键。每个对象最多 128 键，键区分大小写并按 ordinal 比较。未知字段消费完整嵌套值并执行同等结构限制，不保存未知内容。无动态字典映射 DTO、运行时类型名或反射。
3. 根必须是对象，success 必须是布尔 true，errors 若存在必须为空数组，messages 若存在必须是数组，不读取其中内容到诊断。success=false 或 errors 非空固定 cloudflare.provider，不交付局部结果。result 必须是对象，buckets 为 0..limit 个对象。按响应顺序产生只读数组，name 为非空、无控制字符、最多 256 UTF-8 字节的字符串，重复名称拒绝整页。location 与 storage_class 缺失或 null 映射 null，其他仅允许长度 1..128 字节的字符串，未知枚举值逐字保留。creation_date 和 jurisdiction 不进入此版 DTO。只认 [storage_class 线字段](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/r2/buckets/buckets.ts#L263-L295)，不做 camelCase 猜测。
4. 可选 result_info 必须为对象。cursor 缺失、null 或空字符串表示结束，其余必须是不含控制字符的 1..4096 UTF-8 字节字符串，不做预解码。不允许与本次输入相同。若出现 is_truncated 布尔标记，必须与游标是否存在一致。分页客户端 `BucketAdmin.Pages(string accountId, int limit, KxContext context)` 返回 `IAsyncEnumerable<BucketPage>`，按需拉下一页，拒绝任一已见游标及第 1025 次请求。枚举器取消与 context 通过 Core.Link 合并，退出即释放。回环和超限报 cloudflare.cursor，其他结构违规为 cloudflare.malformed。

### 薄桥计量

实现包增加 `RuntimeBindings.Snapshot() → IReadOnlyList<BridgeStats>`。不可变 `BridgeStats(string Operation, long Dispatches, long Completions, long Unknown, long BytesIn, long BytesOut, long Copies, long LiveHandles, bool Overflow)` 按静态 operation 名 ordinal 排序。每个请求内按操作合计，非用户可控名称。可在 DisposeAsync 后读取最终快照。计数饱和到 long.MaxValue 后置 Overflow。派发前失败不计提交，实际调用宿主时 Dispatches 加一。每次已派发操作首次终止时计一次 Completions，包含失败，无法确认提交者另计 Unknown。重复回调不得加计。字节只含跨边界的数据区，入站为宿主到托管，出站为托管到宿主，字符串以 UTF-8 计算，不计协议头和句柄。Copies 只统计薄桥显式执行的缓冲复制次数，不推断 SDK 内部开销。LiveHandles 只跟踪本次拥有的资源，最终为零。

快照是性能证据，不是计费输入。[Usage](usage.md) 的实测值只由组合根根据供应方已验证计量记录写入，使用原始事件 ID 和时间戳。同批消息的单次 Dispatches 不等于消息条数，网络耗时不等于 CPU。没有可核验的计费项即保持缺测。诊断事件只保留静态 operation、计数和错误码，禁止原始别名、游标、账号、模型提示和凭据。两种消费均不增加宿主包依赖。

## 研究基线 · 2026-12-23

* SharpFlare [0.2.1](https://github.com/sebastienros/SharpFlare/tree/88b9809fc8d9d5eebc8f53dede2d2a9756c38941)，主线 [CfQueue](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Bindings/CfQueue.cs#L136-L178) 和 [DesktopTestingFakesTests](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/tests/SharpFlare.Tests/DesktopTestingFakesTests.cs#L34-L203) 的 Vars、AckRetry、Alarm 对应 CF1/2/3。假实现只验证参数和路由。
* workerd v1.20261221.1 [queue/calls](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/tests/queue/calls.js) 的 bytesBodies、bufferDetachment、delaySeconds、responseErrors 对应 CF2。结合 [逐条确认规则](https://developers.cloudflare.com/queues/configuration/batching-retries/) 和 [DO WebSocket](https://developers.cloudflare.com/durable-objects/best-practices/websockets/) 区分默认宿主行为和框架的严格状态检查。
* Cloudflare TypeScript v7.5.0 [BaseBuckets.list](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/r2/buckets/buckets.ts#L132-L150) 会抽取 result。[上游列表测试](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/tests/api-resources/r2/buckets/buckets.test.ts#L54-L79) 标为 skip，CF5 必须独立验证完整响应中的分页信息，避免只保存 buckets。
