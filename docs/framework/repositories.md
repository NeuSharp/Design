# Kx.Repositories · 从业务接口到有界查询和原子写集

应用只用 [SQLite 的 DAO](../sqlite/api/codegen.md) 就能按完整主键操作生成 DTO。需要把租户、版本、领域投影和查询方法固定为一个业务接口时，再选本模块。运行包 `Kx.Repositories` 面向 net10.0、net11.0，直接引用 [Core](core.md)、[Data](data.md)、[Sqlite](sqlite.md)，命名空间同包名，恰有一个 Kx.Generation=1。实现生成放在可选 [Kx.Generators](generators.md) 的 `Features/Repositories/`。手写仓库可实现相同接口。两条路径都使用唯一的 SQL DSL、映射器、参数槽、事务与执行器。无运行时扫描、代理工厂、动态泛型、表达式编译、隐式会话、延迟加载或跨调用实体缓存。

## 两次编译，一份业务声明

1. 以 [Tool 和独立生成器](../sqlite/api/codegen.md) 对下列迁移做 `dotnet kx-sqlite snapshot --migrations migrations --out schema/orders.kxsqlite.json`，追加 `--check` 复查。独立工程 Shop.Schema 只装 Kx.Sqlite，快照和 `orders.kxsqlite.options.json` 均作 AdditionalFiles，后者为 `{"namespace":"Shop.Schema"}`。先编译，再由 Shop 引用 Shop.Schema 的引用程序集。表名保留复数。DTO 可关闭，启用 DAO 时同时启用 DTO。
2. Shop 直接安装运行包和编译私有的 Kx.Generators。示例开启 ImplicitUsings 与 nullable。Repository 只解析明确引用的公开 Tables 成员、表与字段的闭合类型、可空性和[目录描述器](../sqlite/api/codegen.md#generated-symbol-contract)访问签名。生成体按 [S7 前的公开目录声明](sqlite.md) 精确解析 `Tables.Catalog`、Id、Fingerprint、BuildIdentity、Main.Relations 及逐级成员。从 `Tables.Catalog.Fingerprint` 取得快照指纹，从 Main.Relations 逐表读取原表标识、键、列、排序规则、外键、触发器及转换器定义。目录是静态生成的对象图，校验不查库。编译期能证明的错误直接报错，其余值约束首次构造时验证。禁止读取快照文件或假定另一插件本轮已输出类型。目录访问签名缺失阻止生成，禁止靠推测物理表名弥补。
3. 组合根按逻辑库注入当前请求已授权的 IDataSession。工厂只构造实例。构造及每次操作先 `session.Check()`，按 Ordinal 核对 Database、目录 ID、Tenant、Subject 与当前 Context，调用 `session.RequireSchema(目录快照指纹)`。兼容写入须在 Data 的部署清单中获准。禁止记录主体、租户、游标、绑定值或原始 SQL。scope 关闭后实例失效。

```sql
CREATE TABLE orders(
 tenant_id TEXT NOT NULL, id TEXT NOT NULL, buyer_id TEXT NOT NULL,
 status TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0),
 created_ms INTEGER NOT NULL, PRIMARY KEY(tenant_id,id)
) STRICT;
CREATE INDEX orders_buyer ON orders(tenant_id,buyer_id,created_ms DESC,id DESC);
```

```csharp
using Kx.Repositories;
using Kx.Sqlite;
using Shop.Schema;

namespace Shop;

public sealed record Order(string Id, string BuyerId, string Status,
    long Version, long CreatedMs);
public sealed record OrderCard(string Id, string Status);

[Repository("orders", typeof(Tables), nameof(Tables.Orders), typeof(Order),
    CreatedAt = nameof(Order.CreatedMs))]
public interface IOrderRepository : ICrudRepository<Order, string>
{
    Task<Window<Order>> ScrollByBuyerIdOrderByCreatedMsDescAsync(
        string buyerId, ScrollRequest request);
    Task<Page<OrderCard>> PageByStatusOrderByCreatedMsDescAsync(
        string status, PageRequest request);
    Task<IReadOnlyList<OrderCard>> FindTop3ByStatusOrBuyerIdAndCreatedMsBetweenOrderByCreatedMsDescIdAscAsync(
        string status, string buyerId, long from, long through);
    Task<long> CountByBuyerIdAsync(string buyerId);

    [RepositoryQuery(typeof(OrderFilters), nameof(OrderFilters.Visible))]
    Task<Slice<OrderCard>> InboxAsync(string buyer, string status, PageRequest request);
}

internal static class OrderFilters
{
    internal static Condition Visible(string buyer, string status)
        => Tables.Orders.BuyerId.Eq(buyer).And(Tables.Orders.Status.Eq(status));
}
```

仓库接口写入 Shop/Orders.cs。另建 App.Repositories.cs，复用 Boot 主文件中已标有 KxApplication、KxComposition("default") 的唯一 App 根。其余 partial 声明已对当前库登记唯一的 scoped IDataSession。

```csharp
using Kx.Data;
using Shop;

namespace Kx.Generated;

[KxExport("OrderRepository", typeof(IOrderRepository))]
internal static partial class App
{
    [KxProvide("orders.repo", KxLife.Scoped)]
    internal static IOrderRepository BuildOrders(IDataSession session)
        => new IOrderRepositoryImpl(session);
}
```

```csharp
var orders = App.OrderRepository(scope);
await orders.InsertAsync(new Order("o1", "u1", "new", 0, 0));
var order = await orders.FindByIdAsync("o1") ?? throw new InvalidOperationException();
await orders.UpdateAsync(order with { Status = "paid" });
var first = await orders.ScrollByBuyerIdOrderByCreatedMsDescAsync("u1", new(2));
if (first.Next is { } after)
    await orders.ScrollByBuyerIdOrderByCreatedMsDescAsync("u1", new(2, after));
```

以上逐条提交只示范用法。需要一起成功的写入使用下文的 Stage。多库用 KxFrom 指定键，手写装配在同一程序集的 scoped 槽工厂直接调用生成构造器。跨程序集由声明方公开返回接口的工厂。生成类型只在方法体出现。

## 公开协议

下列类型均 public。两个特性为 sealed、Inherited=false、AllowMultiple=false，分别限接口和方法。构造参数对应首字母大写的只读属性，具名属性可读写。

| 声明 | 约束与默认值 |
| --- | --- |
| `RepositoryAttribute(string database, Type tables, string table, Type entity)` | database 为 Data 逻辑库名。表标识由 Tables 类型与其静态字段或只读属性名组成。实体为可见 sealed record class。具名 string 属性 Tenant、Id、Version 默认 TenantId、Id、Version。string? CreatedAt、CreatedBy、UpdatedAt、UpdatedBy、DeletedAt 默认 null，填入生成列的 CLR 名。各角色互斥。 |
| `RepositoryQueryAttribute(Type provider, string method)` | 仅用于下文显式谓词。无字符串 SQL、查找降级或可选参数。 |
| `IReadRepository<T,K> where T : class where K : notnull` | `Task<T?> FindByIdAsync(K id)`、`Task<bool> ExistsByIdAsync(K id)`、`Task<long> CountAsync()`、`Task<IReadOnlyList<T>> FindAllByIdAsync(IReadOnlyList<K> ids)`、`Task<Slice<T>> FindAllAsync(PageRequest request)`。 |
| `ICrudRepository<T,K> : IReadRepository<T,K>`，同约束 | `Task<long> InsertAsync(T entity)`、`Task<long> UpdateAsync(T entity)`、`Task<long> DeleteAsync(K id,long expectedVersion)`，对应 `void StageInsert(IWriteSet writes,T entity)`、`void StageUpdate(IWriteSet writes,T entity)`、`void StageDelete(IWriteSet writes,K id,long expectedVersion)`。 |
| 同步调用 | 两个基础接口另有上述 Async 方法的同参、去 Async 后缀、返回 Task 内类型的同步成员。仅 Local、DO 在合法同步租约内使用，通过 Check 后在 session.Sql 调用同步终结操作，D1 先拒绝。派生方法只生成声明的异步形式。 |
| 请求和返回 sealed record | `PageRequest(int Number=0,int Size=32)`、`ScrollRequest(int Size=32,RepositoryCursor? After=null)`、`Page<T>(IReadOnlyList<T> Items,long Total,int Number,int Size)`、`Slice<T>(IReadOnlyList<T> Items,bool HasNext)`、`Window<T>(IReadOnlyList<T> Items,RepositoryCursor? Next)`、`Aggregate<T,C>(T Root,IReadOnlyList<C> Children)`。返回列表为本次私有副本的只读视图。 |
| `sealed class RepositoryCursor` | `static RepositoryCursor FromBytes(ReadOnlyMemory<byte> value)` 和 `byte[] ToArray()` 均复制，结构见后文。无身份或授权效力，ToString 只给类型名。跨信任边界由应用先封装成经验证的受保护令牌或有期限的服务端引用。 |

接口须为顶层非泛型，仅继承一个上述闭合接口，T 与 entity 一致。只读接口也要求租户和键，不要求存在默认版本列。直接成员只能是无实现、无重载的普通实例方法。禁止 new 覆盖、泛型、ref、可选参数和额外 token。DTO 有唯一可访问主构造，其参数与公开 init 属性按大小写精确对应相同生成列名和类型。跳过 record 合成成员。完整 T 覆盖所有可见业务列，包括版本与配置的审计列，排除 Tenant 和 DeletedAt。键 K 为非空 string 或 long。基础 CRUD 使用显式业务键，拒绝自动生成、局部唯一、可空或缺少任一键分量的身份。其他 PK 形状交给独立 DAO。

**目录判据。** 仅接受 main 普通表，主键按顺序为 (Tenant,Id)，两列强制非空，Tenant 为 TEXT，所有用于身份或有序比较的文本列使用 BINARY。跨租户共享表所有业务唯一约束以 Tenant 开头，外键双方显式包含租户，禁止隐式级联写、未知触发器、非 ABORT 冲突策略、跳过版本或写生成列。版本为非空 INTEGER 映射 long。审计时间用非空 long UTC 毫秒，主体用非空 string，DeletedAt 用 long?。使用可空 DeletedMs 的表显式登记 DeletedAt，部署清单逐表核对租户、版本、审计及软删角色，所有仓库和关联必须一致。禁止通过只读接口漏掉已登记的可见性条件。验证失败禁止发布该绑定。

**发布前角色核验。** 每个已批数据库快照独立交付受信 UTF-8 JSON `roles.json`，根字段 `database,fingerprint,tables`。tables 每个物理普通业务表恰一项，字段 `name,tenant,id,version,createdAt,createdBy,updatedAt,updatedBy,deletedAt,parent,parentKey` 均取 main 原名，未启用的可选角色显式 null。父角色按 parent 指向的表项取得，禁止缺父、循环或多层。例中 lines 的 name=lines、tenant=tenant_id、id=id、version=version、parent=orders、parentKey=order_id，审计与 deletedAt 均 null。orders 的 deletedAt=deleted_ms，createdAt=created_ms，parent 和 parentKey 为 null。

应用发布者按程序集与接口完整名列出全部绑定工厂、只读和手写访问（含跨程序集片段）。对照源接口属性与手写访问的显式同形角色声明，经该绑定的 Catalog 将所有 CLR 成员映到原名。以部署清单为准逐表核对，子绑定必须同时声明 Parent、ParentKey 以及与父项相同的 ParentDeletedAt。聚合读再比对 Children 和 ChildDeletedAt。只读接口可不消费版本或写审计，禁止省略身份和可见性条件。逐个手写路径在副本重放父软删和跨租户负控。来源清单、绑定列表、角色、实际程序集摘要及 BuildIdentity 一起受审，任何未登记、遗漏或差异禁止发布，业务零派发。此检查属于发布门，不在构造器动态扫描或靠 FK 猜测软删列。

## 方法名解析和查询构造

以 [PartTree](https://github.com/spring-projects/spring-data-commons/blob/6bfff26f7be27cb2a09ce750f07eb36f3eb0b6d9/src/main/java/org/springframework/data/repository/query/parser/PartTree.java#L380-L395) 的 Or 分组为基础，解析只发生在编译期。先匹配继承的固定成员，再处理带 RepositoryQuery 的声明，余下必须完整匹配下列文法。ASCII 关键字区分大小写，Field 从 T 的属性符号表按 Ordinal 匹配，不拆 SQL 名。

```text
Method  = Subject "By" Group { "Or" Group } [ "OrderBy" Sort { Sort } ] "Async"
Subject = "Find" | "FindFirst" | "FindTop" N | "Exists" | "Count" | "Page" | "Slice" | "Scroll"
Group   = Term { "And" Term }
Term    = Field [ "Equals" | "Not" | "GreaterThan" | "GreaterThanEqual"
        | "LessThan" | "LessThanEqual" | "Between" | "In" | "NotIn"
        | "IsNull" | "IsNotNull" | "StartingWith" | "Containing" ]
Sort    = Field ( "Asc" | "Desc" )
N       = 1..100 的无前导零十进制
```

* 按字符位置和语法状态做记忆化解析，每状态只留前两个不同完整候选。先判名称唯一，再验签名。存在 StatusIn 与 Status 时，`FindByStatusInAsync` 拒绝歧义，可写 `StatusInEquals` 表示字段，集合条件将 `status_in` 通过 SQL 的 `names` 项 `{"path":["main","orders","status_in"],"name":"InboundStatus"}` 改为 CLR InboundStatus，同步 DTO 与具名绑定，重编 Schema 后原集合方法唯一匹配 Status + In。显式谓词不支持 In。重名排序列、第二个 OrderBy、嵌套路径、删除派生、IgnoreCase、Distinct 和不认识的后缀均拒绝。单名最多 256 个 UTF-16 单元、16 项条件、4 项最终排序。无排序按 Id Asc，有排序且缺 Id 时追加最后一个方向的 Id，显式 Id 必须最后。
* 条件按出现顺序消费实参。无后缀与 Equals 用 Eq，Not 用 Ne，值为 null 改 IsNull/IsNotNull。仅可空列允许同型可空参数。IsNull/IsNotNull 只允许可空列，零参。四个大小比较各一参，Between 两参包含端点，逆序不交换。In/NotIn 消耗一个 `IReadOnlyList<V>`，V 为去可空列类型，禁止 null 元素，空表分别为恒假、恒真。非空集合保留 SQL 三值语义。其余运算参数必须非空。按左至右一次快照，无隐式数字扩大。StartingWith/Containing 仅收 string，以 SQLite DSL 的 StartsWith/Contains 转义通配符和转义符，沿用宿主经验证的默认 LIKE 语义，禁止把它用于身份核对。
* 先在每组内 And，再以 Or 合组。最终条件恒为 `Tenant.Eq(session.Tenant) AND [DeletedAt IS NULL AND] (完整业务条件)`。额外游标条件在组外 And。Count 与 Exists 复用同一过滤，禁止排序，结果分别 `Task<long>` 和 `Task<bool>`。Exists 只取键、Limit(1)。Find 返回 `Task<R?>`，Limit(2) 判零行 null、单行实例、多行错误。FindFirst 取第一条或 null，FindTopN 返回 `Task<IReadOnlyList<R>>`，不得静默截短为宿主较小限制。Page、Slice、Scroll 各追加唯一末参 PageRequest、PageRequest、ScrollRequest，返回 Task 包装同名结果，Scroll 对应 Window。R 为 T 或只投影所需列的 sealed record class。禁止无上界集合。
* FindAllById 的输入最多 64 项，按 Id 去重，空输入在核验会话后直接返回。一次 IN，缺失键略过，按首次出现顺序重排，重复结果视为身份违例。集合与 BLOB 复制后再开始异步工作。

**显式 DSL。** 带标记的方法必须以 Async 结尾，结果限 `Task<R?>` 或 `Task<Slice<R>>`，后者带末参 PageRequest，顺序 Id Asc。provider 是同项目静态类，method 是唯一可见、非泛型、表达式体静态方法，参数精确对应非分页参数，返回 Kx.Sqlite.Condition。以 Roslyn IOperation 校验，只允许指定表的业务列、方法参数和非空同型常量，以及 Kx.Sqlite 已解析的 Eq、Ne、Gt、Ge、Lt、Le、IsNull、IsNotNull、StartsWith、Contains、And、Or、Not 调用。比较右侧只允许非空标量实参或常量。禁止闭包、动态代码、其他调用、子查询、raw、终结操作和外表。直接调用该静态方法一次，返回条件仍包在统一租户和软删谓词中。复杂联表、分组统计和自定义 DML 在手写方法中通过 Data 显式构造原有 DSL，作者负责每个表和子查询的隔离，不能把任意查询交给生成器补过滤。

## 分页、键集与关系

* PageRequest 从 0 开始，Size 1..100，checked 计算 long 偏移，最大 10000。Slice 只取 Size+1，去掉探测行决定 HasNext。Page 要求同一语句返回准确总数和当前页。以共同过滤关系 f 构造计数单行 c 和有序限页 p，`c LEFT JOIN p ON true`，外层重排 p 的完整排序。隐藏投影保留非空 Id 作存在标志，在左连接映射中显式提升为可空。仅一行且 p.Id 为 NULL 时返回空 Items 和 c 的总数。总数重复不一致、负值、混合哨兵或无计数行拒绝整页。与 [Spring 的延迟计数](https://github.com/spring-projects/spring-data-commons/blob/6bfff26f7be27cb2a09ce750f07eb36f3eb0b6d9/src/main/java/org/springframework/data/support/PageableExecutionUtils.java#L52-L71) 分开验收，避免两次读取间写入改变总数。
* Scroll 仅支持非空、不可变、排序可逆的 Id 与 CreatedAt，前进方向。按实际排序生成严格字典序谓词。例中隐式 Id Desc，条件为 `CreatedMs < t OR (CreatedMs = t AND Id < id)`，显式 Id Asc 时最后一项改用大于。投影缺键则追加隐藏列。取 Size+1，只在有多余行时从最后一个已交付项生成 Next。Size 可换。每次重验权，跨页并发增删可改变结果，不提供快照承诺。
* 游标 v1 固定上限 4096 字节。首字节 1，依次为逻辑库、当前 SchemaFingerprint、声明程序集简单名、接口完整名、方法名、Tenant、Subject、排序项数、每项列名和方向（单字节，0 升 1 降）、条件实参数及其值、按排序顺序的锚点值。数目和长度用无符号 16 位大端，字符串为长度加严格 UTF-8。值标签 0=null、1=string、2=有符号 64 位大端、3=元素数及逐个带标签的同型非空标量。只允许这些类型参与 Scroll。逐项核对请求，包含集合顺序、空值和作用域，禁止多余字节、非法方向、缺键、嵌套集合或溢出。跨资源重绑定由应用使原令牌失效。游标内容只决定起点，任何输入都不能更改实际过滤或排序。外部接口不得直接回显明文。
* 一个聚合读取通过仓库具名属性 `string? Children`、`Type? ChildType`、`string? ParentKey` 同时指定子表成员、子 DTO、子表父键列名，默认全 null。可选 `string? ChildDeletedAt` 默认 null。对应声明 `Task<Slice<Aggregate<Order,Line>>> SliceByBuyerIdOrderByCreatedMsDescAsync(string buyerId, PageRequest request)`。ChildType 与 T 采用同样构造器规则，子表以同名 Tenant、Id 为键，仅允许一个精确匹配 (Tenant,ParentKey)→(Tenant,Id) 的 FK，双方存储类型和排序一致。父表先过滤、排序、限 Size+1 个根，再一次 LEFT JOIN 子表，两列同时等值，子表 Tenant 和可选软删条件置于 ON，外层按根序、子 Id Asc。无子行组装空列表。重复子键、同根内容不一致或超限时整组失败。最多 16 个根每页、每根 32 个子项，外层上界 `min((Size+1)*32+1,101)`。第 101 个物理行即超出 Data 的默认 100 行预算，报 repositories.limit，含额外根也检查超限。不得在连接后截出 Size 条当完整根。
* 关联写按业务明确列出的变更逐项 Stage。只更新根不重写子表。子表写由单独仓库承担，声明 `string? Parent` 和 ParentKey 指定父表成员及本表父键，`string? ParentDeletedAt` 指定父软删列，三者默认 null。与 Children 角色互斥。库清单禁止绕开已登记父关系。所有子读、改、删使用同租户同父键且父可见的 EXISTS。插入用相同条件的单行 INSERT SELECT，父不可见则零行。这些子 DML 各自只写一个目标表，父表只作同库只读 EXISTS，Stage 复用相同语句和直接计数守卫。ParentKey 在更新中只参与谓词，不能移动子项。需要根版本约束时先 StageUpdate 根，再提交子增删改。父软删后子项不可见，硬删受 FK 限制，要求显式先删子再删父。多层图和多集合在应用中显式分解，禁止循环自动保存。

## 写入、审计与原子组合

异步操作通过 IDataSession.ReadAsync、WriteAsync 调用，回调只在传入的 DslContext 上执行一个终结操作，使用传入 token。调用前验证预算，已派发的写等结算。独立写取一次 session.NowUnixMs 和已验证 Subject。写集内所有审计与软删时间只取 writes.AuditUnixMs。CreatedAt、CreatedBy、UpdatedAt、UpdatedBy 在插入时强制用会话值，更新和软删只写 UpdatedAt、UpdatedBy。输入中这些属性不影响写入，不能以 DTO 自带时间或主体替代。时钟不作锁凭证。

| 入口 | 唯一写入规则 |
| --- | --- |
| Insert | 必须提供完整业务键、Version=0。写 Tenant、业务列、Version=1、审计列和可选 DeletedAt=NULL。重复键传播唯一性失败，软删键不可直接复用。 |
| Update | 业务键就是显式目标。要求 1..long.MaxValue−1。按租户、Id、可见性及旧版本等值更新所有普通可写列，写 checked(old+1)。即使值相同也递增。不允许失败转插入。 |
| Delete | 要求正版本，按同一谓词删除。指定 DeletedAt 时改为设置 UTC 毫秒、审计和 checked(old+1)，溢出派发前拒绝。无恢复或绕过可见性的生成路径。 |
| 单条结果 | 以 SQL 执行器直接计数为准。1 返回 1，0 为 data.optimistic_lock，统一覆盖过期、缺行和不可见，不补查。大于 1 为 repositories.identity 并保留实际结算。输入对象不改，取新值需显式重读。 |
| Stage | 同一条构造路径，首先执行 `writes.RequireSession(session)`，由写者按引用核对并在失败时使整组失效，再冻结参数，只调用一次 ExpectOne。无读写、无成功回复。Data 拥有操作记录、每项直接计数守卫、唯一事件、结算和恢复，仓库不安装 Reliability 或自行插表。已命中操作记录时不进 Stage，未命中后才发现的写集错误允许一次主库查重、零写派发。 |

以下独立示例在更新前重新读取 order，使用尚不存在的明细键 l4。组合根已安装 Kx.Data.Reliable 并启用同库 Primary 写端口。下例取 `var work = session.Work;`，`lines` 是同一会话的 `ICrudRepository<Line,string>`，Line 有 Id、OrderId、Version。request 包含版本、主体分区、两组业务键、旧版本和新值，reply 是预先确定的业务响应。重试沿用同一操作键及规范请求，不能把本次审计时间加入请求。

```csharp
var result = await work.CommitAsync(new DataOperation("order.pay", key, request), w =>
{
    orders.StageUpdate(w, order with { Status = "paid" });
    lines.StageInsert(w, new Line("l4", order.Id, 0));
    w.Publish(eventKey, "order.paid", payload, reusableKey: true);
}, reply);
```

示例直接传入同步 lambda，也可使用本编译可核验的同步方法组。把同一 lambda 先存为 Action 再传会触发 [KXDATA001](analyzers.md)。查库、网络访问和异步编码在进入提交前完成。同一逻辑库的一次提交受 [Data](data.md) 和 [Reliability](reliability.md) 的完整限额与结果表约束。跨库、交叠、混用父会话、读后决定后项的 D1 批均拒绝。Unknown 仅按原操作核对，PendingParent 等外层，已确认提交后解码失败保留 Committed，三者均禁止自动重放。已确认回滚才允许经业务重新决策。Local、DO 的交互式分支使用 `work.Transaction(tx => { var r = new IOrderRepositoryImpl(tx); var o = r.FindById(id) ?? throw new InvalidOperationException(); return r.Update(o with { Status = "paid" }); })`。子会话只在同步回调内有效，异常逃逸撤销事务，无外部发布。D1 在调用委托前拒绝。

### RP17 · 写入订单后按版本查询

**角色和边界。** 用户付款成功后刷新详情，最少要看到刚提交的版本。客服按买家翻页，投影未就绪应得到明确可重试的等待状态。参考 [Spring Data 聚合事件](https://docs.spring.io/spring-data/relational/reference/repositories/core-domain-events.html) 在仓库写入边界登记事件的用法。这里显式使用同一写集，保存时登记一次，读、按键查重及失败回滚不派发。`DeleteAsync(id,version)` 没有完整实体，禁止据此推导删除事件。启用投影的命令只使用 Stage 和已授权的同版本快照。此例需用带 DeletedAt 的软删表。

**选择方式。** `Kx.Repositories` 的程序集只引用 Core、Data 和 Sqlite 三个框架项目。普通查询中的 OrderCard 是同库列映射，开关 DTO、DAO 和生成仓库都不需要异步投影。仅选择跨库读模型的消费者直接安装 `Kx.Data.Projection`，引入同名命名空间，在应用的 `Shop.ReadModels` 中交付以下包装和记录。删除该目录及其注册即可撤销此选项。路由、分片、迁移工具各自按需组合。生成器不得探测已安装包自动绑定，也不得在普通仓库暴露以下类型。

[Spring Data 的片段组合](https://docs.spring.io/spring-data/relational/reference/repositories/custom-implementations.html)允许分别实现领域接口。这里显式注入两个具体角色，命令与查询注册互不覆盖，给同一角色提供两项时构建应用失败，不依赖扫描顺序。组合消费者公开 `public sealed class ProjectedRepository<T> where T:class` 构造器 `(ProjectionStore store,Func<ProjectionImage,T> decode,Func<string,IReadOnlyList<string>,Task<bool>> canReadAll)` 只接查询角色。`Task<ProjectedHit<T>> GetAsync(string id,ProjectionStamp? minimum=null)` 和 `Task<ProjectedPage<T>> ListAsync(string group,int size=32,ProjectionAnchor? after=null,ProjectionStamp? minimum=null)` 把原参数交给 [Projection](projection.md) 的 ProjectionStore 同名方法。公开 sealed record 为 `ProjectedHit<T>(ProjectionSource Source,T? Item)`、`ProjectedPage<T>(ProjectionSource Source,IReadOnlyList<T> Items,ProjectionAnchor? Next)`，两者均约束 `where T:class`。此包装只供已授权适配器使用。canReadAll 闭包绑定已验证上下文和代际，按 Projection 的 CanReadAllAsync 调权威权限源。详情以返回项的组和 Id 复核，列表以请求组和页面及锚点的全部键复核。只有在全部结果及锚点键核准后才对可见项解码，每项一次，失败整页报 data.mapping，不能交付半页或推进锚点。

订单消费者把 `IOrderRepository`、来源 ProjectionStore 及 IDataSession 一起注入命令服务。先校验目标买家和旧版本，应用预编码完整投影。下例 `order` 来自已加载的付款前快照，`key` 为可信原命令键，样例 `c1.2.o1.01` 用 ASCII 字节数 2 绑定 Id=o1，末段为调用方保存的票号 01。仅在组合消费者显式启用分片时才由路由层校验绑定，普通仓库不解析该键。`plan` 取 Projection 的订单配置，`request` 固定主体分区、订单号、期望版本、目标状态和版本化命令体，重投不得根据当前行改写。`reply` 依次为投影代际与版本，各 8 字节大端有符号整数，先按本次 plan 及预定新版本编码。同键恢复先以原请求查重，已命中不得先校验已变化的当前版本。变量 `view` 为 scoped 来源实例。

```csharp
var paid = order with { Status = "paid" };
var image = new ProjectionImage(paid.Id, checked(order.Version + 1),
    paid.BuyerId, paid.CreatedMs, false, "paid"u8.ToArray());
var result = await session.Work.CommitAsync(new DataOperation("order.pay", key, request), w =>
{
    orders.StageUpdate(w, paid);
    view.Stage(w, image);
}, reply);
```

新单路径在同一个 stage 调用 `orders.StageInsert(w, order);`，再调用 `view.Stage(w, new ProjectionImage(order.Id,1,order.BuyerId,w.AuditUnixMs,false,"new"u8.ToArray()));`。Version=0 的输入 DTO 不提供实际审计值。更新与墓碑沿用已存 CreatedMs，禁止提前采样或再次读钟。

示例将状态作为严格 UTF-8 投影，合法值仅 new、paid，Id 从 image.Id 读取，组成 OrderCard。删除用同一命令形状，StageDelete 后登记 Deleted=true、空 Value，保留原组、排序列和递增版本。写入方的状态转换要求 buyer 和 CreatedMs 不变。只对已确认的返回解码版本。首次成功把当前代、订单号及已确认版本作为受保护的查询水位，确认重投用原回执的代际，禁止把旧版本票直接换成当前代。

在后续已授权请求中，把 `ProjectedRepository<OrderCard> cards` 注入查询服务。`await cards.GetAsync("o1",minimum)` 的来源为 Index、Origin 或 Pending。来源为 Pending 时 UI 显示“正在同步”，不展示旧记录，不再次发起付款。`await cards.ListAsync("u1",2,null,minimum)` 未达到水位返回空等待结果，无游标。无 minimum 表示显式接受最终一致。列表的 Next 仅供同一授权查询续用。查询视图和直接 CRUD 仓库分开注入，后者无权选择全局查询索引。

**换版。** 旧提案中的投影符号从 `Kx.Data` 移至 `Kx.Data.Projection`，普通会话仍用 `Kx.Data`。曾依赖旧提案包装的调用方改为 `using Shop.ReadModels` 并重编译。保留构造器、两种查询、记录、错误、等待语义与原字节。禁止在主包放转发类重新牵入投影。发布时发现旧二进制仍指向主包中的包装类或缺少投影依赖，拒绝激活，保留通过门禁的原组合和水位。

## 映射、预算和失效

* 仅发射生成列引用和闭合构造调用，按 [SQL 映射](../sqlite/api/mapping.md) 读 ordinal。投影只含所需列和隐藏控制列，不得回填不完整实体，禁止 Select *。字段列序使用构造参数次序，控制列按最终排序、存在键、总数顺序追加并按列身份去重。关系侧显式 Nullable，值为 NULL 时不调用非空转换器。自定义双向类型沿用生成列 codec，仅默认允许等值和集合。范围限 long 与 BINARY string，禁止以 REAL 排序金额。Worker 的有符号 64 位值含计数和版本通过 [精确文本传输](../sqlite/runtime/cloudflare.md#value-transport)，保持原生 WHERE 与 ORDER BY，不能证明无损时拒绝。空 BLOB、NULL、空文本分别保留。动态 SqlValue、单向 codec 和缺失类型不生成写入。
* 每次读取至多一次 SQL 派发。总绑定槽最多 96，累计 IN 元素最多 64，最终物理投影最多 64 列，编译文本 UTF-8 最多 64 KiB，请求绑定及物化结果分别最多 512 KiB。按 SQL 实际传输计数，含重复参数、隐藏列、探测行与 Worker 编码膨胀。取上述和宿主、Data 较小者。已知超限零派发。响应未知大小时先用 SQL 执行器上限，读取中超限丢整页并关闭游标，缓冲宿主必须另有经验证的最大返回量，不能以事后检查保证传输内存上界。禁止分批拼接。缓存仅含不可变无值的结构计划。对照同投影手写 SQL DSL 比较派发、物化、分配、桥字节、冷启动与 p95。
* 运行期自身拒绝抛静态安全消息的 KxException，Code 用 `repositories.` 加 invalid、schema、session、cursor、limit 或 identity，Retryable=false。参数或键非法、目录关系错误、会话不匹配、游标失配、预算超限、身份不唯一分别对应。查询超出单结果基数与写入未命中使用 KxDataException 的 data.non_unique、data.optimistic_lock。写入在 Data 委托内部检查直接计数，事务中失配抛出并触发回滚。派发后异常经 Data 保留原观察、结算、物理位置与安全错误，禁止以本地错误抹去提交证据。透传停止、data.schema。SQL Mapping、PrecisionLoss 在 Data 边界转 data.mapping，在脱敏诊断保留细分类。无自动重试。
* 生成单元为 (Repositories,接口完整 metadata name)，角色 Implementation，输出同命名空间 `internal sealed <接口名>Impl(IDataSession session)`，每接口一个 hint。按接口合并 partial 与方法，排序采用规范签名 Ordinal。静态谓词只验证用户声明的操作树，发射普通方法调用。引用程序集记录实际签名，Requires 为空。实现 Read、Bind、Emit 跟踪、按值比较、取消和冲突撤销。缺协议和成员沿用 KXGEN001/002，命名冲突 KXGEN003。未启用无输出。领域错误均只停发所属接口。

| Error | 定位和修正 |
| --- | --- |
| KXREPOSITORIES001 | 接口标识符。改成唯一闭合基接口，去重载和遮蔽。 |
| KXREPOSITORIES002 | 表或具名列实参。引用预编译的正确表、键、版本、审计列。 |
| KXREPOSITORIES003 | 方法名。未知、歧义或过长文法须消歧或改显式谓词。 |
| KXREPOSITORIES004 | 首个不匹配参数，缺参指方法名。修正数量、类型、空性或集合形状。 |
| KXREPOSITORIES005 | 返回类型或 DTO 构造参数。修复结果形状、列映射或转换方向。 |
| KXREPOSITORIES006 | 排序片段或请求参数。修正重复、超界、可变键集排序或错误分页类型。 |
| KXREPOSITORIES007 | RepositoryQuery 或首个越界操作。改成可解析的纯静态同表 Condition。 |
| KXREPOSITORIES008 | 关联具名参数或聚合返回类型。补齐父键、子 DTO，去掉未支持的集合层级。 |

## 参照范围与复验

固定 Spring Data JDBC 4.1.4 的 [查询选择](https://github.com/spring-projects/spring-data-relational/blob/202cbdc160af6a3ef1f6d2feff395a001c7e11e5/spring-data-jdbc/src/main/java/org/springframework/data/jdbc/repository/query/JdbcQueryCreator.java#L229-L254)、[版本处理](https://github.com/spring-projects/spring-data-relational/blob/202cbdc160af6a3ef1f6d2feff395a001c7e11e5/spring-data-jdbc/src/main/java/org/springframework/data/jdbc/core/JdbcAggregateTemplate.java#L655-L684) 与 Commons [审计](https://github.com/spring-projects/spring-data-commons/blob/6bfff26f7be27cb2a09ce750f07eb36f3eb0b6d9/src/main/java/org/springframework/data/auditing/AuditingHandlerSupport.java#L155-L185)。Kx 统一使用版本 1、显式 Insert/Update、强制租户与版本删除、有限切片和预先确定的原子写集。F31 复核同一程序集外的真实包、双租户、分页、原子失败和闭合生成代码。Java 参考测试与 SQLite 原语的实测范围见 Plan 同名页，不能计入 Kx 产品结果。
