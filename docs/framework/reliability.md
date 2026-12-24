# Kx.Reliability · 提交、去重与副作用恢复

直接依赖 [Core](core.md)、[Messaging](messaging.md)。`Kx.Reliability.Sqlite` 直接依赖 Core、Reliability、Kx.Sqlite，使用 [SQLite 原子边界](../sqlite/runtime/transactions.md)。同一原子域只允许一个数据库连接事务、同一 DO 或一次 D1 batch。跨域用持久意图、独立接收和补偿。队列 Ack、HTTP 调用、抢占租约都不能替代存储提交证明。

## REL23 · 可靠投递的最小组合

[Spring Modulith 发布登记](https://docs.spring.io/spring-modulith/reference/events.html) 将持久登记和后续完成分开。Kx 进一步保留未确认发送、接单和最终业务回执的差别。Messaging 提供 SubmissionState、Delivery 与队列端口，直接引用不会启动队列、生成路由或引入作业。业务代码按所需能力装配。

| 调用 | 必须绑定 | 本路径不创建 |
| --- | --- | --- |
| 只做本域幂等写 | IAtomicStore，SqliteJournal 使用 `EffectTargets.Create(_ => {})` | Relay、队列、定时器和 Worker |
| 已授权消息入站 | 上一行与 InboxHandler、消费隔离和可信映射 | 输出目标、OutboxRelay、Execution |
| 写业务及意图 | 同域 IAtomicStore 和冻结的非空目标表，部署时另验相同目标的可恢复中继 | 请求内 Pump、立即发送或第二库事务 |
| 仅中继 | IRelayJournal、同版目标表、IReviewAccess、IClock，调用 PumpAsync | 业务 handler、路由图、Scheduler 和批处理 |

空表合法，仅允许无 Enqueue 的事务，违规在提交前拒绝，业务 Put 同时撤销。各事件持有独立作用域，可用同一库的不同会话，必须验证同租户、同域和目标集合。目标表按部署版本冻结，替换先停新投、核对旧意图至终态再移除绑定。Outbox 通过宿主已登记的可恢复调用推进，主动唤醒失败仍能扫描。可选 Scheduler 只唤醒 Pump，禁止把尝试计数、租约、重投或死信迁往定时器。Delivered 不能从 Accepted/null 推导，处理器重入按原帧去重。跨模块只调用 IAtomicWriter，不得直写 Journal 的技术表。

## 业务入口 · 原子收件和提交后通知

沿用 [Counted、CountCodec](messaging.md) 声明。在需要持久效果的 worker 中，用下面的 Inventory 替换示例的 Stock。生产者和消费者不必共享部署。一个命令在一次提交内创建库存格及两项订阅意图，提交后分别更新两个投影。本例将每个货架限定为只建一次，事件号在租户内永久唯一。

```csharp
using Kx.Core;
using Kx.Messaging;
using Kx.Reliability;

public sealed class Inventory(IAtomicStore store, ICommittedEvents events) {
    public Task<CommitResult> Open(byte bin, KxContext context) {
        var id = $"bin.{bin}";
        return store.CommitAsync(new Operation("bin.open", id, [1, bin]), w => {
            w.Put(new RecordKey("bins", id), 0, [bin], null);
            events.Stage(w, id, new Counted(bin));
        }, [bin], context);
    }

    [AfterCommit("ledger")]
    public void Record(Counted value, IAtomicWriter w) =>
        w.Put(new RecordKey("ledger", $"bin.{value.Bin}"), 0, [value.Bin], null);

    [AfterCommit("catalog")]
    public void Index(Counted value, IAtomicWriter w) =>
        w.Put(new RecordKey("catalog", $"bin.{value.Bin}"), 0, [value.Bin], null);

    [InboxListener("stock", "audit")]
    public void Audit(Delivery<Counted> entry, IAtomicWriter w) =>
        w.Put(new RecordKey("audit", entry.Message.Id), 0, [entry.Message.Body.Bin], null);
}
```

Open 只产生 ledger 和 catalog 的意图。Audit 独立接收外部 stock 队列。若要把提交后事件外发至该队列，在 Counted 上显式追加 `[AfterCommitTo("stock")]` 并提供该端点的原帧绑定和核对者。仅有 MessageContract.Destination 不会外发。普通 PublishAsync 也不会触发 AfterCommit。需要多个实例间可靠恢复时，通过受信宿主事件调用已有 `await relay.PumpAsync(16,context)`，不在请求结束时启动后台任务。

```csharp
public interface ICommittedEvents {
    IReadOnlyList<Effect> Prepare<T>(string eventId, T value);
    void Stage<T>(IAtomicWriter writer, string eventId, T value);
}
```

1. `InboxListener(string source,string consumer)` 和叶包 `Kx.Reliability.Sqlite.SqliteInboxListener(string source,string consumer)` 均为方法标记。沿用 MessageListener 的声明可见性和 `string? When`。方法为同步 `void Apply(T value,IAtomicWriter writer)` 或首参换成 `Delivery<T>`，Sqlite 版第二参必须为 ISqliteAtomicWriter。consumer 是全局唯一、跨重命名保持的消费身份。先验权，使用原帧、原逻辑 ID 和 consumer，分别进入 InboxHandler 或 CommitSqliteAsync。条件在同步 stage 内判定，false 提交空业务写集，写下消费决定，重复不再评估。接受与冲突沿用下文结算表，冲突隔离必须先获存储确认。条件和业务计算都可能在竞争时重复运行，禁网络与逃逸写者。
2. `AfterCommit(string consumer)` 标记 `void Apply(T value,IAtomicWriter writer)`，同样允许 When，条件也在接收事务内判断。与 Inbox 共用 consumer 命名空间，长度限 32，内部目标为 `events.<consumer>`。`AfterCommitTo(string destination)` 是 DTO 上可重复的显式外发，destination 限 48，须与已登记的 Frame 映射一致。T 取 MessageContract 的唯一版本。跨版本双读由保留旧 DTO、旧契约和独立版本绑定完成，旧消费名不可换语义。只在应用声明所在编译收集本地订阅，远程订阅者不能靠运行时扫描补入。
3. Prepare 要求已验证的生产作用域和租户内唯一 eventId，长度 1..48，按已冻结目标名 Ordinal 排序，每项 Effect.Key 用下文长度前缀连接 `evt`、eventId、目标，示例 `3_evt5_bin.713_events.ledger`。按消息协议编码完整帧，Id 为该键、CorrelationId 为 eventId、CausationId 为 null、时间从该批一次取钟。Effect.Payload 保存原帧副本，禁止重发时重算时间。仅确认持久 Inbox 能力时 ReusableKey 为真。Stage 等价于 Prepare 后逐项 writer.Enqueue。没有订阅报 reliability.unbound，重复目标拒绝，超出任一上限整组撤销。命令使用相同 Operation 和稳定 Request，时间与目标快照属于首次提交写集，非请求身份。不要将每次 Prepare 的新时间拼入操作键。提交后新订阅者不会追领旧事件。
4. worker 在应用层为本地目标创建 External 适配器，复用已有 OutboxRelay。提交前只建意图。领取时按已验证租户与目标重新授权，在派发点再验证并开独立作用域。核对 Effect.Key 和帧 Id 后用原版 codec 还原 T，以 consumer、Effect.Key、原帧调用独立消费事务的 IAtomicStore.CommitAsync。操作记录和业务写入同一事务。Committed、Duplicate 返回 Accepted/null，已确定无提交的暂时故障才返回可重试 NotSubmitted，PendingParent、Unknown 或证据不全一律 SubmittedUnknown。原帧冲突报不可重试的 reliability.conflict，只在已证本次无提交时返回 NotSubmitted，否则保持未知并报警。发送端需要核对所有尝试时只信授权的持久收件证据，不能由缺行推断未提交。每个目标独立 Done 或待核，无跨目标顺序保证。目标下线先排空，未排空缺绑定则停发并保留原意图。外发用 Frame，只将正文作为原始字节发送，不再包第二层。同三元组的 DTO 发送器和 Frame 共用唯一输出登记，见下文。
5. Frame 登记与显式类型发送同目标时，生成器统一用 `Output<byte[]>` 和纯复制 codec，生成的强类型发送器先经原 DTO codec 编码正文再调用 IMessageBus 的 byte[] 分支。此绑定下不同时暴露同键的任意泛型输出，显式 MessageOutput<T> 重复登记报 KXMESSAGING001。Integration 的 RouteOutputs 同样去重。同目标既是普通 Queue 又是 Frame 必须拆分目标名。使用 Kx.Data 时，应用桥在 IDataWork 的 stage 内执行 `foreach (var e in events.Prepare(id,value)) set.Publish(e.Key,e.Destination,e.Payload,e.ReusableKey);`，IWriteSet.RequireSession(expected) 核对本次 IDataSession 实例，ExpectOne 交给同一 ISqliteAtomicWriter。跨会话即永久作废本次 stage，Data 桥在回调返回时重查，即使处理器吞错也必须传出异常。禁止另开第二次 Commit 或在同一事件上再调 Stage。Data、Reliability 与 Messaging 不新增反向引用。
6. 不使用 Boot 时，本地及外发目标由宿主用下文 External 或 Frame 登记；有 AfterCommit 或 AfterCommitTo 才在 Kx.Generated.MessageDispatch 生成 `internal static ICommittedEvents CreateCommitted(EffectTargets targets,IClock clock, …)`，余参为参与 Prepare 的 DTO codec 实例，按 Bind 的类型排序规则去重。只从本应用已声明订阅生成目标，按 TryGetDedupMs 判断登记，缺目标拒绝，绑定持久 Inbox 且具去重窗口时才置 ReusableKey。绑定工厂在已授权的生产域调用，构造期零 I/O。对每个本地订阅，生成 `internal static IEffectSink CreateSink0(Func<KxContext,KxScope> openScope,Func<KxScope,IAtomicStore> store,Func<KxScope,H> resolve,C codec)` 等，按完整目标名 Ordinal 从 0 编号，H 和 C 分别是所属类与 DTO codec 的具体类型。使用上述独立消费事务，不捕获当前 scope。核对和准入由宿主显式提供。
7. 所有这些声明由 `Features/Messaging` 在同一 MessageDispatch 汇总，按需生成静态目标工厂、原帧适配、Scoped 的 ICommittedEvents 和消费工厂，直接调用原有注册入口。绑定来自 worker 显式选择的持久能力。原 Bind 外层先去重登记 reliability.conflict，缺 store、核对者、可信开域工厂、EffectTargets 或 SQL 同域能力时相应路径在启动即拒绝，显式服务覆盖默认槽，禁止降级为非持久订阅。错误的 consumer 或签名（如 `[AfterCommit("ledger")] public async Task Index(Counted e,IAtomicWriter w)`）报 KXMESSAGING002，重复消费名报 KXMESSAGING001，writer 外逸、异步 stage 和嵌套提交沿用 Reliability 分析器。诊断按登记目标、阶段和静态码记录 Ready、Leased、Done、Dead、NeedsReview 数，授权核对才允许查看单项键与 fence。

[Spring Modulith 事件](https://docs.spring.io/spring-modulith/reference/events.html) 的每订阅者登记对应 REL17–REL21。下文锁定的 store 与 claimsResubmissionOnce 只提供登记与争用行为参照。独立目标键、事务内条件和未决结果的证明由 Kx 约束。

## 公开 API

```csharp
public sealed record Effect(string Key, string Destination, byte[] Payload, bool ReusableKey);
public sealed record RecordKey(string Area, string Id);
public sealed record Cell(RecordKey Key, long Version, byte[] Data, long? DueUnixMs);
public sealed record Operation(string Scope, string Key, byte[] Request);
public enum Outcome { Committed, Duplicate, Conflict, NotDispatched, RolledBack, PendingParent, Unknown }
public sealed record CommitResult(Outcome Outcome, byte[]? Response);
public interface IAtomicWriter {
    void RequireVersion(RecordKey key, long version);
    void RequireWindow(long? fromInclusiveUnixMs, long? untilExclusiveUnixMs);
    void Put(RecordKey key, long expectedVersion, byte[] data, long? dueUnixMs);
    void Enqueue(Effect effect);
}
public sealed record DueCursor(long DueUnixMs, string Id);
public interface IAtomicStore {
    Task<IReadOnlyList<Cell>> DueAfterAsync(string area, long throughUnixMs,
        DueCursor? after, int limit, KxContext context);
    Task<Cell?> ReadAsync(RecordKey key, KxContext context);
    Task<IReadOnlyList<Cell>> DueAsync(string area, long throughUnixMs, int limit, KxContext context);
    Task<CommitResult> CommitAsync(Operation operation, Action<IAtomicWriter> stage,
        byte[] response, KxContext context);
    Task<CommitResult?> LookupAsync(Operation operation, KxContext context);
}
public sealed record EffectReply(SubmissionState State, byte[]? Response, KxError? Error);
public interface IEffectSink {
    Task<EffectReply> SendAsync(Effect effect, KxContext context);
}
public interface IEffectVerifier {
    Task<EffectReply?> VerifyAllAsync(string destination, string key, long fence,
        int attempt, long createdUnixMs, KxContext context);
}
public interface IRelay {
    Task<int> PumpAsync(int limit, KxContext context);
    Task<EffectReply?> LookupAsync(string key, KxContext context);
    Task<long?> ReadReviewFenceAsync(string key, KxContext context);
    Task ResolveAsync(string key, long fence, EffectReply proof, KxContext context);
}
```

Sqlite 叶包的命名空间为 `Kx.Reliability.Sqlite`，增加 `ISqliteAtomicWriter : IAtomicWriter` 的 `void ExpectOne(IQuery mutation)` 和 `ISqliteAtomicStore : IAtomicStore` 的 `Task<CommitResult> CommitSqliteAsync(Operation operation, Action<ISqliteAtomicWriter> stage, byte[] response, KxContext context)`。每次 ExpectOne 立即调用本 Journal 的 `database.FreezeMutation(mutation)`，只保存返回的不可变 IQuery。由 Kx.Sqlite 的 DslContext 校验同租约、同配置及来源树，受控视图可共享租约，另开连接即使指向同一文件也拒绝。空参、来源或语法不合格、租约失效依次抛 ArgumentNullException、ArgumentException、InvalidOperationException。失败永久标记本次 stage 无效，保留首次异常，用户捕获后继续写也必须在 stage 返回时抛出，零业务批派发。只收同一上下文的已知普通单表 DML，预期直接修改恰好一行。单表指一条语句只有一个写目标。允许 [仓库](repositories.md) 在同库同会话用无副作用的只读 EXISTS 校验父行，含对应的 INSERT SELECT。只接受经 SQL 语法树证明的只读来源和条件，冻结参数后作为同一语句执行，不预查后再写。守卫紧跟该语句，只计直接受影响的目标行。跨库、多个写目标或无法证明只读的子查询在派发前拒绝。拒绝 raw、视图、REPLACE、IGNORE、FAIL、DDL、外部事务及未知触发器冲突策略。业务表通过此入口与技术记录一起提交。其余模块仅用 Cell API。

### 组合根与存储交接

主包公开如下接口，宿主先通过租户与资源映射校验再构造。以下为调用签名。IRelayJournal 供可信的存储适配器实现，不对业务处理器注入。

```csharp
public sealed record Claim(Effect Effect, int Attempt, long Fence, long CreatedUnixMs,
    long? UntilUnixMs, long? ValidUntilUnixMs, bool PriorUnknown);
public interface ICellKeys {
    Task<IReadOnlyList<string>> KeysAfterAsync(string area, string? afterId,
        int limit, KxContext context);
}
public interface IRelayJournal {
    Task<IReadOnlyList<Claim>> ClaimAsync(int limit,
        Func<string,string,KxContext,Task<bool>> canClaim, KxContext context);
    Task<bool> SettleAsync(Claim claim, EffectReply reply, KxContext context);
    Task<EffectReply?> LookupAsync(string key, KxContext context);
    Task<Claim?> ReviewAsync(string key, KxContext context);
    Task<bool> ResolveAsync(Claim current, EffectReply verified, KxContext context);
}
public interface IReviewAccess {
    Task RequireAsync(string permission, KxContext context);
}
```

- 叶包 `SqliteJournal(DslContext database,string tenantId,EffectTargets targets,IClock clock)` 同时实现 ISqliteAtomicStore、IRelayJournal 和 ICellKeys。只借用同一已验证资源的 database，固定 tenantId，每个入口核对上下文租户不变。调用方在该入口全部异步工作结束后清理。主包 `OutboxRelay(IRelayJournal journal,EffectTargets targets,IReviewAccess access,IClock clock)` 实现 IRelay，必须传同一冻结目标表。Journal 只在本次 Work 或宿主事件作用域内有效，不能缓存到下一次调用。Relay 在新的授权域内新建 SqliteJournal，确认同租户、同持久资源和同一冻结 EffectTargets（跨进程重建等价登记）。不得共享旧连接、事务、作用域或捕获请求句柄。目标适配器只保存稳定配置与开域工厂。布局验证与迁移在部署时完成，构造器不做 I/O。
- ICellKeys 是可选的受信存储端口，供本分区维护任务按键发现记录。复用 ReadAsync 的强读和租户校验，area 合法，limit=1..64，afterId 为 null 或合法 RecordKey.Id。参数化查询 kx_cell，只投影 id，按 tenant、area 过滤，非首页追加 `id > ?`，BINARY 升序、LIMIT limit，包含无 Due 的键。返回不可改快照，无跨页一致性承诺，读失败不能当空页。不向业务端导出或用作授权证明。
- Claim.UntilUnixMs 只在 ClaimAsync 返回的 Leased 记录中有值，SettleAsync 只接受此类原租约。ReviewAsync 返回的 NeedsReview 投影必须为 null，不能用 0 代空。ResolveAsync 只收这一类投影并重核当前状态、fence。PriorUnknown 在 Ready/Leased 由 prior_unknown 码恢复，进入 NeedsReview 时也保留该码表示存在未核清尝试。
- 每轮 PumpAsync 先按下文的顺序领取，返回取得的租约数，即使领后失租而未发也计一次。ClaimAsync 的原子转换包含到期恢复、可用性、窗口与尝试次数检查。每次物理发送前复核停止条件和截止；已失效不发。SettleAsync 依下表处理一次回执，存储端按租户、键、Leased、fence、截止校验，失配返回 false，不得覆盖后继。ReviewAsync 只强读待核项，授权在中继调用前完成。ResolveAsync 只在原状态与版本仍匹配时原子记账，false 映射为 stale。Journal 不从队列回执合成业务结果。所有跨层数组按值复制。
- OutboxRelay 按 destination 选择 canClaim，已登记且无回调按 true；缺目标一律停止该项。Journal 先处理过期 Leased 的不确定性，再按 due、key 取本轮最多 limit 个 Ready 候选，在事务外以 destination、原键、已验证上下文逐项等待准入。false 时只按当前租户、键、Ready、fence、原 due 做 CAS，把 due 推到 now+30000（饱和至时间上限），保留所有原始证据、attempt、有效期及 prior_unknown，不领取、不计数、不发送。回调失败不领取该项，外层取消立即停止，其他异常报告并跳过该项。true 也须重新检查状态、同一 fence、due、有效期及授权，权限不能从预检沿用。先完成本批预检，再逐行短事务领取，返回后由中继依次派发。预检期间不持有其他候选的租约。

- 主包 `InboxHandler<T>(string consumer,IAtomicStore store,Action<Delivery<T>,IAtomicWriter> apply) : IMessageHandler<T>` 只接已授权投递。consumer 固定作 Scope，消息 ID 作 Key，空响应为零字节。apply 在同步 stage 里调用一次，禁止直接执行 I/O。带业务 SQL 的叶入口改由宿主实现 IMessageHandler，调用 CommitSqliteAsync 并应用完全相同的 Request 和结算表。

### REL22 · 找出没有明确回执的操作

运营者通常只知道租户，无法提前列举全部待核键。`Kx.Reliability.Sqlite` 提供可选的只读入口 `ReviewReader(SqliteJournal journal,IReviewAccess access)`。只借用当前租户的强读主库。公开 `Task<ReviewPage> ListAsync(string? afterKey,int limit,KxContext context)`，同命名空间定义 `sealed record ReviewItem(string Key,string Destination,long Fence,int Attempt,long CreatedUnixMs)` 与 `sealed record ReviewPage(IReadOnlyList<ReviewItem> Items,string? NextKey)`。组合根只向受信核对作业显式注入。使用同一 Journal 的内部投影，不公开 SQL 连接，不扩大 IRelay 合同。

1. 每页先核对租户、停止条件和 `RequireAsync("reliability.review.read",context)`。limit 为 1..64，afterKey 是上一页最后返回的原始键，首页为 null，非法输入在查询前拒绝。续查位置在宿主侧与租户、数据库和资源代际同存，任一变化即废止，从 null 重新查，不能用作授权。只读 kx_effect 的五个投影列。限定 `tenant=? AND state='NeedsReview' AND due IS NULL`，续页追加 `AND key>?`，按 BINARY 键升序取 limit+1。多取一行才给 NextKey，保留前 limit 行，返回只读集合。损坏列沿用 reliability.corrupt，查询失败原样失败。不得加载载荷、请求、回复或任何身份凭证。
2. 列表只供发现。翻页期间新出现且排在游标之前的键在下一轮从头检查，各页独立强读。发现项不领取、不重试、不续租、不写账、不发网络请求给供应方。处理时先重新读取 ReadReviewFenceAsync，若已退出待核或版本变化，废弃旧行。其余仍走具备独立授权和供应方证明的 ResolveAsync。查阅权限不能解锁发送。

参照 [JdbcEventPublicationRepositoryV2.findIncompletePublications](https://github.com/spring-projects/spring-modulith/blob/9115f1d89ff292f97c2d5db7f771d3611af9834b/spring-modulith-events/spring-modulith-events-jdbc/src/main/java/org/springframework/modulith/events/jdbc/JdbcEventPublicationRepositoryV2.java#L473-L479) 及 [shouldPersistAndUpdateEventPublication](https://github.com/spring-projects/spring-modulith/blob/9115f1d89ff292f97c2d5db7f771d3611af9834b/spring-modulith-events/spring-modulith-events-jdbc/src/test/java/org/springframework/modulith/events/jdbc/JdbcEventPublicationRepositoryV2IntegrationTests.java#L108-L135)。沿用 Spring Modulith 先查未完结发布再核实状态的做法，只分页返回待核摘要。

### Key 与所有权

- 每次调用需要已验证的非空 TenantId。公共设施使用显式验证过的系统租户，不把 null 与空串并桶。Scope、Area、Destination 用 Messaging 逻辑名称，Operation.Key、Effect.Key 取 1..128 个 `[A-Za-z0-9_.~-]`。RecordKey.Id 使用同字符集，最长 384。派生复合键用十进制字符数、下划线、原串逐段连接，禁止相邻段歧义。用户不得写 `kx.` 前缀保留区。比较均 Ordinal。
- Operation 按 `(tenant,scope,key)` 唯一，Request 为操作规范化后的完整字节，包含输入版本、目标与授权分区，不含截止时间、重试次数或 receipt。每次读取缓存结果前重新授权。请求字节不同返回 Conflict，同字节且已提交返回 Duplicate 和已存副本。不存在返回 null，无权确定时返回 Unknown。Inbox 用唯一消费者名作 Scope、生产者消息 ID 作 Key、原帧作 Request。订阅者之间不共享确认。HTTP 幂等请求同理并纳入调用主体分区。
- 每个输入立即复制，输出每次独立持有，默认上限 Request 120000、Response 32768、Cell.Data 131072、Effect.Payload 32768 字节。每次提交至多 16 个变更（含意图）、合计 512 KiB，实际再取已验证的后端字节、参数、语句数和内存上限。跨界大对象写不可变引用与版本，发布引用前确认对象存在，未引用对象由应用回收。禁止在日志写入原帧、存储凭据、身份令牌或明文回复。
- 首版不自动删除去重键或未决记录，保证延迟重投不会重新激活。应用做离线压缩时先停止该分区发布与重放，归档全量操作和响应，保留不可复用键墓碑，墓碑命中只返回 `reliability.retired_key`。无法证明重放窗口关闭则保留原记录。

### 租约和时间条件

`RequireVersion` 只读核对同租户已存在的正版本记录，不增加版本。每键限一次，不与 Put 重叠，计入 16 项。更新的键直接以 Put 的 expectedVersion 核对。`RequireWindow` 最多一次，约束区间为 [from,until)，空端表示无界，两端皆空、越界、空区间或重复条件报 reliability.invalid。查重优先。新操作在持有数据库写权时验证条件，失败整组撤销，强读先判同键已提交，否则条件不满足返回 Conflict。时钟与 fence 是本次运行前提，不加入稳定请求字节。无时间能力时允许不需要租约的普通写。

SQLite 在最后一个业务守卫后按键排序插入 `INSERT INTO kx_guard VALUES(EXISTS(SELECT 1 FROM kx_cell WHERE tenant=? AND area=? AND id=? AND version=?))`。清理 guard 之前最后检查 `INSERT INTO kx_guard VALUES(CASE WHEN t>=? AND t<? THEN 1 ELSE 0 END)`。t 用同一步的 `CAST(strftime('%s','now') AS INTEGER)*1000+CAST(substr(strftime('%f','now'),4,3) AS INTEGER)` 代入，缺端绑定 0 或 253402300800000。以[同一 sqlite3_step 的 now](https://sqlite.org/lang_datefunc.html#time_values) 为判定点，后续提交确认晚到不改判。先以同一宿主数据库校准租约的 UTC 毫秒基准、同一步稳定读钟、CHECK 失败整批回滚和直接计数。宿主不支持、时间为 NULL 或不可证明时关闭该能力并报 reliability.atomic_unavailable，不以客户端预读放行。Relay 回写在相同写权下校验状态、fence、until_ms，过期竞争反向使用 t≥until_ms。

`DueAsync` 等同 DueAfterAsync 的 after=null。分页只返回当前租户与 area 中 due 非空、due≤through 且 (due,id) 严格大于游标的记录，按数值、BINARY 排序，限 1..64。页之间无快照承诺，较早插入项在下轮重扫。

### 原子写算法

1. `ThrowIfStopped`、验证与主节点强读查重，命中时不调用 stage。未命中时同步调用一次，在内存冻结写集，不执行业务 I/O，不自动重试。并发竞争时两个 stage 都可能运行。检测 async 委托、逃逸写者和重入分别报 `KXRELIABILITY001/002/003`，运行时关闭写者后调用报 `reliability.closed`。Put 的 expectedVersion=0 表示仅可插入，后续按版本精确更新并加一。相同键在一组内只能写一次。版本到 9007199254740991 禁止再增加，报 `reliability.version_exhausted`，不能经 JS Number 丢失精度。
2. 固定五表，文本键 BINARY，所有主键列非空。`kx_op(tenant,scope,key,request,response)` 主键前三列。`kx_cell(tenant,area,id,version,data,due)` 主键前三列，索引 `(tenant,area,due,id)`。`kx_effect(tenant,key,destination,payload,reusable,state,attempt,fence,due,until_ms,response,error,created_ms,valid_until_ms)` 主键前二列，索引 `(tenant,state,due,key)`。`kx_guard(ok INTEGER NOT NULL CHECK(ok=1))` 仅在写事务内使用。另有 `kx_resolution(tenant,key,fence,subject,resolved_ms,state)`，前三列为主键，记录人工核对。数据与响应 BLOB，版本、时间、尝试次数与 fence 为受安全范围约束的 INTEGER。原始请求按完整业务字节计量，不把 SQL 索引与列头算入 512 KiB，另计实际宿主物理限制。DueAsync 取非空 due≤through 的前 1..64 个，按 due、id 升序，结果只用于发现，更新必须再次 CAS。
3. 先插入 `kx_op`，顺序执行变更，随每个预期一行的变更插入 `INSERT INTO kx_guard VALUES(changes())`，最后清空本事务 guard。不得在 DML 与守卫之间执行其他写入，允许紧邻只读 `SELECT changes()` 计数。所有约束默认 ABORT。Local 与 DO 在同步事务内让异常逃出，D1 用一次完整预编译 batch。要求逐宿主验证直接计数与守卫，未通过报 `reliability.atomic_unavailable` 且零提交。不要在返回后才以行数判断是否应回滚。
4. 主键冲突或 CHECK 回滚后强读操作键，优先返回 Duplicate/Conflict。未命中且已证实版本失配或意图键碰撞返回 Conflict，其他已证实回滚返回 RolledBack。DO 的 PendingParent 在外层输出门通过前不允许确认或投递。派发后取消、断线、提交后解码失败时保留 [SQLite 写入证据](../sqlite/runtime/transactions.md)，只有已证实提交才返回 Committed，响应丢失从操作表恢复。状态 Unknown 禁止自动重跑 stage 或 ACK，使用独立新调用核对，确认成功或同请求 Duplicate 才 Ack；未决交重投时只重用相同操作键。回调异常不包装成已提交。

### Outbox、恢复与死信

`PumpAsync` 每租户每次取 1..32 行，排序 due、key，每条在独立事务用期望状态和 fence 条件更新，递增 fence 和 attempt，设 30 秒租约，提交后才发。依次处理，返回实际取得的租约数。状态转换如下。

| 当前 | 观察 | 写入与后续 |
| --- | --- | --- |
| Ready | 到期抢占成功 | Leased，租约失效前不得二次派发 |
| Leased | Accepted | Done，保存回复，后续查询返回相同结果 |
| Leased | 明确 NotSubmitted 且错误可重试 | Ready，延迟按 `min(300,2^(attempt-1))` 秒，最多 8 次含首次 |
| Leased | 明确永久拒绝或确定未提交且用尽次数 | Dead，保留错误码与原载荷，仅人工授权纠正 |
| Leased | 提交未知、回执丢失、租约到期 | 只有 ReusableKey 与已登记目标能力均为真且仍在去重有效期内，才允许同键重投。超过 8 次或任一条件不满足转 NeedsReview |
| NeedsReview | ResolveAsync 提交可核对的 Accepted 或已明确未提交证明 | 重新验权并核对当前 fence，记录授权主体、时间与结果，成功转 Done，确认未发转 Dead；未知证明拒绝 |

核对者先调用 ReadReviewFenceAsync。宿主组合根按当前身份与租户分别要求 `reliability.review.read`、`reliability.review.resolve` 许可，两个入口独立验权，未授权在查库前拒绝。仅强读该租户下处于 NeedsReview 的记录，返回当前 fence 数值。其他状态、租户外和不存在统一返回 null。读取不续租、不修改状态，不泄露正文，fence 不能作为凭证。ResolveAsync 先强读当前 NeedsReview 与 fence，冻结人工 proof，再按持久目标调用 VerifyAllAsync。核对端口只信当前租户下供应方或独立核对账本中覆盖 1..attempt 全部尝试的终局证据，未知、部分或迟到仍可能成功时返回 null。禁止从人工参数自身构造证明。仅当非空、合法、与人工提交的 State、Response（逐字节且 null 不等于空）、Error 各字段完全一致才可继续。否则 reliability.invalid_proof、零写入，端口异常保持待核。复核授权后在同一事务条件更新租户、键、NeedsReview 和原 fence 并写 kx_resolution，零行或并发冲突时回滚，返回 `reliability.stale`。此时重新 LookupAsync 核实终态，仍需核对才重新取 fence 和业务证明，不得直接套用先前决定。

每次落库都校验状态和 fence，过期写者不能覆盖新结果。重复提交效果由目标按稳定键去重，fence 只防止本地过期写入。Relay 按静态 Destination 分发，队列用 `IMessageBus.SendAsync<byte[]>` 且 Envelope.Id=Effect.Key。普通意图按固定 Kind=`reliability.effect`、Version=1、空关联与父 ID 和持久化 created_ms 封装，重发复用全部原值。Integration 的帧意图按单独静态登记的目的地解码原帧（必须 ID=Effect.Key），直接转发，禁止双重封套。仅在已配 Inbox 的目标声明可重用键。外部请求由适配器保存供应商原生幂等能力、截止时刻与最终响应，默认不支持。LookupAsync 对未找到返回 null，Ready/Leased/NeedsReview 返回 SubmittedUnknown 并附区分状态的错误码，Dead 返回 NotSubmitted，Done 返回 Accepted。队列接受只证明已入队，不能据此唤醒等待业务回执的 Job。配合 [Execution](execution.md) 由宿主事件驱动 Pump，运行时无常驻线程。

### REL24 · 失联发送者和过载

冷启从同一租户与资源的持久 Journal 继续。用已有 PumpAsync，不创建第二种认领协议。宿主在独立受权事件中按分区轮询，队列提醒可丢。最小配置每轮每分区只 await 一次 PumpAsync(1,context)，已核实时间和内存预算才增大 limit。未通过 canClaim 的过载项只顺延 30000ms，不增 attempt 或 fence。先前有未知发送时即使后来容量恢复也要按剩余窗口重算，禁止刷新 created_ms。缺少目标、积压或并发不足只报告滞后与待核数，Worker 数量由平台控制。执行步骤、Relay、外层队列各自计算尝试，不能相乘成为业务重投额。

| 断点 | 后继动作 |
| --- | --- |
| 意图已提交，尚未发送 | 新域按原键正常领取。无对应操作证据时只核对，不从日志或提醒创建意图 |
| Leased 的持有者退出 | 到期前不抢，到期后统一按 Unknown。即便旧进程自报未发，也须满足既有窗口与目标能力。原持有者迟到回执写零行 |
| 业务端已接受但本地未落回执 | 如果目标支持去重并且新截止严格早于有效期，按同键同原字节重投。否则 NeedsReview，VerifyAllAsync 核实全部尝试。只有单次未发证明不得清除 prior_unknown |
| 已写 Done，消费端尚无业务结果 | 不重开 Done。发起者按原业务键查收件或任务状态。受控补投须保留原字节、同一去重域、目标确认可重投和独立处置记录，无证据保留待核。队列接单永不代替业务确认 |

### REL25 · 有界有序收件

在 Kx.Reliability 显式组装以下类型，使用 [SequencedBody](messaging.md)。每个 consumer 唯一绑定单个受信 Source、Kind、Version、Stream、处理语义和权限策略。由宿主维护固定分区和流清单。只需无序去重时继续用 InboxHandler。无需 Execution、Scheduler 或云桥。

```csharp
public sealed record InboxPosition(long Applied,uint PendingMask);
public sealed class OrderedInbox : IMessageHandler<SequencedBody> {
    public OrderedInbox(string consumer,string stream,IAtomicStore store,IClock clock,
        Action<SequencedBody,IAtomicWriter> apply);
    public Task<Settlement> HandleAsync(Delivery<SequencedBody> delivery,KxContext context);
    public Task<int> DrainAsync(int limit,KxContext context);
    public Task<InboxPosition> ReadAsync(KxContext context);
}
```

```csharp
var inbox = new OrderedInbox("stock.x","x",store,clock,
    (body,w) => w.Put(new RecordKey("stock", "x." +
        body.Number.ToString(System.Globalization.CultureInfo.InvariantCulture)),0,body.Data,null));
int count = await inbox.DrainAsync(8,verified);
InboxPosition position = await inbox.ReadAsync(verified);
```

1. consumer 为长度≤48 的逻辑名，独占 consumer 和其后缀 `.apply` 两个 Scope，全量装配检查冲突。先验证当前分区及该流权限，逐次检查停止。只由已验证来源的 MessageTable 绑定 HandleAsync。宿主为每次 Drain 和读取重新核权开域，不能保存原请求域或凭据。ReadAsync 强读 `reliability.sequence`，Id=consumer。无行等价 (0,0)。固定格式为 `01, i64 Applied, u32 PendingMask`，大端，位 0 表示 Applied+1 已收，位 31 表示 Applied+32 已收。范围或置位越过 Number 上限为 reliability.corrupt，终点不回卷。所有本节 Cell.Due=null。已收 2 而缺 1 的页为 `01000000000000000000000002`。
2. 只收指定 Stream 且 Id 等于规范键。错流、错号按 Quarantine(reliability.conflict)。先查 `Operation(consumer,Id,Original)`，按完整帧逐字节比较。相同已收 Ack，异帧隔离，未知 Retry(5)。未命中才强读游标。若号已应用或已置位，重查原操作排除并发，仍缺则报损坏、告警并 Retry(5)。超出后 32 位窗口时 Retry(5)，不得写收件键，重试耗尽交独立死信。其余按当前版本 CAS 置位，同时插入 `reliability.pending` 不可变 Cell，Id 为 consumer 和 Id 的长度前缀组合，Data 为 SequenceCodec 原正文。Response 空字节。只在本次提交确定或同帧重复时 Ack。CAS 失败先重查原操作，同帧 Ack、异帧隔离、未命中 Retry(5)，不得把流并发误判成冲突帧。PendingParent 仍须外层确认。此入口不执行 apply。
3. 在单独的受权维护事件按已登记流轮转，冷启动和通知丢失后也执行。DrainAsync 的 limit 为 1..32。每次强读游标，低位 0 立即停止。若仍有其他位置位，报告缺号 Applied+1，按 MSG21 恢复。低位 1 只读这一号的不可变页，校验流、号和格式。使用 `Operation(consumer+".apply",Id,页正文)`，同一 writer 核对该页版本 1、Put 游标 Applied+1 且无符号右移一位、同步 apply 一次。apply 只准业务区与意图，禁止改技术区、I/O 或保留 writer。含两项内部守卫总计不超过 16，Response 为空字节。提交确定才继续，最多 limit 次提交尝试，返回本轮直接 Committed 的个数。其他结果停止，Duplicate 或竞争交下一轮从持久游标继续，Unknown 先按相同 Operation 核对。计数不作持久进度。异常传播，禁止跳过出错项。业务更新、意图和游标同存同撤，即使回调并发运行也只有一次有效提交。
4. 不可变页和操作键沿用现有保留策略，32 是单流未应用数量上限，历史存储另计。生产端以同一事务分号和保存完整帧，流身份和线路一经启用不得复用。恢复单须同时强读原收件 Operation 判定 Duplicate 及 ReadAsync 确认 Applied≥目标号。切换前停止新生产、补齐缺号、核对所有已分配号、排空掩码并保留原读者和回退键。不能凭掩码为零判定未投递的尾号已完成。

参照 Temporal [连续确认边界](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/matching/pri_task_reader.go#L483-L511) 与 [先完成 2、3 再完成 1](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/matching/backlog_manager_test.go#L706-L735)。上游按完成前缀推进确认，Kx 另把业务提交也限制在已收的连续前缀。

## 持久列编码与迁移

技术状态按上面的五张表直接映射，不序列化 CLR 对象图。外层表版本使用独立元数据表 `kx_reliability_schema(id INTEGER PRIMARY KEY CHECK(id=1),version INTEGER NOT NULL)` 的 (1,1)，避免占用共享数据库的全库版本号。主键 TEXT 按 UTF-8 严格往返，BINARY 比较，禁止 NUL、类型亲和转换和隐式数字主键。请求、响应、数据与载荷非空 BLOB；空字节写长度零的 BLOB。effect.response 在无回复时为 SQL NULL，与已收到空回复不同。error 保存白名单静态码 TEXT 或 NULL，不存异常。状态 TEXT 使用 Ready、Leased、Done、Dead、NeedsReview 的准确拼写。reusable 为 INTEGER 0/1。due、until_ms、valid_until_ms 无值用 SQL NULL；时间写精确 Unix 毫秒，0 为合法时刻。已损坏或未知状态报 `reliability.corrupt` 并停止派发，不能当空表重建。

原始通道以直接列值为准。Inbox 的 request 为完整 MSG01 帧时长 25 字节，不加额外前缀。Cell.Data 与 operation.request、response 分别使用调用模块已登记的格式。effect.payload 的版本归 Destination 的离散绑定，新格式换目的地名，旧名必须保留到所有 Outbox 处理完成。通用消息的键为 k、目的地 q、载荷 00ff、可重放时，表中依次为 TEXT 'k'、TEXT 'q'、BLOB `00ff`、INTEGER 1，绝不将 BLOB 存为四字节文本。执行核对接口需要传递 EffectReply 时，使用二进制头 01、状态 00=NotSubmitted/01=SubmittedUnknown/02=Accepted、一个字节有无响应（01 追加大端 u32 长度和字节）、一个字节有无错误（01 追加 u8 长度、ASCII 固定码和 00/01 Retryable）。Message 从错误登记表恢复。Accepted 且单字节 ff 的样本为 `01020100000001ff00`；已确认空回复为 `0102010000000000`，无回复为 `01020000`。仅在跨边界核对时使用此表示，不能以调用者自报的编码作为确认依据。

安装前强读元数据与表结构，两者缺一、超前版本、未知列类型直接拒绝写入。迁移按租户分区停写并排空当前租约，导出所有去重键、状态、原始 BLOB 与可回滚快照，使用 SQLite 对应已验证迁移路径。每批比对主键集合、原字节、状态、错误、due、fence 与所有未决意图，全部一致才更新元数据版本并放行。失败保持停写，先核对提交状态再恢复到可读取快照的版本；禁止清表、重发已确认意图或将 NeedsReview 默认回退为 Ready。

## 装配、提交证据与租约恢复

主程序集和 Kx.Reliability.Sqlite 各自声明唯一 `[assembly: AssemblyMetadata("Kx.Generation", "1")]`。组合根以 `EffectTargets.Create(Action<IEffectBindings> bind)` 一次建表。`IEffectBindings` 有三个目标登记方法 void Queue、Frame、External，首参 string destination，次参前两种为 IMessageBus bus，第三种为 IEffectSink sink。三者接着传 long? dedupMs、IEffectVerifier verifier，末参均为 `Func<string,string,KxContext,Task<bool>>? canClaim=null`。复制后冻结，同名跨种类拒绝。仅 External 调用 Sink，另两类由 Relay 按上文构造 Envelope 并只提交一次。External 原样保留合法回复和错误，按下文核验状态。以下仅限 Queue 与 Frame。回执 ID 不匹配、异常无证据或 SubmittedUnknown 一律转 SubmittedUnknown/null/reliability.unknown；Accepted 转 Accepted/null/null；明确 NotSubmitted 转 NotSubmitted/null/reliability.not_submitted，只有该码 Retryable=true。DedupMs 为正整数毫秒，null 表示无能力，使用持久 Inbox 且键永不复用才允许 long.MaxValue。修改目标地址、去重域或键语义必须换 Destination。启动缺旧绑定时停止相应意图派发并告警，不修改其证据。Put 对负版本、负 due、越界时间、无效域在提交前报 `reliability.invalid`。没有业务写入的合法 stage 仍插入操作记录。超出限额报 `reliability.limit`。NotDispatched 仅指存储调用尚未发出。只有 Committed 与 Duplicate 携独立非空响应，其余 Response=null。

- EffectTargets 公开实例方法 `bool TryGetDedupMs(string destination,out long? value)`。Ordinal 查表，未登记为 false/null，已登记无去重为 true/null，正窗或长期登记为 true/原值。写入端与领取端共用这份只读表，不解析或调用目标。
- IEffectBindings 另含 `void Error(KxError error)`，供 External 登记固定错误。EffectTargets 公开 `bool TryGetError(string code,out KxError? error)`，未登记为 false/null。码按 Messaging 的 Reason 语法，ASCII 1..255 字节。Ordinal 唯一，相同三字段重登等价，同码异 Message 或 Retryable 在建表时报 reliability.invalid。内置 reliability.unknown、not_submitted、ready、leased、needs_review、prior_unknown、conflict（各带 reliability. 前缀）均以完整码为 Message，仅 not_submitted 为 true。prior_unknown 只用于内部记录。冻结后拒绝追加。
- 发送、核对编码和落账前按码读取并逐字段比较。Unknown 的无效回执按内置 reliability.unknown 处理，其他伪造回执也转 Unknown，人工证明不符报 reliability.invalid_proof。回读按码还原整项，线上的 Retryable 必须一致，缺码或不一致报 reliability.corrupt。已落库的码和消息、可重试位永久不可改义。部署按存储分区核对旧版冻结清单，缺历史码或字段漂移禁止切换，即使仅剩 Dead 记录也不能删除。新增含义换新码。

1. 提交时冻结目标能力与当前时间 t。新行 Ready、attempt=fence=0、created_ms=due=t、until_ms=response=error=NULL。仅 ReusableKey 且有有效能力时写 valid_until_ms=min(253402300799999,t+DedupMs)，先截差再相加。未登记目标拒绝整批。首次发送不需要重复保护。每次领取同时检查最初有效期与当前登记窗口的较早者，永久禁止延长旧记录。领取后 Leased 的 due=until_ms=t+30000，回写须满足旧 fence、状态与当前时刻严格早于 until_ms。终态及 NeedsReview 清 due 和 until_ms，Ready 清 until_ms。未确认领取提交、未通过输出门或租约已到，一律零外调。
2. 到期 Leased 当作一次 Unknown，独立 CAS 失效，不增加 attempt。若还可重投则转 Ready、due=now，允许本轮重新领取一次。明确收到 Unknown 使用与暂时拒绝相同的延期，不在同一轮循环派发。未知后再次派发的条件为新租约截止严格早于有效期，需目标能保证在该期限内完成去重接纳，不能证明则 NeedsReview。对同键尚未核清的更早尝试，将 `error=reliability.prior_unknown` 持续保存在 Ready 和 Leased，即使后一次明确未派发也不能返回 Dead。除非得到覆盖同键全部尝试的最终证明，耗尽、窗口不足、能力撤回或永久拒绝一律 NeedsReview。人工的 NotSubmitted 证明也必须覆盖全部尝试并排除迟到接纳。
3. Accepted 要求 Error=null，Response 为 null 表示仅接单，空数组为有效零字节回复。其余状态必须有已登记的错误且无回复。发送途中异常、超限回复、非法状态组合、取消无证据均按 Unknown 落账，无法落账靠租约到期接续。人工提交非法证明则报 `reliability.invalid_proof` 且不改记录。LookupAsync 对 Ready、Leased、NeedsReview 的 Error.Code 依次为 `reliability.ready`、`reliability.leased`、`reliability.needs_review`，Retryable 均为 false。Dead 返回最终固定码，Done 按原字节返回。不得把内部 prior_unknown 误报为允许调用者再次发送。
4. InboxHandler 在业务调用前复制 Delivery.Original 作 Operation.Request，不把 ReceiptId、Attempt 或 DTO 重编码写入 Request。组合根通过 MessageTable 显式登记 reliability.conflict，先按消费身份验权。Committed 或 Duplicate → Ack，Conflict → Quarantine(`reliability.conflict`)，其余未证实成功 → Retry(5)。仅由 Messaging 完成宿主结算，遇到 PendingParent 必须等到外层提交可见或让本次投递失败。通用队列封套 created_ms 来自技术行。内部 Relay 在已读取该列的队列分支构造封套，不能要求仅收到 Effect 的外部 Sink 猜出创建时刻。

## 研究对照

2026-12-23 检索。Spring Modulith 稳定 [2.2.0](https://github.com/spring-projects/spring-modulith/tree/1a51c713c5f62d8bbecc2c7048fd192774805a25)。main [DefaultEventPublicationRegistry.java](https://github.com/spring-projects/spring-modulith/blob/9115f1d89ff292f97c2d5db7f771d3611af9834b/spring-modulith-events/spring-modulith-events-core/src/main/java/org/springframework/modulith/events/core/DefaultEventPublicationRegistry.java) 相比该标签增加事务未提交时移除内存注册的路径，[DefaultEventPublicationRegistryUnitTests.java](https://github.com/spring-projects/spring-modulith/blob/9115f1d89ff292f97c2d5db7f771d3611af9834b/spring-modulith-events/spring-modulith-events-core/src/test/java/org/springframework/modulith/events/core/DefaultEventPublicationRegistryUnitTests.java) 的 `releasesInProgressPublicationsIfPublishingTransactionDoesNotCommit` 映射 REL03。[JdbcEventPublicationRepositoryV2IntegrationTests.java](https://github.com/spring-projects/spring-modulith/blob/9115f1d89ff292f97c2d5db7f771d3611af9834b/spring-modulith-events/spring-modulith-events-jdbc/src/test/java/org/springframework/modulith/events/jdbc/JdbcEventPublicationRepositoryV2IntegrationTests.java) 的 `claimsResubmissionOnce`（GH-1321）映射 REL05。MassTransit develop 与公开标签 [v8.5.13](https://github.com/MassTransit/MassTransit/tree/42e28676e3037acdf496b36b35b959bfe6318802) 同提交，[OutboxConsumeFilter.cs](https://github.com/MassTransit/MassTransit/blob/42e28676e3037acdf496b36b35b959bfe6318802/src/MassTransit/Middleware/OutboxConsumeFilter.cs) 的作用域和 [InboxLock_Specs.cs](https://github.com/MassTransit/MassTransit/blob/42e28676e3037acdf496b36b35b959bfe6318802/tests/MassTransit.EntityFrameworkCoreIntegration.Tests/ReliableMessaging/InboxLock_Specs.cs) 的锁测试映射 REL02，采用数据库唯一约束和 CAS，避免跨 await 持锁。只研究公开行为，没有引入其运行时。另核对 [D1 batch](https://developers.cloudflare.com/d1/worker-api/d1-database/)、[直接改动计数](https://www.sqlite.org/c3ref/changes.html) 与 [队列投递保证](https://developers.cloudflare.com/queues/reference/delivery-guarantees/)。
