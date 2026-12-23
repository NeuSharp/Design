# Kx.Data · 按请求装配、事务及一致性

应用只有一套表模型。拿到 [Repository](repositories.md) 做常规访问，拿到 `IDataSession` 做定制查询。两者在同一请求和资源内共享经过核验的上下文。无装配需求的调用者仍可直接使用 [Kx.Sqlite](sqlite.md)。该层借鉴 Spring Boot 的 jOOQ 自动配置、Spring JDBC 资源管理、异常翻译和 Spring TX 的事务模板。WASM 入口显式传作用域，禁止依赖线程局部状态、请求全局变量、运行时扫描和隐式的跨库提交。

## 用户入口和公开契约

主包 `Kx.Data` 仅引用 Core、Sqlite，声明唯一 `[assembly: AssemblyMetadata("Kx.Generation","1")]`。以下名称位于同名命名空间。可空性是契约的一部分。数组型输入进入边界即复制，返回的字节只读且独立。枚举按列出次序从 0 开始。

```csharp
public enum DataEngine { Local, D1, DurableObject }
public enum DataRead { Primary, ReadYourWrites, ReplicaAllowed }
public enum DataPropagation { Required, Mandatory, Never, Nested, RequiresNew }
public enum DataOutcome { Committed, Duplicate, Conflict, NotDispatched, RolledBack, PendingParent, Unknown }
public sealed record DataOperation(string Scope, string Key, ReadOnlyMemory<byte> Request);
public sealed record DataCommit(DataOutcome Outcome, ReadOnlyMemory<byte>? Response);
public interface IDataSession : IDisposable {
    KxContext Context { get; }
    DslContext Sql { get; }
    DataEngine Engine { get; }
    DataRead ReadMode { get; }
    string Database { get; }
    string Tenant { get; }
    string Subject { get; }
    string SchemaFingerprint { get; }
    long NowUnixMs { get; }
    IDataWork Work { get; }
    void RequireSchema(string fingerprint);
    void Check();
    Task<T> ReadAsync<T>(Func<DslContext,CancellationToken,Task<T>> query);
    Task<T> WriteAsync<T>(Func<DslContext,CancellationToken,Task<T>> command);
}
public interface IWriteSet {
    IDataSession Session { get; }
    void ExpectOne(IQuery mutation);
    void Publish(string key,string destination,ReadOnlyMemory<byte> payload,bool reusableKey=false);
}
public interface IDataWork {
    Task<DataCommit> CommitAsync(DataOperation operation,Action<IWriteSet> stage,ReadOnlyMemory<byte> response);
    Task<DataCommit?> LookupAsync(DataOperation operation);
    T Transaction<T>(Func<IDataSession,T> body);
    T Transaction<T>(DataPropagation propagation,Func<IDataSession,T> body);
    void SetRollbackOnly();
}
```

`KxDataException : Exception` 为 sealed，构造器 `(string code, DataOutcome outcome, bool retryable=false)`。只读 Code、Outcome、Retryable 属性，Message 为已登记的 Code。未登记代码构造失败。异常及诊断不得携带 SQL、参数、数据库物理 ID、书签或租户明文。调用者捕获的错误与返回的提交结果共享同一组结果名，按名字映射，禁止跨枚举强制转换。

- `Database` 是逻辑名，ASCII `[a-z][a-z0-9_.-]{0,63}`。`Tenant`、`Subject` 是当前已验证上下文中的非空标识。公共作业用经过授权的系统主体和显式分区。`NowUnixMs` 每次读取调用 IClock，同一逻辑写在第一步冻结一次。RequireSchema 接受 64 位小写十六进制快照指纹，仅接受当前值或部署白名单显式证明可双向读写的旧指纹，失败 data.schema 且零 I/O。还未完成双写兼容的读者仅可在离线迁移流程使用。
- Check 验证尚未释放、作用域和资源代际仍有效、上下文与首次绑定相同，并调用 ThrowIfStopped。关闭幂等，关闭后拒绝所有访问。每个会话至多一项未结算操作，重叠直接报 data.busy；不阻塞调用线程，不在 WASM 排队。委托只调用一次，令牌来自 Context。枚举、映射、游标释放在委托完成前结束，禁止返回未消费 reader、惰性序列或子上下文。请求收尾先汇合已发写入，再关作用域。
- Sql 是高级入口，返回绑定同一受控 IExecutor 的 DslContext。由执行器核对会话有效性、读写类别、单次派发及预算，ReadAsync 只能终结一条已证明只读的查询，WriteAsync 只终结一条 DML。委托启动多条、写入 ReadAsync、绕开当前事务或递归调用同一会话均在违规派发前拒绝。不要因第二条被拒绝推断第一条已回滚。批量与结果依赖的处理使用 Work。直接 Sql 仍是借用句柄，终结操作复查租约。业务声明的共享租户表只可由已绑定租户条件的生成路径或显式审核的应用查询访问。
- 普通 CRUD 无需幂等键，失败不自动重放。需要可恢复提交的操作用 Work.CommitAsync。IWriteSet 仅在同步 stage 内有效。ExpectOne 限单个普通表作为唯一写目标，直接影响恰好一行。允许同库只读 EXISTS，包括单行 INSERT SELECT 的父级可见性校验。禁止其他写目标、跨库、raw 或未知副作用。与写集不同会话的仓库必须先按 Session 引用身份拒绝。Publish 接收已编码的目标载荷，保留键；不触发网络。stage 可构造 IQuery，不得执行 SQL、外部调用、嵌套提交或使用异步委托。运行时在 stage 的 finally 使写者失效，重入和关闭后再用报 data.stage。已发现的违规即使被用户捕获也使本次未派发写集失效。CommitAsync 的 stage 和两种 Transaction 的 body 应直接传入同步 lambda 或本次编译能核对实现体的同步方法组。预存委托、转发参数、外来方法组和显式擦除均触发 [KXDATA001](analyzers.md)。KXDATA002、003 检查逃逸和重入。未执行插件、全动态调用及间接调用不具备此静态保证。同步仍是调用前提，已擦除的 async void 无法靠 Action 的返回值识别，晚到的调用无法撤回已有提交。不得用未编译 schema 的同轮生成结果推断表。
- 非空用户响应最多 32768 字节，允许零字节。Request 上限 120000 字节，是不含重试次数和短截止的规范业务字节，含契约版本、主体分区、目标与命令。Scope 用逻辑名，Key 为 1..128 个 ASCII 字母数字或 `_.~-`。同一租户、Scope、Key，字节相同返回 Duplicate 及原始响应，字节不同返回 Conflict。每次查询和复用前重新授权。Unknown 和 PendingParent 不产生已完成响应，不清缓存、不确认队列、不自动重跑；只有 Committed 或 Duplicate 携响应。LookupAsync 未找到返回 null，不把一次空读视为未派发证明。

## 数据源、装配与资源归属

静态输入为 `DataRoute(string Database,string Tenant,string Resource,long Generation,DataEngine Engine,string Fingerprint,IReadOnlyList<string> Compatible)`。Resource 只取部署内注册的逻辑槽。Generation 为正 long，每次重绑、迁移切换或恢复严格递增。每次构造复制全部列表与键，重复、非法名称、未知默认库、同租户同名多项均拒绝。不同租户可映射到同一个有租户约束的物理库。多库必须指明逻辑名，不按注册顺序回退。

```csharp
public interface IDataEndpoint {
    DataEngine Engine { get; }
    long Generation { get; }
    string Fingerprint { get; }
    bool Active { get; }
    DataLease Open(DataRead read, string? previous);
}
public interface IDataCommitter {
    Task<DataCommit> CommitAsync(IDataSession session, DslContext journal, DataOperation operation,
        Action<IWriteSet> stage, ReadOnlyMemory<byte> response);
    Task<DataCommit?> LookupAsync(IDataSession session, DslContext journal, DataOperation operation);
}
public sealed record DataLease(DslContext Sql, Func<string?> Bookmark, IDisposable Owner);
public sealed record DataFlowLease(string Ticket,long Revision,string? Bookmark,bool PrimaryOnly);
public interface IDataFlow {
    Task<DataFlowLease> BeginAsync(DataRoute route,string flow,KxContext context);
    Task<bool> EndAsync(DataRoute route,string flow,DataFlowLease lease,
        string? bookmark,bool accessed,bool primaryRead,bool uncertain,KxContext cleanup);
}
public sealed record DataCompletion(IReadOnlyList<string> PrimaryNext);
```

1. `DataSources(IReadOnlyList<DataRoute> routes,IClock clock)` 是不可变根。`DataRequest Bind(IReadOnlyDictionary<string,IDataEndpoint> endpoints,IDataCommitter? committer=null)` 在宿主事件中构造一个独占、不可跨请求复用的门面。禁止全局缓存 env、DO 存储、用户、Session 或令牌。`DataRequest` 自身不可释放，只借用宿主管理的入口，私有逐请求表按逻辑库独占租约。命名空间 Kx.Data 只依赖 Core、Sqlite。
2. `IDataSession DataRequest.Open(string database,KxContext context)` 是普通入口，默认 Primary。`Task<IDataSession> OpenAsync(string database,DataRead read,string? flow,IDataFlow? ledger,KxContext context)` 用于要求跨请求一致性的流程。由宿主已授权入口调用，先验权再查租户路由，再验证资源、Engine、Generation、活动期及已测 schema 指纹。缺项 data.unbound、租户/主体不合法 data.identity、代际或资源生命周期不符 data.stale、指纹不符 data.schema。不得因找不到映射而跨租户使用默认库。成功只开一次；同一上下文、逻辑名、模式、流程及 ledger 重复取回同一实例，其他并发或不一致配置拒绝。已释放后不得在同一请求重开。打开中失败移除未发布项，按逆序清理。同步入口不等待异步工厂。`IDataSession DataRequest.GetOpened(string database,KxContext context)` 仅返回已打开、通过 Check、库名匹配且 Context 引用相同的原实例，保持 ReadMode、flow 与 ledger 不变。未开报 data.unbound，打开中报 data.busy，错身份报 data.identity，过期或已关报 data.stale。该方法不新建、不改变模式、不执行 I/O。
3. `DataRequest` 是请求种入值的一部分。入口把它包装进业务 `RequestResources`，以 Boot 的 `host.OpenScope(verified, App.RequestSlot, resources)` 开 scope。生成的 Scoped 工厂以相同 context 与显式库名取得 IDataSession；DAO、仓库和业务服务共享同一个槽。Core 工厂持门闩，只能调用无 I/O 的 Open 或 GetOpened。宿主先开物理资源。需异步准备时在获授权后、开 scope 前 await OpenAsync，工厂只调 GetOpened。注册成功的会话由 Core 逆序释放，预开者额外在入口 finally 的 scope 清理后逐个 Dispose 兜底，即使后续没有解析仓库或开域失败。重复 Dispose 不再关闭 DataLease.Owner。KxScope 的托管释放先于底层绑定关闭。被强制撤销后未发调用一律失败，已发写入仍收集提交证据。
4. `Task<DataCompletion> DataRequest.CompleteAsync(KxContext cleanup)` 在已发操作结算之后、释放 scope 和发布成功响应头之前执行一次，持久化流程书签；cleanup 是宿主的独立短预算，身份与原上下文一致。开始收尾即封闭新访问，逐项尝试结算流程，成功和异常路径都要走到 scope 清理。由宿主显式持有作用域的入口负责调用。使用自动关域的适配器时，须在它关域前从处理器 finally 交回已结算的请求；无法保证该顺序时，改用宿主显式持有 scope 的调用路径。若响应为长流，采用有限页查询，首字节前完成该页，后续页在新入口重验。书签结算失败不撤销已确认的业务提交。PrimaryNext 是独立只读列表，按 Ordinal 升序列出需在同一流程下次强读的逻辑库，成功且无降级时为空。只在宿主可信状态中传递，后续读取必须走主库。无法可靠传递该标记时此流程从开始就只启用 Primary。

### Cloudflare 与跨请求读写

- `Kx.Data.Cloudflare` 提供 `static CloudData.D1(ID1Database db,long generation,string fingerprint,Func<bool> active)` 和 `CloudData.DurableObject(IDurableSqlStorage storage,long generation,string fingerprint,Func<bool> active)`，均返回 IDataEndpoint，分别交给 CloudflareContexts.D1 和 DurableObject。数据库绑定先由宿主打开，平台上下文只借用端口，DataLease.Owner 只关自建会话。Local 用 `LocalData.From(Func<DslContext> create,long generation,string fingerprint,Func<bool> active)`，返回 IDataEndpoint；连接由宿主工厂持有到调用结束。先在 scope 外打开连接并用 SqliteContexts.Local 创建借用的上下文，工厂仅返回该值。DO 外部按经过核验的同一资源路由到目标对象，绝不在 Worker 端伪造本地存储。
- D1 Primary 不开副本会话，使用原数据库主库路径。ReplicaAllowed 只给明确允许陈旧的查询，Session 约束 first-unconstrained，不允许写。ReadYourWrites 在已验证 flow 下读出前一书签，无值取 first-primary；用 WithSession 取得整个单次调用唯一的 D1Session。结束后只收集已确认访问的最终原生书签。未启用 Session 能力时强读仍用 Primary；禁止把任意不透明用户输入交给 OpenSession。DO 与 Local 走相同对象或资源的提交后读，不开放 ReplicaAllowed。
- flow 是宿主发放的会话内逻辑流程 ID，路由与 ledger 分区至少含 Database、Tenant、Subject、Resource、Generation、flow。禁止直接从 HTTP 查询串选择物理资源。只保证同一流程串行写后读。首个 revision=0，无书签。BeginAsync 在读库前原子登记唯一 Ticket 并返回版本快照。发现未退出的旧 Ticket 时持久标记 PrimaryOnly，返回的 Bookmark 必须为 null。保护期内新开会话使用新的 first-primary，只读。当次 ReadMode 仍为 ReadYourWrites，所有写入与持久核对在派发前拒绝。缺失可靠 ledger 或不支持 Session 时从开始即固定 Primary，ReadMode 反映实际模式。已启用 ledger 但 BeginAsync 失败时不派发业务写，禁止绕过未决状态。
- EndAsync 按原分区、Ticket 和 revision 原子结算一次。已结算的请求注销 Ticket，写入结果未知则保留待核 Ticket。成功用最终非空书签 CAS 推进版本加一，无访问（accessed=false）时保留原进度。失败时不发布新书签，存在已发调用则以 accessed=true、bookmark=null 进入主库保护。打开失败、取消和收尾异常也要尝试结算。已发写结果未知传 uncertain=true。访问后缺书签也必须置 PrimaryOnly 并返回 false，若写已确认则无需保留待核 Ticket。版本冲突或 uncertain 时禁止覆盖，置 PrimaryOnly 并返回 false。仍有旧 Ticket 时保留保护，即使已有成功 CAS。仅在旧请求全部退出后**新开**的保护期请求确认主库读取（primaryRead=true）、取得非空书签且无冲突时才升级版本、重建水位并解除保护。其余保护期结算返回 false。失联 Ticket 须由宿主证实旧调用退出、已发写已结算才可清除，不能按超时清除。EndAsync 失败、返回 false 均列入 PrimaryNext。禁止按字符串排序书签。
- 强读、带书签读和幂等核对绕过最终一致缓存。提交后数据库缓存失效由持久意图驱动，失效失败不能把成功改写为失败。 [Sessions 上游](https://developers.cloudflare.com/d1/best-practices/read-replication/)
- 资源绑定、分区、提交器与指纹的部署表属于应用组合根。单库的 `orders` 逻辑名在不同 profile 可以指向 Local、D1 或 DO，禁止在同一作用域中切换。版本变更只影响新请求，撤销旧资源时将 active 置 false。

### DA14 · 一个订单只有一个写入方，列表可跨对象查询

**产品需求。** 订单服务需要并发修改不同订单，客服需要按买家跨对象翻页，刚完成付款的用户不能看到旧状态。单库能同时满足这些条件时保持现有单库装配。显式启用组合模式后，每个订单的唯一权威记录在一个 DO，D1 只保留可重建的查询投影。提交成功只确认 DO 内的业务行、恢复记录和发布意图。队列接受、D1 可见和回执核销分别取证。参考 [Spring Modulith 的发布登记与恢复](https://docs.spring.io/spring-modulith/reference/events.html)，将待办和来源变更落在同一个事务。按 [DO 私有存储](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)、[队列至少一次投递](https://developers.cloudflare.com/queues/reference/delivery-guarantees/) 和 [D1 单批事务](https://developers.cloudflare.com/d1/worker-api/d1-database/) 分设边界。

以下公开契约由 Kx.Data 提供。record 均为 public sealed record class，枚举从零起。视图为可选实例，未启用时不分配队列或索引。每个来源逻辑库首版只绑定一个投影，一个物理表组只服务一对来源和索引。存量应用首次启用先停写，按当前聚合版本和删除记录初始化来源快照与空票表，再按重建流程构造目标，验证前禁止同时启用旧直写入口与新命令入口。订单实例 `new ProjectionPlan("orders","order_view","orders.snapshot",7)`。

```csharp
public sealed record ProjectionPlan(string Origin,string Index,string Destination,long Generation);
public sealed record ProjectionStamp(long Generation,string Id,long Version);
public sealed record ProjectionImage(string Id,long Version,string Group,long Sort,
    bool Deleted,ReadOnlyMemory<byte> Value);
public sealed record ProjectionAnchor(long Sort,string Id);
public enum ProjectionSource { Index, Origin, Pending }
public sealed record ProjectionHit(ProjectionSource Source,ProjectionImage? Item);
public sealed record ProjectionPage(ProjectionSource Source,
    IReadOnlyList<ProjectionImage> Items,ProjectionAnchor? Next);
public interface IProjectionOrigin {
    Task<ProjectionImage?> ReadAsync(string id,long generation,KxContext context);
}
```

`public sealed class ProjectionStore` 的构造器为 `(ProjectionPlan plan,IDataSession session,IProjectionOrigin? origin=null)`。构造与每次使用检查会话、授权、Primary、声明库名、当前部署代际及表版本。索引端角色只允许查询或持受信消费权限的处理器应用事件，来源端角色只允许同一写集登记和核销。生产角色由组合根分开注入，不将索引写能力注入业务。下列成员均 public。

| 入口 | 合同 |
| --- | --- |
| `ProjectionStamp Stage(IWriteSet writes,ProjectionImage image)` | 来源端只冻结同会话变更，必须与本次业务写共用 CommitAsync。返回的版本只在 Committed 或同请求 Duplicate 时对外可见。删除也递增版本并发布墓碑，禁止复用业务键 |
| `Task<ProjectionHit> GetAsync(string id,ProjectionStamp? minimum)` | 先验权，再读 D1 Primary 的含墓碑记录。无 minimum 明确接受最终一致。带 minimum 要求同 ID、同代且版本足够，缺行或落后只回源同一个 DO 一次。回源仍低、无行、无端口或已证实暂时不可用则 Pending/null。达到水位的墓碑给实际来源与 null。拒绝、取消、过期均保持原错误。强制最新或权限判断只用来源，绝不根据 D1 决定写权限 |
| `Task<ProjectionPage> ListAsync(string group,int size,ProjectionAnchor? after,ProjectionStamp? minimum)` | 每次重新授权组与水位键。带水位先查同一代 D1 主库该键含墓碑版本，未达到返回 Pending、空列表、无游标。已达或无水位才查询可见行，按 Sort DESC、Id DESC 严格续页，size=1..32，多取一条，下一锚点来自最后交付行。最多两次有序主库读，期间同代版本单调且租约保持有效。列表永不跨对象扇出，不承诺跨页快照 |
| `Task<DataCommit> ApplyAsync(string key,ReadOnlyMemory<byte> original,ReadOnlyMemory<byte> payload)` | 只供索引消费入口，原帧与已验证 payload 来自同一个 Delivery。以 Scope=`projection.apply`、原消息 ID 和原帧原字节进入 Work。原子写入接收记录、核销凭据及目标行。无回复用空字节。确认冲突进入隔离，不擅自确认未知结果 |
| `Task<DataCommit> ConfirmAsync(string key,ReadOnlyMemory<byte> payload)` | 仅允许受信核销任务在读到 D1 已提交的同租户、同代、同键、同内容凭据后调用。以 Scope=`projection.confirm`、原键及同一载荷进入来源 Work，精确删一张未核票并将待办减一，重复核销不再扣减。未取得凭据时禁止调用 |

**固定路由与编码。** 两个库名不同。来源和索引分别开独立请求，禁止把 D1 绑定移交给 DO 写集。租户来自已验证上下文，受信资源目录按租户和来源逻辑名维护 256 个虚拟桶到对象逻辑槽的完整映射。对业务 Id 的 ASCII 字节做 FNV-1a 32，初始 2166136261，每字节先异或再乘 16777619，按 32 位无符号回绕，低八位为桶。`o1` 落桶 125。该算法仅用于分布。相同 Id 在不同租户映射不同对象。每个对象只服务同租户的登记桶，到达时再次检查桶、代际、授权和 Ready。路由选择在打开 DataRequest 前完成，本次仍只提交一条精确 DataRoute。应用不能把物理对象名当参数传入。D1 以租户为路由单元，每个租户一个索引目标。索引不能容纳单个租户时停止新增分配并报告容量，不进行无界多库扫描。

* `Id`、`Group` 为 1..64 个 ASCII 字母、数字、`_.~-`。Generation 与 Version 为正 long，Sort 为非负 UTC 毫秒。Value 是应用已编码的完整只读快照，最多 2048 字节。投影 v1 按 `01, i64 Generation, u8 Id长度, Id, i64 Version, u8 Group长度, Group, i64 Sort, u8 Deleted, u16 Value长度, Value` 顺序，大端，Deleted 仅 0 或 1，墓碑保留键和排序元数据，Value 为空。拒绝截断、多余字节、未知版本、溢出。各入口立即复制可变字节。返回列表和行不借用数据库游标。
* 消息键为 `p1.<代>.<版本>.<Id>`，前两个数用无前导零正十进制，余下全部字符是 Id。租户通过受信投递入口验证，禁止仅靠载荷恢复身份。A、B 的入口与投递物理队列分别为 orders-a、orders-b。发布侧在已验证的单租户作用域创建独立 QueueBus，逻辑目的 orders.snapshot 只绑定本租户队列。每条队列只能由该租户的授权生产者写入。接收侧按实际队列名静态登记 Source 和唯一租户，两个输入均为 reliability.effect v1。部署先核对写入权限及实际资源映射，错绑或同一源映射两租户禁止启用。运行时未知来源、批次身份与绑定不一致或者无法证明整批同租户时，在解码、查询、派发、Ack 或 Retry 前拒绝整批。同名业务键与消息键可以跨租户重复，故不靠帧或 ID 猜测租户。受保护的水位和列表锚点绑定来源、租户、主体、索引、代际、查询组、过滤条件和排序，撤权或换代即失效。裸记录只用于进程内。水位只能在发布响应前由受信层从已提交回执生成。带水位的详情和列表强制绕过缓存。若买家变更会影响可见性，先向权威授权源复核，禁止按旧索引列授权。不同命令重用同一键或同版本不同内容必须检出，绝不按到达次序覆盖。

**交付协议。** 沿用现有 Data.Reliable 的操作表、直接计数守卫与 Outbox。领域事件包含完整投影，新版本可以跳过缺失的旧投影版本。增量事件禁止走本协议。

1. 来源同一同步 stage 先登记业务 CAS，随后 Stage 依次预占一份在途容量、插入未核票、更新可重建来源快照、调用 `Publish(key,plan.Destination,payload,true)`。来源快照首次必须为 v1，之后严格递增一，所有 DML 必须直接影响一行。每笔只改一项业务聚合。只对已证明持久去重的目标开放。来源表、票、意图、操作和业务行共同回滚。SOFT DELETE 对应版本化墓碑。普通 CRUD 不隐式发布，开启投影的服务只导出显式命令入口，不再暴露绕行写仓库。
2. Relay 用普通 `reliability.effect` v1 字节封套，复用首次 ID、时间和原载荷。队列接受不释放容量。接收端在已授权作用域核对 source、租户、代际、键和帧，再应用。目标单批先登记同键原帧，再写受目标代际约束的凭据，最后按版本 UPSERT。较旧行保留原值且登记旧消息已消费。同版本异文拒绝，所有权和冲突检查先于 Ack。Committed、同请求 Duplicate 才 Ack。Unknown 按原键、原帧在主库核对。输入非法、已证明冲突、旧代转持久隔离，隔离未确认不得 Ack。每次只处理一项。
3. 经授权的核销任务按 (创建时间,键) 正序从来源分页取票，一次至多 8 项，读 D1 主库凭据后在新来源事件中逐项核销。缺凭据的票保留，下一轮从游标之后起查，到尾后回绕。每个来源事件处理一键。到达队列保留边界仍无消费凭据时查死信和原始投递记录。仅在复核授权、同键去重有效期和所有既往尝试后，按原消息键及完全相同的原帧由受审恢复流程重投。无法证明时进入人工核对，不复原为新命令。单个对象默认上限 256 份未核票，可下调至 1。满额时新命令有条件更新零行，直接守卫回滚，已提交的重复操作仍可查重。达到上限的 80% 向上取整或最老未核票达到 60 秒即报告滞后。观察项为未核票数、最老秒数、回源次数、Pending 次数、冲突数和重建位置，不带实体、租户或队列正文。未知、死信及恢复仅凭已验证回执消账，不按年龄删票。
4. 运行时拒绝用 `data.stale`、`data.identity`、`data.schema`、`data.budget` 或 `data.unsupported`。只有强读和明确回滚证据足以确认容量用尽时返回 `data.projection_full`，其他失败保留原结果。损坏载荷报 `data.projection_format`，同版本异文报 `data.projection_conflict`，均不自动重试。Pending 是查询结果，不影响已经成功的命令。

**分片与重建。** 容量以受信配置的每资源字节预算和实际更低的宿主上限为准。使用量达到 80% 或经核实的持续热点时由部署器生成迁移建议，禁止自动改变映射。热点定义为连续三个一分钟窗口内该桶对本对象的已准入命令占比 ≥80%，且每个窗口所有来源写命令数均 ≥100。缺测不推算命中。初始每租户的桶可共用对象。分裂以整桶迁移到另一个已登记对象，禁止把一个热点键拆给多个并行写者。共享对象要按桶导出完整业务、投影及恢复记录。若技术表缺少可靠的桶归属，先迁移整个对象，禁止猜测拆分。

1. `Freeze → Drain → Copy → Compare → Activate → Verify` 由目标之外的部署日志按租户排他推进。阻断新写，排空在途与 Relay，逐项核对所有票、未知提交和外部回执，未决则停在 Drain。冻结旧写者后按桶、Id 升序从权威来源重新读取完整快照和墓碑。禁止由 D1 旧列表反建来源。
2. 新索引以空库和新代际开始，按每批最多 64 行及共同字节和宿主限额的最小值写入，单批数据与批次检查点同一目标事务。检查点含来源快照标识、桶、末键、累计数、批号、内容摘要及目标代际。进程重启只认目标强读确认的连续前缀。若遇绑定变化或无法确认提交，按部署日志隔离。重新编码新代际，不发布任何新业务事件。旧代接收和核销记录作为只读对账材料保留。
3. 逐租户逐键比对业务版本、完整投影字节与墓碑，验证权限和查询索引后才允许资源目录原子切换。切换前必须同步核验来源聚合与快照，来源继续写入时按新代编码，未变更的旧快照只供已核验的迁移读取和按新代重新封装，旧代载荷不得作为新事件。旧写者、书签、锚点、缓存和迟到消息全部失效。新读取及新写各验证一次。切换前失败可废弃隔离副本，旧代重新核验后恢复。切换后旧代保持只读，若新代已写，回退也要重新冻结、对账、以新代迁移，禁止直接切旧指针。

## 事务、恢复与异常

`Transaction(tx => Apply(tx))` 默认使用 Required，Apply 必须同步完成。由同步调用方显式接收子 IDataSession，以子会话重新构造所有参与仓库。必须在同一数据库、同一资源、同一上下文下完成，父 Sql 暂停派发直至子回调清理完成。被捕获的外层仓库不会自动加入子事务，调用报 data.foreign_session。默认不自动重试任何写入，禁止跨 await。逐层回调返回应为已物化结果，Task、ValueTask、异步流、async void、伪装成 object 的 awaitable 在可静态识别时拒绝，运行时发现则抛出并回滚。

| 传播 | 入口与结果 |
|---|---|
| Required | Local 或 DO 的首次调用用 TransactionResult。已在子会话内则加入同一个物理事务，异常即使被外层捕获仍标记 rollback-only；外层试图提交报 data.rollback_only |
| Mandatory | 仅允许在已有活动事务的子会话中加入，否则 data.transaction_required |
| Nested | 无外层时等价 Required。仅对已实测支持的保存点或同步嵌套开放，子级失败只撤销本层；若底层把外层标脏则整组回滚 |
| Never | 已有事务拒绝 data.transaction_active；否则执行一次普通同步调用，不获得原子保证 |
| RequiresNew | 首版所有目标在回调前拒绝 data.unsupported，不能借用另一连接假装等价 |
| D1 | 所有同步回调均在回调前拒绝。只接单语句或在首次派发前可冻结的 CommitAsync，禁止模拟结果依赖事务 |

SetRollbackOnly 在当前物理事务登记一次，只能置位；Nested 归独立层。声明式事务接 [AOP](aop.md) 的同步事务策略，以应用的 Scoped 适配器连接同步策略与目标。策略在 Transaction 的回调内把子会话交给本次调用独占的适配器，调用 next()，finally 清空借用值。代理目标仅持有该适配器，在实际调用中由显式工厂以子会话新建 handler 和仓库。适配器拒绝重叠、错身份与未入域访问。KxNext 不传会话，禁止复用父仓库或用线程状态传递。需要异步网络、模型、队列、跨 DO 或多库的调用按独立事务与持久意图编排，不进入同步事务回调。

`Kx.Data.Reliable` 提供 `ReliableData(EffectTargets targets,IClock clock) : IDataCommitter`。主包没有 committer 时 CommitAsync、LookupAsync 在 stage 之前报 data.unsupported，不能退化成逐条执行。桥按会话构造 SqliteJournal，强读核对必须使用绑定的 Primary 写端口，同一写集只走 [CommitSqliteAsync](reliability.md)。DataWork 在交互式事务内报 data.transaction_active。DataWork 和桥均在查重前核对 ReadMode，非 Primary 报 data.primary_required。租户与数据库固定，Ordinal 校验。DataWork 在进入异步链前复制输入，只有 SqliteJournal 执行首次强读查重。命中时不调用 stage。未命中时桥在 CommitSqliteAsync 的回调内同步构造写者，Session 保持传入的原引用。IDataCommitter 是组合根内部能力，不能注入业务对象。DataWork 为每次调用构造专用 journal，桥仅以该参数创建 SqliteJournal。journal 与 session.Sql 保留同一底层上下文、租约标识、计划配置和预算。只在受控执行器的派发权限上区分两者，核对语句来源按同一底层上下文和租约，禁止仅凭库名或相同连接串接纳。业务使用 session.Sql 构造 DML。整个提交期间该入口禁止终结，journal 独占查重、事务或 batch 及清理权限，绝不交给用户 stage，结算后立即失效。IWriteSet 的 ExpectOne 只转给当前 ISqliteAtomicWriter；Publish 只转为同一原子域的 Effect。写集、守卫及响应沿用 Reliability 的上界，超过 16 项、总 512 KiB 或任何更低宿主上界整组拒绝，不自动拆批。已确认提交后解码错误保留 Committed 证据，按原键强读；DO 的 PendingParent 要等外层提交，不得提前发布。整个回调失败时按主错、清理错的顺序报告。未获提交证据不直接返回成功。

| 来源 | 应用边界 |
|---|---|
| 已知唯一键、外键、非空、CHECK | data.duplicate_key、data.foreign_key、data.not_null、data.check，保留提供方已证实结果。只有结构化证据足够时分类 |
| CAS 未命中、非唯一单结果、无单结果 | data.optimistic_lock、data.non_unique、data.missing；不通过额外查询暴露其他租户的存在性 |
| 已证明锁忙或限流且未派发 | data.busy 或 data.limited，只有可安全重读或有明确无副作用证明时 Retryable=true |
| 未知提供方错误、已发无回执、读结果无法解码 | data.provider、data.unknown、data.mapping；禁止从异常文本猜约束或把写入异常一概标成可重试 |
| 发起前显式取消、截止 | 保留 Core 原异常。发送后优先保留提交结果。连接出错后不得在事务回调中自动换资源 |

每次物理调用向宿主提供逻辑库、静态查询 ID、执行类别、调用次数、行数、读写计数和耗时。未提供统计字段保留缺测。预算默认每个业务入口至多 32 次物理派发、单查询正常页最多 100 行加一条探测行，应用可下调，另取宿主更小上限。第 33 次在发送前拒绝 data.budget。已执行的超预算查询仅报告，不撤销已知写入。完整 SQL 只允许离线、参数占位的诊断输出。

## 生命周期与运维交接

`dotnet kx db` 由 Boot.Tool 读取编译前部署清单与已经生成的 schema 快照，不引用应用程序集。`inspect` 只读历史、版本、结构漂移和资源资格；`plan` 生成有序、不可变的单资源尝试与批次清单；`apply` 只消费已经审核且摘要一致的 plan，逐资源落实 [SQL 部署日志](sqlite.md)；`verify` 强读历史、指纹及数据不变量；`restore-plan` 仅生成恢复对账清单，绝不发起平台回档。真实资源切换由部署方独立授权。具体字段和失败决策由下游实施表固定。

新 DO 在单独的受信供应操作注册资源，建库与验证完成才标记 Ready，未完成时请求拒绝 data.provisioning。旧 DO 唤醒先验资源代际和版本，只允许兼容读写；暂停或落后者隔离并由部署任务处理。恢复时在目标库之外先保留未决键、已终局副作用与当前授权版本，隔离写入和 Relay，切换资源代际并废止旧书签。恢复数据库后，按原键逐条比对外部终局与入站确认。无法证明的操作只能进入人工核对。禁止仅凭恢复后的空表重新付款、发送、调用工具或补发审批。复原不能撤销已经发生的外部效果。参见 [D1 时间点恢复](https://developers.cloudflare.com/d1/reference/time-travel/) 与 [DO 还原](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)。

## 参考落点

固定 [AbstractRoutingDataSource 的目标选择](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-jdbc/src/main/java/org/springframework/jdbc/datasource/lookup/AbstractRoutingDataSource.java#L239) 与 [TransactionTemplate 的执行和回滚](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-tx/src/main/java/org/springframework/transaction/support/TransactionTemplate.java#L116) 为对照。前者在 Kx 收紧为身份验证后的精确映射，未命中立即停止。后者的同步子会话仅用于支持该能力的本地或 DO 事务。D1 走独立的预声明批次。

[Spring Boot 数据源与 jOOQ](https://docs.spring.io/spring-boot/reference/data/sql.html) 对应用户覆盖默认值、请求内复用以及独立安装验证。[Spring 事务传播](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/tx-propagation.html) 对应逻辑加入与物理事务、rollback-only 和嵌套的分离。[D1 batch](https://developers.cloudflare.com/d1/worker-api/d1-database/) 与 [DO transactionSync](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) 分列验收。后端差异留在签名和诊断中，不隐藏为跨平台的空实现。
