# Cloudflare.Management · 独立的只读资源目录

## CM01 · 运营人员按权限核对部署资源

运营工具只引用 `Kx.Cloudflare.Management → Kx.Core`。用账户 A 的只读凭据列 R2 桶，翻到第二页前撤销权限，第二页必须零发送。恢复权限后发起全新扫描，只有完整结果可替换上一份目录。无需安装 Worker、SQL、对象存储、HTTP 服务端、序列化生成器或计费模块。桌面托管和 NativeAOT 分别验收，真实服务授权另验。没有管理权限的 Worker 仍能按绑定正常读取对象。

```csharp
using var client = new ManagementTransport(grants, clock);
var inventory = new BucketAdmin(client, clock);
var pending = new List<Bucket>();
await foreach (var page in inventory.Pages(accountId, 50, verified))
    pending.AddRange(page.Items);
// 仅自然读完并通过调用方的发布前检查后交付。
return pending.AsReadOnly();
```

示例省略 using 和调用方法。此处 grants、clock、accountId 和 verified 来自受信宿主，分别为下文的授权端口、IClock、固定账号和 KxContext。业务只注入所需的 Admin。自动翻页的扫描拥有临时集合，失败、break 或取消均不得发布已读前缀。

**E21 的隔离线。** 从 [minimal 模板](boot.md) 的桌面宿主为运营工具显式安装管理包，仅在 app 切片注入本地只读传输。最小 Worker 的独立清单只取 [CF9](cloudflare.md) 的端口依赖。两份还原不共享输出、凭据或全局注册。把管理包直接或间接放进 Worker 清单必须在启动前失败。管理测试只比较清单，无须构建或启动 Worker。

## 公开契约

`Kx.Cloudflare.Management` 收录 R2、DNS、Workers Routes、Access、WAF、Workers 指标与受限的账户用量读取。后续资源逐项登记版本化 schema 与离线向量，不发布“所有 API 已支持”的总开关。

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

### 传输、授权与撤销

命名空间 `Kx.Cloudflare.Management`。BucketAdmin、ResourceAdmin、WorkerAnalytics 都是 public sealed，按下文构造，借用传输和时钟。三个类直接实现对应接口。默认实现只依赖 BCL 和 Core。自定义 transport 也要通过相同的 CM01 向量，业务方法不接收凭据。

```csharp
public interface IManagementGrants {
    ValueTask<string?> BearerAsync(string operation, string resourceId, string? script,
        KxContext context);
}
public sealed class ManagementTransport : IManagementTransport, IAnalyticsTransport, IDisposable {
    public ManagementTransport(IManagementGrants grants, IClock clock);
    // 实现两接口的全部方法和 Dispose()。
}
```

* 宿主按 `(management, resourceSlot, operation, version=1, target)` 建表。resourceSlot 只映射一个已批准的账户或 zone、授权脚本和凭据句柄。target 绑定编译版本与环境。重复、跨平面、两个槽映射同一操作同一资源、缺必要权限时拒绝注册。表和凭据不进入部署到 Worker 的任何资源。operation 固定为 `r2.buckets.list`、`dns.list`、`routes.list`、`access.list`、`rulesets.list`、`analytics.workers`、`usage.read`，分别对应下文七个方法。R2 配置仅选 [Workers R2 Storage Metadata Read](https://developers.cloudflare.com/api/r2/buckets/methods/list/)。
* 默认 transport 的 REST 端口只接受本页路径模板。先按原始字符串核对前缀、参数顺序、次数和取值，重新编码后必须逐字符相同。拒绝额外参数、完整 URL、非规范编码、反斜杠、路径穿越和片段。GraphQL 仅由 QueryWorkersAsync 写固定查询。校验失败为 cloudflare.invalid。无匹配操作资格为 cloudflare.unsupported，作用域不符为 cloudflare.denied。内部构造请求前检查停止，再调用 BearerAsync 一次，参数为静态操作、规范小写资源 ID 和已授权脚本（非分析请求传 null）。宿主实现须逐次核对操作员、资源与该项实时资格，缺资格抛 ManagementException，授权拒绝时返回 null。空白、换行或无令牌一律 denied，不发送。取令牌后再次检查停止。每页、每个二分窗口独立执行，禁止按请求复用已撤销授权。
* ManagementTransport 拥有一个长期复用的 HttpClient，关闭自动跳转、Cookie 和默认凭据。HttpClient.Timeout 取 InfiniteTimeSpan，单次传输以 30 秒和剩余调用预算的较小者作为上限。合并调用取消与定时器，传给发送、解压和每次读取。触发先检查调用取消和绝对截止，均未发生时本地超时为 cloudflare.transport，退出释放定时器与链接。使用每次新建的 HttpRequestMessage 设置 Bearer，固定 HTTPS origin，不修改共享请求头。用 ResponseHeadersRead、显式 gzip 或 identity 单层解压、限长读取，未知编码按 malformed。非 200 仅保留状态与 Retry-After，响应体不解析。响应、内容流与请求在返回或异常前释放一次，返回字节由本次调用独占。按 Core 复查调用取消与截止，读取失败不交付半页。关闭时宿主先停止接收并等待在途调用，再 Dispose 一次。默认关闭重试，REST 与分析不共用错误信封。传输异常转静态安全错误，禁止把内层异常、原始正文、脚本、令牌或完整地址带入日志和返回对象。
* 只有已授权资源清单可送到操作员视图。实时健康检查、路由分配、对象数据面、数据库管理、写权限及费用入账均无隐式入口。Analytics、Usage 和 Access 权限互不推导。缺失真实授权记录的操作保持未验证。

### 管理响应的线格式

固定 API 路径版本 v4，客户端本地契约 `r2.buckets.list/1`。版本来自入口及请求清单，不要求服务端添加 Kx 字段。后续 incompatible 形状用独立解码器和消费测试。禁止通过试错调用下一版本。请求使用无 body 的 GET，Accept 为 application/json，传输层每次从受信配置获取只读 Bearer 凭据，路径前缀 `/accounts/`，accountId 规范为小写，后缀 `/r2/buckets?per_page={十进制}`。cursor 缺省时省略，存在时附加 `&cursor=` 和不含加号替代的 RFC 3986 组件编码，仅 ASCII 字母、数字、负号、点、下划线、波浪号保留，其他字节为大写百分号转义。只支持默认 jurisdiction，不请求跨辖区合并。

1. 按状态优先分类。200 以外的 2xx、重定向为 cloudflare.malformed，401/403 为 denied，429 按上节处理，其余 4xx 为 invalid，5xx 或无响应为 transport。失败响应不反序列化供应商 message，不把错误正文带入 Exception。取消按 Core 处理。仅 200 进入数据解析。
2. 传输端在解压后限 1,048,576 字节，在超过上限的首字节立即关闭响应，不能无上界缓冲后判长。用严格 UTF-8 的 Utf8JsonReader 单次前向读取，深度上限 32，不接受 BOM、注释、末尾逗号、尾部第二个值、无效代理项和相同对象内任何解码后重名的键。每个对象最多 128 键，键区分大小写并按 ordinal 比较。未知字段消费完整嵌套值并执行同等结构限制，不保存未知内容。无动态字典映射 DTO、运行时类型名或反射。
3. 根必须是对象，success 必须是布尔 true，errors 若存在必须为空数组，messages 若存在必须是数组，不读取其中内容到诊断。success=false 或 errors 非空固定 cloudflare.provider，不交付局部结果。result 必须是对象，buckets 为 0..limit 个对象。按响应顺序产生只读数组，name 为非空、无控制字符、最多 256 UTF-8 字节的字符串，重复名称拒绝整页。location 与 storage_class 缺失或 null 映射 null，其他仅允许长度 1..128 字节的字符串，未知枚举值逐字保留。creation_date 和 jurisdiction 不进入此版 DTO。只认 [storage_class 线字段](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/r2/buckets/buckets.ts#L263-L295)，不做 camelCase 猜测。
4. 可选 result_info 必须为对象。cursor 缺失、null 或空字符串表示结束，其余必须是不含控制字符的 1..4096 UTF-8 字节字符串，不做预解码。不允许与本次输入相同。若出现 is_truncated 布尔标记，必须与游标是否存在一致。分页客户端 `BucketAdmin.Pages(string accountId, int limit, KxContext context)` 返回 `IAsyncEnumerable<BucketPage>`，按需拉下一页，在交付前拒绝任一已见游标和跨页重名的桶，拒绝第 1025 次请求。跨页重名为 cloudflare.cursor，同页重复名称按结构违规处理。枚举器取消与 context 通过 Core.Link 合并，退出即释放。回环和超限报 cloudflare.cursor，其他结构违规为 cloudflare.malformed。

### 只读资源目录与观测

`Kx.Cloudflare.Management` 内独立的 `ResourceAdmin(IManagementTransport transport, IClock clock)` 实现 IResourceAdmin，`WorkerAnalytics(IAnalyticsTransport transport, IClock clock)` 实现 IWorkerAnalytics。管理入口由受信操作员身份授权，组合根按账号、zone 和操作绑定独立凭据；每次派发前复核授权与截止时间，不能使用公网请求 DTO 直接选择资源。端口限定 `https://api.cloudflare.com/client/v4`，不得注入完整 URL、任意 GraphQL、Cloudflare 全局密钥或 Worker 的运行时 env。所有读取默认为禁用，只有受控验收宿主能用专用账号的独立授权测试该项，经真实只读请求验证后才逐项开放业务读取。

```csharp
public sealed record NumberPage<T>(IReadOnlyList<T> Items, int? NextPage);
public sealed record DnsEntry(string Id, string Name, string Type, int Ttl, bool? Proxied);
public sealed record WorkerRoute(string Id, string Pattern, string? Script);
public sealed record AccessApp(string Id, string Type, string? Name, string? Domain);
public sealed record Ruleset(string Id, string Name, string Kind, string Phase, string Version);
public sealed record RulesetPage(IReadOnlyList<Ruleset> Items, string? After);
public sealed record UsageLine(string MetricId, string Unit, string? QuantityText,
    string PeriodStart, string PeriodEnd, string? Region, string ChargeCategory, string? ChargeClass);
public sealed record UsageReport(IReadOnlyList<UsageLine> Importable, IReadOnlyList<UsageLine> Review);
public interface IResourceAdmin {
    Task<NumberPage<DnsEntry>> DnsAsync(string zoneId, int page, KxContext context);
    Task<IReadOnlyList<WorkerRoute>> RoutesAsync(string zoneId, KxContext context);
    Task<NumberPage<AccessApp>> AccessAsync(string accountId, int page, KxContext context);
    Task<RulesetPage> RulesetsAsync(string zoneId, string? after, KxContext context);
    Task<UsageReport> UsageAsync(string accountId, DateOnly from, DateOnly to,
        KxContext context);
}
public sealed record WorkerSample(long AtUnixMs, string Script, string Status,
    long Requests, long Errors, long Subrequests);
public interface IAnalyticsTransport {
    Task<ManagementReply> QueryWorkersAsync(string accountId, string script,
        long startUnixMs, long endExclusiveUnixMs, KxContext context);
}
public interface IWorkerAnalytics {
    Task<IReadOnlyList<WorkerSample>> ReadAsync(string accountId, string script,
        long startUnixMs, long endExclusiveUnixMs, KxContext context);
}
```

下列 REST 端点均为 GET，账号与 zone 统一使用前述 32 位十六进制约束。复用 R2 的严格 UTF-8、响应上限、HTTP 错误和根 success/errors 规则，但此处 result 为数组。字段按下表所列顺序映射，非空引用字段要求非空字符串，缺失可空字段映射 null，重复键和错误类型拒绝整页。资源 id 是不透明字符串，不能强转 GUID。下列是按[权限目录](https://developers.cloudflare.com/fundamentals/api/reference/permissions/)限定的只读配置，不自动申请更高权限。403 仅表示当前凭据无法读取，不证明资源不存在。

| 方法和官方依据 | 固定路径与授权范围 | 返回与语义 |
| --- | --- | --- |
| [DnsAsync](https://developers.cloudflare.com/api/dns/records/methods/list/) | `/zones/{z}/dns_records?page={p}&per_page=50`，该 zone 的 DNS Read | id、name、type、ttl、proxied。ttl=1 保持自动模式的原始值。忽略记录内容、备注与标签。 |
| [RoutesAsync](https://developers.cloudflare.com/api/workers/routes/methods/list/) | `/zones/{z}/workers/routes`，该 zone 的 Workers Routes Read | id、pattern、script。单次全表，无 script 仍保留路由。不能据此推断运行中 Worker 的健康。 |
| [AccessAsync](https://developers.cloudflare.com/api/zero-trust/access/applications/methods/list/) | `/accounts/{a}/access/apps?page={p}&per_page=50`，该账号的 Access: Apps Read | id、type、name、domain。仅应用清单，不访问用户、策略或秘密，也不据此给请求授权。 |
| [RulesetsAsync](https://developers.cloudflare.com/api/rulesets/methods/list/) | `/zones/{z}/rulesets?per_page=50`，可附加 `&cursor={after}`，该 zone 的 Zone WAF Read | id、name、kind、phase、version。WAF 视图只选 http_request_firewall_custom 和 http_request_firewall_managed，保留其余可见 phase 元数据。不能证明规则实际启用或具有账号级完整权限。 |
| [UsageAsync](https://developers.cloudflare.com/api/billing/usage/methods/get-account-usage-v2/) | `/accounts/{a}/billable/usage?from=yyyy-MM-dd&to=yyyy-MM-dd`，账号 Billing Read，v2 Alpha Restricted，默认不支持未获准账户 | x_BillableMetricId、ConsumedUnit、ConsumedQuantity、ChargePeriodStart、ChargePeriodEnd、RegionId、ChargeCategory、ChargeClass。只提供普通 Usage 作为导入候选，不读取价格、发票或支付资料。 |

* 页码从 1 到 1024。DNS、Access 每次只取一页，result_info.page、per_page、count 存在时与请求及实际数组核对；total_pages 存在则按其判定，空结果允许第一页 total_pages=0。缺失时满 50 条才请求下一页。Rulesets 使用 result_info.cursors.after，禁止误用 R2 的 result_info.cursor。空值结束，非空游标沿用 R2 编码限制。单页最多 50 条。目录扫描调用方按操作和资源保存已见 token 及 ID，重复、页数超界、宣称后续页却无进展均报 cloudflare.cursor。不可把失败前的半份清单当完整结果。Routes 和 Usage 只接受根 result_info 缺失或空对象。null、非对象、任意非空对象（含未知 next_token）一律 cloudflare.malformed，丢弃整批且不请求下一页。其他未知扩展字段按通用规则检查后跳过。
* 用量要求两个日期均显式传入，0 ≤ to.DayNumber−from.DayNumber ≤ 30；原样发送，不猜日期端点的闭合规则。以返回的 RFC 3339 计量时段为准，必须起点早于终点，按左闭右开导入。数量保留原 JSON 数字词法，禁止经 double。缺失为 null，显式 0 是已知用量。整份通过结构校验后按原顺序稳定分流，不合并同维度的行。仅 ChargeCategory 精确为 Usage 且 ChargeClass 缺失或 null 进入 Importable。Correction、其他非空分类或未知类别进入 Review，保留类别与分类原文，不覆盖旧值。缺少必填 ChargeCategory 或类型错误拒绝整份，无部分报告。只有组合根具备稳定行标识、确定单位与无损整数换算时才能交给 [Usage](usage.md)，否则仅保留查询结果。不支持 POST 成本查询。
* Workers 使用[官方查询](https://developers.cloudflare.com/analytics/graphql-api/tutorials/querying-workers-metrics/)和[账号级 Account Analytics Read](https://developers.cloudflare.com/analytics/graphql-api/getting-started/authentication/api-token-auth/)。仅固定 POST `/graphql`，Content-Type application/json。query 操作名 GetWorkersAnalytics，四个 string 变量 accountTag、scriptName、datetimeStart 和 datetimeEnd 分别来自已授权账号、脚本、UTC 起点和排他终点减 1 毫秒。时间格式为 UTC 毫秒 ISO 8601、窗口 1..3600000 毫秒，禁止脚本插值。只请求 viewer.accounts 按 accountTag 过滤后 workersInvocationsAdaptive，limit=100，filter 为 scriptName、datetime_geq、datetime_leq。dimensions 只取 datetime、scriptName、status，sum 只取 requests、errors、subrequests。
* CF15 的 Importable 仅按类别分流。[Usage v2 的行结构](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/billing/usage.ts#L615-L822) 无稳定行号，直接查询只能展示。另选 [Usage](usage.md) 的宿主必须从受信、可重放的独立明细取得成对的 `(string AccountId,string SourceId,string LineId,UsageLine Line)`。SourceId 是固定来源标识，禁止用下载批次号。整批先按同一账户和账期比对八字段原值的多重集合，包括 null、精确数量文本和重复次数，按原始三列核对唯一性。禁止按位置、指标、内容散列或排序猜行号。只有逐行配对证据、单位和精确换算齐全才从带键明细生成观察，任一缺项整批转复核，零写。原始三列分存，事件键为 `cf.` 后依次接三段，每段为 UTF-8 正字节数的无前导零十进制、下划线、原串。事件键及每个 seg 子键限 256 UTF-8 字节。重放同键同值去重，异值按 usage.conflict 保留原值。导入和明细持久化归宿主，Management 不引用 Usage。

* GraphQL 不使用 REST success 外层。HTTP 成功仍检查 errors，非空时丢弃部分 data 并报 cloudflare.provider。只接受 data.viewer.accounts 恰有一项且包含上述数组；空数组仅表示没有样本。校验脚本完全匹配、时刻在窗口内，计数为非负且不超过 9007199254740991 的整数。达到 100 条时不直接交付，以 start + floor((end−start)/2) 二分半开窗口，深度优先先左后右。整次 ReadAsync 共享 63 次查询额度，含根和未饱和叶。下次发送前额度耗尽或饱和窗口只剩 1 ms 报 cloudflare.cursor，丢弃所有暂存叶。第 63 次恰好遍历完可成功。按时刻、脚本、状态排序，重复维度拒绝。未知 status、type、kind 和 phase 原样保存，不赋予成功、放行或激活语义。自适应统计不作为可结算用量。

### CM02 · 在授权范围内复核活动与费用缺口

操作员先在独立管理宿主阅读 CF14 的活动趋势，再按另一项资格读取 CF15 的账户日量。默认七项权限互相独立，日志作业配置权、归档读取权、开票读取权和商业账权限均在此表之外。此流程只用已有 WorkerAnalytics.ReadAsync、ResourceAdmin.UsageAsync 与传输接口。它不增设可执行任意 GraphQL 或 Logpush 配置的通道。

```csharp
var activity = await analytics.ReadAsync(account, script, startMs, endMs, verified);
var accountDays = await resources.UsageAsync(account, day, day, verified);
```

* account、script、day、startMs、endMs 来自经审核的排障任务。两次调用分别复核资格与停止，先缓存本次受控结果。交付前由宿主按原任务、操作员、当前资格、账号与环境再授权。没有同时获准或已撤权时不交付合并视图，禁止跨账号兜底。两种单项查看按各自权限独立提供。管理取数不自动触发限流、伸缩、重试付费操作或扣款。
* [Workers Metrics](https://developers.cloudflare.com/workers/observability/metrics-and-analytics/) 有聚合延迟。GraphQL 的请求、错误和子请求按 UTC 窗口、脚本和状态分别展示，按原维度严格去重，禁止把请求与子请求相加后当作可收费请求。未返回样本与返回 0 区分，未知状态单列。P99、抽样计数或聚合脚本名不能复原一次调用。运维日志只记静态操作、资格结果、窗口跨度、样本数、观测延迟与状态，禁止输出脚本、账户、头和原始正文。
* [Usage v2](https://developers.cloudflare.com/api/billing/usage/methods/get-account-usage-v2/) 是账户级消费明细。导出原始数量词法、时段、单位与更正类别，不能由单天记录反推租户或脚本。按同来源、账户、计费范围、时区、版本与单位核准映射后才与外部汇总比较。真实账单由获准的核对宿主另取。未实证可用的账户保持 unsupported，不能自动换用更高权限、旧 API 或有价 POST。

### CM03 · 管理读取与调用证据分离

[Workers Trace Events](https://developers.cloudflare.com/logs/logpush/logpush-job/datasets/account/workers_trace_events/) 的 CPUTimeMs 是异步调用级数据。[Usage 的 US-14、US-15](usage.md) 在单独的受信导入器中按标记及来源关联。WorkerSample 与 UsageLine 均没有可供逐次调用使用的唯一键。管理端不得混入日志正文、以接收时刻冒充消费时刻或根据日期与 Ray ID 补关联。管理客户端停用不会阻塞资源尝试记录，日志关闭也不授权用 CF14 的统计值补 CPU。

联合核对仅交付已授权账户各自的日量、来源时间区间、读取时刻、配置版本、完整性状态及缺口数量。保留每日原始重复次数和未知单位，禁止先合并再判断完整性。跨日边界、舍入或共享额度规则未核准、日量缺失、出现 Correction、日量与独立明细不一致都进入受限复核。不得自动修补调用、改写已发布分区或重收费用。管理侧归档从别名访问，送入独立消费者前和实际发布前均按当前授权复查。撤权、超时、进程中断或分页失败时废弃本次暂存结果，保留上一份已核验快照，从头重读，不能免授权复用。

### 管理端跨页一致性

对外的 NumberPage 不暴露供应商总数。另由 ResourceAdmin 提供 `Task<IReadOnlyList<DnsEntry>> AllDnsAsync(string zoneId, KxContext context)` 和 `Task<IReadOnlyList<AccessApp>> AllAccessAsync(string accountId, KxContext context)`。内部共用解析器同时返回单页、可空 total_pages、可空 total_count 和解压字节数。每次扫描新建状态，独立单页调用无副作用。首个非空总数固定，后续提供时必须相等。任何总数非整数或负数、页内 count 与实际行数不符、总页数缩小、末页累计行数与已知 total_count 不同均报 cloudflare.malformed。仅有 total_count 时先以累计行数决定是否继续，不凭短页提前结束。到已知总页数时不再探测额外空页。没有总数时满页才继续。声称还有后页却返回空页、重复 ID、页数超界为 cloudflare.cursor。DNS 与 Access 两种全表扫描均限累计解压 8 MiB，超限报 cloudflare.limit，失败时丢弃临时清单。通过只证明扫描过程内部一致，不提供供应商时间点快照。

## 参考与偏差

* Cloudflare TypeScript v7.5.0 [BaseBuckets.list](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/r2/buckets/buckets.ts#L132-L150) 会抽取 result。[上游列表测试](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/tests/api-resources/r2/buckets/buckets.test.ts#L54-L79) 标为 skip，CF5 必须独立验证完整响应中的分页信息，避免只保存 buckets。
