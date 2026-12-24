# Kx.Data.Projection · 订单写后可查与视图重建

**PJ01 · F34 · E14。** 顺序投递 v2、v1、v2、删除 v3、旧 v2，旧版本不得覆盖墓碑。复制中断时禁止切换到未核对的索引。

**产品需求。** 订单服务需要并发修改不同订单，客服需要按买家跨对象翻页，刚完成付款的用户不能看到旧状态。单库能同时满足这些条件时保持现有单库装配。显式启用组合模式后，每个订单的唯一权威记录在一个 DO，D1 只保留可重建的查询投影。提交成功只确认 DO 内的业务行、恢复记录和发布意图。队列接受、D1 可见和回执核销分别取证。参考 [Spring Modulith 的发布登记与恢复](https://docs.spring.io/spring-modulith/reference/events.html)，将待办和来源变更落在同一个事务。按 [DO 私有存储](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)、[队列至少一次投递](https://developers.cloudflare.com/queues/reference/delivery-guarantees/) 和 [D1 单批事务](https://developers.cloudflare.com/d1/worker-api/d1-database/) 分设边界。

## 公开契约

`Kx.Data.Projection` 是 portable 包，直接引用 `Kx.Core`、`Kx.Data`、`Kx.Sqlite`。命名空间同包名，唯一 `[assembly: AssemblyMetadata("Kx.Generation","1")]` 标识供 KXDATA002 识别同步写者。普通应用仅为单库查询时无需此包。投影库不选分片，不引用队列、Cloudflare、仓库、调度器或可靠提交实现。来源可以是一座库或多个已独立选址的单写资源。索引每租户一个目标。宿主提供独立的来源、索引会话，写入端通过 Data 的公开提交口交由部署选择的持久实现完成。

record 均为 public sealed record class，枚举从零起。视图为可选实例，未启用时不分配队列或索引。每个来源逻辑库首版只绑定一个投影，一个物理表组只服务一对来源和索引。存量应用首次启用先停写，按当前聚合版本和删除记录初始化来源快照与空票表，再按重建流程构造目标，验证前禁止同时启用旧直写入口与新命令入口。订单实例 `new ProjectionPlan("orders","order_view","orders.snapshot",7,originFingerprint,indexFingerprint)`。

```csharp
public sealed record ProjectionPlan(string Origin,string Index,string Destination,long Generation,
    string OriginFingerprint,string IndexFingerprint);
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
public sealed record ProjectionCursor(long CreatedMs,string Key);
public sealed record ProjectionTicket(ProjectionCursor Cursor,ReadOnlyMemory<byte> Payload);
public sealed record ProjectionBatch(IReadOnlyList<ProjectionTicket> Items,ProjectionCursor? Next);
```

`public sealed class ProjectionStore` 的构造器为 `(ProjectionPlan plan,IDataSession session,IProjectionOrigin? origin=null)`。构造与每次使用检查会话、授权、Primary、声明库名、当前部署代际及表版本。两个指纹由发布者分别从通过 S9 表、索引、约束与行为检查的来源及索引应用快照原件取得，与本次部署绑定，禁止从待检会话或路由抄取。来源、索引按角色分别调用 `session.RequireSchema(plan.OriginFingerprint)` 和 `session.RequireSchema(plan.IndexFingerprint)`。Compatible 中旧指纹同样要有该角色的 S9 双向验证。缺项或不符报 data.schema，业务零派发。索引端角色只允许查询或持受信消费权限的处理器应用事件，来源端角色只允许同一写集登记和核销。生产角色由组合根分开注入，不将索引写能力注入业务。下列成员均 public。

| 入口 | 合同 |
| --- | --- |
| `ProjectionStamp Stage(IWriteSet writes,ProjectionImage image)` | 来源端首先调用 writes.RequireSession(session)，只冻结同会话变更，必须与本次业务写共用 CommitAsync。返回的版本只在 Committed 或同请求 Duplicate 时对外可见。删除也递增版本并发布墓碑，禁止复用业务键 |
| `Task<ProjectionHit> GetAsync(string id,ProjectionStamp? minimum)` | 先验权，再读 D1 Primary 的含墓碑记录。无 minimum 明确接受最终一致。带 minimum 要求同 ID、同代且版本足够，缺行或落后只回源同一个 DO 一次。回源仍低、无行、无端口或已证实暂时不可用则 Pending/null。达到水位的墓碑给实际来源与 null。拒绝、取消、过期均保持原错误。强制最新或权限判断只用来源，绝不根据 D1 决定写权限 |
| `Task<ProjectionPage> ListAsync(string group,int size,ProjectionAnchor? after,ProjectionStamp? minimum)` | 每次重新授权组与水位键。带水位先查同一代 D1 主库该键含墓碑版本，未达到返回 Pending、空列表、无游标。已达或无水位才查询可见行，按 Sort DESC、Id DESC 严格续页，size=1..32，多取一条，下一锚点来自最后交付行。最多两次有序主库读，期间同代版本单调且租约保持有效。列表永不跨对象扇出，不承诺跨页快照 |
| `Task<DataCommit> ApplyAsync(string key,ReadOnlyMemory<byte> original,ReadOnlyMemory<byte> payload)` | 只供索引消费入口，原帧与已验证 payload 来自同一个 Delivery。以 Scope=`projection.apply`、原消息 ID 和原帧原字节进入 Work。原子写入接收记录、核销凭据及目标行。无回复用空字节。确认冲突进入隔离，不擅自确认未知结果 |
| `Task<DataCommit> ConfirmAsync(string key,ReadOnlyMemory<byte> payload)` | 仅允许受信核销任务在读到 D1 已提交的同租户、同代、同键、同内容凭据后调用。以 Scope=`projection.confirm`、原键及同一载荷进入来源 Work，精确删一张未核票并将待办减一，重复核销不再扣减。未取得凭据时禁止调用 |
| `Task<ProjectionBatch> PendingAsync(ProjectionCursor? after)` | 仅来源核销任务，严格按 (created_ms,event_key) 升序，取至多 9 项，交付前 8 项。有第 9 项时返回最后交付项的 Cursor，否则 Next=null，下次从头查。每次重验身份与代际 |
| `Task<bool> HasReceiptAsync(string key,ReadOnlyMemory<byte> payload)` | 仅索引核销任务，强读当前授权租户下同键的 image 及 active 代际。缺失为 false，完全相同才为 true，异文抛 data.projection_conflict，旧代抛 data.stale。禁止把读取失败替换为 true |

**角色与信任。** 组合根按部署角色建立专用作用域，绑定前先检查受信授权。公开 Store 只交给应用内部的窄接口适配器。命令服务仅调用 Stage，查询服务仅暴露 GetAsync、ListAsync，接收器仅调用 ApplyAsync，核销服务仅持相应一端的查票、读凭据或核销能力。索引和来源都要求 `session.Generation == plan.Generation`、`DataRead.Primary` 和 `session.Check()`。会话不一致时 data.foreign_session，非主库报 data.primary_required，缺提交器报 data.unsupported。角色未获授权时宿主在创建实例前拒绝。两个逻辑库不能同名，禁止跨库或跨会话复用写集。Store 不拥有会话。任何 Pending、Unknown、PendingParent 均不导出付款成功水位。原键 Duplicate 沿用原始响应和原代际。越代旧票不得换成新水位，用户重新从权威来源读取。

**交付前复核。** 原始 Store 结果仅供受信宿主内部使用。宿主查询适配器执行组与水位授权，再由应用实现的批量权限入口 `Task<bool> CanReadAllAsync(KxContext context,long generation,string group,IReadOnlyList<string> ids)` 对一次权威快照核验。输入为当前页全部返回键和传入、传出锚点键的 Ordinal 去重并集（最多 33 个），投影详情按单键同验。传入锚点另须在查询前验证受保护的绑定。权限源与索引独立，覆盖主体、租户、代、组、每个 Id 的当前归属与授权，不使用 D1 投影或遍查 DO。改组先在权威权限源封锁旧归属，再写新归属并核清后开放。删除锚点须保留可核对的历史归属，无证据则拒绝。宿主在解码、缓存、签发下一锚点及输出前一次性完成复核，失败、超时、缺项、部分授权或代际变更时拒绝整个结果，无条目、无条数、无锚点，禁止删去一项继续交付。没有此能力时不启用可改组的索引查询。Pending 不交付行。

**固定编码。** 以下协议与消息键属于投影模块。索引目标装不下整个租户时停止新增分配并报告容量，禁止运行时退化成无界多库查询。

* `Id`、`Group` 为 1..64 个 ASCII 字母、数字、`_.~-`。Generation 与 Version 为正 long，Sort 为非负 UTC 毫秒。Value 是应用已编码的完整只读快照，最多 2048 字节。投影 v1 按 `01, i64 Generation, u8 Id长度, Id, i64 Version, u8 Group长度, Group, i64 Sort, u8 Deleted, u16 Value长度, Value` 顺序，大端，Deleted 仅 0 或 1，墓碑保留键和排序元数据，Value 为空。拒绝截断、多余字节、未知版本、溢出。各入口立即复制可变字节。返回列表和行不借用数据库游标。
* 消息键为 `p1.<代>.<版本>.<Id>`，前两个数用无前导零正十进制，余下全部字符是 Id。租户通过受信投递入口验证，禁止仅靠载荷恢复身份。A、B 的入口与投递物理队列分别为 orders-a、orders-b。发布侧在已验证的单租户作用域创建独立 QueueBus，逻辑目的 orders.snapshot 只绑定本租户队列。每条队列只能由该租户的授权生产者写入。接收侧按实际队列名静态登记 Source 和唯一租户，两个输入均为 reliability.effect v1。部署先核对写入权限及实际资源映射，错绑或同一源映射两租户禁止启用。运行时未知来源、批次身份与绑定不一致或者无法证明整批同租户时，在解码、查询、派发、Ack 或 Retry 前拒绝整批。同名业务键与消息键可以跨租户重复，故不靠帧或 ID 猜测租户。受保护的水位和列表锚点绑定来源、租户、主体、索引、代际、查询组、过滤条件和排序，撤权或换代即失效。裸记录只用于进程内。水位只能在发布响应前由受信层从已提交回执生成。带水位的详情和列表强制绕过缓存。若买家变更会影响可见性，先向权威授权源复核，禁止按旧索引列授权。不同命令重用同一键或同版本不同内容必须检出，绝不按到达次序覆盖。

**交付协议。** 运行层仅使用 IDataSession、IDataWork、IWriteSet 和静态 SQL。组合验收选 Data.Reliable 的操作表、直接计数守卫与 Outbox。领域事件包含完整投影，新版本可以跳过缺失的旧投影版本。增量事件禁止走本协议。

1. 来源同一同步 stage 先登记业务 CAS（新单为插入，Sort 与落库创建时间同取 writes.AuditUnixMs，更新沿用原创建值，票的 created_ms 取本次 writes.AuditUnixMs），随后 Stage 依次预占一份在途容量、插入未核票、更新可重建来源快照、调用 `Publish(key,plan.Destination,payload,true)`。来源快照首次必须为 v1，之后严格递增一，所有 DML 必须直接影响一行。每笔只改一项业务聚合。只对已证明持久去重的目标开放。来源表、票、意图、操作和业务行共同回滚。SOFT DELETE 对应版本化墓碑。普通 CRUD 不隐式发布，开启投影的服务只导出显式命令入口，不再暴露绕行写仓库。
2. Relay 每轮在新作用域重开原持久来源库的同租户主库及同一冻结目标配置，重建 SqliteJournal。用普通 `reliability.effect` v1 字节封套，复用首次 ID、时间和原载荷。队列接受不释放容量。接收端在已授权作用域核对 source、租户、代际、键和帧，再应用。目标单批先登记同键原帧，再写受目标代际约束的凭据，最后按版本 UPSERT。较旧行保留原值且登记旧消息已消费。同版本异文拒绝，所有权和冲突检查先于 Ack。Committed、同请求 Duplicate 才 Ack。Unknown 按原键、原帧在主库核对。输入非法、已证明冲突、旧代转持久隔离，隔离未确认不得 Ack。每次只处理一项。
3. 经授权的核销任务按 (创建时间,键) 正序从来源分页取票，一次至多 8 项，读 D1 主库凭据后在新来源事件中逐项核销。缺凭据的票保留，下一轮从游标之后起查，到尾后回绕。每个来源事件处理一键。到达队列保留边界仍无消费凭据时查死信和原始投递记录。仅在复核授权、同键去重有效期和所有既往尝试后，按原消息键及完全相同的原帧由受审恢复流程重投。无法证明时进入人工核对，不复原为新命令。单个对象默认上限 256 份未核票，可下调至 1。满额时新命令有条件更新零行，直接守卫回滚，已提交的重复操作仍可查重。达到上限的 80% 向上取整或最老未核票达到 60 秒即报告滞后。观察项为未核票数、最老秒数、回源次数、Pending 次数、冲突数和重建位置，不带实体、租户或队列正文。未知、死信及恢复仅凭已验证回执消账，不按年龄删票。
4. 运行时拒绝用 `data.stale`、`data.identity`、`data.schema`、`data.budget` 或 `data.unsupported`。只有强读和明确回滚证据足以确认容量用尽时返回 `data.projection_full`，其他失败保留原结果。损坏载荷报 `data.projection_format`，同版本异文报 `data.projection_conflict`，均不自动重试。Pending 是查询结果，不影响已经成功的命令。

**版本核对。** 写入方按部署登记的同一租户分区，原始帧保留至核销且所有合法重投窗口结束。已见旧版本在新版本之后再送时，先依赖原键操作和原帧比对。即使该操作已过保留期也不能让同一键异文覆盖凭据。凭据、历史版本校验和操作日志共同覆盖可重放窗口。超过窗口的重投必须隔离核对。受信文件和消息入口禁止信任调用方自报的原帧与载荷一致性。由适配器从同一个已验证封套提取两个参数，按原始内存复制后交给 Store。

### 重建与切换

部署方控制停写和影子库，仅在离线流程中调用以下静态 API。`public static class ProjectionRebuild` 的 `public static ReadOnlyMemory<byte> Reencode(ReadOnlyMemory<byte> source,long fromGeneration,long toGeneration)` 按上述格式严格解码、核实旧代并只改变代际，返回独立副本。要求 `0 < fromGeneration < toGeneration`，违反时报 data.stale，编码异常报 data.projection_format。逐行输入必须已核实来源租户、业务版本、删除和权限。不得将普通接收器暴露为重建入口。

**来源完整性。** 对象按 Id 分配时，宿主在开放该键首次写入前，先在目标与来源之外以 (来源逻辑库,租户,代,Id) 唯一登记受信资源、桶与状态 Reserved。权威目录确认登记后才允许创建，业务提交后强读标为 Live，删除持久转 Tombstone 不移除。进程中断留下的 Reserved 必须按原键强读核清，失败或归属未定阻断冻结。存量对象在启用前须独立证明完整清册。Freeze 同时冻结分配、删除与目录版本，按桶、Id 排序封存主目录的全部键，含墓碑及分片归属。Compare 从独立权威目录重读该版本，双向比对键、状态、来源、快照及影子行，不能复用复制者提供的遍历列表自证。少一个仅有墓碑的对象也不激活。

**离线原子门。** 部署端口签名 `Task CommitBatchAsync(IReadOnlyList<IQuery> rows,IQuery receipt,IQuery checkpoint,CancellationToken cancellation)`，rows 按来源键升序只含普通 INSERT，receipt 为唯一 INSERT，禁止覆盖。离线目标预建 `CREATE TABLE projection_guard(n INTEGER NOT NULL CHECK(n=1)) STRICT`。检查点首批 INSERT SELECT、后续按旧 batch、末键和快照 CAS UPDATE，两者均用同租户、桶、目标代、ownerEpoch、fence 的 EXISTS。执行顺序为 rows、receipt、checkpoint、`INSERT INTO projection_guard VALUES(changes())`、`DELETE FROM projection_guard`，单事务或同一次原子 batch，检查点与守卫之间仅容许计数 SELECT。按完整展开预留宿主容量。CHECK 失败整批回滚。失联先强读整批凭据与前缀，未证明终局时隔离，禁止自动重发。此表及端口为部署夹具专用。

1. `Freeze → Drain → Copy → Compare → Activate → Verify` 由目标之外的部署日志按租户排他推进。阻断新写，排空在途与 Relay，逐项核对所有票、未知提交和外部回执，未决则停在 Drain。冻结旧写者后按桶、Id 升序从权威来源重新读取完整快照和墓碑。禁止由 D1 旧列表反建来源。
2. 新索引以空库和新代际开始，按每批最多 64 行及共同字节和宿主限额的最小值写入，单批数据与批次检查点同一目标事务。检查点含来源快照标识、桶、末键、累计数、批号、内容摘要及目标代际。另在同一事务写入不可覆盖的每批凭据，主键为租户、桶、目标代、批号。以目标库内该租户、桶、目标代的 ownerEpoch 与 fence 条件写入检查点，未精确命中整批回滚。接管者先在目标登记新 fence，再强读核实此前提交的连续批凭据。进程重启只认目标强读确认的连续前缀。若遇绑定变化或无法确认提交，按部署日志隔离。重新编码新代际，不发布任何新业务事件。旧代接收和核销记录作为只读对账材料保留。
3. 逐租户逐键比对业务版本、完整投影字节与墓碑，验证权限和查询索引后才允许资源目录原子切换。切换前必须同步核验来源聚合与快照，来源继续写入时按新代编码，未变更的旧快照只供已核验的迁移读取和按新代重新封装，旧代载荷不得作为新事件。旧写者、书签、锚点、缓存和迟到消息全部失效。新读取及新写各验证一次。切换前失败可废弃隔离副本，旧代重新核验后恢复。切换后旧代保持只读，若新代已写，回退也要重新冻结、对账、以新代迁移，禁止直接切旧指针。

单库来源统一用桶 0。若使用 [Sharding](sharding.md)，桶号由已冻结的来源清单提供。共享一次冻结、核对和原子目录切换，禁止两个模块各自行使激活权。投影本身不重新计算哈希，不调用 ShardMap。来源 projection_gate 为资源控制行。Drain 必须同时证明 pending=0、无票、已结清发布与核销。按新目录逐资源重建停用的空 gate，核对容量并在切换后才启用，绝不按桶分摊旧 pending。先冻结写的旧资源撤销后才启用新 epoch。保留未改动来源快照的原始编码与其已验证的代际证明，后续重建用快照的真实代际作 fromGeneration，不得把旧帧直接用于新代消费。

## 对照

采用 [Spring Modulith 发布登记](https://github.com/spring-projects/spring-modulith/blob/cddf6c95407175be34ffd401b19ca72c85dd60f5/spring-modulith-events/spring-modulith-events-core/src/main/java/org/springframework/modulith/events/core/DefaultEventPublicationRegistry.java#L81-L94) 的来源登记和 [受限重发](https://github.com/spring-projects/spring-modulith/blob/cddf6c95407175be34ffd401b19ca72c85dd60f5/spring-modulith-events/spring-modulith-events-core/src/main/java/org/springframework/modulith/events/core/DefaultEventPublicationRegistry.java#L228-L248)。Kx 增加可核销票、版本化墓碑、水位和分资源重建。受控 SQL 形状和直接影响行数按 [SQLite](sqlite.md) 公开行为验收。
