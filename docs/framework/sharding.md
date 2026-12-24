# Kx.Data.Sharding · 订单按键分库、分表与迁移

**SH01 · F33 · E18。** 移动整个 125 号桶，以旧代重放时不得再写原对象，换代后只向一组表提交。

用户用订单号找到一个写入资源及对应的一组订单和明细表。迁移一批订单时，其余租户的入口不变。普通单库无需本包。只按租户分库时直接采用 [Routing](routing.md)。只有按聚合键分配对象、库或表的业务才安装此包。跨对象按买家翻页可另装 [Projection](projection.md)。

## 公开契约

`Kx.Data.Sharding` 是 portable 包，直接引用 `Kx.Core`、`Kx.Data`、`Kx.Data.Routing`。命名空间同包名。下列类型签名省略方法体。输入集合逐项深复制，返回集合为独立只读快照。

```csharp
public sealed record BucketPlacement(string Database, string Tenant, long Generation,
    byte Bucket, string Resource, byte TableSlot);
public sealed record ShardTarget(DataRoute Route, byte Bucket, byte TableSlot);
public sealed record ShardRead(DataRoute Route, byte TableSlot, IReadOnlyList<string> Ids);
public sealed record ShardMinute(long StartUnixMs, long BucketWrites, long TotalWrites);
public enum ShardPressure { Normal, Capacity, Hot, Both }
public sealed class ShardMap
{
    public ShardMap(IReadOnlyList<DataRoute> routes, IReadOnlyList<BucketPlacement> placements,
        IReadOnlyList<byte> tableSlots, IClock clock);
    public static byte BucketOf(string id);
    public ShardTarget Locate(string database, string id, KxContext context);
    public IReadOnlyList<ShardRead> PlanRead(string database,
        IReadOnlyList<string> ids, KxContext context);
    public static ShardPressure Inspect(long usedBytes, long limitBytes,
        IReadOnlyList<ShardMinute> windows);
}
```

1. **配置。** 受信组合根逐租户、逻辑库、代际注册可选资源及静态表槽。构造器用所有 routes 构造一个私有 RouteDirectory，`Direct=false`。同一租户与库只有一代。每组必须恰好覆盖 0..255 一次，每桶必须指向同组同代已登记资源和已声明表槽。禁止缺表、孤立分配、重复登记和隐式默认值。空引用抛 ArgumentNullException，配置矛盾抛 ArgumentException。DO 资源按租户隔离。表槽全集由应用代码静态列举，每个实际资源上线前按槽核对表结构、指纹和约束，未核验的资源不标 Ready。
2. **键与选择。** Id 为 1..64 个 ASCII 字母、数字和 `_.~-`，区分大小写，不做 trim 或归一化。BucketOf 做 FNV-1a 32，初值 2166136261，每字节先异或再乘 16777619，按无符号 32 位回绕，低 8 位即桶。仅用于分布。`o1 → 125`。Locate 先检查停止与非空主体、租户，按上述键选唯一桶，再用 ResolveTarget 精确选资源。授权须先于选址。错误用 KxDataException 且 NotDispatched、Retryable=false。非法键或身份 data.identity，无登记 data.unbound。Locate、PlanRead 仅查构造时快照，不访问实时目录。旧图仍返回原代，目标入口用现行登记再次选址并比较原描述，代际或归属变化报 data.stale。已绑定会话在 Open、Check 与终结派发前验证 Active。禁用当前物理库数直接取模。到达目标 DO 后从权威部署表再次根据授权上下文和 Id 重算，对照实际入口的槽、代际和 Ready 状态。
3. **分表。** 仅分库时 `tableSlots = [0]`，每库使用同一套表。仅分表时所有桶映到一个 Resource。二者组合时同一 TableSlot 表示静态绑定的一整组表。示例 0 对应 `orders_00 / lines_00`，1 对应 `orders_01 / lines_01`。应用用穷尽式 switch 为每槽返回实现同一业务接口的静态 DAO 工厂，默认分支报 data.unbound。未分表的 0 对应原 `orders / lines`。子表均按订单 Id 定位，父子使用同一会话与同一表槽，按租户和订单号双键关联。禁止使用明细 Id 独立选槽、从请求拼表名、改写任意 SQL、将跨槽 join 伪装为本地查询。加载后再次校验目标键，普通更新不得改变聚合键，即使两个键碰巧在同槽。
4. **写入。** 只把单个 `ShardTarget.Route` 交给 DataSources。会话与工厂仅在请求内有效。写命令限一个聚合，跨资源、跨表组的原子命令报 data.unsupported。命令在选址前持有与 Id 绑定的可重放操作键，格式 `c1.<Id的ASCII字节数>.<Id>.<票号>`，长度用无前导零十进制，按长度截取含点 Id，票号为 1..32 个 ASCII 字母数字。例如 `c1.2.o1.01`。键与授权命令中 Id 不一致零派发。DataOperation.Request 含版本、主体分区、Id、业务期望版本和规范载荷，重试及迁移不改变字节。全租户任意操作键必须唯一的业务统一由单一权威登记库受理并持久编排，禁止跨库分别去重后宣称全域唯一。分片包本身不持有提交器或投递端口。
5. **批量读。** PlanRead 只接受 1..64 个显式 Id，先校验身份、所有键与权限，再 Ordinal 去重并执行 Locate，按 Resource 升序、TableSlot 升序返回组，组内 Id 按 Ordinal 排序。每组一个只读查询，单请求最多 8 组。超限 data.budget，空集合及范围广播 data.unsupported。未通过预检时零 I/O。执行由应用逐组新建请求，使用相同授权上下文的受限子调用，重新核对代际，各组 `Bind(endpoints, budget: budget)` 共享入口创建的同一个 DataBudget。按输入次序重放结果，重复项复用物化值，缺行返回 null，拒绝结果中的异租户、异组、重复键或未请求键。任一组失败整次失败，不返回残页。不承诺跨组快照。
6. **容量。** limitBytes 取部署预算和实际宿主上限的较小值，必须为正。usedBytes 非负。Inspect 的 windows 为空到三项，按分钟升序，UTC 毫秒从零起且为 60000 的倍数，`0 ≤ BucketWrites ≤ TotalWrites`。违规抛 ArgumentOutOfRangeException。达到 80% 即 Capacity。连续三个完整窗口、各总准入命令数 ≥100 且该桶各占比 ≥80% 时为 Hot。缺测、时间断档或样本不够不构成热点。两者命中为 Both，其余 Normal。整型交叉相乘用 UInt128 防止溢出。Inspect 只产生建议。容量耗尽停止新增分配，禁止静默更改路由。单热点键始终一个写者。

### 整桶迁移协议

部署任务在目标库之外保留每个 `(database,tenant,fromGeneration)` 唯一记录，含 toGeneration、旧新目录摘要、桶清单、源目标表槽、快照号、ownerEpoch、fence、阶段、末键、行数、批号、批摘要、审批摘要。每次阶段转换用旧阶段、ownerEpoch 与 fence 做 CAS。接管任务递增 fence，在每个影子目标安装新 fence 后才公布接管成功。在各目标的安装与最后一笔旧提交之间，以目标本地事务顺序为准。旧提交若先完成必须纳入接管后的强读核对，安装后旧任务的任何新写必须整批回滚。只有应用部署器能执行此协议。Schema 变更先按 [Migrations](migrations.md) 完成，分片库不直接执行 DDL。

**数据副本的确定性。** 部署器按已审快照的表顺序为每种记录分配零起的 u32 表号。每行依次写表号、u32 列数和按列序的值，均用大端。值标签 0 为 NULL 无后缀，1 为有符号 i64，2 为 IEEE 754 binary64 位串，3 为严格 UTF-8，4 为原 BLOB，后两者附 u32 字节数再跟原文。源端或目标不能无损往返时停止。按同一规则编码主键元组，游标含桶、聚合 Id、表号与主键元组，排序按桶号、Ordinal Id、表号和主键编码字节升序。生产表或技术表没有稳定唯一键时先在停写的快照中生成并固化一次按完整编码排序的行号，禁止用临时查询顺序。迁移摘要只用于核对，激活仍要求逐列一致。

**整资源与控制行。** 冻结清单先按物理来源完整清点业务与技术表。已登记的 projection_gate 是资源容量控制行，仅在 Drain 同时确认 pending=0、票表为空、发布与核销结清后排除出按订单复制的集合。旧行停用。所有新代写入资源含留在原槽的资源分别按已审容量构造一条 (tenant,newGeneration,0,0,capacity)，Compare 对照清单逐项核对，目录 CAS 确认后才更新 active=1。未换代租户不变。shared 上停用按租户隔离。切换前失败恢复原槽须重验原 gate，留在原槽的行先写隔离准备表，不能在生产表提前覆盖原行。目录 CAS 后在同一资源事务按 tenant、旧代、inactive、pending=0 更新原行至准备值，再设 active=1，任何未命中均保持入口关闭并核对。

其余无法证明桶归属的持久技术行一律阻止拆分。整资源方案须重新审批同租户该来源的全部桶到同一个隔离目标，不与另一来源合并。无租户归属且不能隔离则拒绝。能归桶的行照常搬，剩余行进入该源唯一的资源级技术流，使用离线 INTEGER 哨兵 bucket=256，绝不送入 byte 定位 API。冻结日志固定来源和目标一一对应。资源流 lastKey 仅含 u32 大端表号与完整主键编码，按表号、主键编码字节升序。每行仅入一流，空流同样核验。Compare 独立反查来源和目标清单，覆盖资源流、全部桶及各自批证据。

**每个目标的进度证据。** 离线部署器使用隔离的迁移表，每条流以 `(database,tenant,toGeneration,resource,bucket,snapshot)` 唯一，文本取 BINARY，代际、桶和所有计数为非负 INTEGER。`move_gate` 以流为主键记录 ownerEpoch 和 fence。`move_head` 以流为主键记录 batch、lastKey、cumulative、digest。`move_batch` 追加同样内容及 ownerEpoch、fence，主键为流加 batch。lastKey 与 32 字节 digest 用 BLOB。批号从 1 连续。首批插入 head，后续对旧批号与末键 CAS，均须同一语句检查 gate，影响行数为一。搬迁行、batch 和 head 同事务。在同一事务内紧随检查点写入 `INSERT INTO move_guard VALUES(changes())`，技术表 `CREATE TABLE move_guard(n INTEGER NOT NULL CHECK(n=1)) STRICT`，成功末尾同批清空。任何不符整批回滚。强读需核实从首批到 head 的每一段，缺证据时禁止单靠末键或行数跳过。空桶由来源和目标的双向空集核对记入部署日志。投影重建采用独立的影子进度记录，沿用相同的夺权与原子校验规则。

| 阶段 | 持久条件与失败处理 |
|---|---|
| Freeze | 新代严格大于旧代。先确认来源、目标指纹和完整新表，再按租户冻结相关库的写入、分配和未开始的命令。未移动桶在新目录内同步换代，其他租户不换代。源、目标写门绝不同时开放 |
| Drain | 等待在途结束，逐键核对未知提交、接收、外部回执、恢复票与意图。允许核销和清理完成后关闭旧发布入口。仍有一项待核就停在当前阶段 |
| Copy | 按桶、Id、表号、完整主键的固定升序复制权威行、子行、墓碑、操作原请求与响应、未清理的终局记录和可选投影快照。不能归桶时严格按上述控制行与整资源协议处置。每批最多 64 行，另取字节和宿主限制的较小值。目标行与批检查点同一事务，按旧批号和末键 CAS，摘要为每行规范快照前加 u32 大端长度后的当批串接字节 SHA-256。验收前目标隔离 |
| Compare | 目标主库核实连续批号、每批摘要和末键。按表双向逐键比对版本、列值、墓碑、历史操作键、请求、响应与回执。禁止仅凭数量切换。启用投影时共用一次冻结和目录发布，索引必须完成独立的重建核对 |
| Activate | 撤销旧租约，旧写者确认不可再派发，持久目录按旧代和摘要 CAS 发布全组新路由。未知结果强读核对。确认后才开放新代。书签、游标、旧队列入口和缓存均按代失效 |
| Verify | 新资源读取已复制的已知键，按原命令重放必须 Duplicate 且无新效果。再提交专用验证键一次并读回，才允许对外写入。切换前失败隔离副本，重新核验旧代后恢复。切换后旧代只读，回退同样冻结、新增代际和迁移 |

## 成熟实现的取舍

参考 ShardingSphere 5.5.2 的 [先资源后表](https://github.com/apache/shardingsphere/blob/ebb6d23b3626e526969562212535d2927ea7538f/features/sharding/core/src/main/java/org/apache/shardingsphere/sharding/route/engine/type/standard/ShardingStandardRouteEngine.java#L248-L281) 和 [绑定表](https://github.com/apache/shardingsphere/blob/ebb6d23b3626e526969562212535d2927ea7538f/features/sharding/core/src/main/java/org/apache/shardingsphere/sharding/rule/BindingTableRule.java#L63-L74)。Kx 将算法输入固定为可跨宿主复算的字节键，用静态槽和明确的多键读替代无谓词广播。迁移采用同版本 [按数据节点核对](https://github.com/apache/shardingsphere/blob/ebb6d23b3626e526969562212535d2927ea7538f/kernel/data-pipeline/scenario/migration/src/main/java/org/apache/shardingsphere/data/pipeline/scenario/migration/check/consistency/MigrationDataConsistencyChecker.java#L109-L123) 和 [独立提交与撤销](https://github.com/apache/shardingsphere/blob/ebb6d23b3626e526969562212535d2927ea7538f/kernel/data-pipeline/scenario/migration/src/main/java/org/apache/shardingsphere/data/pipeline/scenario/migration/api/MigrationJobAPI.java#L293-L318) 的组织方式。256 桶、迁移批次上限与热点阈值是本产品的约束。
