# Kx.Data.Routing · 租户从共享库迁到专库

**RT01 · F32 · E18。** 缺租户无默认回落，已开工作单元换代后不得继续派发。

商家 A 的订单要迁到专属资源，商家 B 继续使用原库。应用仍只请求 `orders` 和同一个仓库，迁移中不会为 A 自动打开 B 的库。只在部署侧需要维护多个候选、切换资源或与分片表组合时安装。单项静态绑定直接用 [Data](data.md)。

## 公开契约

`Kx.Data.Routing` 是 portable 包，直接引用 `Kx.Core`、`Kx.Data`。以下声明位于同名命名空间，构造器与实例方法均为 public。`RouteDirectory` 仅供受信组合根持有。

```csharp
public sealed record RouteEntry(DataRoute Route, bool Direct);
public sealed class RouteDirectory
{
    public RouteDirectory(IReadOnlyList<RouteEntry> entries, IClock clock);
    public DataRoute Resolve(string database, KxContext context);
    public DataRoute ResolveTarget(string database, string resource, KxContext context);
}
```

上述无方法体的签名用于冻结 API。`DataRoute(Database,Tenant,Resource,Generation,Engine,Fingerprint,Compatible)` 沿用 Data 的逻辑名、指纹和字段约束。`Resource` 是部署注册的逻辑槽。`Direct` 决定是否允许按库名直接取用这个候选。首次启动在受信部署侧一次性发布同代的不可变入口表。不得持有宿主句柄、会话、主体、请求或环境绑定。

| 调用 | 决策与失败 |
|---|---|
| 构造 | 非空输入。逐项复用 DataSources 对单条记录的格式校验，复制 Route 和 Compatible 并使内部集合不可变。按 Ordinal 建唯一 `(Database,Tenant,Resource)` 索引。相同库与租户的所有候选须同代，至多一条 Direct。同租户不同库不得复用同一个 Resource，否则即使引擎、指纹、代际相同也抛 ArgumentException。跨租户相同资源槽复用时 Engine、Generation 和 Fingerprint 必须一致。无效配置抛 ArgumentException，空引用抛 ArgumentNullException。构造全败时仍沿用已核验的旧快照 |
| Resolve | 受信入口先验证身份与库权限。方法调用 `context.ThrowIfStopped(clock)`，核对 SubjectId 与 TenantId 均非空，再精确取 `(database,TenantId,Direct=true)`。即使只剩一条非 Direct 项也禁止推断。无默认库、通配租户或环境变量回退 |
| ResolveTarget | 同一验证顺序，再精确取 `(database,TenantId,resource)`。只由已核验的分片表或受信部署逻辑调用，禁止直接接收请求、SQL 或模型传来的资源名。Direct 标记不影响精确槽匹配 |
| 返回 | 每次只返回一个不可变路由描述，零数据库调用。过期与取消保留 Core 原异常。空身份抛 `KxDataException("data.identity",DataOutcome.NotDispatched)`，非法或无对应逻辑名或槽报 data.unbound，均不可重试。身份错误优先于查表。不得通过错误消息泄露任何候选项 |

**发布校验。** Compatible 每项须是不同于当前指纹的唯一合法摘要。目录只检查格式与重复。部署者在发布前按租户、逻辑库、资源、代际、当前指纹及候选旧指纹查独立受信的双向读写审批表，缺一项即禁止发布，不能把配置本身视为审批。Resolve 和 ResolveTarget 只查当前实例的不可变快照，旧实例不会自动感知撤销。目标入口按现行权威登记复核，Data 在 Open、Check 和每次派发前检查 Active。

**交给会话。** 应用入口先授权，再从同一部署快照 Resolve，向 `new DataSources(new[] { route }, clock).Bind(endpoints, committer)` 只交已选的一条。`endpoints` 的键取 `route.Resource`，值取宿主按同一登记核验的实例，未选端口打开次数为零。当前请求由 `DataRequest.Open("orders", verified)` 或 `OpenAsync` 取得唯一会话。再次取得用 `GetOpened`。会话必须持有同一上下文且 `Generation == route.Generation`。读写分离、书签与本地事务归 Data，路由目录不打开副本、不缓存事务。多逻辑库在同一个入口分别选择，收齐所有选择结果后一次 Bind，每库只允许一个结果。多库没有联合事务。

**变更。** 以 `(Database,Tenant)` 为发布单元。把旧代的 `Direct=true` 改到另一槽时必须递增 Generation，所有候选一起重建。部署器先验证目标可用、schema 与授权，冻结旧写入并排空未知结果，确认权威行和恢复记录一致，在持久目录上用旧代做 CAS。不同租户共享过同一槽时仅为迁出的租户移除旧候选，剩余租户的资源代际保持不变。宿主按已选租户、库、槽与代际提供 `active` 回调。撤销 A 的旧租约不能关闭 B 的租约。当前部署未登记或无法读到有效授权时禁止新开，已派发操作仍结算。过期租约在下一次派发前抛 data.stale。若底层无法按租户阻止旧写，先停整个共享写端并排空所有请求再换代，不能只靠进程内换表。新代启用前旧读流程、缓存、预开会话必须失效。切换后的回退按更高代重新迁移和验证，禁止复用旧代。

## 对照与边界

取 [Spring 的初始化与显式目标解析](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-jdbc/src/main/java/org/springframework/jdbc/datasource/lookup/AbstractRoutingDataSource.java#L122-L135) 的先解析、后选路结构。其 [查找逻辑](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-jdbc/src/main/java/org/springframework/jdbc/datasource/lookup/AbstractRoutingDataSource.java#L239-L249) 允许空键命中默认数据源。Kx 对空身份先拒绝，使用显式 KxContext，禁止 ThreadLocal。分桶、同组表、数据移动由 [Sharding](sharding.md) 负责。查询视图和投递归 [Projection](projection.md)。这些包均不进入本包依赖。
