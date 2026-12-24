# Kx.Credits · 多个 Hub 共用一笔预付额度

**CR01 · F42 · E25。** 两个已授权 Hub 从同一钱包各申请 80 Credits，初始只有 100。最多一个获准。成功履约实际用 60，返还预扣差额 20，可用 40。无论执行重试几次，都只接受一个业务终局。直接查余额只用于展示，真正的准入点是预扣提交。

应用决定谁能共享钱包、卖什么、如何计价和提供哪些履约证据。可以单独安装账本。[Usage](usage.md) 保留真实成本与物理尝试，普通 SaaS 请求的 CPU、子请求或观测数量不自动变成商业扣费。自营 SaaS 和外售 Billing Hub 各有独立部署、身份授权、支付方登记、数据与恢复流程。后者可自选支付方或只记录内部配额。禁止借前者账户清算、复用其凭证或共用一个写端。通用包不含支付、汇率、税、定价、套餐或商户 SDK。

## 公开契约

`Kx.Credits` 是 portable，直接引用 `Kx.Core`。命名空间同包名。依赖 BCL、KxContext 和 IClock。方法体省略，所有枚举从 0 连续取值。命令集合封闭，拒绝其他派生类型。金额均为 signed checked long 微额度，1 Credit = 1_000_000 µC，金额字段非负。Sequence 和 ReadCreditEntry.Version 的输入从 1 起。内部乘除和守恒复算用 Int128，入账前检查 long 上界。无浮点、负扣款、静默截断或自动透支。

```csharp
public sealed record CreditWallet(string Realm, string Tenant, string Wallet);
public abstract record CreditCommand;
public sealed record PostCredit(string Change, long Sequence, string Period,
    long FromUnixMs, long UntilUnixMs, string Source, long Issued, long Revoked,
    string Proof) : CreditCommand;
public sealed record SetCreditAccess(string Change, long Sequence, string Period,
    string Tariff, long ValidUntilUnixMs, bool Enabled, string Proof) : CreditCommand;
public sealed record ReserveCredit(string Operation, string Hub, string Period,
    string Tariff, long Maximum, string Request) : CreditCommand;
public sealed record StartCredit(string Operation) : CreditCommand;
public sealed record SettleCredit(string Operation, long Actual, string Proof) : CreditCommand;
public sealed record ReleaseCredit(string Operation, string Proof) : CreditCommand;
public sealed record RefundCredit(string Change, string Operation, long Amount,
    string Proof) : CreditCommand;
public sealed record ReadCredit(string Period, string? Operation = null) : CreditCommand;
public sealed record ReadCreditEntry(long Version) : CreditCommand;

public enum CreditState { Held, Started, Settled, Released }
public enum CreditStatus { Applied, Insufficient, Blocked, Conflict, Gap, Found, Missing }
public sealed record CreditPeriod(string Period, long FromUnixMs, long UntilUnixMs,
    long Issued, long Revoked, long Held, long Spent, long Refunded,
    long Expired, long Debt, long Available);
public sealed record CreditHold(string Subject, ReserveCredit Reservation, CreditState State,
    long Actual, long Refunded);
public sealed record CreditEntry(long Version, long AtUnixMs, string Subject,
    CreditCommand Command, CreditStatus Status);
public sealed record CreditResult(CreditStatus Status, bool Replay, long Version,
    long Sequence, long Debt, SetCreditAccess? Access, CreditPeriod? Period,
    CreditHold? Hold, CreditEntry? Entry);
public interface ICreditTransaction
{
    long NowUnixMs { get; }
    byte[]? Get(string key);
    void Put(string key, ReadOnlyMemory<byte> value);
}
public interface ICreditStore
{
    Task<CreditResult> ApplyAsync(CreditWallet wallet, CreditCommand command,
        KxContext context);
}
public interface ICreditPolicy
{
    bool Allow(CreditWallet wallet, CreditCommand command, KxContext context);
}
public sealed class CreditLedger
{
    public CreditLedger(ICreditStore store, IClock clock);
    public Task<CreditResult> ApplyAsync(CreditWallet wallet, CreditCommand command,
        KxContext context);
    public static CreditResult Process(ICreditTransaction transaction, ICreditPolicy policy,
        CreditWallet wallet, CreditCommand command, KxContext context);
}
```

**接入。** 应用授权后构造 CreditWallet，Realm 表示一个已登记的独立业务空间。三个分量各为 1..64 个 ASCII 字母、数字或 `._-`，命令内除 Request、Proof 外的标识同规则。键按 Ordinal 比较，大小写有别。租户必须等于已核实的 context.TenantId，已验 SubjectId 在本协议中另限严格 UTF-8 1..256 字节。Request 为 64 个小写十六进制字符，指向不可变的业务请求摘要。应用将规范业务请求原字节、计价规则版本和最大值持久绑定到 Operation，逐字节查重，相同摘要异载荷也拒绝。Proof 同格式，定位独立持久化、已验权、可复核的事实。禁止直接信任外部的金额、摘要、Hub、账期、钱包或成功标志。

CreditLedger 先检查 context.ThrowIfStopped(clock)、身份、命令类型及参数，再交 ICreditStore 一次。Store 必须按完整钱包分区串行化，强读也走同一路径。在一笔隔离、可回滚的持久事务里只调用一次 Process。事务开始时冻结 NowUnixMs，Get 返回独立快照，缺键返回 null，Put 复制并允许读己写，委托外访问失败。Process 重验停止、身份、参数，在读账前用同步本地 Allow 校验空间、钱包、主体、动作、业务键和证据权限。策略失败、抛错或无匹配均拒绝。业务调用者只能使用本人获授权的查询、预扣及启动，其他变更和流水读取限授权服务。操作归属还要对照原保留，越权统一拒绝。服务恢复使用经核验的原命令身份或受限委托，禁止仅凭业务键放行。策略与 Proof 的外部取证、付款和业务执行全部在事务外。只有存储提交成功才交付结果。只读投影、缓存和进程锁不具备该资格。

### 同钱包顺序与可重放结果

- Version 为钱包全部已登记命令的连续版本，Sequence 只对 PostCredit 与 SetCreditAccess 的受信供给流连续编号。初值均为 0。时间为 UTC Unix 毫秒，范围 0..253402300799999。账期按 `[FromUnixMs,UntilUnixMs)`，起点严格早于终点。持久时钟取上次已见与事务时间较大者，读也推进该水位，时钟回拨不能复活旧余额。水位不推进 Version。
- 在授权后先查不可变回执，再验证当前状态。Reserve、Start、终局分别用 `r/Operation`、`s/Operation`、`t/Operation`，Settle 与 Release 共一个终局键。Post、SetAccess、Refund 共用 `c/Change`。键的作用域是完整钱包，不能按 Hub、用户、账期或尝试再细分。首个 Applied 以及首次 Reserve 的 Insufficient、Blocked 持久登记。相同主体与命令规范字节返回原 CreditResult，仅 Replay 改 true，原余额和版本保持不变。重放结果仅用于核对。更换主体须先过授权和归属校验，获准但内容不同为 Conflict，拒绝后补款也不能复用原预扣键。其他拒绝不登记、不耗序号，原键可在补齐前因后复核。禁以查空直接推定旧提交失败。
- 每次登记同事务写钱包头、涉及的期行、来源、保留、不可变回执和一条 `CreditEntry`。先在局部副本计算并验证，再写入，异常必须抛出事务。冲突、缺前因和读取只允许更新时钟水位。登记结果含提交后 Version、Sequence、全钱包 Debt、当前 Access、涉及期和操作的快照，Entry 为 null。无对应期或操作的字段为 null。未结算的 Actual、Refunded 为 0。未登记的拒绝仅返回当前头，三个明细均 null。ReadCredit 返回指定期及可选的同一期操作，ReadCreditEntry 从 1 起精确取一条流水，只填 Entry。用流水中的命令定位原回执，核验主体、命令、版本和状态。版本不大于当前头而流水或对应回执缺失时必须报 corrupt，不能返回 Missing。读到返回 Found，任一请求对象缺失返回 Missing 且三个明细全空，均带当前头、Replay=false。查询操作只看已准入的保留，被拒的请求查原回执或流水。读头版本为 V 后按 1..V 重放可核对固定前缀，不把跨次读取拼成同一时点的余额。
- **供给。** 两种供给命令 Sequence 必须等于当前值加一，超前为 Gap，落后为 Conflict。Change 是一个供给修订或一笔独立消费退款的稳定键。PostCredit 首次登记 Source 时绑定唯一账期、区间和正数 Issued，Revoked 是 `0..Issued` 内该来源累计撤回的绝对值。再次 Post 只更新 Revoked，可凭新证明下降，绝不把 Issued 重加。相同 Source 换期、换额或换区间为 Conflict。新期只能按起点不早于已登记最大终点的顺序引入，未到起点返回 Gap。已登记期可补录其他 Source，如中途升级差额或已实收的旧期偿付。已过期的正余额不再可用。同一期各来源合池，跨期绝不挪用。
- **权限。** 初始 Access=null，禁止预扣和启动。SetCreditAccess 整体替换当前许可，须指向已登记期，Enabled=true 时 ValidUntilUnixMs 在该期起点之后且不晚于终点，false 时为 0。缺期为 Gap。暂停、待核、撤权关闭许可，不能抹去流水。供给表发生多笔联动时先关闭，再按次序写完并核对，最后才打开。热路径只访问这个钱包。未证实关门的写入按未决处理，入口同时停止新请求，不能声称远端付款事件与账本同一事务。门禁关闭但未收到当前期交易的首次授权时，Access 仍为 null，禁止为解冻虚构新期。
- **预扣与启动。** Maximum>0。业务键已在应用持久固定。Reserve 要求账期已登记且与许可期匹配、Access 启用且未到 ValidUntilUnixMs、Tariff 一致、全钱包无债，任一失败 Blocked。满足条件但可用不足为 Insufficient。成功建立 Held，冻结 Maximum。Start 仅限 Held 的原主体，重新检查完整许可和债务，检查失败返回 Blocked，允许有证据地释放。成功转 Started，冻结额不变。只有首次提交的 Started 能作为业务启动依据。确认原提交的回执可以恢复相同业务流程，Replay 本身不得授予新的执行权。应用还须用同一 Operation 持久排他登记执行权，执行方按键幂等或可查。崩溃时先查业务受理和终态。旧尝试仍可能成功时禁重派、释放和改键绕行。
- **履约与补偿。** 只接受 Started 的已证实成功终局，Settle 的 Actual 在 0..Maximum。一次撤掉整笔 Held，将 Actual 计入 Spent，差额回原期。Release 可处理 Held 或 Started，须证实从未交付且旧尝试已隔离，释放全部预扣，Actual=0。未收到回执、任务超时、取消、跨月均不能单独证明无效果。结算或释放即使撤权、欠款、跨期仍可由获准服务完成。缺保留或缺启动等可补前因为 Gap，非法终态、超扣或互斥终局为 Conflict。Refund 只针对已 Settled，单次 Amount>0，累计不能超过该操作 Actual。每个退款事实固定唯一 Change，应用排他绑定其证明。账本在同一事务占用退款 Proof，已占用却换键返回 Conflict。消费退款增加原期 Refunded，支付侧退订或拒付则用 Post 调整原供给，禁止自动同时走两条路径。
- **守恒。** 每期 `G=ΣIssued−ΣRevoked`，`H=Σ尚在 Held 或 Started 的 Maximum`，`U=ΣSpent−ΣRefunded`。期行保存各累计分量，Debt=max(0,H+U−G)，余量=max(0,G−H−U)。到期后余量全部记 Expired，之前全部记 Available，未到期的 Available 仍须另过权限和债务检查。每次触及旧期也按事务时间重算。恒有 `G+Debt=H+U+Available+Expired`。钱包头 Debt 按被改期的新旧差增减，等于各期 Debt 之和。旧期撤款造成的缺口阻断所有新预扣和启动，换期、换 Hub、续费都不能清债。凭反转、有效消费退款、释放或指向欠期的已收偿付将缺口降至零，复核许可后才能继续。

### E25 在运行登记处接入预付

以下规则属于可选应用。只有组合宿主显式装配 [Parallel](parallel.md)、[Governance](governance.md) 和 [Reliability](reliability.md)。普通 SaaS 默认不启用 CPU 扣费。每次控制调用和分片尝试的实际资源证据仍单独计入成本。

1. **先锁定请求和报价。** 一个租户的受信入口共用同一持久登记分区，防止两个 Hub 分别放行。商业 Operation 等于 Parallel 的 `H("op",TenantId,RunId)`。H 将每个参数写成 u32 大端字节长度跟原字节，依次串接后求 SHA-256 的 64 位小写十六进制，字符串用严格 UTF-8，数字用无前导零十进制 ASCII。应用在同一 IAtomicStore 提交中用 expectedVersion=0 写 `billing.run / RunId` 和 `billing.op / Operation`，两者互指。冻结完整 CreditWallet、Operation、租户、原授权主体与业务 Hub、Parallel 规范请求原字节、布局摘要、已核验前序及保留权、报价版本、账期、最大额和依据。按规范字节计算 Request 摘要并保留原文。双向一一绑定，业务入口来源可不同，但主体、业务 Hub、钱包或其他冻结内容变化即冲突。同值重投只能查询原流程。只有该分区获准用受信运行身份提交对应的 ParallelRequest，外部入口不得绕过。
2. **按缺失部分报价。** 发起前核验冻结来源树与已发布前序，依据相同布局、完整范围和逐层摘要证明计算可复用的原始逻辑叶。按源阶段分别计数，同一叶被物理拆开仍计一份。空快照、确认全复用直接记 Free，走控制准入和运行登记，账本调用为零，不构造 Maximum=0。部分复用只报未命中项，非零报价按批准上限 ReserveCredit。无可核验前序不得擅改为全额付费。暂不能确定命中数时仅允许采用用户已明确接受的上限，最终按封口事实取实扣，超上限暂停并核对。若启动后才证实全复用，同一 Started 以 SettleCredit(原键,0,证明) 归还全额。
3. **控制尝试只负责启动一次运行。** 正额先确认预扣。无论是否 Free，应用均以单独持久化的控制 Demand 调 ICapacity.RequestAsync，Key=`H("control",Operation,控制尝试序号)`，序号从 1 起，不与分片 AttemptId 混用。固定受信分区、地区、一个槽、子请求上限和原截止。先写 Granted 的 Permit 和 GateStarting 阶段，只有本次 ICapacity.StartAsync 赢得 Running 且 Error=null 才可继续。正额且仍 Held 时先按下文条件写入 CreditStarting，取得唯一首次发送权后才允许原主体调用 StartCredit。确认首次 Started 后凭当前控制票的 Key、Fence、期限及控制行旧版本排他登记 Dispatch，再调 IParallelRuns.StartAsync。Free 从 GateStarting 直接登记 Dispatch。禁止持有跨组件事务或在持票期间轮询等待。控制调用确认停止、迟到旧发送已隔离即归还该票，不等作业完成。控制票核销获证后才开放分片，应用的 IParallelCatalog 在此之前不授权 dispatch。IParallelPolicy 仅为各物理尝试单独领票、启动和核销，不访问账本。不存在首个分片时仍有控制入口，分片重试不得重复商业启动。
4. **区分已取得治理许可和已取得商业启动权。** 先强读原控制行及原动作回执，ICapacity.CheckAsync 只接受原池、原代、原 Demand。Running/replay、Blocked 均不赋予派发权，禁止在旧票上补启动。未启动的申请按治理协议撤排。已启动的控制尝试必须先封闭旧入口，包括延迟回调，确认已接收的调用均已停止，才用原 Permit 归还。归还失联按 [治理核销证据](governance.md) 处理。核销事实和钱包事实分别取证，不能以过期、查空或容量已退证明未收费。下文给出两类接管路径。
5. **只核销成功封口。** 强读同一运行的 ParallelView，要求 State=Published、Result 非空、Completed=Total、0≤Reused≤Total，核实冻结请求、最末 Revision、结果根和对应复用证明。按 `Total−Reused` 个未复用原叶及原报价计算，不能按 Job、归并、重试或 CPU 次数计价。持久登记原证明与结算命令后才按原键 SettleCredit，丢回复核对原回执，禁止重做运行。失败或取消经排空并确认没有交付且不能再发布，才可 ReleaseCredit。未决、暂停、凭据矛盾均保持冻结。Free 无终局账本命令，若实际存在未报价的工作则隔离核对，不追加收费。

#### E25 两次条件更新与接管证据

`billing.run` 是唯一可推进的业务记录。所有授予发送权的提交按控制行预期版本 Put，并用 RequireWindow 限于本票原截止前。阶段数据固定控制序号、Demand、Permit、冻结请求引用、待发动作与已验凭据。每次动作按 `billing.<动作>` 和 `H(动作,Operation,控制序号,旧版本)` 独立查重，保存稳定请求原文。截止、Fence 和下次核对时间是执行前提，不进稳定请求。只有本次确认 Committed 的写者能执行所登记的那一次调用。Duplicate、冲突、未知、外层未确认只核对。对同一版本并发的不同动作由版本条件裁决。

| 原状态和强读证据 | 恢复操作 |
|---|---|
| 治理 StartAsync 回执丢失，仍是 GateStarting | 以 GateStarting 的版本 CAS 转 Closing，与旧执行者转 CreditStarting 或 Free 转 Dispatch 竞同一行。前者成功即阻止迟到响应再取得权利。若输，强读新阶段，不能宣称未发。封闭旧票、确停并核销后，核对原保留仍为 Held、未获商业发送权且无启动意图。只有确认所有旧调用均未发送 StartCredit、无在途及无延迟派发可能，才在一次提交中插入不可改的 `billing.unsent / 旧控制Key`（初版 1，含操作、序号、旧票、封口、停机、核销和未发证明）并将原控制行转 RetiredHeld。Free 仅核实未派发，无钱包访问 |
| RetiredHeld 且业务授权仍在 | 两个恢复者以同一旧版本 CAS 登记下一序号、全新控制 Key 与 Demand，只有胜者申请。重新获票并记录 GateStarting。只有新票首次 Running/null、复核原 Reserved 内容和 Held，且在同一提交 RequireVersion 校验上一代 unsent 证据、按控制行版本转 CreditStarting 成功，才取得**首次** StartCredit 发送权。不得重新预扣。核对必须覆盖整个前代链，不能以一次 Held 查询替代未发证明 |
| CreditStarting 已经登记 | 该次 StartCredit 可能已在途。禁止仅据 Held 换票发送。必须首先隔离旧执行者并核实全部发送证据。只有独立证明确未发送、旧票已封闭确停且核销、原单仍 Held、无派发意图时，才可按上行相同证明协议退到 RetiredHeld。已证实拒绝且无履约可能时按原键有证释放。未知保留复核 |
| 已证实同一笔 Started、没有 Dispatch | 原控制尝试已封闭、确停且核销后，可按旧版本登记新控制尝试。获准后沿用已核实的首次 Started，直接竞争 Dispatch，不再调用 StartCredit。已终局的保留不得派发 |
| 已有 Dispatch | 按 [Parallel](parallel.md) 的查证整场启动契约，在原控制分区对 `parallel.start`、同一 RunId 与原规范字节做 IAtomicStore.LookupAsync。Duplicate 须核对 OperationId 并由 IParallelRuns.GetAsync 验当前视图，已受理只续同一 RunId。null 不能自行证明未执行。明确未受理、在途已排除且旧执行者已隔离并核销时，才可取得新控制票并按旧版本恢复同一条派发意图。禁止新建运行键、预扣或再次商业启动。未能证明则保持未决 |

#### E25 没有作业或重投时的发现

首次双向登记时 `billing.run` 的 DueUnixMs=当前可信 UTC 毫秒。每个非终态包括申请、GateStarting、Closing、RetiredHeld、CreditStarting、Dispatch、受理、票据核销、运行中、待核、结算和交付确认，都在**同一笔**阶段提交中写下一次核对时间，默认 `checked(now+1000)`，治理明确要求更长等待时取更迟者。不得越过可表示范围，不能调度时拒绝提交并保留原到期记录。仅当费用或 Free 决定、业务结局、交付或无效果证据、所有占用与未决都已核清，才以终局 CAS 将该行 due 清空。静态反向索引和不可改证明无需到期时间。不得在提交后另发消息填补空 due。

应用按受信租户与控制分区清单，在宿主冷启和独立周期触发时扫描，不能依赖作业、业务重投或尚未设置的 alarm。每轮固定 through=本轮可信时间，第一页 DueAsync，后续 DueAfterAsync，按 (DueUnixMs,Id) 升序每页至多 32 条。逐项强读当前版本、授权与阶段后按上述条件更新。并发输家不派发。缺证时保留待核与下一到期时间。页处理后持久保存本轮 through 和末项原游标，空页或不足一页结束并清游标，下轮必从头补扫。中断重复页无害，游标只用于发现。超出单次预算则下次从上次已处理项续扫。每个租户独立推进。查询失败不当作空页。周期扫描须有独立部署的可靠触发器，启动前验证其能覆盖全部受信分区。

### 持久格式与错误

记录版本为 1。所有整数用大端，long 用 8 字节有符号二补码，enum、bool 各 1 字节，bool 只收 0 或 1。字符串为 u16 字节长度加严格 UTF-8。可空字段前置 0 表示 null，1 才跟值。其余记录递归按声明顺序编码，不带属性名，CreditCommand 在字段前写 1..9 的单字节类型号，顺序与声明一致。拒绝未知类型、版本、未配对代理项、非规范布尔、截断、超限和尾随字节。示例 StartCredit("a") 为 `04000161`。严禁将大整数经 JS Number 往返。

钱包分区内固定键 `clock` 存时间，`head` 存 CreditWallet、Version、Sequence、总 Debt、最大期末、可空 Access，`p/{Period}` 存 CreditPeriod，`g/{Source}` 存最近 PostCredit，`o/{Operation}` 存 CreditHold，`j/{Version}` 存 CreditEntry，版本号用无前导零十进制。上列 r、s、t、c 回执存 Subject、命令和首次 CreditResult。退款证据键 `f/{Proof}` 存原 Change。各值首字节 1，单值 ≤8192 字节，按键直接寻址。登记时确认下一流水键未占用，版本和余额均不得回绕。受信新分区在首次登记前按空头处理，曾有账本却缺头、缺被引用记录、解码或复算不符均隔离。禁止 TTL 淘汰、仅保摘要去重或按月份另建钱包。上线前由应用独立登记钱包和初始化状态，核对持久版本水位，恢复旧副本不得直接开放。达到部署存储预警线先停新预扣，保留结算及核对空间，迁移时冻结写入、排空未决、逐键双向核对后仅开一个新写者。无已验证容量时不可开售。

空引用抛 ArgumentNullException。预检取消与截止沿用 [Core](core.md)。非法格式、金额或未知类型用 KxException 的 `credits.invalid`，身份和策略失败 `credits.denied`，溢出 `credits.overflow`，损坏 `credits.corrupt`，缺能力 `credits.unsupported`，已知未提交的存储瞬态失败 `credits.unavailable`。仅最后一项 Retryable=true，仍须原键和剩余预算。已派发但无法确认提交含超时、丢响应或坏响应报 `credits.unknown`。先强读及核实在途命令，必要时只以同一主体、原键原字节经查重入口恢复。禁止推断成功、另扣或静默放行。错误消息固定，不含密钥、原始请求、Proof 或余额隐私。

### Cloudflare 桥

`Kx.Credits.Cloudflare` 是 bridge，直接引用 `Kx.Core`、`Kx.Credits`、`Kx.Cloudflare.Runtime`，命名空间同包名。应用显式装配 [CF18](cloudflare.md)，Worker 私有入口持有请求级端口。只安装主包的消费者不会引入 Runtime。

```csharp
public sealed class CloudflareCreditStore : ICreditStore
{
    public CloudflareCreditStore(ICfObjectRoute route);
    public Task<CreditResult> ApplyAsync(CreditWallet wallet, CreditCommand command,
        KxContext context);
    public static byte[] Handle(ICfAtomicObject target, CreditWallet expected,
        ICreditPolicy policy, ReadOnlyMemory<byte> request, KxContext verified);
}
```

1. 组合根只给受信 Worker 私有绑定 `CREDITS`，实际 DO 名为 `cr1/{Realm}/{Tenant}/{Wallet}`，不含 Hub、操作、部署版本、订阅期。名称最长 198 个 ASCII 字节。InvokeAsync 一次，第三参 context.Cancellation。请求为 ASCII `KXCR`、字节 1、CreditWallet、SubjectId、TraceId、可空 DeadlineUnixMs、命令。私有 DO 宿主核对实际对象归属和部署登记，按受信调用身份重建授权上下文，截止只能收紧，禁止透传公网请求或身份头。Handle 比对 expected、身份与期限。路由须有 do.route 和同槽 body.read，事务须有 do.atomic。无授权入口时禁用。
2. 在一次 ICfAtomicObject.Transact 的同步委托内将 ICfAtomicTransaction 的 NowUnixMs、Get、Put 映射为 ICreditTransaction，调用 Process，所有异常逃出委托以触发回滚。禁止 await、网络、重入或读后分两次事务写。每条命令预算 32 次 Get/Put、累计 256 KiB，返回前检查编码。底层依赖 SQLite DO 的 [transactionSync](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/#transactionsync)。只有通过宿主输出门取得有效回复后，调用方才确认提交。对象间由平台伸缩，同一热点钱包保持单写。
3. 响应为 ASCII `KXCA`、字节 1、原钱包、原命令、单字节结果标志。0 接 CreditResult，1..6 分别对应 invalid、denied、overflow、corrupt、unsupported、unavailable 且无后缀。拒绝性异常仅在派发前或已证实回滚后编码。请求与响应各 ≤16384 字节，先限长再分配。路由已派发后身份、命令或响应无法核验均视作 unknown。CfPortException 的 SubmittedUnknown 原样进入未知流程，NotSubmitted 按权限、格式、能力或已证实回滚原因分类。SharpFlare.Sdk 0.2.1 与 NetWasm 0.17.1 未通过 CF18 真实资格前不启用该桥。禁用 Workers KV、读副本或普通异步读写代替事务。

## SaaS 私有适配的验收边界

以下仅给独立应用组合做兼容性验证，外售 Billing Hub 不需要 Paddle。月付 20 USD、100 万 Credits 和 L1..L4 每次 1、10、100、1000 Credits 仅用于模拟，不构成报价、利润承诺或默认规则。一个模拟月额为 1_000_000_000_000 µC。只有显式开通的预付业务使用此路径。商户配置、Webhook、付款与退款审批、原文存档及对账作业留在私有应用。Kx 仅接收归一后的命令。

1. **接收与核对。** Paddle Billing [请求版本与通知目的地](https://developer.paddle.com/api-reference/about/versioning/) 分别固定 v1。按环境、商户和目的地选验签配置，使用 [原始请求字节与 Paddle-Signature](https://developer.paddle.com/webhooks/about/signature-verification/) 和官方验证器或经核验的标准库，验证签名和双向 5 秒窗口后才解析，不能拿 occurred_at 验新鲜度。按 `(环境,商户,event_id)` 持久去重，notification_id 只留投递证据。按 [至少一次通知规则](https://developer.paddle.com/webhooks/about/how-webhooks-work/) 在 5 秒内落收件记录与待处理标记后返回 200，未落盘不确认。重投比较事件实体和业务负载，排除通知信封差异。冲突隔离。每个实体单独比 occurred_at，保留原精度，同刻异值、迟到逆转、缺前因或未知动作强查权威实体和完整关联调整，不能跨实体按一个时间水位丢弃退款。
2. **发放与更新。** 应用预先将商户、客户、订阅与交易项唯一绑定到受信钱包，拒绝按回调自报租户选址。一个订阅周期只接受一个已核准基础交易项。以 [transaction.completed](https://developer.paddle.com/webhooks/transactions/transaction-completed/) 核实交易、订阅、币种、已付金额、价格和适用区间，完成同交易所有调整核对后，按不可重绑的交易行登记 Source，不能凭 paid、订阅通知或 checkout 页面发放。续订按供应方给出的实际账期创建新期，不用固定 30 天或 Cron 补发。早到的新期等生效再记账。已有调整先于交易到达时先搁置，在首次 Post 一并计入，禁止短暂开放全额。按 [订阅状态](https://developer.paddle.com/build/subscriptions/provision-access-webhooks/) 刷新权限。此预付样例仅 active 且有已完成交易才开放新消费，trialing、past_due、paused、canceled 不新增预付权限。已排期取消或暂停将有效期截到生效点，撤销排期经强查再延长。
3. **变更与退款。** 同周期[升级](https://developer.paddle.com/build/subscriptions/replace-products-prices-upgrade-downgrade/)仅在预览、实际交易和生效期吻合且差额支付完成时，以单独来源补 `floor((新期额−旧期额)×剩余毫秒/全期毫秒)`，零差额不发。变更时刻与两份期额绑定到唯一升级单，失败不补发。降级下期生效，跨频率、待排期或无法分摊的组合停下核对。同步消费 [adjustment.created](https://developer.paddle.com/webhooks/adjustments/adjustment-created/) 和 [adjustment.updated](https://developer.paddle.com/webhooks/adjustments/adjustment-updated/)。既处理创建时即 approved，也处理 pending_approval 后变为 approved 或 rejected。待审先冻结新消费，不先撤款。拒绝后核对再解冻。已批退款和 chargeback 按交易行净撤回额重算，chargeback_reverse 仅冲原拒付，chargeback_warning 与 chargeback_warning_reverse 只改变风险冻结状态。credit、credit_reverse 及无法归属项隔离核账，禁止把供应方货币 credit 当钱包额度。设原合格行金额 m>0，已去重的净撤款为 n 且 0≤n≤m，币种及最小货币单位同口径，累计 Revoked=`floor(Issued×n/m)`，满额恰好全部撤回。超界、费税无法拆分或多重索赔不猜测。
4. **重建。** 应用按钱包串行构造供给修订，在独立持久事务分配 Sequence，保存来源快照、已验凭据、完整命令、Change 和待投项后才投递。相同供给事实不分配第二个业务键。首次未建期时若事件缺前因，保留在私有收件库，核清后再分配序号，不能把不可执行的命令放在供给流首位。未知确认先查流水与原回执，收妥后才推进下一项。重复通知、手动重放与定时补漏共用同一登记。每次恢复及每日对账逐页核对交易行、订阅、调整、授权和命令，从钱包版本 1 重放至固定高水位，逐期复算并逐操作核对终局与退款。发现缺页、序号断层、不可解释差额、账本恢复倒退则停新消费，保留原证据，以新修订纠偏，绝不覆写历史。私有收件库和钱包之间无跨服务原子保证。

## 可复查的行为依据

OpenMeter v1.0.0-beta.242 的 [有效区间](https://github.com/openmeterio/openmeter/blob/5e02edf78952d30c9c9870c70d7be5c52c5d6ecf/openmeter/credit/grant/grant.go#L79-L113) 和 [重置及超支结转](https://github.com/openmeterio/openmeter/blob/5e02edf78952d30c9c9870c70d7be5c52c5d6ecf/openmeter/credit/engine/reset.go#L24-L56) 提供期末边界与欠额测试的依据。这里选择预付上限、独立期行和撤款后的全钱包阻断。Paddle 官方 Node SDK v3.13.0 的 [验证顺序](https://github.com/PaddleHQ/paddle-node-sdk/blob/fbf59d0a524415da895260edb144c44b14b5197c/src/notifications/helpers/webhooks.ts#L65-L75) 与 [通知解析测试](https://github.com/PaddleHQ/paddle-node-sdk/blob/fbf59d0a524415da895260edb144c44b14b5197c/src/__tests__/notifications/notifications-parser.test.ts#L193-L216) 只用于校验私有适配行为。两者不进入项目依赖。
