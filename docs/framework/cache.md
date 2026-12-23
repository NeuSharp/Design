# Kx.Cache · 有界本地缓存与显式一致性

主包 `Kx.Cache → Kx.Core` 只读已验证身份，提供强类型 API、静态编码和读穿策略。可选 `Kx.Cache.Memory → Kx.Cache + Kx.Core` 独立交付内存缓存。可选 `Kx.Cloudflare.Cache → Kx.Cache + Kx.Cloudflare.Runtime + Kx.Core` 使用 KV。业务数据库、授权结果、扣费、唯一性约束、幂等记录、锁和任务状态不得以缓存为权威。没有隐式多级回填、后台续期或跨实例互斥。

## 公开签名

```csharp
public enum CacheConsistency { Instance = 0, Eventual = 1 }
public enum CacheScope { Subject = 0, Tenant = 1, Public = 2 }
public sealed record CacheKey<T>(string Region, int Schema, string Id,
    CacheScope Scope = CacheScope.Subject) where T : notnull;
public readonly record struct CacheRead<T>(bool Found, T? Value) where T : notnull;
public interface ICacheCodec<T> where T : notnull {
    string TypeId { get; }
    byte[] Encode(T value);
    T Decode(byte[] bytes);
}
public interface ICacheEvictionSink {
    void Record(string code);
}
public static class CacheWire {
    public static string Key<T>(CacheKey<T> key, string typeId, KxContext context) where T : notnull;
    public static byte[] Encode<T>(T value, ICacheCodec<T> codec) where T : notnull;
    public static byte[] Frame(ReadOnlyMemory<byte> payload, long now, int ttlSeconds,
        CacheConsistency consistency);
    public static CacheRead<T> Decode<T>(ReadOnlyMemory<byte> frame, ICacheCodec<T> codec,
        long now, CacheConsistency consistency) where T : notnull;
}
public interface ICache<T> where T : notnull {
    CacheConsistency Consistency { get; }
    Task<CacheRead<T>> GetAsync(CacheKey<T> key, KxContext context);
    Task PutAsync(CacheKey<T> key, T value, int ttlSeconds, KxContext context);
    Task RemoveAsync(CacheKey<T> key, KxContext context);
}
public interface ILoadingCache<T> : ICache<T> where T : notnull {
    Task<T> GetOrLoadAsync(CacheKey<T> key, int ttlSeconds,
        Func<KxContext,Task<T>> load, KxContext context);
}
```

内存包中命名空间仍为 `Kx.Cache` 的 public sealed `MemoryCache<T>(ICacheCodec<T> codec, IClock clock, int maxEntries = 256, int maxBytes = 1048576) : ILoadingCache<T>` 与适配包的 public sealed `KvCache<T>(ICfKv kv, ICacheCodec<T> codec, IClock clock) : ICache<T>` 均约束 T 为 notnull。前者按实例发布，保证同一实例内发布、失效及读快照有确定先后，后者只声明最终一致性，不暴露自动加载。API 的 miss 为 `(false, default)`，必须检查 Found，命中 0 或 false 仍是命中。禁止存 null、异常、流、句柄和凭据。Codec.TypeId 在构造时冻结，消费方提供已注册的静态编码器，同一 Region、TypeId、Schema 只允许单一值契约。结构或编码改变须递增 Schema，旧键自然过期，不尝试反序列化其他版本。

## 物理键、字节格式与时间

1. Region 与 TypeId 均匹配 `[a-z][a-z0-9_.-]{0,31}`，Schema 为正 int，Id 为非空、无控制字符的有效 Unicode 字符串。Id 必须覆盖改变返回值的全部规范输入，不能用不稳定 GetHashCode。组合键由生成的调用方按每个字段的 UTF-8 字节长度十进制、冒号和原文拼接，字段按键成员清单的显式顺序，整型用 invariant 十进制，区分空文本与未提供。禁止未声明输入、格式化日期、本地化大小写折叠和隐式 ToString。组合多字段时 null 表示为 `-1:`。初版生成规则只接 string、int、long 和 bool（`1` 或 `0`），复杂类型必须用显式纯函数输出 Id。
2. Subject 必须有 SubjectId，包含可空的 TenantId；Tenant 要求 TenantId 非空且允许全租户共读；Public 仅限匿名上下文与全局公开数据。缺失或越权报 `cache.scope`。实际物理键按 `kx1|region|typeId|schema|scope|tenant|subject|id` 拼接，scope 为 0/1/2，最后三段由严格 UTF-8 字节的逐字节小写十六进制构成，空槽用 `-`。Tenant 忽略 subject，Public 两槽均空。先按字节预算计长，最多 512 个 ASCII 字节，不截断、不做 Unicode 规范化，超限、格式错误或未定义枚举报 `cache.key`。编码可逆，禁用秘密及敏感个人信息，部署使用不含业务语义的标识，日志不记录键。
3. 值布局为四字节 ASCII `KXC1`、8 字节有符号大端写入 Unix ms、8 字节有符号大端过期 Unix ms、Codec 字节。总长 20..65536 字节，超限 `cache.limit`。使用 checked 的 `now + ttlSeconds * 1000L`，本地 TTL 1..86400，KV TTL 60..86400，其余或溢出报 `cache.ttl`，不静默向上取整。写入时刻在编码后、实际提交前读取；过期与写入差应为范围内的整秒。读取检验长度、魔数和时间字段，`now < written` 或 `now >= expires` 视为 miss。不可解码、空返回或非法字段报 `cache.corrupt`，绝不当作默认值。编码器失败报 `cache.codec`。失败不重试，不将原消息输出。
4. 输入和输出均复制私有字节，读取和每个等待者分别调用 Decode，已返回的可变对象不能改变后续命中。调用前、外部 await 前及读取结果后执行 `context.ThrowIfStopped(clock)`；提交成功不因稍后超时重标失败。宿主明确拒绝归 `cache.provider`，按下文分别裁定读写的 Retryable。写或失效在发出后确认丢失报 `cache.unknown`，不声称已撤销。外层组合根只允许在读取 provider 故障时绕过缓存做一次已授权的无副作用查询，不能在写结果不明时重放业务。

## 静态键生成

`Kx.Cache.CacheIdAttribute(params string[] members)` 是可选 public sealed、只用于顶层封闭 sealed class 或 record 的单次标记，含只读 `string[] Members`。传入 1..16 个互异、可读、非索引、无副作用的实例属性名，按**标记中的显式顺序**编码，不受源码调序影响。字段类型限 string、int、long、bool 及其 nullable 形式。Kx.Generators 的 Cache 特性生成同命名空间的 `internal static class <Type>CacheId`，公开静态方法 `string Create(<Type> input)` 返回上文逐字段拼成的 Id。角色 CacheId。空清单、重复或超额报 KXCACHE001，属性不存在、不可访问或类型不支持报 KXCACHE002。生成函数不收主体或租户，隔离槽只由缓存从当前上下文填入。字段增删、次序或类型变更必须提高 Schema。手写键经相同金样验证。

## 逐字节示例和编解码边界

端口的值分两层。Cache 拥有物理键、帧头、大小限制和生命周期。应用提供 `ICacheCodec<T>` 并在组合根按 `(Region, TypeId, Schema)` 注册，要求每个三元组唯一绑定一个 Kx 值类型、一种载荷格式和一份键字段顺序。重复注册即在装配时拒绝。类型、格式与版本只从固定注册表获取，禁止按不受信任的载荷选择 CLR 类型或尝试另一个解码器。内存和 KV 使用完全相同的字节帧。仅当应用选择 JSON 时，应用自己的 codec 才能调用 Kx.Serialization 的静态 DTO 编解码器。主包和 KV 桥都不引用该包。禁止对二进制帧再做 JSON 包装、额外 base64、换行或 BOM。

以下四字段 Filter 仅用于 CA08 格式金样，在独立消费者同一程序集声明，`clock` 测试时间为 1000，`context` 的租户为 A、主体为 u。`valueCodec` 是应用注册的 `ICacheCodec<Counter>`，TypeId 为 v。组合根对照固定的 (v, 1) 校验 `Kx.Serialization.IJsonCodec<Counter>.TypeId` 和 Version，失败时拒绝装配。应用实现的适配器只把 Encode 传给 JSON codec，Decode 将传入的私有 byte[] 作为 ReadOnlyMemory<byte> 读取。若通用 JSON codec 接受未知属性，则在本适配器额外验证成员清单。示例的 JSON 载荷仅接受一个名称为 n 的字段，类型为规范十进制字符串，精确映射 Int64，字段缺失、额外字段、重名、前导零、数字 token 和尾随内容均拒绝。

```csharp
[CacheId("Locale", "Name", "Live", "Limit")]
public sealed record Filter(string? Locale, string Name, bool Live, int Limit);
[Kx.Serialization.KxJson("v", 1)]
public sealed partial record class Counter(long n);
```

JsonConsumer 直接引用 Kx.Core、Kx.Cache、Kx.Cache.Memory、Kx.Serialization，并以编译期 analyzer 引用 Kx.Generators（PrivateAssets=all），启用 Cache 与 Serialization。按 [Serialization](serialization.md) 的 `KxJsonAttribute(string typeId, int version)` 标记顶层 public sealed partial record class。公开的 `Kx.Serialization.IJsonCodec<T>` 只有 `string TypeId { get; }`、`int Version { get; }`、`byte[] Encode(T value)`、`T Decode(ReadOnlyMemory<byte> utf8)`。生成的 `public static IJsonCodec<Counter> JsonCodec { get; }` 只读共享。适配器与以下调用仅在独立消费者编译。

```csharp
internal sealed class CounterCodec : ICacheCodec<Counter> {
    private readonly Kx.Serialization.IJsonCodec<Counter> json;
    public CounterCodec(Kx.Serialization.IJsonCodec<Counter> json) {
        if (json.TypeId != "v" || json.Version != 1) throw new ArgumentException();
        this.json = json;
    }
    public string TypeId => json.TypeId;
    public byte[] Encode(Counter value) => json.Encode(value);
    public Counter Decode(byte[] bytes) {
        var reader = new System.Text.Json.Utf8JsonReader(bytes);
        if (!reader.Read() || reader.TokenType != System.Text.Json.JsonTokenType.StartObject ||
            !reader.Read() || reader.TokenType != System.Text.Json.JsonTokenType.PropertyName ||
            !reader.ValueTextEquals("n"u8) || !reader.Read() ||
            reader.TokenType != System.Text.Json.JsonTokenType.String ||
            !reader.Read() || reader.TokenType != System.Text.Json.JsonTokenType.EndObject ||
            reader.Read()) throw new FormatException();
        return json.Decode(bytes);
    }
}
```

在消费者异步方法中使用以上类型。

```csharp
var valueCodec = new CounterCodec(Counter.JsonCodec);
var id = FilterCacheId.Create(new Filter(null, "é", false, 12));
var key = new CacheKey<Counter>("profile", 1, id);
var cache = new MemoryCache<Counter>(valueCodec, clock);
await cache.PutAsync(key, new Counter(9007199254740993L), 60, context);
var hit = await cache.GetAsync(key, context);
```

类型声明与该消费者放在同一命名空间。每步都可单独比较。

| 位置 | 必须得到的值 |
| --- | --- |
| FilterCacheId.Create | `-1:2:é1:02:12`，14 字节，此处 é 为 U+00E9。若改成空 Locale，开头变成 `0:` |
| 完整物理键 | `kx1\|profile\|v\|1\|0\|41\|75\|2d313a323ac3a9313a30323a3132`，52 字节，表格分隔转义表示实际 ASCII 0x7c |
| 头部 [0,4)、[4,12)、[12,20) | `4b584331`、`00000000000003e8`、`000000000000ee48`，分别是版本 1、1000 和 61000 |
| 载荷 [20,44) | `{"n":"9007199254740993"}` 的严格 UTF-8。最后一字节是右花括号 |
| 命中值 | Found=true，Value.n=9007199254740993L。单项 LRU 预算恰为 96 字节 |

读路径严格按以下顺序分类，物理 KV 无值返回 miss，宿主返回零字节表示有值但帧损坏。短于 20 或大于 65536 的已存帧、魔数不匹配、checked 的过期减写入溢出、TTL 不在所属后端范围或不是整秒，均报 `cache.corrupt`，不进入 Decode。帧头合法后才判时间窗，窗外不调用 Decode。通过才把剩余的全部字节交给同一 codec，必须完整消费。Decode 抛出或返回 null 报 corrupt，不能驱逐 KV 的后来值或自动回源。写路径先验键、作用域、TTL 和非空值，再调用 Encode。空引用或编码异常报 `cache.codec`；字节数为零合法，仅代表 codec 允许的空载荷。超过 65516 字节拒绝写入。Codec 只负责载荷，调用方负责在编码前后检查停止条件。仅对 KV 写入和删除将 NotSubmitted 与 SubmittedUnknown 分别映射 provider 与 unknown。KV 条目旧版本不能凭本地锁或读后删除获得全局一致性。

## 本地状态机

- 构造时要求 maxEntries 在 1..4096、maxBytes 在 20..16777216，超界抛 ArgumentOutOfRangeException。字典索引加双向 LRU，容量按物理键 ASCII 字节数与完整值帧总和计，附加元数据按 maxEntries 另计。命中移到表头，过期按引用复核删除。单项超过总预算报 limit，不连带淘汰其他键。替换先扣除旧项，再从尾部淘汰到两个约束都满足。私有短锁只管索引、链表、不可变帧交换和加载登记，不在锁内解码或调用用户代码。Worker 同样采用同步临界段，不把 await 放进临界段。
- 每个物理键有一个**当前加载记录**。未命中者在锁内二次检查。若已有同一 KxContext 引用、同一 TTL、同一键的加载，加入现有等待，调用方保证同键同加载语义。此时只运行一次 load，共享停止条件，除加载者外最多 32 个等待者。同一上下文遇到不同 TTL 的在途记录报 `cache.busy`，不加入、不重复调用。不同上下文即使 TraceId 或租户相同，也绝不共享 Task 和请求 I/O。它们各自执行 load，但不登记为该键的发布者，不回填。所有加载者包括绕过共享的调用都受同一实例 32 个进行中 load 的上限，超限或超额等待者报 `cache.busy`。load 不得递归调用同一加载器，生成的实现只把剩余管道传给 load。
- 登记加载者在锁外执行并编码。成功后仅当字典中记录仍与其**引用相同**，才在同一个临界段写入和移除登记。Remove 即使键为空也先撤销登记，显式 Put 同样撤销，随后执行删除或替换。加载完成或失败只清除自己的登记，绝不删除后继。撤销时已开始的读允许得到先前结果，后来的读不得加入旧加载。失败、取消、截止、无效值均不回填，清理后才在锁外唤醒等待者。load 原始异常保留。加载委托只能用于当前调用，在请求结束前必须等待加载清理。等待者不能脱离当前上下文延续宿主句柄，独立取消的调用使用不同子上下文。
- 缓存透明接入点位于 Security、Validation、Idempotency 之后，仅对可复读的单值查询生效。缓存命中不进入下层重试和事务。写成功且已确认提交才触发 Remove，失败不驱逐，写后失效失败用独立事件记录，不能将已提交业务改判失败。需要强一致读的路径直接走权威存储。

## 从应用绑定到并发结算

- 组合根为每个逻辑区域建立只读登记项 `(Region, TypeId, Schema, Scope, KeyFields, Codec, Provider, TtlSeconds)`，先比对声明与运行时 codec，再按登记项构造强类型缓存与键。Scope、Schema 和 Provider 由静态业务操作选择，不能从请求字段覆盖。即使载荷类型相同，不同形状的键也必须有不同的 Region 或 Schema。JSON 适配版本取 1..65535 的交集。本地实例仅在 codec 无状态、线程安全、每次 Decode 都归还独立可变实例时允许部署级共享。禁止在加载记录清理后保留 load、KxContext 或请求服务。请求级 KV 桥使用同一份键清单，端口只借用到最后一次 await，清理由入口负责。两个实现都没有后台任务、定时器或自己持有的宿主租约。
- GetOrLoad 先验键、作用域、TTL 和 load，命中也拒绝非法 TTL。首次查找和未命中登记在同一短同步段执行，不在段外拿着一次 miss 直接开工。读取在得到不可变帧引用时确定可见版本，锁外检查、复制和解码。若过期或时钟回拨到写入前，回锁仅当索引仍指向原记录才删除并重新查找，不能删除新值。KV 对这两种时间窗外的值只报 miss。损坏的帧一律报 corrupt，不登记 loader。LRU 移动也只作用于同一记录。Put 在锁外完成编码、总预算检查、TTL 溢出检查和停止复核，全部通过才进临界段撤销加载并替换，失败的 Put 不影响在途发布权。
- 已撤销的加载仍占一个活动名额直至完成。只有登记者与同一上下文的等待者共享一个完成信号，绕过登记者独自执行相同的编码、预算检查及结果复制。先对私有副本做一次 Decode 得到加载者自己的返回值，失败为 corrupt，不能发布。停止条件和写入时钟在编码及试读后复查。只在登记仍相同时发布，已撤销或绕过的调用仍可获得自身加载结果。所有分支先清理登记、释放名额，再于锁外完成共享信号。附加读者每人再独立 Decode 一次并检查停止；拒绝在 continuation 内持锁进入新调用。并行等待者最多 32 人，每次结果最多 65516 字节载荷，帧和解码对象均计入峰值报告，maxBytes 只限制常驻 LRU。限制内存更严的目标在组合层限制并行请求，禁止将 LRU 上限当成总进程预算。
- 先按 ICfKv 操作分类。GetAsync 失败始终先检查原取消和截止，再按 Code 映射，cloudflare.transport 为可重试 cache.provider，其他为不可重试 cache.provider，Observation 不改变读分类。PutAsync 和 DeleteAsync **没有 Submission 返回值**。正常完成代表已确认，异常读取 `CfPortException.Observation`。NotSubmitted 时原调用已停止先传播停止，否则报 provider，仅 cloudflare.transport 可重试。SubmittedUnknown、发出后原因不明的取消或断流均报 unknown，即使父令牌随后取消。只允许读取阶段明确可重试的 provider 错误走一次授权回源，禁止在 denied、corrupt、unknown 或已取消时回源。回源不自动 Put，成功写入与删除不做二次读确认。
- 登记表切换时旧 Schema 的加载者仅可填原命名空间。数据版本由拥有业务数据的服务提供，并作为显式键字段加入每次读写，不能仅靠 Schema 代表对象变更。回滚读者须重新获取当前对象版本，无法确认时绕过缓存。需要 Durable Object 权威读写时走 [SQLite](sqlite.md) 的 DO 适配或实例内已定义的业务存储边界，V1 不注册第三种 CacheConsistency，也不把 KV 成功回执解释成强一致性。

### 业务键与加载版本

应用以独立 Region=profile_live、TypeId=v、Schema=1、Subject 注册下列业务键。通过授权与校验后，从权威源读取当前不可复用的对象版本，将查询条件与版本固定在同一不可变输入。没有版本证据则绕过缓存直接查询权威源。以下 read 由组合根绑定同一对象、租户与主体，返回同一存储快照中的版本和值。

```csharp
[CacheId("Locale","Name","Live","Limit","ObjectVersion")]
public sealed record LiveFilter(string? Locale, string Name, bool Live, int Limit,
    long ObjectVersion);
```

```csharp
var filter = new LiveFilter(null, "é", false, 12, version);
var key = new CacheKey<Counter>("profile_live", 1, LiveFilterCacheId.Create(filter));
async Task<Counter> Load(KxContext ctx) {
    var (actual, value) = await read(ctx);
    ctx.ThrowIfStopped(clock);
    if (actual != filter.ObjectVersion)
        throw new KxException(new KxError("app.version_conflict","app.version_conflict"));
    return value;
}
var result = await cache.GetOrLoadAsync(key, 60, Load, context);
```

read 的类型为 `Func<KxContext,Task<(long Version,Counter Value)>>`。应用错误 app.version_conflict 作为加载原错交付，不编码、不发布、不在旧键上重读。KV 显式填充须在 Put 前同样调用 Load。旧远端写入即使晚于 Delete 也只能触及原版本键。

## CA11 在服务方法上声明查询与提交后失效

在 [Boot](boot.md) 模板的 Kx.Generated 命名空间内替换示例根。空业务项目引用 Core、Cache、Cache.Memory、Boot、Aop，编译期引用 Generators。在 `CacheDefaults.cs` 的文件顶层写 `[assembly: Kx.Cache.UseMemoryCache]`。沿用上文 Counter 和 CounterCodec 时才需要 Serialization。以下接口由 Prices 实现。授权后的业务入口从权威源取不可复用的 ObjectVersion，先构造不可变请求。Read 按该版本查询，读到其他版本抛 app.version_conflict。Retire 正常返回只代表已按该版本提交，冲突必须抛错。

```csharp
[CacheId("Id", "ObjectVersion")]
public sealed record PriceKey(long Id, long ObjectVersion);

[KxProxy("price")]
public interface IPrices {
    [Cacheable("prices", 60)]
    Task<Counter> Read(PriceKey key, KxContext context);
    [CacheEvict("prices")]
    Task Retire(PriceKey key, KxContext context);
}

[Kx.Boot.KxApplication, KxComposition("default")]
[Kx.Boot.UseStarter(typeof(Kx.Boot.StandardStarter))]
[Kx.Boot.UseService(typeof(IPrices), typeof(Prices))]
[KxExport("Prices", typeof(IPrices))]
internal static partial class App {
    [KxProvide("codec", KxLife.Singleton, Key="prices")]
    internal static ICacheCodec<Counter> Codec() => new CounterCodec(Counter.JsonCodec);
}
```

标准 Starter 提供 IClock。业务只调用 `await App.Prices(scope).Read(key, scope.Context)`。首次成功加载，同 scope 二次命中；`await App.Prices(scope).Retire(key, scope.Context)` 返回后旧版键已请求删除。后续读先取最新权威版本，未取得时走显式非缓存服务。不得将客户端自报版本直接用于该快捷路径。

1. Cache 新增两个 public sealed 方法特性，单次、不可继承。`CacheableAttribute(string region, int ttlSeconds)` 的 Region、TtlSeconds 只读，命名属性 `int Schema` 默认 1，`CacheScope Scope` 默认 Subject。`CacheEvictAttribute(string region)` 只读 Region。同一根内一个 Region 对应一个查询声明，零到多个失效方法引用它，复用同一请求类型、键函数、值类型、Schema、Scope 和缓存槽。查询限非空 Task<R>，失效限 Task，唯一输入须有 CacheId，另带末位 KxContext。声明者保证键覆盖所有变化来源，固定输入缺有效版本证明则禁用此声明。
2. 只对同编译中 [UseService] 选中的 KxProxy 生效。无选中根、跨版键、孤立失效、同名多读、两特性同标、与同方法显式 KxUse(Cache,…) 争用、非法返回和 TTL 等报 KXBOOT005，定位冲突标记。CacheId 自身仍报 KXCACHE001/002。Boot 读原始符号，Aop 单元 Requires 对应 CacheId 单元；接口、DTO 与代理必须在同一编译。类型按完整元数据名参与代理构造器排序。
3. 仅显式安装 `Kx.Cache.Memory` 并在当前应用程序集声明 `[assembly: Kx.Cache.UseMemoryCache]` 后才提供缺省工厂。按 Region 作 Key 注入唯一单例 `ICacheCodec<R>` 和无键 IClock，生成单例 MemoryCache<R>，默认 256 项、1048576 字节。显式同键 `ICache<R>` 可替换此槽，登记方负责核对 codec、版本、Scope 与一致性，KV 必须显式选择并限定调用级，最小 TTL 为 60。按 profile 过滤后，(ICache<R>,Region) 为独占槽。显式候选超过一份即报 KXDI002，普通标量的 Primary 不参与消歧。仅在需要默认工厂时才检查同键 codec，缺失报 KXDI001，多份同样报 KXDI002；启动期或请求级工厂在首次使用前再次校验声明与实际提供者，不能匹配即拒绝，业务调用为零。
4. 在代理内生成 internal sealed `Cache_Read(ICache<Counter> cache)`、`Cache_Retire(ICache<Counter> cache, ICacheEvictionSink sink)`，分别实现 `IKxAsyncAdvice<PriceKey,Counter>` 和 `IKxAsyncAdvice<PriceKey,KxUnit>`，均为 Cache 阶段 Order=0。调用 PriceKeyCacheId.Create 一次。同一实例加载接口使用 GetOrLoadAsync，loader 只调用本次 next。普通端口按 Get、Found 判断、一次 next、成功后 Put 排序。默认传播读故障，明确需要上文有限回源时改用手写策略。失效先固定旧键，等 next 正常完成才调用 RemoveAsync 一次。仅捕获删除阶段故障，提交后保留 next 的结果，不重放、不回滚。业务失败时删除和报告均为零。
   - 仅含 CacheEvict 的根需要无键单例 ICacheEvictionSink。用户用 `[KxBind("evictions", typeof(ICacheEvictionSink), typeof(EvictionCounter), KxLife.Singleton)]` 提供，零份时由 Core/Composition 生成空实现，多份在 Primary 选择前报 KXDI002。删除成功不报告。失败时只同步调用一次 Record，已知码 cache.unknown、cache.provider、cache.scope、cache.key、cache.codec、core.deadline_exceeded 按常量逐一映射，取消映射 cache.cancelled，其他一律 cache.provider。丢确认后又取消仍报 cache.unknown。禁止传原文、未知码、键、Exception 或 context。接收器只计数或有界入队，抛错即丢弃，不重试、不改变提交结果。
5. 方法特性仅描述已具备读写语义的业务接口，不判定提交状态。返回值中携带失败分支或需要跨事务提交钩子的操作，去掉便捷特性并使用手写 KxUse 或直接 ICache。需要重试的读取把有 Observation 的上游调用放在查询实现内，按 [Resilience](resilience.md) 先核对终态再返回 R，禁止把失败 Attempt 缓存成业务值。

## CA12 缓存故障时保留一次受控查询

商品价格页允许在缓存暂时不可读时回到权威源。授权结果、账本和必须强读的资料不经过这条路径。参考 [Spring Cache 的独立读写错误处理](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/cache/interceptor/AbstractCacheInvoker.java#L65)，将故障按真实调用阶段分开。CA11 的声明式默认仍传播读取故障，普通加载器的合并等待语义保持。以下示例沿用“业务键与加载版本”中的 key 和 Load，将末行替换为独立读取。需要明确回源的只读服务在手写策略中选择下面的独立方法。

```csharp
var reply = await CacheReads.ReadThroughAsync(cache, key, 60,
    Load, clock, context);
return reply.Value;
```

* Kx.Cache 新增 `public enum ReadPath { Hit, Filled, Bypassed }`、`public sealed record ReadReply<T>(T Value, ReadPath Path) where T : notnull`。静态 `CacheReads.ReadThroughAsync<T>(ICache<T> cache, CacheKey<T> key, int ttlSeconds, Func<KxContext,Task<T>> load, IClock clock, KxContext context) where T : notnull` 返回 `Task<ReadReply<T>>`。只用于已授权的无副作用读取。调用前固定同一对象版本，load 复查该版本。版本不符沿用 app.version_conflict。与默认 Cacheable 互斥，显式使用手写 KxUse 时每次最多执行一次 next。
* 先验参数、TTL 和预算。Instance 的 TTL 为 1..86400，Eventual 为 60..86400，其他一致性枚举拒绝为 ArgumentException。始终单独调用 GetAsync，不借用 ILoadingCache 的合并接口。命中时不运行 load，0 与 false 仍是 Hit。只捕获 GetAsync 范围内 `cache.provider` 且 Retryable=true 的失败，复查停止条件后仅回源一次，成功返回 Bypassed，不发 Put。cache.corrupt、不可重试 provider、denied、unknown、取消和截止均不回源。
* 普通 miss 才调用一次 load，非空结果复查停止条件后调用一次 PutAsync。Put 确认成功才返回 Filled。加载或回填故障原样传播，绝不重新执行 load。已派发且结果不明仍保留 cache.unknown，不把异常变成成功。对 load 返回 null 报 cache.codec，禁止写入。load 前和返回或失败后复查原停止条件。跨请求不合并任务，不触发隐式重试或二次读取。ReadPath 只供应用内部计数，不进入缓存键或公开响应。与 [RS15](resilience.md) 组合时，Load 只交付已确认且版本匹配的真实值。仅供展示的替代报价只能在整个缓存调用外产生，不能作为 Load 的成功值写回。

## CA13 · 按后端安装，默认值只能由应用激活

应用只需 Kx.Cache 即可按公开签名使用 CacheWire。Key 和 Decode 按 CA01、CA02、CA08 执行。Decode 不保留帧内存，向 codec 交付私有副本。后端固定传各自一致性枚举，操作开始前拒绝未知枚举，Frame 和 Decode 对未知枚举抛 ArgumentOutOfRangeException。TypeId 在后端构造时冻结，每次调用 codec 前后核对，改变即 cache.codec。禁止两个实现自行编写帧格式或靠友元调用内部方法。

1. Put、加载者在进入写路径前验证键、作用域、TTL 范围与停止条件。CacheWire.Encode 只编码一次，拒绝空引用或失败为 cache.codec，载荷超过 65516 字节为 cache.limit，交付独立私有副本。内存后端检查键与完整帧预算。加载者用载荷的另一份副本试读，失败为 cache.corrupt，不写入。
2. 编码、预算、必要的试读和停止复核均结束后，才读 `clock.UtcNowUnixMs` 传给 `CacheWire.Frame(payload, now, ttlSeconds, consistency)`。Frame 只复核一致性、TTL、大小与 checked 到期值，复制载荷并交付完整新数组，不调用 codec。随后按前述发布权与停止条件提交，锁内无用户代码。丢失发布权时不写。KV 的 expirationTtlSeconds 用同一 TTL，逻辑命中窗以帧内时间为准。

`Kx.Cache.Memory` 独占 LRU、加载合并、容量预算、失效时序与 `[AttributeUsage(AttributeTargets.Assembly, AllowMultiple=false)] public sealed class UseMemoryCacheAttribute : Attribute`。应用未声明该特性时，即使某个依赖带入 Memory，也不能生成默认实例。显式同键实现优先，零候选报 KXDI001，多候选报 KXDI002，禁用按安装顺序选择。`Kx.Cloudflare.Cache` 只负责 KV 输入输出和平台故障，作独立参数传入，不带 Memory。保留 CA11 业务方法签名和 CA12 故障语义。

## KV 与上游核对 · 2026-12-23

- KV 桥按单次调用使用 `ICfKv.GetAsync(key,context.Cancellation)`、`PutAsync(key,bytes,ttlSeconds,context.Cancellation)`、`DeleteAsync(key,context.Cancellation)`。每个操作至多一次宿主调用。不跨请求复用绑定。[KV 写约束](https://developers.cloudflare.com/kv/api/write-key-value-pairs/) 给出 512 字节键与最短 60 秒 TTL。[一致性说明](https://developers.cloudflare.com/kv/concepts/how-kv-works/) 表明负缓存也会滞后，因此删除完成后仍可能读到旧值。使用业务提供的不可变对象版本作为 Id 的一部分，绝不以 KV 失效保障撤权。写热点和需要条件更新的路径走权威 DO 存储，禁止抽象出虚假的全局 CAS。
- Spring Framework v7.1.1 [CacheAspectSupport](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/cache/interceptor/CacheAspectSupport.java) 区分执行前后驱逐。[AbstractCacheAnnotationTests](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/testFixtures/java/org/springframework/context/testfixture/cache/AbstractCacheAnnotationTests.java) 的 `testCacheableSync`、`testEvictException` 对应 CA03、CA05。Kx 采用成功后失效，放弃自动表达式和空值缓存。主线 [6774ccd](https://github.com/spring-projects/spring-framework/commit/6774ccd8e29d35898ef2fa47073e86ade0fc0501) 所查文件与稳定版相同。
- dotnet/extensions v11.1.0 [DefaultHybridCache.Stampede](https://github.com/dotnet/extensions/blob/ec513f282588f3913b27da41b51bca01c333b3a7/src/Libraries/Microsoft.Extensions.Caching.Hybrid/Internal/DefaultHybridCache.Stampede.cs) 与 [StampedeTests](https://github.com/dotnet/extensions/blob/ec513f282588f3913b27da41b51bca01c333b3a7/test/Libraries/Microsoft.Extensions.Caching.Hybrid.Tests/StampedeTests.cs) 在主线 [c6f509d](https://github.com/dotnet/extensions/commit/c6f509d560aca7c03cf60cd5105046e029a56594) 所查文件相同。`CompletedOldOperationDoesNotRemoveReplacement`、`MutableTypesNeverShareFinalTask` 映射 CA03、CA04。[Worker 请求 I/O 归属](https://developers.cloudflare.com/workers/observability/errors/#cannot-perform-io-on-behalf-of-a-different-request) 使跨请求合并不适用。以上是预定验证项，不能据此声称宿主已通过。

- [Spring 声明式缓存](https://docs.spring.io/spring-framework/reference/integration/cache/annotations.html) 的业务入口参照 [CacheAspectSupport.evaluate](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/cache/interceptor/CacheAspectSupport.java#L545-L590) 与 [AbstractCacheAnnotationTests.testEvictException](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/testFixtures/java/org/springframework/context/testfixture/cache/AbstractCacheAnnotationTests.java#L163-L176)。Aop 代理只在写成功后失效，静态 CacheId 与权威版本限定键。CA11 验收时，提交失败不删除，确认后失效一次，已提交结果不因失效失败改变。
