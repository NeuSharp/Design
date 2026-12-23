# Kx.Data.Migrations · 按资源审核、升级和恢复核对

**MG01 用户路径。** 发布负责人要知道哪些库已同步、哪些可以升级、哪些必须隔离。审核后即使连断两次也能以原计划核对结果。业务开发者依旧调用仓库或 DSL，无须实现迁移回调。F35 验证同一份已审工件在全新工作区、首次升级、重启与只读恢复演练中的行为。

## 公开契约

`Kx.Data.Migrations` 是一个独立的 net11.0 本地 .NET 工具，命令 `kx-db`，没有 Kx 项目引用。只安装它即可处理已审的文件。生成和校验输入仍使用 [Sqlite.Tool 快照 v1](../sqlite/api/codegen.md)，二者没有运行期互调。应用的 [Data](data.md) 仅消费发布后的代际、指纹和准入状态。未选此工具时可由部署方提供同样的准入证明。普通 SQL、Data、Repositories、Boot、Worker 不装部署工具、不获取部署权限，不创建历史表。源生成器不加载部署配置。

### MG01 · 审核的输入和输出

在已有本地工具清单的工作区根执行。`MIGRATIONS_VERSION` 来自锁，`PLAN_SHA256` 来自独立审核。`DEPLOYMENT_ROOT` 指向发布方预置的受信目录。无 Boot 也能运行。选装 [Boot](boot.md) 后可把 `dotnet tool run kx-db --` 替换为 `dotnet kx db`。两个入口都没有默认动作。命令示例描述候选包。

```sh
dotnet tool install --local Kx.Data.Migrations --version "$MIGRATIONS_VERSION"
export KX_DB_CATALOG="$DEPLOYMENT_ROOT/catalog.json"
dotnet tool run kx-db -- inspect --manifest deploy/orders.json
dotnet tool run kx-db -- plan --manifest deploy/orders.json --out plan.json
dotnet tool run kx-db -- apply --manifest deploy/orders.json --plan plan.json --digest "$PLAN_SHA256"
dotnet tool run kx-db -- verify --manifest deploy/orders.json
dotnet tool run kx-db -- restore-plan --manifest deploy/orders.json --point 2026-12-23T01:00:00Z --out restore.json
```

* 只收上述动作与各自列出的选项，每项恰好一次，选项顺序自由，大小写精确。所有文件参数是根下相对路径，禁止空段、点段、链接越界和同一输入输出。`--out` 的父目录必须存在，输出写同目录临时文件、落盘后原子重命名，已有相同字节复用，异文拒绝覆盖。JSON 严格 UTF-8 无 BOM，未知、重复、缺字段和溢出拒绝。工具写入的 JSON 均按下文声明顺序、紧凑默认 System.Text.Json 编码、十进制整数、单 LF 结尾，摘要均为完整原字节 SHA-256 小写十六进制。审核的是工件，禁止用重排后的等价 JSON 替换。
* 清单 v1 的 `version,database,generation,schema,resources,driver` 分别为整数 1、逻辑库名、正 Int64 部署代际、快照路径、非空资源数组、受信登记名。库名与登记名满足 `[a-z][a-z0-9_.-]{0,63}`。每项 `resource,engine,current,target,fileHashes,snapshotHashes`，依次为登记槽（与 DataRoute.Resource 同为 `[a-z][a-z0-9_.-]{0,63}`，清单、目录、回复逐项全串匹配。非法清单槽在 plan 预检报 resources[i].resource，i 从零起）、Local/D1/DurableObject、已批准的非负前缀长度、目标正整数及两个长度为 target 的摘要数组。`current ≤ target`。按槽名 Ordinal 严格递增，禁止物理别名。单清单只用一条迁移链，允许升级不同长度的前缀。
* `schema` 为 `schema/<database>.kxsqlite.json`，其 sources 对应 `migrations/` 顶层 *.sql 的非空 Ordinal 序列。以同名文件保留各前缀的 Tool 快照在 `schema/prefix/<n>/`，最大前缀与 schema 原字节相同。每一前缀的 sources 必须逐项对应文件名和原件摘要，`fileHashes[n−1]` 与 `snapshotHashes[n−1]` 分别指向该文件和该前缀快照。离线生成时用相同锁和参数，仅复制前 n 个文件到干净目录，不能截断完整快照拼出前缀。只读数据库导出的空 sources 不能用于升级。
* `inspect`、`plan`、`verify`、`restore-plan` 都不改目标或外部日志。inspect 读权威状态，plan 另输出 `version,manifestHash,database,generation,catalogHash,resources`，每资源 `resource,engine,bindingVersion,head,fingerprint,steps`，后续每步 `n,action,fileHash,snapshotHash` 按编号递增，动作仅 init 和 migrate。未建历史表但已证明为空时 head=−1，已建空表为 0，两者仅允许 current=0。仅在强读已证明对应空状态时，head=−1 和 0 的 fingerprint 及步骤 n=0 的 snapshotHash 均为零字节摘要 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。缺证明或返回 null 均不能生成计划。n=0 的文件摘要为下文建表语句的 UTF-8 原文，不加分号和换行。其余 head 表示已完整匹配的前缀。fingerprint 返回对应快照摘要，结构比对失败不能仅凭该值成功。
* apply 验证审核摘要、输入、驱动登记和资源目录原件，独立重建所有步骤，整份预检后才可 reserve。首次快照与 current 不一致、漂移、缺口、历史超前或登记变更，整份零发送。重启时只允许同摘要日志中连续 Applied 且经强读确认的变化。Pending 先核对，未执行项重新预检。verify 逐库强读到 target，核对全部历史、逻辑列、主外键、索引、约束和已审只读数据断言，每项必须通过。输出按资源序，每资源一行 `version,action,database,resource,engine,generation,bindingVersion,head,fingerprint,state,observation`。这里的 generation 是待发布代际，必须与计划、登记及最终 DataRoute 一致。对每个资源只允许使用来自受信部署作业、action 为 verify、head 等于 target、state 为 Ready 且身份与代际均匹配的最新记录放行。verify 对照目标而非要求退回 current。冲突、未决、失效记录和 plan、inspect、apply 的输出不得作为放行证明。日志不得含 SQL、凭证、请求内容、回执原件或平台标识。发布方在 verify 通过后才可启用新代际，旧进程不热换绑定。

### MG02 · 受信驱动与日志

**登记。** 部署环境以 `KX_DB_CATALOG` 指定只读目录文件，凭证由驱动保管，清单不能提供命令、URL 或密钥。目录 v1 根 `version,drivers`，每项 `name,kind,program,programHash,resources`，name 唯一。kind=local 时 program 两字段为 null，工具内置文件驱动。kind=process 要求已审绝对路径、可执行文件摘要固定，用参数数组无 shell 启动。每资源 `resource,engine,identity,bindingVersion,generation,proofRoot,applicationHashes`，identity 为稳定物理身份，Local 为登记的数据库绝对实路径，bindingVersion 为正 Int64，proofRoot 为受信绝对证据目录。外部驱动依照同一登记读取只读工件和宿主绑定，按部署环境静态注入。applicationHashes 为发布方从受信部署记录取得的所有仍需运行或回退的应用制品 SHA-256，Ordinal 排序、唯一。只有确认没有存量调用方时才允许空数组。按目录原件、再按目录中驱动及资源声明顺序逐资源取 checks.json、compatibility.json，各文件前加 8 字节无符号大端长度，按此顺序串接完整原字节得 catalogHash。`proofRoot/checks.json` 是按前缀排列的 `{n,queries}` 数组，0 到 target 各一项，queries 为经审核的单条只读 SELECT 字符串列表，每条必须恰得一行一列整数 1。非空前缀至少一条。强读另核对逻辑结构并排除技术表及已登记的宿主内部对象，无法观测的约束须有隔离副本正反例证明，证据不足即 Blocked。

**兼容证明。** 发布作业先在匹配该资源身份与引擎的隔离副本回放到目标，运行每个登记旧应用的真实读写映射与回退查询并检查列名、宽度、类型和结果。将证明存入受信只读 `proofRoot/compatibility.json`，根 `resource,generation,bindingVersion,target,snapshotHash,results`，摘要为目标快照，results 与 applicationHashes 顺序一一对应，每项 `applicationHash,passed`，passed 必须是布尔 true。空集合也交付空 results。工具只比对受信原件与登记，不加载应用。plan 和 apply 均全量预检，缺漏、错代、摘要不同或失败退出 2，reserve=0。批准旧指纹双向绑定还需应用部署者单独授权。

**工件交接。** 本地工具从当前已审工作区读取原件，process 驱动的工作目录也设为该根。仅由工具设置 `KX_DB_MANIFEST` 为已校验的清单相对路径。执行 apply 时另给 `KX_DB_PLAN` 表示已审核的计划相对路径，其余命令清除此变量。保留受信目录变量。驱动按 resource、generation 选择唯一登记，读取工件后重新核对摘要、绑定与 target。所有写操作只认与请求 planDigest 相同的原件，拒绝文件从预检到使用间的替换。执行 SQL 的缓冲区必须与刚验证的原件相同。工作区和登记在派发期间只读，诊断输出与外部日志单列。

**协议。** 每次调用 stdin 送一条 JSONL，stdout 只收一条，单行上限 64 KiB，超时 30 秒。内部驱动按相同字段验证。固定请求 `operation,resource,generation,n,fileHash,snapshotHash,attemptId,ownerEpoch,planDigest,point,candidate`。无编号时请求 n 至 ownerEpoch 为 null。仅 check-candidate 填 point 和 candidate，其他操作两项均 null。reserve、execute、reconcile 和重启 inspect 必带计划摘要。驱动以摘要查阅部署端已审的计划及工件，不接受清单指定的动态 SQL。返回 `state,head,fingerprint,pendingN,attemptId,ownerEpoch,observation`。pendingN 为未决日志原步骤号（含 0），仅 Pending 时必填，并同时返回原尝试标识和代号。非 Pending 为 null。inspect、verify 无未决尝试时标识与代号也为 null。state 取 Ready、Pending、Applied、RolledBack、Blocked，observation 为 NotSent、Committed、RolledBack 或 Unknown。除 check-candidate 外无可信 head 或 fingerprint 时仅能返回 Blocked 或 Pending，对应字段置 null。attemptId 为每次新申请产生的 32 位小写十六进制标识，ownerEpoch 为单资源严格递增的正 Int64，两项无尝试时同为 null。强读结果和最初调用观察分别存档，不覆盖 Unknown。

| 操作 | 唯一允许的效果 |
| --- | --- |
| inspect、verify | 按登记重读历史和结构，inspect 一并返回唯一未决尝试，verify 加验目标和数据断言。发现未决不宣告 Ready。 |
| check-candidate | 只读，按登记的物理 identity、bindingVersion、generation、point 与 candidate 验证独立归档和保留窗口。只返回 Ready 或 Blocked，observation=NotSent，head 至 ownerEpoch 均为 null，此操作不评价当前前缀。 |
| reserve | 输入尝试两字段为空。核对登记、旧写者隔离、可恢复副本、精确前缀，在目标外按 identity 排他条件写 Pending，持久确认后返回尝试和代号。未决在同一物理资源的所有别名、代际和绑定间互斥。 |
| execute | 按身份、绑定、代际、计划摘要、步骤、两摘要和原尝试两字段条件占用唯一发送权，持久记录已占用后才派发一次。重复、过期或已接管一律拒绝。按新权威读取确认完整新结构才记 Applied。 |
| reconcile | 先隔离旧发送进程，用原尝试 CAS 递增 ownerEpoch，永不执行 DDL 或再授发送权。已证实完整新前缀和结构时记 Applied。仅同次回滚证明加旧前缀及旧结构均一致时记 RolledBack，下一次显式 apply 才可重新申请。 |

Local 使用目录文件同级的 `control.sqlite`。同一物理库只能有一个登记目录和一份外部日志，改名迁址前须在原目录结清全部尝试。登记时验证数据库文件身份，禁止用不同路径或硬链接绕行。首次生成空日志属于受信供应操作，读取日志缺失时禁止自动重建。日志持久记录 `identity,bindingVersion,generation,planDigest,n,fileHash,snapshotHash,attemptId,ownerEpoch,state,claimed,observation`，另存核对证据和旧代。重启 inspect 由驱动按登记和计划摘要读取外部日志带回 pendingN、attemptId、ownerEpoch。调用方仅按原计划中该资源和 pendingN 取 fileHash、snapshotHash，填入 reconcile 的 n 和两摘要并原样回传尝试两字段。禁止用 head 或 head+1 猜步骤。驱动必须逐项比对原日志，步骤缺失、越界、摘要不符或无可信尝试均保持隔离且零发送。reserve 回复丢失、刚登记就中断、旧前缀仍在、强读超时、不能隔离旧进程都不证明回滚。执行后非零退出、格式损坏或超时按 Unknown 进入核对。任何无法排除已占权的中断按 Pending 处理。退出码 0 表示全部达到该命令要求，2 表示参数或预检拒绝，3 表示存在未决，4 表示已证实失败或恢复证明不足，混合优先 3、4、2。失败资源隔离。每批至多 8 个，最多两个资源并发，每资源一次一个编号。同批独立资源继续，批末遇未决或失败停止接纳新批。

**MG06 资源目录。** 以 `(generation,resource)` 为遍历键，外部日志同时保存已登记位置和待核槽。下一批启动前重查目录完整性和上批结算。新对象独立按目标版本供应，旧对象休眠后唤醒时先查代际和版本，落后者由单独作业处理。未取得完整目录证明时拒绝全量放行。

**MG04 入口。** 配套 Boot.Tool 检查本地工具包名和精确版本，缺失时退出 2 并提示手动安装。工具独立运行时不检查也不加载 Boot。SDK 保留的完整参数 `--allow-roll-forward` 不能作为转发参数。对照用例需检查输入输出和错误流未被改写。

### MG05 · SQL 文件的原子边界

首次初始化仅对已证明为空且显式批准的目标执行 `CREATE TABLE kx_schema_history(n INTEGER PRIMARY KEY CHECK(n>0), file_hash TEXT NOT NULL, snapshot_hash TEXT NOT NULL)`。n=0 只存外部日志。已有业务数据但无历史时禁止自动领养。按 n 排序逐行比对全部历史，缺口、摘要冲突或未知行一律隔离。部署前排空旧写者和 Relay。每个文件与末尾参数化 `INSERT INTO kx_schema_history(n,file_hash,snapshot_hash) VALUES(?,?,?)` 必须同一原子边界。冻结文件原字节，按 SQLite 语句解析器拆分，拒绝自行控制事务、越库操作和改写部署技术表。禁止字符串按分号分割。超出宿主原子能力时预检拒绝，不拆批。

Local 显式同步事务，DO 在目标对象执行同步事务，两者提交前完整消费外键检查，非空即回滚。D1 只接受已经确认支持的预定长[同库批次](https://developers.cloudflare.com/d1/worker-api/d1-database/)，不允许依赖中间结果决定后续语句。完成后 Local 新连接、DO 新事件、D1 新 first-primary 会话分别读回。已提交但读回结构异常，保留历史和隔离状态，禁止删除历史或倒跑 DDL。回退使用已通过显式列查询复验的旧应用，或另行恢复旧副本后核对数据水位。

### MG03 · 恢复清单与应用准入

`restore-plan` 只读。point 是 UTC 整秒 `yyyy-MM-ddTHH:mm:ssZ`。部署方在 `proofRoot/restore/<Unix秒>.json` 登记该时刻的独立证据 `candidate,stopped,receiptHash,unresolved`，分别为不透明候选引用、已隔离写者及 Relay 的确认、库外封存索引摘要、排序去重的待核键摘要数组。候选来源为 Local 归档副本、[D1 时间点恢复](https://developers.cloudflare.com/d1/reference/time-travel/) 或 [DO 书签](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)。必须属于原资源和有效保留窗口。每个槽单独调用 check-candidate，planDigest=null。Local 以控制库中受信供应时登记的 (identity,bindingVersion,generation,point,candidate) 唯一索引取归档路径、文件摘要与 expiresUnixMs，要求当前 UTC 毫秒严格小于到期点且只读打开的完整归档存在、原字节摘要一致。process 由受权存档服务按同字段确认归属、存活与未过期，不能独立证明则拒绝。候选从不解释为路径或命令。任何缺失、超时、错误或非 Ready 一律 Blocked、退出 4。不得仅用 restore JSON 自证。输出 `version,database,point,resources`，各项 `resource,generation,candidate,stopped,receiptHash,unresolved,nextGeneration,state`。下一代为原代加一，溢出拒绝。证据缺失项置 null，停止未确认、候选不可用、待核未清或外部证据不全均 Blocked，完整才为 Ready。此状态只说明清单完备。真实恢复须由另行授权的控制面执行，工具永不调用平台恢复。

1. 在目标库之外封存每个原操作键、请求摘要、部署尝试、入站确认、外部效果回执及最新授权水位。换代后旧租约、游标、缓存和书签失效，旧代的 Applied 在副本中缺失不能改记 RolledBack。
2. 先核对恢复点的历史、结构及业务水位。逐键核对外部终局。已确认的效果只能凭独立证明修复去重记录，缺失业务行必须另核对业务结果。未决、冲突或授权不足保持隔离，禁止凭空表重新付款、投递、审批或调用工具。
3. 恢复控制面，验证双读兼容和新代一致性，重建所选索引与去重后逐级开放读、写、Relay。新增版本重新审核，禁止自动补跑。未投递的应用不创建 Relay。切换数据库只由应用组合根完成，工具不安装任何业务模块。

## 参考与取舍

采用 Flyway 的[历史验证](https://documentation.red-gate.com/flyway/reference/commands/validate)和[每步结果](https://github.com/flyway/flyway/blob/97a7cee037a4ad1a2a5579bbf53ad091f408b242/flyway-core/src/main/java/org/flywaydb/core/internal/command/DbMigrate.java#L480-L494)。Kx 对文件和前缀快照分别核验原字节，拒绝自动修补。借鉴 Liquibase 的[变更锁](https://github.com/liquibase/liquibase/blob/977f2075679bbf9b89dc07f309a067f504118fd6/liquibase-standard/src/main/java/liquibase/lockservice/StandardLockService.java#L302-L351)和[成功记录](https://github.com/liquibase/liquibase/blob/977f2075679bbf9b89dc07f309a067f504118fd6/liquibase-standard/src/main/java/liquibase/changelog/StandardChangeLogHistoryService.java#L399-L423)，为跨进程失联和平台回档增加独立外部日志。只允许部署期显式执行，不使用启动时自动迁移。
