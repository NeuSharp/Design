# Kx.Sqlite · 框架中的强类型数据边界

2026-12-23 的设计增量。沿用 [SQLite 总索引](../sqlite/README.md)、[合约修订表](../sqlite/contracts/index.json)、[公开调用](../sqlite/api/csharp.md)、[项目图](../sqlite/contracts/projects.tsv) 和 [117 项行为矩阵](../sqlite/contracts/features.tsv)。旧文中整个项目仅做 SQLite、等待 Java 后再研究通信、第二种宿主不在范围等调度语句只描述原分支。这里改变框架范围，不放宽数据库行为。旧 `SQ-CORE` 仅指 SQL 编译器，不能占用 `Kx.Core` 命名空间。

## 独立包与执行器

* `Kx.Sqlite` 只带编译期 `Kx.Sqlite.Generator`，后者单独构建并放在前者的 analyzer 资产中，不作为运行库。保留专用生成器这一唯一所有者。框架生成器不得生成第二份 SQL 类型。Schema 文件和用户声明是输入，跨生成器只通过预先编译的引用程序集交换元数据。`Kx.Sqlite.Tool` 负责离线 schema；`Kx.Sqlite.Local` 引用 Sqlite 和本地驱动。普通 C# 程序只用 SQL 包即可 render。
* `Kx.Cloudflare.Abstractions` 提供 BCL 数据库端口。`Kx.Cloudflare.SharpFlare` 实现这些端口。`Kx.Sqlite.Cloudflare` 仅引用 Sqlite 与 Abstractions，Worker 在入口组合。两项数据库端口工程的唯一施工路径是 SQ-BUILD → SQ-PORTS → SQ-BRIDGE，后续[平台扩展](cloudflare.md)不回写它们。**无 Core、DI、Runtime、可靠性或 ASP.NET 运行时依赖**。
* 固定 [ID1Database、IDurableSqlStorage、能力位和失败证据](../sqlite/runtime/cloudflare.md#binding-contracts)。`CloudflareContexts.D1(ID1Database database)` 与 `CloudflareContexts.DurableObject(IDurableSqlStorage storage)` 均返回 `DslContext`。执行器继续是 `IExecutor`。保留 [事务签名与状态表](../sqlite/runtime/transactions.md) 的 `TransactionResult<T>(Func<DslContext,T> body)`、`Batch(params IQuery[] statements)` 等。能力分开判定，禁止额外的平行 SQL DSL。DO 同步回调不得返回 awaitable。入口同时静态诊断 async void、Task 伪装为 object 及捕获的未等待外部 I/O，运行时检查无活跃子租约；不能静态证明的第三方委托不得套用自动事务切面。
* D1 只准单语句或预先定长的同一数据库原子 batch。DO 默认使用同步事务；异步事务仅限显式 API、同对象存储和经过探针确认的嵌套组合。跨 handler 的 `await`、消息、文件、远程调用和不同 DO 不能共享事务。D1 Session 与书签只提供独立的顺序读写语义。默认重试次数为零。

## 框架调用闭环

1. 调用方先检查 `context.ThrowIfStopped(clock)`，验证主体与租户，从宿主预配置的租户到资源映射中按 ordinal 找到唯一绑定并创建本次调用的 DslContext。缺失、多命中、映射版本变化或跨租户复用均在 I/O 前拒绝。共享表的租户条件和联合唯一键由应用 schema 与请求处理器明确提供。SQL 不改写任意用户语句来自动注入租户过滤。迁移按资源和 schema 指纹登记，禁止请求路径隐式跑迁移。
2. 只把 `context.Cancellation` 交给 SQL 终结操作。Core 令牌触发后，已发出的写请求仍等待结算。把 [P06 六种观察](../sqlite/runtime/cloudflare.md#failure-evidence) 保留到执行器。NotDispatched 不产生副作用，PendingParent 不能发布，Unknown 进入业务键核对，Committed 即使随后解码失败也不重放。上游错误脱敏后保留 operation、phase、observation、outcome、physicalIndex 和相关 ID，不能仅凭 Retryable 判断写入安全。不得记录原始 SQL、绑定值或书签。
3. [可靠性模块](reliability.md)拥有业务写与 outbox 的适配，不向 Sqlite 注入事件概念。DO / Local 的校验、业务写、事件唯一插入共享同一子 DslContext，预期影响一行而实际为零时抛出并回滚。框架持久化写必须按 Reliability 的 kx_op、kx_cell、kx_guard、kx_effect 协议对每个预期单行 DML 追加 `INSERT INTO kx_guard VALUES(changes())`，CHECK(ok=1) 保证任一 CAS 失配中止整批。以下 D1 受限模板仅作裸 SQL 单更新对照，不作为 Reliability 实现。对照只接收带主键和版本谓词的单表单行 CAS。紧随的 `INSERT INTO event(id) SELECT ? WHERE changes()=1` 必须与业务 UPDATE 同批、无中间 DML、无 IGNORE/REPLACE/视图/隐式抑制触发器，使用独立唯一键约束失败触发整批中止。读取每步紧随的直接计数，不读计费计数。零行表示未应用，两步都应为零。1/0、0/1 或计数损坏一律停止发布并按已知提交证据核对，不能事后宣称回滚。对照模板中的多行 CAS、结果依赖写等不满足前提的请求在派发前拒绝。
4. 可靠状态转为可推送事件前已关闭游标并完成提交。D1 只缓冲，DO 游标只活在同步 turn 内。长读使用固定上界、唯一排序键和页游标分段，各页独立读取，不承诺同一快照。金额采用业务显式单位、范围和舍入策略。INTEGER 的精确传输遵守[文本投影](../sqlite/runtime/cloudflare.md#value-transport)，金额十进制文本不能用隐式 REAL 运算。聚合溢出是错误，不转浮点续算。

## 逐项复核与新增判据

| 参考和范围 | 新增验收，不重复计算旧通过数 |
|---|---|
| [jOOQ OSS 3.21.10](https://github.com/jOOQ/jOOQ/tree/3c58109e7ab69772de75e640852935ee7e284177)，主线 [InsertQueryImpl](https://github.com/jOOQ/jOOQ/blob/a92c9d279c83866a5aa84a4353c6fdce5a0383fb/jOOQ/src/main/java/org/jooq/impl/InsertQueryImpl.java#L495-L534) 和 [SelectQueryImpl](https://github.com/jOOQ/jOOQ/blob/a92c9d279c83866a5aa84a4353c6fdce5a0383fb/jOOQ/src/main/java/org/jooq/impl/SelectQueryImpl.java#L345-L380) | S1 对照 INSERT SELECT 后 [ON CONFLICT 的语法歧义](https://sqlite.org/lang_upsert.html)，缺条件时插入 WHERE true。S2 复核 DISTINCT ON 等价改写、复合查询括号和重复投影。主线语法不进入稳定版覆盖率。公开树没有可代用的完整商业测试，继续用固定 JVM oracle、独立期望与 SQLite 执行三方判定。 |
| workerd 发布 v1.20261221.1，主线 [sql-test](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/tests/sql-test.js#L792-L897) 和 [session tests](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/cloudflare/internal/test/d1/d1-api-test-with-sessions.js#L68-L132) | S3 复核 rollback 子事务、raw 的原始列顺序，S4 在同一 session 复核书签与过期回复。模拟 token 测试只证明客户端状态变换。 |
| [D1 batch 与取消](https://developers.cloudflare.com/d1/worker-api/d1-database/) 和 [DO 存储](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) | S5 验证上面的 CAS 模板与反例，S6 验证精度、宿主函数授权差异及超时后果。版本不可读取时记录拒绝证据，逐项执行 [64 个组合](../sqlite/contracts/qualifications.tsv)，禁止根据运行时日期推断 SQL 功能。 |

性能按相同绑定和结果比较手写参数 SQL 与 DSL 的编译、派发次数、跨桥字节、物化行数、分配和 p95。缓存只能保存无请求数据的不可变计划，结构键包含 schema 指纹、方言能力和投影映射。禁止把租户、Session、游标或未释放语句纳入跨请求缓存。
