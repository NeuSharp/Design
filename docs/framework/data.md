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
    long Generation { get; }
    long NowUnixMs { get; }
    IDataWork Work { get; }
    void RequireSchema(string fingerprint);
    void Check();
    Task<T> ReadAsync<T>(Func<DslContext,CancellationToken,Task<T>> query);
    Task<T> WriteAsync<T>(Func<DslContext,CancellationToken,Task<T>> command);
}
public interface IWriteSet {
    IDataSession Session { get; }
    long AuditUnixMs { get; }
    void RequireSession(IDataSession expected);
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
- 普通 CRUD 无需幂等键，失败不自动重放。需要可恢复提交的操作用 Work.CommitAsync。IWriteSet 仅在同步 stage 内有效。查重未命中后、进入用户 stage 前只读取一次 Session.NowUnixMs 并冻结为 AuditUnixMs，所有 Stage 的创建、更新、软删时间及同次新单的排序值均从此取得。命中 Duplicate 不进入 stage，不新建时间或票据。ExpectOne 使用同租约 journal.FreezeMutation 冻结，限单个普通表作为唯一写目标，直接影响恰好一行。允许同库只读 EXISTS，包括单行 INSERT SELECT 的父级可见性校验。禁止其他写目标、跨库、raw 或未知副作用。每个 Stage 方法在构造语句前调用 `writer.RequireSession(boundSession)`。写者先检查活动期，再按 ReferenceEquals 与 Session 比较。空值或不等时先不可逆地标记本次写集失败再抛 data.foreign_session。ExpectOne 仍独立检查语句来源。所有写者方法共用失败位，后续调用报 data.stage。提交器在同步 stage 返回后、交回底层原子回调前再次检查，若已置位则抛首个违规异常（NotDispatched），丢弃已有登记。禁止仅在仓库本地比较后抛错。Publish 接收已编码的目标载荷，保留键；不触发网络。stage 可构造 IQuery，不得执行 SQL、外部调用、嵌套提交或使用异步委托。运行时在 stage 的 finally 使写者失效，重入和关闭后再用报 data.stage。已发现的违规即使被用户捕获也使本次未派发写集失效。CommitAsync 的 stage 和两种 Transaction 的 body 应直接传入同步 lambda 或本次编译能核对实现体的同步方法组。预存委托、转发参数、外来方法组和显式擦除均触发 [KXDATA001](analyzers.md)。KXDATA002、003 检查逃逸和重入。未执行插件、全动态调用及间接调用不具备此静态保证。同步仍是调用前提，已擦除的 async void 无法靠 Action 的返回值识别，晚到的调用无法撤回已有提交。不得用未编译 schema 的同轮生成结果推断表。
- 非空用户响应最多 32768 字节，允许零字节。Request 上限 120000 字节，是不含重试次数和短截止的规范业务字节，含契约版本、主体分区、目标与命令。Scope 用逻辑名，Key 为 1..128 个 ASCII 字母数字或 `_.~-`。同一租户、Scope、Key，字节相同返回 Duplicate 及原始响应，字节不同返回 Conflict。每次查询和复用前重新授权。Unknown 和 PendingParent 不产生已完成响应，不清缓存、不确认队列、不自动重跑；只有 Committed 或 Duplicate 携响应。LookupAsync 命中同文返回 Duplicate 与原响应，异文返回 Conflict。未找到返回 null，不把一次空读视为未派发证明。

## 数据源、装配与资源归属

静态输入为 `public sealed record DataRoute(string Database,string Tenant,string Resource,long Generation,DataEngine Engine,string Fingerprint,IReadOnlyList<string> Compatible)`。Resource 只取部署内注册的逻辑槽。IDataSession.Generation 是开租约时捕获的同一 Generation，只读。子会话继承原值。Generation 为正 long，每次重绑、迁移切换或恢复严格递增。每次构造复制全部列表与键，Compatible 中重复或包含当前指纹、非法名称、同租户同名多项均拒绝。Resource 与 Database 采用相同格式，Tenant 非空，Engine 必须是已声明值，Fingerprint 与 Compatible 各项均为 64 位小写十六进制。空引用抛 ArgumentNullException，其余配置错误抛 ArgumentException。同租户跨库禁止复用 Resource，即使其他字段一致也抛 ArgumentException。不同租户可映射到同一个有租户约束的物理库，每次 Bind 的端口与 Active 检查只服务当前授权租户。多库必须指明逻辑名，不按注册顺序回退。

```csharp
public interface IDataEndpoint {
    DataEngine Engine { get; }
    long Generation { get; }
    string Fingerprint { get; }
    bool Active { get; }
    bool SupportsSession { get; }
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

1. `DataSources(IReadOnlyList<DataRoute> routes,IClock clock)` 是不可变根。`DataRequest Bind(IReadOnlyDictionary<string,IDataEndpoint> endpoints,IDataCommitter? committer=null,DataBudget? budget=null)` 在宿主事件中构造一个独占、不可跨请求复用的门面。禁止全局缓存 env、DO 存储、用户、Session 或令牌。`DataRequest` 自身不可释放，只借用宿主管理的入口，私有逐请求表按逻辑库独占租约。命名空间 Kx.Data 只依赖 Core、Sqlite。
   `public sealed class DataBudget` 的公开构造器 `DataBudget(int maxDispatches=32,int maxPageSize=100)` 接受 1..32 和 1..100，其余抛 ArgumentOutOfRangeException。公开只读 int 属性 MaxDispatches、MaxPageSize、Remaining，初值 Remaining=MaxDispatches。单请求省略时新建默认值。宿主先取与自身上界的较小值，跨库、子会话、分组及同入口各次 Bind 显式共享同一实例，不克隆或重置。执行器在最后一次有效性检查后、交出调用前原子扣减，一次原子 batch 算一次派发并另记展开后的语句数。Local 和 DO 逐次执行各扣一次，事务中途耗尽必须回滚，回滚及强制资源清理不得被预算阻止。查重、核对、直接 Sql 与 journal 同计，已发不返还，余额不足拒绝 data.budget。已知分页请求超过 MaxPageSize 在派发前拒绝，额外一行仅供探测。流账本与宿主清理使用独立宿主限额。
2. `IDataSession DataRequest.Open(string database,KxContext context)` 是普通入口，默认 Primary。`Task<IDataSession> OpenAsync(string database,DataRead read,string? flow,IDataFlow? ledger,KxContext context)` 用于要求跨请求一致性的流程。由宿主已授权入口调用，先验权再查租户路由，再验证资源、Engine、Generation、活动期及已测 schema 指纹。缺项 data.unbound、租户/主体不合法 data.identity、代际或资源生命周期不符 data.stale、指纹不符 data.schema。不得因找不到映射而跨租户使用默认库。成功只开一次；同一上下文、逻辑名、模式、流程及 ledger 重复取回同一实例，其他并发或不一致配置拒绝。已释放后不得在同一请求重开。打开中失败移除未发布项，按逆序清理。同步入口不等待异步工厂。`IDataSession DataRequest.GetOpened(string database,KxContext context)` 仅返回已打开、通过 Check、库名匹配且 Context 引用相同的原实例，保持 ReadMode、flow 与 ledger 不变。未开报 data.unbound，打开中报 data.busy，错身份报 data.identity，过期或已关报 data.stale。该方法不新建、不改变模式、不执行 I/O。
3. `DataRequest` 是请求种入值的一部分。入口把它包装进业务 `RequestResources`，以 Boot 的 `host.OpenScope(verified, App.RequestSlot, resources)` 开 scope。生成的 Scoped 工厂以相同 context 与显式库名取得 IDataSession；DAO、仓库和业务服务共享同一个槽。Core 工厂持门闩，只能调用无 I/O 的 Open 或 GetOpened。宿主先开物理资源。需异步准备时在获授权后、开 scope 前 await OpenAsync，工厂只调 GetOpened。注册成功的会话由 Core 逆序释放，预开者额外在入口 finally 的 scope 清理后逐个 Dispose 兜底，即使后续没有解析仓库或开域失败。重复 Dispose 不再关闭 DataLease.Owner。KxScope 的托管释放先于底层绑定关闭。被强制撤销后未发调用一律失败，已发写入仍收集提交证据。
4. `Task<DataCompletion> DataRequest.CompleteAsync(KxContext cleanup)` 在已发操作结算之后、释放 scope 和发布成功响应头之前执行一次，持久化流程书签；cleanup 是宿主的独立短预算，身份与原上下文一致。开始收尾即封闭新访问，逐项尝试结算流程，成功和异常路径都要走到 scope 清理。由宿主显式持有作用域的入口负责调用。使用自动关域的适配器时，须在它关域前从处理器 finally 交回已结算的请求；无法保证该顺序时，改用宿主显式持有 scope 的调用路径。若响应为长流，采用有限页查询，首字节前完成该页，后续页在新入口重验。书签结算失败不撤销已确认的业务提交。PrimaryNext 是独立只读列表，按 Ordinal 升序列出需在同一流程下次强读的逻辑库，成功且无降级时为空。只在宿主可信状态中传递，后续读取必须走主库。无法可靠传递该标记时此流程从开始就只启用 Primary。

### Cloudflare 与跨请求读写

- `Kx.Data.Cloudflare` 提供 `static CloudData.D1(ID1Database db,long generation,string fingerprint,Func<bool> active)` 和 `CloudData.DurableObject(IDurableSqlStorage storage,long generation,string fingerprint,Func<bool> active)`，均返回 IDataEndpoint，分别交给 CloudflareContexts.D1 和 DurableObject。数据库绑定先由宿主打开，平台上下文只借用端口，DataLease.Owner 只关自建会话。Local 用 `LocalData.From(Func<DslContext> create,long generation,string fingerprint,Func<bool> active)`，返回 IDataEndpoint；连接由宿主工厂持有到调用结束。先在 scope 外打开连接并用 SqliteContexts.Local 创建借用的上下文，工厂仅返回该值。DO 外部按经过核验的同一资源路由到目标对象，绝不在 Worker 端伪造本地存储。
- D1 Primary 不开副本会话，使用原数据库主库路径。ReplicaAllowed 只给明确允许陈旧的查询，Session 约束 first-unconstrained，不允许写。ReadYourWrites 在已验证 flow 下读出前一书签，无值取 first-primary；先构造 `var primary = CloudflareContexts.D1(db);`，两个 Session 模式均执行 `var owned = primary.WithSession(constraintOrBookmark);`，交回 `new DataLease(owned.Dsl(), owned.GetBookmark, owned)`。此历史 SQL 扩展只调用一次 db.OpenSession，封装的 ID1Session 无需实现 ID1Database，所有 Prepare 和 Batch 均走该原生会话，失败或关域只释放 owned 一次。结束后只收集已确认访问的最终原生书签。未启用 Session 能力时强读仍用 Primary；禁止把任意不透明用户输入交给 OpenSession。DO 与 Local 走相同对象或资源的提交后读，不开放 ReplicaAllowed。
- flow 是宿主发放的会话内逻辑流程 ID，路由与 ledger 分区至少含 Database、Tenant、Subject、Resource、Generation、flow。禁止直接从 HTTP 查询串选择物理资源。只保证同一流程串行写后读。首个 revision=0，无书签。BeginAsync 在读库前原子登记唯一 Ticket 并返回版本快照。发现未退出的旧 Ticket 时持久标记 PrimaryOnly，返回的 Bookmark 必须为 null。保护期内新开的 ReadYourWrites 会话使用新的 first-primary，只读。当次 ReadMode 仍为 ReadYourWrites，所有写入与持久核对在派发前拒绝。OpenAsync 在 BeginAsync 前读取只读 SupportsSession（D1 精确映射 Capabilities 的 Session 位，Local、DO 恒 false）。ReadYourWrites 缺可靠 ledger 或无此能力时直接 Open(Primary,null)，BeginAsync、EndAsync 和 OpenSession 均零次。ReplicaAllowed 缺能力则 data.unsupported。使用同一流程既提交又续读时，必须采用下述带保护票的 Primary。ReplicaAllowed 不接收账本或 flow。端点必须兑现传入的实际模式，不能自行降级，ReadMode 反映实际模式，重复开租约匹配原始请求参数。已启用 ledger 但 BeginAsync 失败时不派发业务写，禁止绕过未决状态。
- **D1 付款后续读。** 使用副本续读的流程必须有可靠 ledger 和 Session 能力。提交侧调用 `OpenAsync("orders",DataRead.Primary,flow,ledger,verified)`，flow 与 ledger 必须成对，缺一报 data.unbound。先 BeginAsync 原子持久占票，票未结算即禁止该分区任何新请求消费旧书签。Begin 失败保留原错误。发现 PrimaryOnly 或旧票时以 accessed=false 结清本次新票，保留旧票与保护标记，在开端点前报 data.busy。只可在独立入口做主库核对，等待旧调用结清后用新的保护期读重建水位。正常占票才开 Open(Primary,null)，允许 CommitAsync，不在副本会话提交。结算已访问的 Primary 传 bookmark=null、accessed=true、primaryRead=false，按下款持久置 PrimaryOnly、清除旧书签并返回 false，已发结果未明另传 uncertain=true。若进程在写后中断，未退出的票本身触发同样保护。下一次 ReadYourWrites 从 first-primary 读取，严禁旧缓存或旧书签。未决键由独立 Primary 作用域强读原键核对，未证实终局不可清票或宣布付款完成。无会话能力时所有请求从一开始固定无账本 Primary，禁止同一 flow 中途恢复旧 Session 分区，重启副本流程必须另建分区。未带 flow 的同步 Primary 不得写入仍会续读旧书签的业务流程。
- EndAsync 按原分区、Ticket 和 revision 原子结算一次。已结算的请求注销 Ticket，写入结果未知则保留待核 Ticket。成功用最终非空书签 CAS 推进版本加一，无访问（accessed=false）时保留原进度。失败时不发布新书签，存在已发调用则以 accessed=true、bookmark=null 进入主库保护。打开失败、取消和收尾异常也要尝试结算。已发写结果未知传 uncertain=true。访问后缺书签也必须置 PrimaryOnly 并返回 false，若写已确认则无需保留待核 Ticket。版本冲突或 uncertain 时禁止覆盖，置 PrimaryOnly 并返回 false。仍有旧 Ticket 时保留保护，即使已有成功 CAS。仅在旧请求全部退出后**新开**的保护期请求确认主库读取（primaryRead=true）、取得非空书签且无冲突时才升级版本、重建水位并解除保护。其余保护期结算返回 false。失联 Ticket 须由宿主证实旧调用退出、已发写已结算才可清除，不能按超时清除。EndAsync 失败、返回 false 均列入 PrimaryNext。禁止按字符串排序书签。
- 强读、带书签读和幂等核对绕过最终一致缓存。提交后数据库缓存失效由持久意图驱动，失效失败不能把成功改写为失败。 [Sessions 上游](https://developers.cloudflare.com/d1/best-practices/read-replication/)
- 资源绑定、分区、提交器与指纹的部署表属于应用组合根。单库的 `orders` 逻辑名在不同 profile 可以指向 Local、D1 或 DO，禁止在同一作用域中切换。版本变更只影响新请求，撤销旧资源时将 active 置 false。

### 静态绑定的边界

Data 只负责把预先确定的 `(Database,Tenant)` 绑定到一个已登记目标，并为每次请求守住身份、代际、租约、预算和事务。主包不维护候选策略，不解释业务键或 SQL 表名，不执行部署，也不创建投影。`DataSources`、`DataRequest`、`LocalData` 的公开方法和类型名固定，前两个是 public sealed class，后者是 public static class。会话模拟、包装器和真实端口统一实现只读 Generation。禁止给未实现代际的适配器填默认值。领域包现有错误码 data.projection_full、data.projection_format、data.projection_conflict 仅在异常代码表中保留，主包不触发其处理逻辑。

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

`Kx.Data.Reliable` 提供 `ReliableData(EffectTargets targets,IClock clock) : IDataCommitter`。主包没有 committer 时 CommitAsync、LookupAsync 在 stage 之前报 data.unsupported，不能退化成逐条执行。桥按会话构造 SqliteJournal，强读核对必须使用绑定的 Primary 写端口，同一写集只走 [CommitSqliteAsync](reliability.md)。DataWork 在交互式事务内报 data.transaction_active。DataWork 和桥均在查重前核对 ReadMode，非 Primary 报 data.primary_required。租户与数据库固定，Ordinal 校验。DataWork 在进入异步链前复制输入，只有 SqliteJournal 执行首次强读查重。命中时不调用 stage。未命中时桥在 CommitSqliteAsync 的回调内同步构造写者，Session 保持传入的原引用。IDataCommitter 是组合根内部能力，不能注入业务对象。DataWork 为每次调用构造专用 journal，桥仅以该参数创建 SqliteJournal。journal 与 session.Sql 保留同一底层上下文、租约标识、计划配置和预算。只在受控执行器的派发权限上区分两者，核对语句来源按同一底层上下文和租约，禁止仅凭库名或相同连接串接纳。业务使用 session.Sql 构造 DML。整个提交期间该入口禁止终结，journal 独占查重、事务或 batch 及清理权限，绝不交给用户 stage，结算后立即失效。Relay 在新授权作用域重新打开同租户、同一持久资源的 Primary，重新创建 SqliteJournal 并使用同一冻结的 EffectTargets 配置。进程重启亦然，禁止跨域复用原实例、租约或 journal。IWriteSet 的 ExpectOne 只转给当前 ISqliteAtomicWriter；Publish 只转为同一原子域的 Effect。写集、守卫及响应沿用 Reliability 的上界，超过 16 项、总 512 KiB 或任何更低宿主上界整组拒绝，不自动拆批。已确认提交后解码错误保留 Committed 证据，按原键强读；DO 的 PendingParent 要等外层提交，不得提前发布。整个回调失败时按主错、清理错的顺序报告。未获提交证据不直接返回成功。

| 来源 | 应用边界 |
|---|---|
| 已知唯一键、外键、非空、CHECK | data.duplicate_key、data.foreign_key、data.not_null、data.check，保留提供方已证实结果。只有结构化证据足够时分类 |
| CAS 未命中、非唯一单结果、无单结果 | data.optimistic_lock、data.non_unique、data.missing；不通过额外查询暴露其他租户的存在性 |
| 已证明锁忙或限流且未派发 | data.busy 或 data.limited，只有可安全重读或有明确无副作用证明时 Retryable=true |
| 未知提供方错误、已发无回执、读结果无法解码 | data.provider、data.unknown、data.mapping；禁止从异常文本猜约束或把写入异常一概标成可重试 |
| 发起前显式取消、截止 | 保留 Core 原异常。发送后优先保留提交结果。连接出错后不得在事务回调中自动换资源 |

Relay 宿主工厂在每次授权事件中执行 `var journal = new SqliteJournal(sql, tenant, targets, clock); var relay = new OutboxRelay(journal, targets, access, clock);`。sql 是该事件新开、已核对活动期和租户的同一持久主库专用 DslContext，禁止传上一事件的 journal 或借用禁止批处理的业务 Sql。等调用全部结算再释放自己的底层租约，冷启动按相同持久登记重建。

每次物理调用向宿主提供逻辑库、静态查询 ID、执行类别、调用次数、行数、读写计数和耗时。未提供统计字段保留缺测。预算默认每个业务入口至多 32 次物理派发、单查询正常页最多 100 行加一条探测行，应用可下调，另取宿主更小上限。第 33 次在发送前拒绝 data.budget。已执行的超预算查询仅报告，不撤销已知写入。完整 SQL 只允许离线、参数占位的诊断输出。

## 生命周期与运维交接

运行应用只读取已批准的部署结果。采用工具管理的资源必须读取受信部署作业的最新 `verify` 输出。比对 `database、resource、engine、generation、bindingVersion、head、fingerprint` 与受信目录、目标版本、应用快照及已授权租户，只有 `action=verify、state=Ready、head=target` 且无未决冲突时才发布 DataRoute。部署方校验 bindingVersion 并在同一绑定的 active 回调中持续检查。仅靠 plan、inspect、apply 或历史 verify 不能放行。手工装配仍可直接提供等价的已验证路由，无工具运行依赖。未创建、Pending 或隔离状态在入口拒绝 data.provisioning，旧代或已失效的绑定版本拒绝 data.stale。独立 [Migrations](migrations.md) 工具持有 inspect、plan、apply、verify 和 restore-plan。应用只拿公开结果，启动、Open 与首次查询都不得执行迁移或擅自恢复。

新 DO 在单独的受信供应操作注册资源，建库与验证完成才标记 Ready，未完成时请求拒绝 data.provisioning。旧 DO 唤醒先验资源代际和版本，只允许兼容读写；暂停或落后者隔离并由部署任务处理。恢复时在目标库之外先保留未决键、已终局副作用与当前授权版本，隔离写入和 Relay，切换资源代际并废止旧书签。恢复数据库后，按原键逐条比对外部终局与入站确认。无法证明的操作只能进入人工核对。禁止仅凭恢复后的空表重新付款、发送、调用工具或补发审批。复原不能撤销已经发生的外部效果。参见 [D1 时间点恢复](https://developers.cloudflare.com/d1/reference/time-travel/) 与 [DO 还原](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)。

## 按需安装与旧提案迁移

| 需求 | 唯一责任与交接 |
|---|---|
| 一座订单库，或多个逻辑名各绑定一个确定目标 | 直接安装 Data 及所选 SQL 提供方。仅使用原生 DSL 时连 Data 也可省去。Cloudflare 适配与可恢复提交分别按需安装 Data.Cloudflare 和 Data.Reliable |
| 每租户有多个候选或从共享库切到专库 | [Routing](routing.md) 的 RouteDirectory 在开域前选择一个 DataRoute。静态单项调用方仍直接 new DataSources |
| 同一租户按聚合键分库分表 | [Sharding](sharding.md) 的 ShardMap 先选桶、已登记资源与表组，交给 Data 的仍是一条 DataRoute。无按键分片的程序不安装 |
| 跨对象订单查询 | [Projection](projection.md) 的 ProjectionStore 使用独立来源和索引会话。在授权完毕后按单资源提交和查询。投递、核销与查询回源彼此分开。单来源的投影可跳过路由和分片包 |
| 业务仓库、迁移和测试宿主 | 分别在应用、部署和测试工程中引用。工具只在部署侧安装。仓库及其生成器不进入数据主包 |

DA14 保留为组合应用的回归编号。对曾采用旧提案的调用方，原 ProjectionPlan、ProjectionStamp、ProjectionImage、ProjectionAnchor、ProjectionSource、ProjectionHit、ProjectionPage、IProjectionOrigin 与 ProjectionStore 移到 `Kx.Data.Projection` 命名空间和同名程序集。重编译消费端和分析器，删除指向旧程序集的类型假设。保持 v1 帧、业务键、SQL 表和未核票，不通过主包转发类型。未启用过投影的应用保持零表变更。已在用的部署先停写，导出并核对旧 256 桶映射、快照、历史操作、核销凭据与原帧。新映射、表槽或资源发生变化必须按新代搬迁和重建。仅程序集重编、持久定义完全相同时保留原代际，在预发布隔离环境重放完整回归后恢复。旧代未核对完毕禁止新旧写入口并存。

## 参考落点

固定 [AbstractRoutingDataSource 的目标选择](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-jdbc/src/main/java/org/springframework/jdbc/datasource/lookup/AbstractRoutingDataSource.java#L239) 与 [TransactionTemplate 的执行和回滚](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-tx/src/main/java/org/springframework/transaction/support/TransactionTemplate.java#L116) 为对照。前者在 Kx 收紧为身份验证后的精确映射，未命中立即停止。后者的同步子会话仅用于支持该能力的本地或 DO 事务。D1 走独立的预声明批次。

[Spring Boot 数据源与 jOOQ](https://docs.spring.io/spring-boot/reference/data/sql.html) 对应用户覆盖默认值、请求内复用以及独立安装验证。[Spring 事务传播](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/tx-propagation.html) 对应逻辑加入与物理事务、rollback-only 和嵌套的分离。[D1 batch](https://developers.cloudflare.com/d1/worker-api/d1-database/) 与 [DO transactionSync](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) 分列验收。后端差异留在签名和诊断中，不隐藏为跨平台的空实现。
