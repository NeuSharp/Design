# Kx.Governance · 两个租户共享一组执行槽

**GV01 · F41 · E24。** 租户 A 已经占满两个槽，A3、A4、B1 正在等待。一次归还即使送达两次，也只让 B1 取得下一张许可。A 的另一项执行失联，冷启动后仍须占位，直到有证据说明它停止。业务作者只处理申请、开始和结束。Cloudflare 决定 Worker 的实例数及扩缩容，治理限制所有实例合计可以派发的工作。

普通调用只需 [Resilience](resilience.md)。需要跨入口共享硬额度时安装本包。一个受信调度域指定一个池和一个串行权威，所有共享资源都在这个权威内决定。一个独立应用可用自己的事务存储。使用 [Cloudflare](cloudflare.md) 时仅选用下列桥。计数单位为**授予次数和占用量**，信用冻结、金额扣减及未决业务效果另有所有者。

## 公开契约

`Kx.Governance` 直接引用 `Kx.Core`。命名空间同包，省略类成员实现、BCL 与 Core 的 using。所有集合在入口按值复制，数组不得跨次共享可写缓冲。两个包各声明一次 `Kx.Generation=1`。

```csharp
public sealed record TenantLimit(string Tenant, int Slots, int Grants, int QueueSize,
    int Records, string PreferredRegion, string? FallbackRegion = null);
public sealed record CapacityPlan(string Pool, long Generation, int HardSlots, int InitialSlots,
    int MaxSubrequests, int GrantsPerWindow, int WindowMs, IReadOnlyList<TenantLimit> Tenants);
public sealed record Demand(string Key, string Partition, string Region, int Slots,
    int Subrequests, long UntilUnixMs);
public sealed record Permit(string Key, long Fence, long UntilUnixMs);
public enum GateState { Waiting, Granted, Running, Retired, Blocked, Denied }
public enum Pressure { Neutral, Healthy, Overload }
public sealed record Decision(GateState State, Permit? Permit, int RetryAfterMs, KxError? Error);
public interface ICapacity {
    Task<Decision> RequestAsync(Demand demand, KxContext context);
    Task<Decision> CheckAsync(Demand demand, KxContext context);
    Task<Decision> StartAsync(Permit permit, KxContext context);
    Task<Decision> CancelAsync(Demand demand, KxContext context);
    Task<Decision> FinishAsync(Permit permit, KxContext context);
    Task<Decision> FinishAsync(Permit permit, Pressure pressure, KxContext context);
}
public sealed record CapacityChange(byte[] Page, Decision Result);
public interface ICapacityStore {
    Task<Decision> TransactAsync(Func<long, byte[], CapacityChange> apply, KxContext context);
}
public sealed class CapacityGate : ICapacity {
    public CapacityGate(CapacityPlan plan, ICapacityStore store, IClock clock);
    public static byte[] Initialize(CapacityPlan plan, long nowUnixMs);
    public static byte[] Replace(CapacityPlan previous, CapacityPlan next,
        byte[] page, long nowUnixMs);
    public static string ChooseRegion(TenantLimit limit, IReadOnlyList<string> available);
    public Task<Decision> RequestAsync(Demand demand, KxContext context);
    public Task<Decision> CheckAsync(Demand demand, KxContext context);
    public Task<Decision> StartAsync(Permit permit, KxContext context);
    public Task<Decision> CancelAsync(Demand demand, KxContext context);
    public Task<Decision> FinishAsync(Permit permit, KxContext context);
    public Task<Decision> FinishAsync(Permit permit, Pressure pressure, KxContext context);
}
public sealed class EventBudget {
    public EventBudget(int subrequests, int connections);
    public bool TrySpend();
    public IDisposable? TryOpen();
}
```

`Kx.Governance.Cloudflare` 直接引用 `Kx.Core`、`Kx.Governance`、`Kx.Cloudflare.Runtime`，同名命名空间。每个事件借用自己的端口。CloudflareCapacity 实现上述同名同参数方法，无管理 RPC。

```csharp
public sealed class CloudflareCapacity : ICapacity {
    public CloudflareCapacity(CapacityPlan plan, ICfObjectRoute route, IClock clock);
    public Task<Decision> RequestAsync(Demand demand, KxContext context);
    public Task<Decision> CheckAsync(Demand demand, KxContext context);
    public Task<Decision> StartAsync(Permit permit, KxContext context);
    public Task<Decision> CancelAsync(Demand demand, KxContext context);
    public Task<Decision> FinishAsync(Permit permit, KxContext context);
    public Task<Decision> FinishAsync(Permit permit, Pressure pressure, KxContext context);
}
public sealed class CapacityObject {
    public CapacityObject(CapacityPlan plan, ICfAtomicObject storage, IClock clock);
    public Task<byte[]> HandleAsync(ReadOnlyMemory<byte> command, KxContext verified);
}
```

### 使用一个已核验的调度身份

下面的应用方法只处理能在返回前证实已停止的本地计算。输入由调度记录恢复，cleanup 由宿主提供独立、仍获授权且有界的同主体同租户核对上下文。先持久记录 Demand 和许可，获启动确认才交付工作。示例先保存票据，已执行的本地工作即使抛错也须核销。远端移交见下文的停机条件。

```csharp
static async Task<Decision> ExecuteAsync(ICapacity pool, Demand request,
    Func<Permit, Task> remember, Action<Permit> compute, IClock clock,
    KxContext verified, KxContext cleanup)
{
    var d = await pool.RequestAsync(request, verified);
    if (d is not { State: GateState.Granted, Permit: { } ticket }) return d;
    await remember(ticket);
    var started = await pool.StartAsync(ticket, verified);
    if (started is not { State: GateState.Running, Error: null }) return started;
    async Task<Decision> CloseAsync() {
        var close = await pool.FinishAsync(ticket, cleanup);
        if (close.State != GateState.Retired)
            throw new KxException(close.Error!);
        return close;
    }
    try {
        verified.Child(default, ticket.UntilUnixMs).ThrowIfStopped(clock);
        compute(ticket);
    }
    catch (Exception primary) {
        try { await CloseAsync(); }
        catch (Exception secondary) { throw new AggregateException(primary, secondary); }
        throw;
    }
    return await CloseAsync();
}
```

真实入口单列清理失败，主错优先。记票失败或取消时，在尚未开始且已确认没有其他执行者的条件下用原 Demand 调 Cancel。Start 失联时只用原 Demand 调 CheckAsync 强查，绝不据 Running 补启动。所有工作路径在派发前再检查截止和现行权限，过期即零派发。

### 授权与边界值

1. Pool、Partition、Region 及地区配置均为 1..32 个 ASCII 字母、数字、`_.-`，Key 为 64 个小写十六进制字符。先以 Core 的 ThrowIfStopped 及应用授权校验事件，再取 SubjectId、TenantId，均须存在、符合 Core 标识规则且严格 UTF-8 各不超过 96 字节。按 Ordinal 比较，不回退到匿名、客户端 IP 或头部。唯一键为池、租户、Key，首次登记绑定主体和完整 Demand，不同主体不可读，不同需求冲突。Key 对应一个物理尝试，受信调度记录永久禁止同 Key 延长寿命或换载荷。许可是对本池尝试记录的引用，不是持有人凭证。许可只能交回原先绑定的 ICapacity。应用核对原任务、池、调度身份与授权操作，禁止跨池传票。外部调用者无权指定尝试号、租户、分区、截止或资源估算。
2. Generation 为正 long。HardSlots 1..1024，InitialSlots 和各租户 Slots 为 1..HardSlots。MaxSubrequests 1..1000000。WindowMs 100..60000，GrantsPerWindow 1..1000000，各租户 Grants 1..GrantsPerWindow。租户 1..32 个，名称唯一，按 Ordinal 升序。Records 为各自保留的状态行数 1..128，合计最多 128，QueueSize 为 1..Records。冷租户的等待位和记录位不能被借用。每项 Slots 和 Subrequests 分别为正且不超过该租户槽限及池的子请求限。分区独占范围是整个池，平行无冲突的工作使用不同的已登记分区。首次申请的 UntilUnixMs 是权威时间之后至多 60000ms 的排他截止，受已核验的原尝试租约约束。Check 和 Finish 可在原截止后使用原值，核对事件仍须持有未到期的独立上下文。短事件的父截止只收紧本次 I/O，禁止用新事件重算 Demand。
3. ChooseRegion 在已通过区域限制、能力、健康和部署授权的可用集里先找 PreferredRegion，缺失时仅使用登记的不同 FallbackRegion。无合格项报 governance.region。权威检查 Demand.Region 属于此租户的配置，应用复核当前可用性。已经选定的尝试不随重试换区。eu、us 等应用标签由授权表映射到下游目标，不能直接当作 CF19 的 locationHint。区域改变工作目标，不改变池名、命名空间、计数键或租约。遵循 [DO 地区约束](https://developers.cloudflare.com/durable-objects/reference/data-location/)，放置提示不能证明数据驻留。若合规边界不允许共享权威，部署前静态分池并分割额度，配额总和不超过原预算，禁止每区复制全额。
4. 空引用抛 ArgumentNullException，无效配置、非法 Pressure 和构造参数抛 ArgumentException。其他调用错误用 KxException，前缀 `governance.`，消息为静态码。拒绝身份 identity、参数 invalid、地区 region、键冲突 conflict、票据不符 stale，均不可重试，业务调用零次。禁止把许可或任意异常直接序列化到公网。

### 单次原子推进

ICapacityStore 在同一个串行事务中读取完整页和可信 Unix 毫秒，调用同步 apply 恰一次，原子替换页，确定提交后返回 Result。不得持锁调用业务、跨 await 或在冲突时重入委托。读取的是脱离存储的副本，没有数据时停服。负时间、倒退、超出 `long.MaxValue-120000` 报 clock，冻结一切新动作，直到权威时间追平。所有加法及计数使用 checked 的 long 中间值。序号用尽报 exhausted，禁止回绕。事务异常整页回滚。截止与取消在委托入口复查，已提交后不能声称未执行。

1. 从上次记录的时间推进到 now。窗号 `now / WindowMs` 取整，变化时只清各租户本窗授予数，池计数是其和。所有窗口为 UTC 对齐的半开区间。允许相邻窗口边界短时双峰。等待、重放和拒绝不计次。授予一次即消耗一次，取消、失败、归还、冷启动均不恢复本窗次数。每次成功提交都保存 LastNow=now。先淘汰已过原截止的 Retired。到期的 Waiting、Granted 直接移除，旧尝试以后因原截止拒绝。到期的 Running 变 Blocked，继续占用全部维度，直到确证停止。没有自动续期或跨进程定时器。
2. Check 只执行第 1 步和下文的核对，不入队、不授票、不取号、不采样。其他操作先处理已存在的目标。Request 返回同键当前态，新项若超出 Records 或 QueueSize 则 Denied，不占任何资源。否则追加 Waiting 并分配递增入队号。Cancel 只将 Waiting、Granted 转为 Retired。取消先于登记到达时，有记录位则分配递增入队号并写同需求的 Retired 墓碑，满则返回 Denied，不允许宣称已撤销。Start 要求同主体、原截止、同 Key 和 Fence，原子地将唯一的 Granted 转为 Running。已过期且无记录的 Request 和 Cancel 报 expired，票据缺失或数值不同报 stale。Finish 只处理匹配的 Running、Blocked，或已归还的相同票据。截止前重放归还得到 Retired，不再改计数或采样。到期的 Blocked 结束后在当次调用返回 Retired，之后再推进可清除该行。清除后旧票报 stale，不能据此推断业务是否执行，丢失回执须按目标的终止证据核对。对尚未启动项调用 Finish 报 stale。
3. 在同一事务内处理调度。按上次获准租户的下一位开始循环，初次从第一位开始，每租户只看入队号最小的 Waiting。若其本窗次数、该租户现有占用加本项后的槽数、分区独占、单项目标上限不允许，跳过该租户。找到候选后检查池的本窗次数、动态目标和总子请求占用。如果整个池剩余不足，停止本轮，保留下次游标让该候选等满所需空间，避免多槽项被连续小项越过。可用则以新递增 Fence 授予至原截止，游标移到该租户，同时记一次计数，再循环直到一整圈无候选或全池见底。单命令最多发 128 张。新入队者无插队权。授予的前提是所有维度同时可得，绝不部分预拿。若首个候选因暂时短缺而停轮，游标不变，下一次从同一位置重新检查。跨池组合拒绝，不准持票等待下一张。分区冲突与降载期间不保证等待时间，按原截止退出。
4. 占用等于 Granted、Running、Blocked 的 Slots 和 Subrequests 分别求和。目标从 InitialSlots 起，永不超过 HardSlots。Finish 两参等于 Neutral。仅一次真实归还可提供压力样本，来源限受信宿主。收到明确超限 Overload 时 `target=max(1,target/2)` 向下取整并清连续成功值。Healthy 在归还前槽占用达到目标且仍有排队时累计，连续四次后 `target=min(HardSlots,target+1)` 并清零。其他 Healthy 和 Neutral 清连续值。降载只暂停新授予，旧许可保留至结束或到期。目标低于全部候选需求而无可用样本时，等待项会到期，业务须在下一次独立尝试拆小工作或排空后调换策略。禁止靠虚构成功回升。
5. 决策取推进后的状态。获准时返回 Permit，Running 和 Blocked 也带原票便于核对。仅本次 Start 赢得转换返回 Running、Error=null。已开始项的任何其他查询、重复 Start、Cancel 返回 Running/replay。Blocked 对应 blocked。Retired 的重复 Request 或 Start 为 retired，成功归还、撤销及其重放为 Retired/null。Waiting 与 Denied 均无票。Waiting 按租户或池窗耗尽优先返回 rate，RetryAfterMs 为到下一窗的距离，其他情况为 waiting/100。Denied 在记录满、队列满时分别为 records/100、queue/100。仅此四种状态错误 Retryable=true，其他 RetryAfterMs=0。Retryable 只表示背压可能解除。保留排队的 Waiting 可在下一事件用原 Demand 调 Request 推进，加入 0..50ms 非负抖动且不越过原截止。明确 Denied 的物理尝试终止，获准重试须另登记新尝试。在线请求用 429 表达受限，排队工作由持久调度器记录下次时间，不在 Worker 睡眠。拒绝后不能降级为直接执行。

### 两槽如何从限流中恢复

GV01 的基线先让 A1、A2 运行，A3、A4、B1 按序等待。失联的 A2 到期后仍在目标运行。Check(A2) 只把它改为 Blocked。在 A1 停止前，让 B1 的同一份申请再次到达，若收到 Granted 就立刻调用 Start 并记录目标是否开始。正常结果仍为 Waiting。若实现错误地在过期时退槽，B1 会因为这次 Request 取得新票，目标端实测 A1、A2、B1 同时运行。仅检查 A2 的状态或先归还 A1 都不足以复现这项超额。

E24 第一轮由应用保留排队位置。A1 确停，重复 Neutral 归还只授 B1 一次。B1 明确遭下游拒绝，确认停止并报告 Overload，目标从 2 降到 1。B2 是 B1 的唯一后继尝试，按持久延期到时入队，保留原商业操作键并使用新治理 Key。A2 核清后以 Neutral 归还，A3 获准，随后补 A5 和另一个独立请求 B3。此时两租户的等待队列分别为 A4、A5 和 B2、B3。

| 已实际启动并完成的项 | 归还前等待总数 | 本次 Healthy 后的连续值和目标 | 下一张票 |
|---|---|---|---|
| A3 | 4 | 1，目标 1 | B2 |
| B2 | 3 | 2，目标 1 | A4 |
| A4 | 2 | 3，目标 1 | B3 |
| B3 | 1 | 0，目标 2 | A5 |

四次归还前均占满一槽。中途跨窗只重置授予次数。A5 最后启动并以 Neutral 归还。恢复的目标是 2，剩余需求只有一项，不能把此时的实际占用 1 误读为恢复失败。若缺 B3，第四个完工者改为 A5，归还前等待为零，目标保持 1。第二轮独立运行 [Parallel](parallel.md) 的逐尝试策略，已撤排的尝试不保留上述位置。

### 满表、失联和跨截止核对

应用在首次调用前持久绑定原池、策略代、租户、主体、完整 Demand 及物理尝试号。先登记发送意图，再允许对应一次调用，逐次保存已知结果。关闭尝试时先用原版本 CAS 禁止新的申请和派发，核对尚未获得结论的发送。崩溃后保留同一记录，迟到者不能再从旧阶段取得启动权。未核清不得换策略代或迁池。

`CheckAsync` 只对原池原代核准的原 Demand 开放。按池、租户、Key 定位，核验主体和所有字段，任何不符均拒绝。命中时按 Request 重放返回当前态，永远不产生 Running/null。保留的 Retired 不再占位。未命中时无 Permit、RetryAfterMs=0、Retryable=false，强制区分两种结果。

- now < UntilUnixMs 时给 Denied/governance.missing。此刻没有登记，不能排除在途申请稍后抵达。
- now ≥ UntilUnixMs 时给 Retired/governance.absent。必须在原权威持久提交 LastNow 并完成输出确认。此后迟到申请以原截止被拒，回拨报 clock。这个结果仅证明该尝试已不占用容量，不能证明是否执行、是否扣款或此前哪条命令成功。原页丢失、策略更换、无资格或读取失败都不能制造 absent。

| 已知证据 | 应用的收尾动作 |
|---|---|
| Request 明确 Denied/records 或 Denied/queue，已确认本号从未登记、没有其他在途或不明申请 | 本次没有落行。持久记 Aborted 和拒绝回执，RecordAsync 只核对本地终局并按同号去重，无需 Cancel。重启见该终局不再 Request。即使此刻有空位也不能让旧尝试复活 |
| 已知 Waiting 或尚未启动的 Granted，或存在可能已登记的在途申请 | 禁止再次申请。未到原截止以原 Demand 撤排，Retired/null 表示已写撤销墓碑或同键已终止。满表 Cancel 返回 Denied/records，不能据此销号。保留待核，按延迟原键复查并在截止前重试撤排。跨截止改用 Check。仅在已封闭本号启动、无目标受理可能且取得原池终止或 absent 证据后按 Aborted 完成 |
| Start 回执不明，或 Check 给 Running、Blocked | 不补启动。核对唯一许可及目标受理，先封闭后续接收再等待停止。未取证期间保留未决。若尚为 Granted，撤排与在途 Start 按同一事务顺序判胜。撤排失败且已开始时走停机核对 |
| Finish 可能已提交 | 首发前持久保存原 Permit、Pressure、目标拒绝迟到派发的封口记录和全部已接收工作停止的证明。重启先按原 Demand 调 Check。Running 或 Blocked 须逐字段匹配原票，再以同票同压力 Finish。Retired/retired 或跨截止 absent 须同时核验原授权、所存原票、封口与停机证据，才可按已无占用关闭核销，不能再减槽或补采样。证据不齐、错票、异常状态保持待核。单独的 stale、expired、missing 或本地时间经过均不算成功 |

### 何时归还与隔离

- 在任务记录中先保存许可和预期执行者。唯一成功的启动者才可派发，目标入口按授权的池、分区、Key、Fence 核实并以持久条件更新拒绝旧票或同票二次开始。停止证明必须排除迟到的旧发送。正常等所有子调用、流与清理结束。崩溃时先在目标持久封闭此票的后续接收，再查已接收者是否全部结束，检查完成记录或明确未接收证据，留存审计后才由同一调度身份 Finish。无法封闭或无法确认就保持 Blocked 并报警，不能把取消通知、超时或 Worker 重建当作停止。费用结果仍未知时由账本继续核对。
- 事件入口为所有并行分支共用同一 EventBudget，参数为部署审定值与[实际平台限额](https://developers.cloudflare.com/workers/platform/limits/)的较小剩余额度，扣除已用量和清理预留，各为 0..1000000。TrySpend 原子消耗一个子请求单位，余额零返回 false，失败、重定向和回执未知均不退已发单位。TryOpen 原子取得一条可用连接，满则 null，实际关闭后 Dispose 幂等退还。要同时使用时先 TryOpen，再 TrySpend，失败立即归还连接，绝不带着一个等待另一个。包括治理路由、存储、队列、每跳重定向和重试的可计费派发前都须检查。控制面归还预留单独预算，不能用来执行任务。CPU、内存、体积、连接和目标子请求上界在任务规划时逐项预检，缺上界就不派发。超限时停止新增分支，取消并排空已有分支，按实际停止证据归还。动态控制不改变平台限额。
- 可选[并行适配](parallel.md)将 ParallelAttempt.AttemptId 作为 Key，Slots=1，Subrequests 取该尝试经核验的上界，UntilUnixMs 取原租约、业务截止和首次登记时间加 60000ms 的最小值。ReserveAsync 将 Request 的 Waiting、Granted、Denied 分别映射同名结果，StartAsync 只有首次成功映为 Started，重放映 Replay，失联映 Unknown。Waiting 的物理尝试记录 Aborted 后撤排，持久调度器稍后开启新尝试。要保留 FIFO 位置须在物理尝试外由应用编排。RecordAsync 依上表区分明确拒绝、待撤排及已停止情形。只有本次核销事实已持久确认才成功返回。Unknown 只记待核，不能据此放还并行槽。

### 一次收费运行与分片的关系

[Credits](credits.md) 由选用预付的应用直接安装。钱包动作统一走 `CreditLedger.ApplyAsync(wallet, command, verified)`。应用将同一钱包的 Operation 与租户、RunId、原业务请求及已批准计价规则持久绑定。各物理尝试使用自己的治理 Key，不把 AttemptId 当成商业 Operation。

1. 采用 Credits 的 E25 双向登记，Operation 为 Parallel 定义的 `H("op",TenantId,RunId)`。正额先用 ReserveCredit 预扣已同意的正上限并确认 Held。首次报价已确认空快照或全复用则登记 Free，账本零调用，禁止构造 Maximum=0。
2. 两条路径都登记独立的控制尝试。Key 为 `H("control",Operation,序号)`，序号从 1 起，按 Parallel 的 H 对数字使用无前导零十进制 ASCII。固定控制分区、地区、一槽需求、请求上界和截止，记录原票。仅首次治理 StartAsync 返回 Running/null 才可推进，Waiting 或拒绝不启动业务。
3. 正额只由该控制尝试发出一次 `new StartCredit(operation)`，要求 Applied、Replay=false、Hold.State=Started。Free 跳过此命令。用当前控制票、期限和控制行旧版本排他登记启动意图，再调 `IParallelRuns.StartAsync(request, verified)` 创建同一 RunId。失联时按 Credits 的恢复流程查 ReadCredit、原启动意图、在途执行者和运行。旧执行者已隔离且没有启动意图，才可用新控制票按旧版本接管已核实的首次 Started。已有意图只核对原登记和同一运行。禁止再发商业启动，禁止凭重放回执派发。控制尝试只覆盖启动交接，确认自身所有调用结束并封口后立即 Finish，禁止持控制槽等待分片或等待信用重试。各服务之间无共享事务。
4. 控制票核销后才放行各物理分片、归并及重试，逐项独立申请和归还治理票，不访问账本。Count(0)=0 时发布空清单，无数据任务或数据票。Free 不生成账本终局。已按批准的正上限预扣并启动后，成功发布且取得履约证明，由应用按整场执行一次 SettleCredit。若此时才证实全部复用，原 Started 用 Actual=0 结算。只有无交付且已排除迟到发布，才可据证 ReleaseCredit。未决保留核对。未选预付的应用全程不访问账本。

### 存储与桥的字节约定

所有数字大端。下文 b 为 u8，n 为非负 i32，l 为非负 i64，s 为 b 字节长度加严格 UTF-8 原文，空串仅表示无 fallback。枚举 b 按声明从 0 排列。数组长度先校验再分配。拒绝非法编码、尾字节、越界、重复、未知版本和非法枚举。

- 页位于固定键 `gv.page`。顺序为 ASCII `KGV1`、Plan、LastNow:l、入队高水位:l、Fence 高水位:l、目标:n、连续成功:b、上次租户:b（零起，255 表示无）、各租户窗计数:n、记录数:b、按入队号升序的记录。Plan 为 Pool:s、Generation:l、声明顺序的五个 n、租户数:b、依次 Tenant:s、四个 n、PreferredRegion:s、FallbackRegion:s。每记录为租户下标:b、主体:s、Demand、入队号:l、Fence:l、状态:b。Demand 为三个 s、两个 n 和一个 l。Permit 为 s、l、l。未授予 Fence=0，票的截止即原截止，Retired 保留曾发出的 Fence。窗号由 LastNow 算出。完整页上限 65536 字节，最大配置按 32 租户和 128 记录仍在上限内。读回先验证规范序、唯一键与 Fence、上下界、同分区互斥和各硬限，再与当前 Plan 逐字节核对。空页、破损、超长报 corrupt，策略不一致报 generation。绝不当作新池。
- 部署器在已确认从未启用的空池中用独占事务写 Initialize 的返回页，时间取事务时钟。初始水位、成功数和计数全零，无游标和记录。Replace 只能在同池、严格递增代、旧策略页匹配、全部停止且记录已清、原窗和新窗均已跨过最后一次授予所在时间后使用。部署先停新申请，处理或取消排队，核清 Blocked 和全部失联申请、归还回执及跨截止核对记录，等待至最后一次推进时间加两种窗长的较大值。Replace 要求 `nowUnixMs >= LastNow + max(oldWindow,newWindow)`，允许丢弃已经到期的非运行记录，禁止丢弃 Running 或 Blocked。换代条件未满足报 generation，在途未清报 busy。保留两个高水位，其他字段按新池初始化。事务内覆盖原键，失败留原页。回退同样用更高代，禁止恢复旧快照或销毁旧池后清零重建。
- 桥要求 do.route、同槽 body.read 和对象端 do.atomic，使用 `GOVERNANCE` 绑定、固定对象名 `gv.<Pool>`。请求为 ASCII `GVC1`、Pool:s、Generation:l、SubjectId:s、TenantId:s、DeadlineUnixMs:l（无值取 long.MaxValue）、操作:b、负载。0 Request、2 Cancel 和 4 Check 带 Demand，1 Start 带 Permit，3 Finish 带 Permit、Pressure:b。总长最多 1024。Worker 只向私有对象路由，应用在 DO 端核实调用来源、目标对象、调度主体、原尝试和操作权限，重新构造 verified，核对两身份并采用更早截止。禁止公开透传字节。HandleAsync 只调用一次主包相应方法。桥内 ICapacityStore 用 CF18 的 Transact，委托取 NowUnixMs、Get 一次、apply、Put 一次，并返回决策字节，禁止在委托中 await。
- 响应为 ASCII `GVR1`、状态:b、是否带票:b（0 或 1）、可选 Permit、RetryAfterMs:n、错误后缀:s（空为成功，按上文恢复静态错误）。已确认无副作用的契约异常按状态 255、无票、0、错误后缀传回并还原 KxException，Core 停止按原契约处理。操作 0..3 响应最多 256 字节。操作 4 的响应在上述字段后追加完整原请求字节，合计最多 1024 字节，调用方逐字节核对以防错池、错键或错截止回执。仅操作 4 允许 missing 和 absent。拒绝状态组合矛盾或票据不匹配。CF18 缺资格、越权、明确未提交分别报 unsupported、denied、unavailable，仅最后一种可原键复查。提交不明、派发后响应损坏或取消未获确证报 unknown，停发并在独立授权上下文强查，禁止换键、退化到本地计数或自动再调用。仅输出状态、原因、池级计数和耗时，不输出原始身份、Key、票据或载荷。

[Cloudflare 限速绑定](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/)可选作早期过滤。各地点独立的近似计数不能授予本池许可。全池硬限依赖同一 [SQLite-backed Durable Object 事务](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)。单权威处理能力不足时先对新流量背压，扩展采用离线切割不相交额度。当前 SDK 没有通过所需事务和路由资格的目标须标记不可用。


## 取舍依据

APISIX 的[按资源生成键](https://github.com/apache/apisix/blob/07446140f87b475330ab86f280b94eaf2aeda020/apisix/plugins/limit-count/init.lua#L362-L388)及[相同路由下的双消费者测试](https://github.com/apache/apisix/blob/07446140f87b475330ab86f280b94eaf2aeda020/t/plugin/limit-count-consumer-isolation.t#L144-L170)用于区分池和业务身份。其[延迟同步队列饱和测试](https://github.com/apache/apisix/blob/07446140f87b475330ab86f280b94eaf2aeda020/t/plugin/limit-count-redis-delayed-sync.t#L211-L241)允许跳过同步。共享硬限不能容忍这项差异。跨 Worker 采用 workerd [同步事务](https://github.com/cloudflare/workerd/blob/bf3ac21df07d7a89ea79b6578fd05258e7dde7f5/src/workerd/api/actor-state.c++#L746-L789)与[抛错回滚测试](https://github.com/cloudflare/workerd/blob/bf3ac21df07d7a89ea79b6578fd05258e7dde7f5/src/workerd/api/tests/sql-test.js#L821-L858)所展示的同对象原子边界。四次健康采样、两阶段准入和隔离到期运行者是本产品的选择。
