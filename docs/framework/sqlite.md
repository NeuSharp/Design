# Kx.Sqlite · 框架中的强类型数据边界

2026-12-23 的设计增量。沿用 [SQLite 总索引](../sqlite/README.md)、[合约修订表](../sqlite/contracts/index.json)、[公开调用](../sqlite/api/csharp.md)、[项目图](../sqlite/contracts/projects.tsv) 和 [117 项行为矩阵](../sqlite/contracts/features.tsv)。旧文中整个项目仅做 SQLite、等待 Java 后再研究通信、第二种宿主不在范围等调度语句只描述原分支。这里改变框架范围，不放宽数据库行为。旧 `SQ-CORE` 仅指 SQL 编译器，不能占用 `Kx.Core` 命名空间。

## 独立包与执行器

* `Kx.Sqlite` 只带编译期 `Kx.Sqlite.Generator`，后者单独构建并放在前者的 analyzer 资产中，不作为运行库。保留专用生成器这一唯一所有者。框架生成器不得生成第二份 SQL 类型。Schema 文件和用户声明是输入，跨生成器只通过预先编译的引用程序集交换元数据。`Kx.Sqlite.Tool` 负责离线 schema；`Kx.Sqlite.Local` 引用 Sqlite 和本地驱动。普通 C# 程序只用 SQL 包即可 render。
* `Kx.Cloudflare.Abstractions` 提供 BCL 数据库端口。`Kx.Cloudflare.SharpFlare` 实现这些端口。`Kx.Sqlite.Cloudflare` 仅引用 Sqlite 与 Abstractions，Worker 在入口组合。两项数据库端口工程的唯一施工路径是 SQ-BUILD → SQ-PORTS → SQ-BRIDGE，后续[平台扩展](cloudflare.md)不回写它们。**无 Core、DI、Runtime、可靠性或 ASP.NET 运行时依赖**。
* 固定 [ID1Database、IDurableSqlStorage、能力位和失败证据](../sqlite/runtime/cloudflare.md#binding-contracts)。`CloudflareContexts.D1(ID1Database database)` 与 `CloudflareContexts.DurableObject(IDurableSqlStorage storage)` 均返回 `DslContext`。执行器继续是 `IExecutor`。保留 [事务签名与状态表](../sqlite/runtime/transactions.md) 的 `TransactionResult<T>(Func<DslContext,T> body)`、`Batch(params IQuery[] statements)` 等。能力分开判定，禁止额外的平行 SQL DSL。DO 同步回调不得返回 awaitable。入口同时静态诊断 async void、Task 伪装为 object 及捕获的未等待外部 I/O，运行时检查无活跃子租约；不能静态证明的第三方委托不得套用自动事务切面。
* D1 只准单语句或预先定长的同一数据库原子 batch。DO 默认使用同步事务；异步事务仅限显式 API、同对象存储和经过探针确认的嵌套组合。跨 handler 的 `await`、消息、文件、远程调用和不同 DO 不能共享事务。D1 Session 与书签只提供独立的顺序读写语义。默认重试次数为零。

## S7 · 从迁移到第一条订单查询

下列命令是候选包的消费合同。当前 Kx 的 Hello 样例不提供这两套工具。在已按 [Boot](boot.md) 安装本地工具的工作区创建 data 模板。模板根的工具清单固定 Kx.Boot.Tool 与 Kx.Sqlite.Tool 的各自版本。前者的命令名是 `dotnet-kx`，后者沿用 `kx-sqlite`。模板自带 [订单表与索引](repositories.md) 的 `migrations/001.sql`、已审快照及仓库声明。改表时新增有序迁移，在开发目录显式刷新快照并审查差异。干净的 CI 从已提交文件直接执行检查，跳过写快照那一行。

```sh
dotnet kx new Shop --starter data
cd Shop
dotnet tool restore
dotnet kx-sqlite snapshot --migrations migrations --out schema/orders.kxsqlite.json
dotnet kx-sqlite snapshot --migrations migrations --out schema/orders.kxsqlite.json --check
dotnet kx build
dotnet kx test-slice data
```

文件名决定逻辑库 `orders`。只有 `src/Shop.Schema/Shop.Schema.csproj` 引入以下项。只用仓库时选项写 `{"namespace":"Shop.Schema"}`。同时试用 DAO 时把 `schema/orders.kxsqlite.options.json` 改为 `{"namespace":"Shop.Schema","dtos":true,"daos":true}` 再构建。选项影响生成物，单独锁定其字节，不能靠快照摘要检测改名。

```xml
<ItemGroup>
  <PackageReference Include="Kx.Sqlite" />
  <AdditionalFiles Include="../../schema/orders.kxsqlite.json" />
  <AdditionalFiles Include="../../schema/orders.kxsqlite.options.json" />
</ItemGroup>
```

`src/Shop/Shop.csproj` 通过 `<ProjectReference Include="../Shop.Schema/Shop.Schema.csproj" />` 先构建 Schema，再对其引用程序集运行仓库生成。应用装运行包和编译私有的 Kx.Generators，不再传入两份 JSON。只用底层时可在独立本地工具清单执行 `dotnet tool install --local Kx.Sqlite.Tool --version "$SQLITE_TOOL_VERSION"`，版本取锁定值。沿用上面两条快照命令，从根执行 `dotnet build src/Shop.Schema/Shop.Schema.csproj`，独立 net11.0 消费者引用 Schema、Sqlite、Sqlite.Local 和本地驱动即可。工具的私有回放库不保留数据。以下两个消费者在 DAO 联合验收中依次打开同一个临时文件，先由切片夹具执行已审核迁移，再由应用写入，最后由独立程序重开核对。

在应用切片的异步方法中，`scope` 已绑定租户 A 和逻辑库 orders。`data` 是交给该作用域的请求门面，`verified` 是同一已验证上下文。导入 Shop、Shop.Schema、Kx.Sqlite、Kx.Generated。仓库负责租户限制、初始版本与创建时间。需要手写查询时显式带齐租户和业务键，沿用 [Data](data.md) 的取消与预算。

```csharp
var orders = App.OrderRepository(scope);
var session = data.Open("orders", verified);
await orders.InsertAsync(new Order("o1", "u1", "new", 0, 0));
var order = await orders.FindByIdAsync("o1") ?? throw new InvalidOperationException();
var t = Tables.Orders;
var row = await session.ReadAsync((sql, ct) =>
    sql.FetchSingleAsync(t, t.TenantId.Eq(session.Tenant), t.Id.Eq(order.Id), ct));
if (row.BuyerId != "u1" || row.Version != 1 || row.Status != order.Status)
    throw new InvalidOperationException();
```

独立程序使用 [Local](../sqlite/runtime/local.md) 已打开的专属连接 `connection`，启用上述 DAO 选项。完整键按主键顺序生成。这里 A 是受信夹具常量，真实程序须取已验证租户。DAO 不提供仓库的自动授权、版本策略或软删过滤。

```csharp
var sql = SqliteContexts.Local(connection);
var dto = new OrdersDao(sql).FindById(new OrdersKey("A", "o1"));
if (dto is null || dto.BuyerId != "u1" || dto.Status != "new" || dto.Version != 1)
    throw new InvalidOperationException();
```

再加入租户 B 的同号订单，按 Id 单列查询应检出两行，不能生成单列唯一查找。只改 001 注释时 `--check` 退出 2 且不写文件。新迁移改名 buyer_id 后重新出快照，旧查询和映射须编译失败。只保留选项缺快照报 KXSG002，单开 DAO 报 KXSG005。同一次编译中让仓库发现生成表须报 KXREPOSITORIES002。所有构建、解释和业务请求对部署库的 DDL 次数均为零。

## 框架调用闭环

1. 调用方先检查 `context.ThrowIfStopped(clock)`，验证主体与租户，从宿主预配置的租户到资源映射中按 ordinal 找到唯一绑定并创建本次调用的 DslContext。缺失、多命中、映射版本变化或跨租户复用均在 I/O 前拒绝。共享表的租户条件和联合唯一键由应用 schema 与请求处理器明确提供。SQL 不改写任意用户语句来自动注入租户过滤。迁移按资源和 schema 指纹登记，禁止请求路径隐式跑迁移。
2. 只把 `context.Cancellation` 交给 SQL 终结操作。Core 令牌触发后，已发出的写请求仍等待结算。把 [P06 六种观察](../sqlite/runtime/cloudflare.md#failure-evidence) 保留到执行器。NotDispatched 不产生副作用，PendingParent 不能发布，Unknown 进入业务键核对，Committed 即使随后解码失败也不重放。上游错误脱敏后保留 operation、phase、observation、outcome、physicalIndex 和相关 ID，不能仅凭 Retryable 判断写入安全。不得记录原始 SQL、绑定值或书签。
3. [可靠性模块](reliability.md)拥有业务写与 outbox 的适配，不向 Sqlite 注入事件概念。DO / Local 的校验、业务写、事件唯一插入共享同一子 DslContext，预期影响一行而实际为零时抛出并回滚。框架持久化写必须按 Reliability 的 kx_op、kx_cell、kx_guard、kx_effect 协议对每个预期单行 DML 追加 `INSERT INTO kx_guard VALUES(changes())`，CHECK(ok=1) 保证任一 CAS 失配中止整批。以下 D1 受限模板仅作裸 SQL 单更新对照，不作为 Reliability 实现。对照只接收带主键和版本谓词的单表单行 CAS。紧随的 `INSERT INTO event(id) SELECT ? WHERE changes()=1` 必须与业务 UPDATE 同批、无中间 DML、无 IGNORE/REPLACE/视图/隐式抑制触发器，使用独立唯一键约束失败触发整批中止。读取每步紧随的直接计数，不读计费计数。零行表示未应用，两步都应为零。1/0、0/1 或计数损坏一律停止发布并按已知提交证据核对，不能事后宣称回滚。对照模板中的多行 CAS、结果依赖写等不满足前提的请求在派发前拒绝。
4. 可靠状态转为可推送事件前已关闭游标并完成提交。D1 只缓冲，DO 游标只活在同步 turn 内。长读使用固定上界、唯一排序键和页游标分段，各页独立读取，不承诺同一快照。金额采用业务显式单位、范围和舍入策略。INTEGER 的精确传输遵守[文本投影](../sqlite/runtime/cloudflare.md#value-transport)，金额十进制文本不能用隐式 REAL 运算。聚合溢出是错误，不转浮点续算。

## 旧合同、安装产物和资源迁移

本轮保留历史合同的原始字节与重放语义。当前产品按下述框架覆盖条款实施，未列出的规则继续沿用。历史锁仍验证原 Design 提交的合同、包图和行为摘要。框架锁另行验证当前 Design 提交。合并时先按原路径逐字节核对旧锁定输入，再核对框架新增的 S1–S8 和上层消费。两个提交号可以不同。若历史签名、依赖边、能力位或故障含义需要改动，先升级对应合同修订号、消费向量与受影响 SQ 节点的输入锁，再重新验收该节点及所有后继。未完成时保留已通过的旧候选和新旧差异，禁止只改锁或把旧证据转签。

### 当前候选的合同覆盖

1. **TX 4 的 D1 计数覆盖。** 历史回放仍用 kx_count。当前 SQ-TX 先冻结逻辑项到物理位置及角色的映射。SQ-D1 在最终展开时为每条需要计数的 DML 紧接一条 `SELECT changes() AS kx_count_i`，i 替换成这条辅助 SELECT 在整个 batch 的零基物理位置，十进制无前导零。不给用户投影分配此保留前缀。保持 DML 顺序、绑定、公开端口及单次派发。SELECT 不改变前一条 DML 的 changes()，随后用该值的守卫仍可生效。
2. 按成功证据、条数、逐位置角色的顺序验证，辅助项必须恰有一行且唯一自有键按 Ordinal 等于预期名称，值为非负安全整数。首个错位即 Decode / InvalidPayload，保留 PhysicalIndex，不交付任何计数。已确认成功保留 SuccessConfirmed / Committed，未确认的已发断线仍为 Unknown。禁止从值组合或元数据推断来源，不声称能识别没有位置标记的相同普通结果互换。
3. **SERV 2 的部署覆盖。** 成功历史与未决日志分工如下。TX 与 SERV 两项覆盖分别记为 `TX4.framework.1`、`SERV2.framework.1`，修订号、当前条款及向量摘要由框架锁和候选外层清单关联。SQ-TX、SQ-D1、SQ-SERVICES 及所有受影响消费和验收后继必须按覆盖后的有效输入重新出证。原锁、原图及历史账本只读。历史合同本身若另行升级仍按上段流程。

当前 Worker 交付只按 [N 的锁定清单](wasm.md) 验收，运行 U01–U10 基线和故障向量。替换工具链只保留架构边界，未来实际变更时才遵守[成对替换试验](../sqlite/runtime/upgrades.md#paired-upgrade-trial)。冻结同一完整候选的 Sqlite（含 Generator）、Local、Tool、Cloudflare.Abstractions 和 Sqlite.Cloudflare 五套包及符号。Cloudflare.SharpFlare 为第六套，单列实现。升级试验根只替换具体实现与入口，旧根用原六套，两个根都禁用上层源码引用。实测还原后的 DLL 和生成输出与归档同等重要。先按缺证据或验收失败判 `blocked`，公开面、生成内容或行为改变判 `contract-review`，同包选中不同可移植资产判 `asset-review`，仅剩宿主替换且所有比较等价才判 `host-only`。主动更改冻结的应用输入或包字节使该次对照无效，重建全套候选。任何替换均须重新走常规六包验收才能发布。

**数据库版本推进由部署消费者持有。** 每次只处理一个已核验资源，先隔离流量、排空旧写者、留存可恢复的旧数据版本。部署清单按 [Tool 快照](../sqlite/api/codegen.md) 的文件顺序储存从 1 开始的连续序号、原文件字节 SHA-256 和逐前缀产生的快照摘要。每资源首次显式初始化空表 `CREATE TABLE kx_schema_history(n INTEGER PRIMARY KEY CHECK(n>0), file_hash TEXT NOT NULL, snapshot_hash TEXT NOT NULL)`。此表由部署器独占，排除在业务 schema 输入之外。已有数据且无可信历史时禁止自动领养。重读所有历史行按 n 排序，要求精确等于清单前缀。缺口、同号异文、未知新版本或绑定变更均停在隔离态。已完整应用时不再执行 DDL。

部署器在目标库之外持久维护排他日志，资源身份为互斥键。记录 `(resourceId,bindingVersion,n,fileHash,snapshotHash,attemptId,ownerEpoch,state,observation)`。申请时验证无未决记录、旧写者已隔离且前缀匹配，以原子条件写取得新代并持久化 Pending，等落盘确认后才准唯一持有人发送一次。不能保证排他或日志不可读时禁止派发。历史表的初始化也走该流程，使用 n=0 和冻结的建表语句及空前缀摘要，只记外部日志，不在历史表写 0。

重启先隔离旧部署进程的发送权限，再按原资源、绑定版本、序号和两摘要接管原 attemptId，原子递增 ownerEpoch，旧代不得更新日志。接管只能核对，不能凭锁到期、进程退出、旧前缀或超时再发。新权威读确认完整新前缀与结构后条件更新为 Applied，保留原调用的 Unknown 观察。确认同一尝试已回滚且旧前缀与旧结构均未改变才记 RolledBack，允许另申请新 attemptId。未决遇旧前缀、读取失败、身份变化或矛盾证据继续隔离，包括写完 Pending 但不能证明是否发出的窗口。不得改用新绑定规避未决记录。

每个新增文件与其末尾的参数化 `INSERT INTO kx_schema_history(n,file_hash,snapshot_hash) VALUES(?,?,?)` 在同一资源的同一原子边界执行。Local 和 DO 使用同步事务，提交前消费外键检查全部行，非空即抛错。D1 仅接受已逐项验证支持的、预先拆好的同一[原子批次](https://developers.cloudflare.com/d1/worker-api/d1-database/)，不放事务控制语句，不按分号切割，文件超限或需要看中间结果才能决定后续语句时派发前拒绝。提交后用新的权威读取核对历史与已锁定的列投影、约束正反例。DO 用新事件，D1 用新 first-primary session。回执丢失先核对，未决时禁止重发。确认原子失败且仍为旧前缀才能重新申请该步。结构验证失败继续隔离，不删除历史行。回退只允许经旧消费者复测兼容的新结构，或恢复已验证的旧副本并复核数据水位。禁止直接倒跑 DDL。

## S8 · 部署核验与时间点恢复

独立部署器可以直接遵循上述日志协议。[Data](data.md) 把同一协议封装到 Boot.Tool 的 `dotnet kx db`。仅前述 SQL 工具生成离线快照。以下为已登记驱动与受审资源清单的候选调用，`PLAN_SHA256` 由独立审核记录提供。最后一行是单独的恢复演练，只生成清单，不触发平台恢复。

```sh
dotnet kx db inspect --manifest deploy/orders.json
dotnet kx db plan --manifest deploy/orders.json --out plan.json
dotnet kx db apply --manifest deploy/orders.json --plan plan.json --digest "$PLAN_SHA256"
dotnet kx db verify --manifest deploy/orders.json
dotnet kx db restore-plan --manifest deploy/orders.json --point 2026-12-23T01:00:00Z --out restore.json
```

时间点恢复前先隔离旧代写者、部署器和 Relay，在目标库之外封存资源代际、迁移尝试、原操作键与请求摘要、入站确认、外部副作用回执和最新授权水位。恢复后递增代际，旧租约、缓存和书签作废。先核对历史前缀和结构，再逐键比较恢复点与外部记录。已确认发送但库内缺回执的事件仅凭独立终局证明修复去重状态，禁止再发。已确认入站但缺业务行的操作单独核对业务结果，不能靠补回执冒充业务完成。未知、摘要冲突、证明缺失或授权不可核实均隔离待核。数据库结构验证通过不能独自恢复派发资格。按 [Data 恢复顺序](data.md) 分别放开读、写、Relay。

## S9 · 版本投影的独立 SQL 合同

**用户目标。** 同一租户下，先到 v2 再到 v1 时仍能查询 v2，删除后的旧内容不可复现。另一个租户同键互不影响。单次接收的去重、凭据、投影三者要么都提交，要么都不变。只核验 SQL 能力，业务装配由 [Data](data.md) 负责。这里的测试只依赖 SQL 包，绝不引入外层项目。

**固定夹具。** 每个物理来源或目标只服务一个投影定义。逻辑表由应用迁移管理，技术队列和操作表由上层独占。下列方括说明为列类型和约束。表均为 STRICT、非空、无触发器、无级联写，TEXT 取 BINARY。T 为 TEXT，I 为 INTEGER，B 为 BLOB，列头的 `+` 表示按书写顺序组成主键。所有语句参数化，宿主整型和二进制按端口的精确传输合同。

| 位置 | 表与必需约束 |
| --- | --- |
| 来源 | `projection_gate(+tenant:T, generation:I, active:I, pending:I, capacity:I)`，active 为 0/1，容量在 1..256，0 ≤ pending ≤ capacity |
| 来源 | `projection_ticket(+tenant:T,+event_key:T, created_ms:I, image:B)`，索引 (tenant,created_ms,event_key) |
| 来源 | `projection_source(+tenant:T,+id:T, version:I, group_id:T, sort_ms:I, deleted:I, image:B)`，version>0，deleted 为 0/1，含墓碑 |
| 目标 | `projection_epoch(+tenant:T,generation:I,active:I)`，active 为 0/1。`projection_receipt(+tenant:T,+event_key:T,image:B)` |
| 目标 | `projection_item` 同来源快照结构，另建 `(tenant,group_id,sort_ms DESC,id DESC) WHERE deleted=0` 索引。image 覆盖全部公开投影字段和代际，查询时核对列与编码一致 |

1. 来源同一事务内，在业务 CAS 后按 tenant、generation、active=1 且 pending<capacity 更新 pending+1，插一张独立票，再按版本写快照。v1 只 INSERT，后续只 UPDATE 同键未删行且版本恰为新版本减一。删除也写完整墓碑。随后插入发布意图。每次直接修改一行，紧邻计数守卫。任一失败令整个事务回滚。核销单独按 tenant、event_key 和原 image 删除一行票，再以同代活动且 pending>0 递减一行。核销去重与两次修改同事务。
2. 目标 D1 将同租户消费键及原帧登记、凭据插入、投影写入和所有守卫冻结在一个 batch。凭据用 `INSERT … SELECT … WHERE EXISTS` 验证同租户目标代际及 active=1。受控的 UPSERT 等价于下列语句。示例是 SQL 期望，实际通过静态 DSL 构造。直接计数 1 表示限定目标匹配，旧版本物理匹配一次但逻辑快照保持不变，禁止以直接计数推断更新到新版本。

```sql
INSERT INTO projection_item(tenant,id,version,group_id,sort_ms,deleted,image)
VALUES(?,?,?,?,?,?,?)
ON CONFLICT(tenant,id) DO UPDATE SET
  version  = CASE WHEN excluded.version > version THEN excluded.version ELSE version END,
  group_id = CASE WHEN excluded.version > version THEN excluded.group_id ELSE group_id END,
  sort_ms  = CASE WHEN excluded.version > version THEN excluded.sort_ms ELSE sort_ms END,
  deleted  = CASE WHEN excluded.version > version THEN excluded.deleted ELSE deleted END,
  image    = CASE WHEN excluded.version > version THEN excluded.image ELSE image END
WHERE excluded.version <> version OR excluded.image = image
```

3. 同版本异文应影响零行，计数 CHECK 必须在同批触发失败。只有新强读证明版本和内容冲突后才能报告冲突。目标端先做同键同帧去重，必须另建无该消费键的预填行测试以命中 UPSERT 的异文分支。点读含墓碑，列表限定当前 tenant、group_id、deleted=0，续页条件 `sort_ms < ? OR (sort_ms = ? AND id < ?)` 必须整体加括号与前述过滤条件相与。只比较同一代际，换代后旧票、锚点和封套都不能复用。
4. 用户版本与排序列保留整数比较，不先转浮点。v=9007199254740993 与 v−1 各重放，精度不足要在派发前拒绝该宿主。移除版本谓词、移除 tenant、将接收登记单独提交、将 guard 推迟到批外均必须被对应反例检出。失败禁用该部署的投影能力，保留单库独立验收和所有未决状态。

## 逐项复核与新增判据

| 参考和范围 | 新增验收，不重复计算旧通过数 |
|---|---|
| [jOOQ OSS 3.21.10](https://github.com/jOOQ/jOOQ/tree/3c58109e7ab69772de75e640852935ee7e284177)，主线 [InsertQueryImpl](https://github.com/jOOQ/jOOQ/blob/a92c9d279c83866a5aa84a4353c6fdce5a0383fb/jOOQ/src/main/java/org/jooq/impl/InsertQueryImpl.java#L495-L534) 和 [SelectQueryImpl](https://github.com/jOOQ/jOOQ/blob/a92c9d279c83866a5aa84a4353c6fdce5a0383fb/jOOQ/src/main/java/org/jooq/impl/SelectQueryImpl.java#L345-L380) | S1 对照 INSERT SELECT 后 [ON CONFLICT 的语法歧义](https://sqlite.org/lang_upsert.html)，缺条件时插入 WHERE true。S2 复核 DISTINCT ON 等价改写、复合查询括号和重复投影。主线语法不进入稳定版覆盖率。公开树没有可代用的完整商业测试，继续用固定 JVM oracle、独立期望与 SQLite 执行三方判定。 |
| workerd 发布 v1.20261221.1，主线 [sql-test](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/tests/sql-test.js#L792-L897) 和 [session tests](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/cloudflare/internal/test/d1/d1-api-test-with-sessions.js#L68-L132) | S3 复核 rollback 子事务、raw 的原始列顺序，S4 在同一 session 复核书签与过期回复。模拟 token 测试只证明客户端状态变换。 |
| [D1 batch 与取消](https://developers.cloudflare.com/d1/worker-api/d1-database/) 和 [DO 存储](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) | S5 验证上面的 CAS 模板与反例，S6 验证精度、宿主函数授权差异及超时后果。版本不可读取时记录拒绝证据，逐项执行 [64 个组合](../sqlite/contracts/qualifications.tsv)，禁止根据运行时日期推断 SQL 功能。 |

性能按相同绑定和结果比较手写参数 SQL 与 DSL 的编译、派发次数、跨桥字节、物化行数、分配和 p95。缓存只能保存无请求数据的不可变计划，结构键包含 schema 指纹、方言能力和投影映射。禁止把租户、Session、游标或未释放语句纳入跨请求缓存。
