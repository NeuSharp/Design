# Kx.Providers · 可移植对象存储与提供者选择

`Kx.Providers → Kx.Core`。首个公共资源是对象存储，按租户及用途显式绑定。消息、缓存、模型和任务继续使用各自的领域接口，不能为统一提供者而引入中间通用请求体。对象存储只用 BCL 的 Memory 和取消令牌，HTTP、Streaming 和文件系统均非必需。`Kx.Providers.Cloudflare → Providers + Core + Cloudflare.Runtime` 负责转换，具体 SDK 只在[运行时适配包](cloudflare.md)。没有额外 Storage 包。

## 公共签名

```csharp
namespace Kx.Providers;

[Flags] public enum StoreFeatures {
    None = 0, Range = 1, ConditionalRead = 2, ConditionalWrite = 4,
    Paging = 8, StrongReadAfterWrite = 16, AbortBeforeCommit = 32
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
public interface IProviderMap<T> where T : class {
    T Require(string name, KxContext context);
}
```

`ProviderMap<T>(IReadOnlyDictionary<(string TenantId,string Name),T> entries, IClock clock)` 按键复制快照，大小写敏感，空名称和重复逻辑键拒绝。仅注册闭合泛型，构造时注入已验证的请求级绑定，借用实例。Require 先检查 deadline、取消和 SubjectId、TenantId，使用已验证 TenantId 和精确别名查表。无租户报 `providers.identity`，未登记报 `providers.unbound`，无默认租户、空别名、跨资源重试或枚举 secret。存储实例同时绑定单一 tenant，所有操作都要复核。跨租户共享 bucket 时编排层对每个租户提供唯一、非空且末尾为斜杠的固定前缀，禁止前缀相互包含。

`Kx.Providers.Cloudflare.R2Store(ICfR2 binding, string tenantId, string prefix, IClock clock)` 校验前缀与调用上下文。对象 key 按 UTF-8 原样拼接，禁空、前导斜线、反斜线、控制字符、空路径段和单独的 . 或 .. 段，含前缀最多 1024 字节，不隐式解码。列表查询允许空前缀和单个末尾斜线。返回项必须全部属于请求前缀，只移除固定租户前缀，任一违规即整页失败。ETag 是无引号的供方不透明值，不推断内容摘要。offset 和 length 同时缺省或同时存在，offset≥0、length>0、相加不溢出，长度和偏移不超过 JS 安全整数及已核实宿主上限。超出文件末尾的起点报 `providers.range`，尾部可缩短。禁止自动改用全量下载。

## 云端边界

以下声明在 Kx.Cloudflare.Runtime，由云模块拥有。枚举以声明顺序从零编号。对每个功能分别验证后再开放，未识别位视为关闭。

```csharp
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
```

1. Supports 的键依次为 `range`、`conditional_read`、`conditional_write`、`paging`、`strong_read_after_write`、`abort_before_commit`，按位映射。缺少所需能力直接报 `providers.unsupported`，禁止以先 HEAD 再 PUT 模拟 CAS。云端 GET 返回 null 表示缺失，返回 metadata 但无 body 表示条件失败，非空 body 即使零字节也是命中。只有 Found 包含由消费者释放的 body，异步读取不可并发。元数据 Size 为对象全长，范围读取按实际 EOF 结算。
2. PUT 使用固定长度的宿主写流，最多一个在途 64 KiB 缓冲，长度 0 也必须读出 EOF。调用方拥有 source，桥只释放 upload。Begin 后循环检查停止条件，读取一片、验证累计长度、等待对应 WriteAsync，再读取下一片。实际长度不匹配报 `providers.length`。EOF 后确认未停止才允许 Complete。AbortBeforeCommit 要求成功 Complete 之前宿主不得暴露新结果。若实现不能保证，关闭该位并拒绝这类上传。按声明长度保留最后一片到 Complete，空对象只在 Complete 时提交。严禁先发全部字节再试图撤销可见对象。
3. Open → Completing → Committed / PreconditionFailed / Unknown。Open 期间失败、取消或 Dispose 只发一次 Abort，等待其结算并释放。Abort 失败须保留原始错误与辅助观察；无法证明未提交时返回 Unknown。Complete 返回 null 只在附条件且确认失败时表示 PreconditionFailed，成功含 metadata；已发送后失联、错误响应无法解析或提交确认丢失均为 Unknown。未知写入不重放，留给调用者用独立证据核对。Delete 未附条件，已确认缺失也算完成，超时后保持 Unknown。绝不补发删除来“回滚”。
4. List 的 limit 为 1..1000，按单页拉取。Truncated 必须有非空新 cursor，结束时 Cursor=null，不以返回条数判断终止。单页相同 token 报 `providers.cursor`。公开静态 `ObjectListings.Pages(IObjectStore store, string prefix, int limit, KxContext context)` 返回 `IAsyncEnumerable<ObjectPage>`，从空 token 开始，保存本次序列的已见 token，拒绝环和超过 1024 页的继续读取，退出时释放集合。游标仅由原调用在同租户、资源和查询范围内复用。跨页不提供并发写入时的快照保证。

## 提供者选择、编码及资源上界

* IProviderMap 与 R2Store 均按请求构造。别名固定 `[a-z][a-z0-9_.-]{0,63}`，最多 256 条绑定；构造时不触发远端探测。对象名非规范 Unicode 不合并，拒绝未配对代理项。键含 % 时按字面量处理。前缀形如 `p/a/`，禁止根前缀、空段及点段，所有比较区分大小写。列表游标仅在同一请求的 R2Store 内有效。每一页保存 `(prefix,limit,token)`，跨 store 或修改查询即报 providers.cursor，零派发。不得将游标持久化、作为对象名、解码为 JSON 或日志化。单个游标最多 4096 UTF-8 字节，同实例累计不超过 256 KiB，超限要求缩小前缀并重新查询。
* 页中的 metadata 先完整校验再交付。Size 非负且在 JS 安全整数内，ETag 是 1..256 字节无控制字符的字符串，Key 必须非空且满足同一编码规则。页内重复键、Items.Count 超出 limit、错误前缀、缺标签、声明未截断却附带非空 token 均报 `providers.malformed`。读路径校验 Key 与请求一致，条件命中时 ETag 完全匹配。范围读预期字节数为 min(length, Size−offset)，整件为 Size。提前 EOF、负返回数及超过剩余字节均关闭并报 providers.length。提前 Dispose 属于调用方中断，不承诺已经校验余下字节。
* Put 必须支持 abort_before_commit，取消关闭流程由上传泵唯一持有。每次读取前和读取后、写入前和 Complete 前均执行 ThrowIfStopped。长度刚好满足时额外读 1 字节，以 EOF 排除超长源，此时不得先提交。生产者缓冲从 WriteAsync 结束后可以复用，宿主若延迟发送必须先复制最后一片。64 KiB 泵缓冲外最多保留 64 KiB 宿主尾片和一字节探针。Complete 收到错误 Key、ETag、Size、无条件写返回 null 等不可信确认时按 Unknown 处理。Abort 本身故障不能触发第二次 Abort。List、Get 传输失败未产生写入，报 `providers.transport` 并保留原始异常仅供私有诊断。取消与截止沿用 Core，失效、越权、能力缺失和响应损坏均不重试。

## 上游对照和证据

2026-12-23 核对 [R2 Workers API](https://developers.cloudflare.com/r2/api/workers/workers-api-reference/) 与 [SharpFlare 0.2.1](https://github.com/sebastienros/SharpFlare/tree/88b9809fc8d9d5eebc8f53dede2d2a9756c38941)。主线 [CfR2Bucket](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare/Bindings/CfR2Bucket.cs) 有 range、条件 GET 及流式 Put，PutOptions 中没有对应的条件参数。须通过专用薄桥验证条件写，公开 SDK 调用不足以点亮此能力。[FakeCfR2Bucket_SupportsRange_ConditionalOnlyIf_And_FromR2Object](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/tests/SharpFlare.Tests/DesktopTestingFakesTests.cs#L73-L108) 对应 P2。

workerd 主线与 v1.20261221.1 的 [largeListings、listingBudgetInBytes](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/server/tests/r2/r2-listing-test.js) 对应 P4，测试字节预算导致短页。[putFailsOnForeignStream](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/tests/r2-cross-request-stream-test.js) 对应 P3，清理失败不得掩盖跨请求使用错误。[FixedLengthStream 和 BYOB 消费](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/tests/streams/r2-patterns/r2-consumption.js#L94-L170) 对应 P5，重点校验背压和最后一片。只发布经过实测的功能位。
