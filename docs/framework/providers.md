# Kx.Providers · 可移植对象存储与提供者选择

`Kx.Providers → Kx.Core`。首个公共资源是对象存储，按租户及用途显式绑定。消息、缓存、模型和任务继续使用各自的领域接口，不能为统一提供者而引入中间通用请求体。对象存储只用 BCL 的 Memory 和取消令牌，HTTP、Streaming 和文件系统均非必需。`Kx.Providers.Cloudflare → Providers + Core + Cloudflare.Runtime` 负责转换，具体 SDK 只在[运行时适配包](cloudflare.md)。没有额外 Storage 包。

## 订单回执的对象客户端 · P9

[Worker 模板](cloudflare.md) 把已绑定的对象客户端作为构造参数提供。常见的 S3 风格操作只暴露逻辑 key。桶、租户分区、原生请求与资格检查由底层提供。Kx.Providers 增加以下 public sealed 门面，无新包依赖。它只借用一个已经选定的 store 和时钟。

```csharp
public sealed class ObjectClient
{
    public ObjectClient(IObjectStore store, IClock clock);
    public StoreFeatures Features { get; }
    public Task<ObjectInfo?> HeadAsync(string key, KxContext context);
    public Task<byte[]?> GetBytesAsync(string key, KxContext context, int maxBytes = 65536);
    public Task<ObjectRead> OpenSectionAsync(ObjectInfo expected, long offset, long length,
        KxContext context);
    public Task<ObjectWrite> CreateBytesAsync(string key, ReadOnlyMemory<byte> data,
        KxContext context);
    public Task<ObjectWrite> ReplaceBytesAsync(string key, ReadOnlyMemory<byte> data,
        string ifMatch, KxContext context);
    public IAsyncEnumerable<ObjectPage> Pages(string prefix, KxContext context, int limit = 100);
}
```

```csharp
var saved = await objects.CreateBytesAsync("orders/o1", new byte[] { 0, 1, 2 }, context);
if (saved.Status == WriteStatus.Committed)
{
    byte[]? receipt = await objects.GetBytesAsync("orders/o1", context);
    // 只有确定内容相同，才可在独立业务步骤发布引用。
}
```

* 此扩展示例显式申请 r2.put、r2.create_only、r2.abort_before_commit、r2.get、同槽 body.read 和 r2.strong_read_after_write。立即回读一致性是该业务流程的前置条件，单次创建不推导该能力。Create 仅在 store 实现 ICreateOnlyObjectStore 且资格齐全时调用 CreateAsync。Replace 要求非空合法 ETag 与 ConditionalWrite，调用 PutAsync 并按原样传 ifMatch。两者都要求 AbortBeforeCommit。单个小对象最多 65536 字节，超限报 providers.limit，不拆件。每次先复查停止，核对能力与参数，通过后才复制有效切片到独占的只读源。以 data.Length 声明长度，零长度也提供 EOF。包装层始终在 finally 释放自己的 source，不释放 store，不直接调用 Complete 或 Abort。
* Committed 才有成功元数据。PreconditionFailed 表示确证创建冲突或版本不符，业务可读旧值核对，禁止自动覆盖。Unknown 交还调用者按原业务键核对，不重发、不删除、不因随后取消改写已知结论。已有内容相同也不把一次拒绝记作一次新提交。对象成功与数据库引用提交分别记录。没有跨资源事务。
* Head 直接调用一次 HeadAsync。GetBytes 只调一次 `GetAsync(key,null,null,null,context)`。maxBytes 可设 0..65536，越界 ArgumentOutOfRangeException。Missing 为 null，Found 的零字节为独立空数组。先按 Info.Size 判限，过大也要释放 Body，零正文读取即报 providers.limit。合法时按确切长度分配，逐次等待短读，读满再以一字节确认 EOF。每次读取前后复查取消和截止，提前结束或超长均报 providers.length，失败不返回部分结果。无条件读取不接受条件拒绝，矛盾结果为 providers.malformed。所有路径只关闭收到的 Body 一次，保留首错。
* Pages 直接委托 ObjectListings.Pages，继续使用原游标边界。大对象、范围、删除、无条件覆盖仍显式走 IObjectStore。门面没有上传无限流或自动补齐缺失能力的隐含模式。更换供方只需在事件入口替换 `(tenant,"receipts")` 对应实现，仍须通过同等能力和隔离测试。切片替身刻意去掉 CreateOnly 时应在调用前拒绝，不能向别名或默认租户再试一次。

[workerd 条件解析](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/r2-bucket.c++#L1545-L1569) 分开处理 Headers 和对象参数，[条件测试](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/tests/r2-test.js#L483-L497) 检查通配符编码。2026-12-23 两种原生写法各 20 组本地竞争，均只有一项成功且回读相符。仅证明当次本地直接调用。P9 仍需编译后的 Kx 薄桥执行 Headers 形式，复验尾片、清理、提前拒绝、准确计数和跨事件行为，真实云端另列。

## 公共签名

**P-Isolation · 存储能力与宿主分开。** Kx.Providers 拥有下列逻辑键、选择表、对象读写和能力判定。可直接注入已经限定租户与用途的 IObjectStore 并构造 ObjectClient，只有同一入口需要按租户或用途选择时才建立 ProviderMap。该表只匹配闭合 T，不调用 DI、扫描实现或协调跨资源事务。可替换存储独立声明能力，R2Store 的包装、前缀、条件比较与上传泵只在 Kx.Providers.Cloudflare。宿主绑定、薄桥和 JS 由 Runtime 适配包管理。列账户下所有桶归 [Management](management.md)，列已授权桶内的对象归本模块，二者的游标、错误与权限不能互换。业务未选择云存储时不加载任何云类型。

对象接口只描述可调用的形状。注册前校验每个用例要求的 Features，调用前仍复核能力、身份和上下文。CreateOnly、Section 和 Multipart 还须具备各自的扩展接口。自定义实现声称能力但不满足接口时拒绝相应操作，抛出编码为 providers.unsupported 的 KxException，禁止尝试无条件覆盖或全量下载。能力缺失不影响其它已通过的读取。应用在同一请求内借用 store，适配器不得把绑定缓存到下一请求。

```csharp
namespace Kx.Providers;

[Flags] public enum StoreFeatures {
    None = 0, Range = 1, ConditionalRead = 2, ConditionalWrite = 4,
    Paging = 8, StrongReadAfterWrite = 16, AbortBeforeCommit = 32, CreateOnly = 64,
    Section = 128, Multipart = 256
}
public sealed record ObjectInfo(string Key, string ETag, long Size);
public sealed record ObjectPage(IReadOnlyList<ObjectInfo> Items, string? Cursor);
public interface IObjectBody : IAsyncDisposable {
    ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellation);
}
public enum ReadStatus { Missing, PreconditionFailed, Found }
public sealed record ObjectRead(ReadStatus Status, ObjectInfo? Info, IObjectBody? Body);
public enum WriteStatus { PreconditionFailed, Committed, Unknown }
public sealed record ObjectWrite(WriteStatus Status, ObjectInfo? Info);
public interface IObjectStore {
    StoreFeatures Features { get; }
    Task<ObjectInfo?> HeadAsync(string key, KxContext context);
    Task<ObjectRead> GetAsync(string key, long? offset, long? length,
        string? ifMatch, KxContext context);
    Task<ObjectWrite> PutAsync(string key, long length, IObjectBody source,
        string? ifMatch, KxContext context);
    Task<WriteStatus> DeleteAsync(string key, KxContext context);
    Task<ObjectPage> ListAsync(string prefix, int limit, string? cursor, KxContext context);
}
public interface ICreateOnlyObjectStore : IObjectStore {
    Task<ObjectWrite> CreateAsync(string key, long length, IObjectBody source, KxContext context);
}
public interface IProviderMap<T> where T : class {
    T Require(string name, KxContext context);
}
```

`ProviderMap<T>(IReadOnlyDictionary<(string TenantId,string Name),T> entries, IClock clock)` 按键复制快照，大小写敏感，空名称和重复逻辑键拒绝。仅注册闭合泛型，构造时注入已验证的请求级绑定，借用实例。Require 先检查 deadline、取消和 SubjectId、TenantId，使用已验证 TenantId 和精确别名查表。无租户报 `providers.identity`，未登记报 `providers.unbound`，无默认租户、空别名、跨资源重试或枚举 secret。存储实例同时绑定单一 tenant，所有操作都要复核。跨租户共享 bucket 时编排层对每个租户提供唯一、非空且末尾为斜杠的固定前缀，禁止前缀相互包含。

`Kx.Providers.Cloudflare.R2Store(ICfR2 binding, string tenantId, string prefix, IClock clock)` 校验前缀与调用上下文。对象 key 按 UTF-8 原样拼接，禁空、前导斜线、反斜线、控制字符、空路径段和单独的 . 或 .. 段，含前缀最多 1024 字节，不隐式解码。列表查询允许空前缀和单个末尾斜线。返回项必须全部属于请求前缀，只移除固定租户前缀，任一违规即整页失败。所有输入、回执及页的 ETag 统一为 1..256 个 ASCII 0x21..0x7E 字符，排除双引号、星号和反斜线，按 Ordinal 原样传递。仅 Get、Put 的 null 表示无条件。Replace、Section 必须给精确值。输入非法报 providers.invalid，在复制、读源、Begin 或 Get 前终止。只创建的通配条件由适配器独占，不接受业务 ETag 指定。offset 和 length 同时缺省或同时存在，offset≥0、length>0、相加不溢出，长度和偏移不超过 JS 安全整数及已核实宿主上限。起点大于或等于全长报 `providers.range`，尾部可缩短。禁止自动改用全量下载。

### P10 一笔订单的一段回执

消费者先拿 `ObjectInfo`，使用 `await receipts.OpenSectionAsync(info,1,2,context)` 读取同一版本的第二、第三字节。HTTP、桌面客户端和作业都只需处理 Missing、PreconditionFailed、Found。应用为每次请求从可信上下文选择同一 store，传入该 store 的 Head 或已确认写入返回的元数据，不从请求参数构造 ObjectInfo。

* `StoreFeatures.Section = 128` 独立于 Range。新增 `public interface ISectionObjectStore : IObjectStore`，成员是 `Task<ObjectRead> OpenSectionAsync(ObjectInfo expected,long offset,long length,KxContext context)`。ObjectClient 增加相同参数和返回值的 public 方法。检查停止、接口、Section 与 ConditionalRead、同一租户和逻辑键后再派发。缺能力报 providers.unsupported，不允许退回普通 Get。offset 或 length 非法、Size 无效、标签超出 1..256 个可见 ASCII 字符或含空格、双引号、星号、反斜线中的任一字符时为 providers.invalid。offset 大于等于 Size 报 providers.range。合法长度先取 `min(length,Size-offset)`，不做可能溢出的加法。offset、length、Size 限 JS 安全整数。空对象没有可读区间。
* R2Store 实现 ISectionObjectStore，在绑定提供 ICfR2Section 且同槽 r2.get、body.read、r2.section 和 r2.conditional_read 资格有效时才公开 Section。加一次受信租户前缀，按 [CF17](cloudflare.md) 调用一次 GetSectionAsync，返回前复核前缀再剥去。null 为 Missing 且 Info、Body 均空。合法异标签元数据且无 body 为 PreconditionFailed，返回当前逻辑 Info。命中必须有原 Info 与唯一 body。复用常规读的长度校验器，在读完目标长度后以一字节探针核对 EOF，短读、超读与释放遵循原规则。不得以新版自动续传。调用者读取后显式 await DisposeAsync，提前中断不再读。
* 对外 HTTP 下载的组装由应用负责。使用 [H-Product](http.md) 的闭包捕获本次可信 info，Found 适配为 IHttpBody，读和释放原样转发，其他两种状态返回 null 表示旧表示已不可用。入口先授权，再查 Head。最初 Head 缺失走 404。版本不稳的请求不交付部分成功。同一 Handler 中不保存上一次调用的资源，Providers 包不引用 Http。

### P11 大对象按片保存

例如归档作业从稳定源按需读取 5 MiB，收到本片回执后保存进度，下一次事件可在相同存储上接着写。单个小回执仍用 P9，普通固定长度一次写仍用原上传泵。仅需断点上传时选择这个扩展。Kx.Providers 定义下列接口，StoreFeatures 中 `Multipart = 256` 独立判定。Kx.Providers.Cloudflare 的 R2Store 额外实现该接口，只有绑定同时实现 [ICfR2Multipart](cloudflare.md) 并通过 multipart 资格才置位。装配缺项为 providers.unsupported。主包不引用宿主、SQL、消息或任务模块。

```csharp
namespace Kx.Providers;

public sealed record ObjectUpload(string TenantId, string SubjectId, string Key,
    string UploadId, long Length);
public sealed record ObjectPart(string UploadId, int Number, int Length, string ETag);
public interface IMultipartObjectStore : IObjectStore
{
    Task<ObjectUpload> CreateMultipartAsync(string key, long length, KxContext context);
    Task<ObjectPart> UploadPartAsync(ObjectUpload upload, int number,
        ReadOnlyMemory<byte> bytes, KxContext context);
    Task<ObjectWrite> CompleteMultipartAsync(ObjectUpload upload,
        IReadOnlyList<ObjectPart> parts, KxContext context);
    Task<WriteStatus> AbortMultipartAsync(ObjectUpload upload, KxContext context);
}
```

* 只允许为每次新尝试分配**独占且不重复的逻辑键**，例如归档记录内原子分配的 `archive/42/attempt/3`。最终写是无条件的，已有键、条件创建、可见旧版本更新都不走此路径。应用须独占写前缀，无独占资格就关闭该用途。一次 create 不隐含 list、head、条件写或 abort_before_commit。主包不保存绑定，部署信息由调用者随检查点持久化。
* 每次先按 Core 检查停止，绑定复核租户、主体和效果权限。上传记录只来自该部署可信检查点，不能将客户端传来的 UploadId 或 record 当作权限。R2Store 复核原身份、逻辑键、长度与 UploadId，使用当前租户固定前缀构造 CfMultipart，回程核对完整键再去前缀。不同身份报 providers.identity，非本次上传的部件、非法片号、长度、标签或顺序报 providers.invalid，零派发。原绑定、别名、前缀和部署代必须由恢复方核对后才能取 store。
* 令 B=5242880，要求总长 L 在 1..52428800000，N=(L−1)/B 向下取整再加 1。片 i 从 checked((long)(i−1)*B) 开始，长度为 min(B,L−起点)，i 取 1..N。调用方保持有效切片到 await 返回。每次调用只处理一片，不能等待整个文件。UploadId 按 CF21 原样往返。ObjectPart 的 UploadId 取已核准的会话，Number、Length 必须与本次相符，ETag 沿用本页精确语法。Complete 前快照并逐项验证同一 UploadId、1..N 升序、逐片长、有效标签和总长。不可将一片的 ETag 当成全件版本。
* 发送前 CfPortException 按本页同后缀转译。create 或 uploadPart 已发后失联、取消且无最终证据、收到不合法的回执均抛 `providers.submission_unknown`，不返回伪造 UploadId 或 ObjectPart。Complete 成功时 ObjectWrite 为 Committed 且 Info 的逻辑键和全长完全相符，损坏或未决为 Unknown 且 Info=null。Abort 成功为 Committed，未决为 Unknown。两者没有 PreconditionFailed。保留已确认结果，不补发、不以 Delete 模拟中止。Dispose 只释放事件资源。

### P12 恢复到已确认的一片

调用方持久化每次尝试的状态，盘点后才允许发布业务引用。每个上传单写者，由应用在自己的强一致记录上以版本 CAS 领取下一步。保存版本 1、业务操作号、尝试序号、租户、主体、存储别名、部署代及前缀标识、逻辑键、不可变源版本、总长、阶段、待办片号、UploadId 与逐片回执。身份和别名逐字段按 Ordinal 比较。每个部件按尝试和片号单独索引，回执与进度在同一事务写入，不能把 10000 个回执硬塞入单条 KV。日志只记录阶段、片号和长度。未配持久记录时不得声称支持跨事件恢复。

| 已持久化阶段 | 恢复与下一次合法动作 |
| --- | --- |
| Creating | 分配新键并写此阶段后，获胜者调用一次 Create。拿到有效 UploadId 后 CAS 为 Open，下一片为 1。重启仍在 Creating 视为结果不明，不再创建同一键，交给隔离清理 |
| Open | 校验授权、绑定、原始源版本和已确认连续前缀。若下一片 ≤ N，用 CAS 进 Sending(i)，获胜者读源的准确区间并发送一次，保存回执并回到 Open(i+1)。若为 N+1，则校验全表并 CAS 到 Completing。只有 Open 能主动取消并进入 Aborting |
| Sending(i) | 有证据未发出时可回到 Open(i)。挂起、进程丢失或失联均冻结尝试，禁止二次写同一片。确认发送者已退场且从未启动 Complete 时才可安排一次受控 Abort，否则等待桶生命周期清理 |
| Completing | 只有获得本次转换的执行者发送一次 Complete。确定成功保存 Committed 和 Info。丢回复或重启时不补发、不 Abort。由独立授权读取者按唯一键取元数据，固定版本逐段与完整稳定源逐字节比对，全部匹配才记为已核实，缺失、失配或无法证明独占时保持待核对 |
| Aborting | 获胜者只中止原会话一次，确认后 Aborted。丢回复时冻结；单凭 resume 成功或对象缺失不能判已中止。到期后核对清理证据 |
| Committed 或已核实 | 用原操作号与版本对业务引用做一次幂等 CAS，冲突不得替换已发布版本。中断后先查引用。Aborted 和被冻结的未决尝试都不能发布，新的批准尝试必须分配新键 |

片事件中的最小业务调用如下。store 和 upload 已通过本次审核，片 1 已持久确认，示例文件共 5242883 字节。后续另一次已领取 Completing 的事件才将两片交给 CompleteMultipartAsync。

```csharp
static Task<ObjectPart> SaveTailAsync(IMultipartObjectStore store, ObjectUpload upload,
    KxContext context) =>
    store.UploadPartAsync(upload, 2, new byte[] { 0, 255, 128 }, context);
```

## 云端边界

[Runtime 对象端口与能力键](cloudflare.md#可移植签名) 是 ICfR2、ICfR2Create、ICfUpload、CfObject、CfRead、CfPage、ICfR2Section、ICfR2Multipart、CfMultipart 和 CfPart 的唯一声明，随 Cloudflare 适配包公开依赖交付。Providers 枚举未显式编号时从零递增。以下 providers.* 错误统一抛 KxException，Error.Code 取对应码，Message 只用固定安全文本，Retryable=false。

1. Supports 的键依次为 `range`、`conditional_read`、`conditional_write`、`paging`、`strong_read_after_write`、`abort_before_commit`、`create_only`，按位映射。第八位 section 独立核对 ICfR2Section 和 conditional_read。第九位 multipart 核对 ICfR2Multipart 与四项操作。缺少所需能力直接报 `providers.unsupported`，禁止以先 HEAD 再 PUT 模拟 CAS。云端 GET 返回 null 表示缺失，返回 metadata 但无 body 表示条件失败，非空 body 即使零字节也是命中。只有 Found 包含由消费者释放的 body，异步读取不可并发。元数据 Size 为对象全长，范围读取按实际 EOF 结算。合法范围仅发一次 Get。先判缺失、再判条件失败，二者都不按起点报错。只有确证无交集的 `CfPortException("cloudflare.range", Submission.NotSubmitted)` 映射 providers.range，普通 invalid、transport 分别映射 providers.invalid、providers.transport。范围命中返回有 body 却 Size≤offset 属于矛盾响应，关闭并报 providers.malformed。无法区分结果则关闭 range，零 Head，零全量回退。
2. PUT 使用固定长度的宿主写流，最多一个在途 64 KiB 缓冲，长度 0 也必须读出 EOF。调用方拥有 source，桥只释放 upload。Begin 后循环检查停止条件，读取一片、验证累计长度、等待对应 WriteAsync，再读取下一片。实际长度不匹配报 `providers.length`。EOF 后确认未停止才允许 Complete。AbortBeforeCommit 要求发出 Complete 之前宿主不得暴露新结果。若实现不能保证，关闭该位并拒绝这类上传。按声明长度保留最后一片到 Complete，空对象只在 Complete 时提交。严禁先发全部字节再试图撤销可见对象。
3. 正常提交为 Open → Completing → Committed / PreconditionFailed / Unknown。提前拒绝走 Open → PreconditionFailed，缺少确证走 Open → Unknown。Open 期间失败、取消或 Dispose 只发一次 Abort，等待其结算并释放。Abort 失败须保留原始错误与辅助观察；无法证明未提交时返回 Unknown。Complete 返回 null 只在附条件且确认失败时表示 PreconditionFailed，成功含 metadata；已发送后失联、错误响应无法解析或提交确认丢失均为 Unknown。未知写入不重放，留给调用者用独立证据核对。Delete 未附条件，已确认缺失也算完成，超时后保持 Unknown。绝不补发删除来“回滚”。
4. List 的 limit 为 1..1000，按单页拉取。Truncated 必须有非空新 cursor，结束时 Cursor=null，不以返回条数判断终止。单页相同 token 报 `providers.cursor`。公开静态 `ObjectListings.Pages(IObjectStore store, string prefix, int limit, KxContext context)` 返回 `IAsyncEnumerable<ObjectPage>`，从空 token 开始，保存本次序列的已见 token，拒绝环和超过 1024 页的继续读取，退出时释放集合。游标仅由原调用在同租户、资源和查询范围内复用。跨页不提供并发写入时的快照保证。

**派发前拒绝。** Features 表示构造时快照，只可用于初筛。已通过初筛后仍由绑定逐次鉴权。对 Get、读体、列表、BeginCreate、Begin、写片、Complete、Delete 等端口的 CfPortException，若 Observation 为 NotSubmitted，cloudflare.denied、cloudflare.expired、cloudflare.unsupported、cloudflare.invalid、cloudflare.malformed、cloudflare.transport 分别以同后缀的 providers.* KxException 交付。不能用动态 Supports 的 false 把撤权后的 denied 改成 unsupported。Begin 前拒绝无源读取，无清理未取得的 upload。已有句柄只做一次中止和释放。已提交或无法证明未提交的写仍按提交状态结算，未知不转为拒绝；读响应格式错关闭已得 body 后报 providers.malformed。

**上传泵提前终止。** 仅在条件替换或仅创建的 BeginAsync、BeginCreateAsync、WriteAsync 收到 `CfPortException` 且 Code 为 `cloudflare.precondition_failed`、Observation 为 `Submission.NotSubmitted` 时映射为 `new ObjectWrite(WriteStatus.PreconditionFailed, null)`。Begin 未返回句柄时泵不清理未取得的对象。Write 失败立即停止读取，调用 AbortAsync 和 DisposeAsync 各一次。即使桥已关闭 writer，Abort 也只回收剩余资源。清理故障作为辅助观察，不改已确认的拒绝。两条路径均不得调用 CompleteAsync。收到 `Submission.SubmittedUnknown`、异常码与观察不符或无条件请求收到条件拒绝时返回 Unknown、Info=null，执行同等清理，不重发。

## 流式写与不可变引用

* R2Store 实现 ICreateOnlyObjectStore。构造时仅从已验证的绑定快照读取 Supports，未知名返回 false。`create_only` 需 ICfR2Create、相应资格和 abort_before_commit 同时成立。现有 Put 的 ifMatch=null 仍为无条件写，不复用特殊 ETag 作创建标记。Create 在同一次 R2 put 的 [onlyIf](https://developers.cloudflare.com/r2/api/workers/workers-api-reference/) 传入 Headers 的 `If-None-Match: *`，须实测空键、已有键、竞争三条路径才启用。现存键返回 PreconditionFailed，无写入。缺接口或能力在读 source 前报 providers.unsupported，不可 HEAD 后盲写。普通条件替换用 etagMatches 原值。成功的 ObjectWrite.Info 必填并验证键和全长，其余状态为 null。Missing 的 ObjectRead 两项为 null，条件失败只给经过验证的 Info。无条件 Get 返回无 body 的元数据为 providers.malformed。
* 正长度写使用 [FixedLengthStream](https://developers.cloudflare.com/workers/runtime-apis/streams/transformstream/)，宿主 put 消费 readable，writer 逐片写入 writable。第一片非尾片才启动宿主 put，不能先等待 put 完成再写入。终片和仅一片的输入推迟到 Complete，零长度用空字节数组。Complete 先置 Completing，再写尾片、关闭 writer、等 put 结算。Abort 在 Open 中丢弃尾片，若已启动则中止 writer 并等 put 终态。并发关闭造成 writer 失败时也检查同一 put 的确定条件拒绝，禁止把它当作成功或再发一次。无法验证终片保留、提前拒绝和中止结算的桥只开放读。这里保证发出 Complete 之前不暴露写入，调用之后即使未收到回复也可能已提交。
* [Harness](harness.md) 的 ISnapshotObjects 由应用组合根实现。固定按已验证的租户和主体隔离前缀，静态授予创建和读取，禁用覆盖和删除。仅对 CreateOnly、StrongReadAfterWrite 和含 body.read 的读取均可用的绑定接通此实现。提交引用前以独立 Get 校验长度及全部字节。结果未知或回读不符时不提交引用，交给原操作键核对。重启后的新绑定重新检查身份与能力，不保存对象句柄、ETag 或分页 token 充当授权。此适配不产生 Providers 与 Harness 间的依赖。

R2 快照 ID 为 `s_` 后接 SHA-256 的 64 位小写十六进制。依次对已验证的 tenantId、subjectId、runId、operationId、role 的严格 UTF-8 字节以及原始 data 共六段计算，每段均前置四字节无符号小端长度。仅使用经过目标验证的标准摘要实现，缺能力则不开放该组合。按 ID 创建时若键已存在，独立回读完全相同的字节才允许返回同一 ID，异文拒绝且不覆盖。未提交的并发候选正文不同则自然获得不同 ID，只有通过任务提交检查的 ID 才能发布。读取时仍在已授权前缀内按已提交引用查询。

## 提供者选择、编码及资源上界

* IProviderMap 与 R2Store 均按请求构造。别名固定 `[a-z][a-z0-9_.-]{0,63}`，最多 256 条绑定；构造时不触发远端探测。对象名非规范 Unicode 不合并，拒绝未配对代理项。键含 % 时按字面量处理。前缀形如 `p/a/`，禁止根前缀、空段及点段，所有比较区分大小写。列表游标仅在同一请求的 R2Store 内有效。ObjectPage.Cursor 只交付不透明字符串句柄。每个实例建双向表，正向以 (prefix,limit,原始 token) 按 Ordinal 比较，反向以句柄取回原查询和原始 token。整页通过后在同一临界区登记，首次使用目标已验证的唯一 ID 源（如 Guid.NewGuid().ToString("N")），跨实例或查询不得共享句柄；同键必复用旧句柄，不重复占用额度。无可用 ID 源关闭 Paging。ListAsync 在派发前查反向表并核对实例和查询，未知或错配报 providers.cursor，零派发；只把原值交给桥。Pages 每次遍历另持已见句柄集合，在交付页前验环。单个原始 token 最多 4096 严格 UTF-8 字节，同实例累计登记最多 262144 字节，超限报 providers.cursor，不登记或交付该页。请求结束清空两表，不持久化、解析或记录游标。
* 页中的 metadata 先完整校验再交付。Size 非负且在 JS 安全整数内，ETag 遵守上述精确标签语法，Key 必须非空且满足同一编码规则。页内重复键、Items.Count 超出 limit、错误前缀、缺标签、声明未截断却附带非空 token 均报 `providers.malformed`。读路径校验 Key 与请求一致，条件命中时 ETag 完全匹配。范围读预期字节数为 min(length, Size−offset)，整件为 Size。提前 EOF、负返回数及超过剩余字节均关闭并报 providers.length。提前 Dispose 属于调用方中断，不承诺已经校验余下字节。
* Put 必须支持 abort_before_commit，取消关闭流程由上传泵唯一持有。每次读取前和读取后、写入前和 Complete 前均执行 ThrowIfStopped。长度刚好满足时额外读 1 字节，以 EOF 排除超长源，此时不得先提交。生产者缓冲从 WriteAsync 结束后可以复用，宿主若延迟发送必须先复制最后一片。64 KiB 泵缓冲外最多保留 64 KiB 宿主尾片和一字节探针。Complete 收到错误 Key、ETag、Size、无条件写返回 null 等不可信确认时按 Unknown 处理。Abort 本身故障不能触发第二次 Abort。List、Get 传输失败未产生写入，报 `providers.transport` 并保留原始异常仅供私有诊断。取消与截止沿用 Core，失效、越权、能力缺失和响应损坏均不重试。

## 上游对照和证据

2026-12-23 核对 [R2 Workers API](https://developers.cloudflare.com/r2/api/workers/workers-api-reference/) 与 [SharpFlare 0.2.1](https://github.com/sebastienros/SharpFlare/tree/88b9809fc8d9d5eebc8f53dede2d2a9756c38941)。主线 [CfR2Bucket](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Bindings/CfR2Bucket.cs) 有 range、条件 GET 及流式 Put，PutOptions 中没有对应的条件参数。须通过专用薄桥验证条件写，公开 SDK 调用不足以点亮此能力。[FakeCfR2Bucket_SupportsRange_ConditionalOnlyIf_And_FromR2Object](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/tests/SharpFlare.Tests/DesktopTestingFakesTests.cs#L73-L108) 对应 P2。

workerd 主线与 v1.20261221.1 的 [largeListings、listingBudgetInBytes](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/server/tests/r2/r2-listing-test.js) 对应 P4，测试字节预算导致短页。[putFailsOnForeignStream](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/tests/r2-cross-request-stream-test.js) 对应 P3，清理失败不得掩盖跨请求使用错误。[FixedLengthStream 和 BYOB 消费](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/tests/streams/r2-patterns/r2-consumption.js#L94-L170) 对应 P5，重点校验背压和最后一片。只发布经过实测的功能位。
