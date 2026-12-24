# Kx.Execution · 持久步骤与恢复

Kx.Execution 直接依赖 [Core](core.md)、[Messaging](messaging.md) 的启动消息、[Reliability](reliability.md) 的原子记录与意图、[Resilience](resilience.md) 的单次准入。作业可以只做手工启动、定时 Wait、检查点、补偿和恢复。宿主事件驱动，每次推进受限，确认状态以存储为准。Worker 不依赖调度或批处理实现。`Kx.Execution.Cloudflare` 只引用 Core、Execution、Cloudflare.Runtime，`Kx.Execution.Streaming` 只引用 Core、Execution、Streaming。两者均可移除。

Kx.Execution 各自声明唯一 `[assembly: AssemblyMetadata("Kx.Generation","1")]`。生成时只检查当前路径实际使用的运行库，未选桥不需安装或探测。

## 业务入口 · 手工启动一个持久步骤

```csharp
using Kx.Core;
using Kx.Execution;

[Job("verify", 1)]
public sealed class Verify {
    [Step(1, "check")]
    public Task<StepResult> Check(StepInput input, KxContext context) =>
        Task.FromResult(new StepResult(StepAction.Complete,
            new Checkpoint(1, input.Payload), null, null, null));
}
```

已授权域中使用 `[KxExport("Jobs",typeof(IJobScheduler))]` 与 `await App.Jobs(scope).StartAsync(new JobRequest("v.7","verify",1,[],0,0),scope.Context)`。重投必须保留原 Due=0。无需周期表、分区表、队列订阅或云适配。需要跨事件推进才显式提供 Tick 唤醒。瞬时单步可直接调用 IJobStep。

### 从声明到唯一 JobTable

- `Job(string definition,int version)` 标具体类，`Step(int ordinal,string stepId)` 标公开或 internal 的非泛型实例方法 `Task<StepResult> Run(StepInput input,KxContext context)`，Schema 默认 1，Compensation 可引用反向步骤。生成按定义名和数值版本排序的 Find、Ordinal 顺序的 StepBinding、私有调用适配器。手写注册同样核验。定时声明归 [Scheduler](scheduler.md)，分块声明归 [Batch](batch.md)。持久组合贡献到同一 JobTable，普通作业不解析可选属性或依赖可选符号。
- jobs 只合成一份 Scoped JobRuntime，显式存储、准入与时钟优先。缺强读、时间窗、授权或唤醒能力不启用持久任务。构造器末参可换为 `Func<KxContext,KxScope> openScope`，Root 重载转发 root.OpenScope。每次恢复重新授权开域。相同步号或调度 ID 报 KXEXECUTION001，反向环报 002，非法签名报 003。禁止从配置动态加载类型。语义或布局变化须另发版本并保留旧项。

在有 KxApplication 的应用里，Execution 按 [组合输入](generators.md) 交给 App 的是原始声明、无键默认绑定和内部解析请求。由 Core 在 App 的槽工厂内调用 `Kx.Generated.JobTable.Create(…)`，返回 IJobDefinitions。参数按 Job 声明类、步骤类、定时方法所属类、分块组件及补偿类的具体闭合类型合并去重，按完整元数据名 Ordinal 排序，依次为 `Func<KxScope,T> resolve0` 等。没有显式绑定时为这些类型补 Scoped 槽。仅当存在 Chunk 时，在全部具体类型之后按固定顺序追加 `Func<KxScope,IAtomicStore> store, Func<KxScope,IClock> clock`，各一次，作为内部解析请求。构造 ChunkStep 时以同一步骤域解析组件、store 和 clock，存储归属必须与运行时同租户同持久资源，无需额外 KxExport。每个请求都作为内部入口保留对应槽，传入 `static scope => scope.Get(对应槽)`。JobTable 只在已重新授权的步骤域调用这些委托，禁止直接引用 App 私有槽、捕获 resolver、在建表时解析实例。如此可选示例 Health 的 IJobStore 取自步骤域，不与构建定义表形成构造环。Core 直接调用 JobTable 时声明对 Execution/@assembly 的 Requires，JobTable 只引用运行库与用户类型。无 App 时也可以显式传入相同委托。

模板显式绑定同分区 IAtomicStore、IRelay、IJobAccess、IResiliencePipeline、IIdSource 和 `Func<KxContext,KxScope>`。后者由 [Boot 请求门面](boot.md) 的 Scoped 工厂取得，本事件持有者以 host 和本分区资源创建，重新核验后为每次调用打开独立域并注入对应门面。JobRuntime 用此委托重载，由生成工厂显式构造。IJobScheduler、IJobWorker、IJobStore 均以 Scoped 工厂返回本域的 JobRuntime。持久调度桥提供 IScheduleControl（含 IScheduleReader），批次桥提供 IBatchProgress。组合模式由 JobTable 生成单个 Scoped JobServices 门面，按已选模块实现相应接口并转发到同一 JobRuntime、同一 ScheduleStore 与同一 ProgressStore。Jobs、Worker、IJobStore 和已选的 Schedules、IScheduleReader、Progress 均引用该门面，不创建第二个运行器。Relay 是独立 IRelay，由发送事件另开授权域。部署、扫描与中继分别导出 Jobs、Worker、Relay，后两项声明为 `[KxExport("Worker",typeof(IJobWorker))]` 和 `[KxExport("Relay",typeof(IRelay))]`。以下首行仅启用持久调度时存在，三行分别属于三个已授权的事件，事件结束前必须等所有借用者退出。

```csharp
await JobTable.InstallAsync(App.Schedules(install), effectiveUnixMs, install.Context);
var claimed = await App.Worker(tick).TickAsync(16, tick.Context);
var pumped = await App.Relay(send).PumpAsync(16, send.Context);
```

[固定调度处理](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/main/java/org/springframework/scheduling/annotation/ScheduledAnnotationBeanPostProcessor.java#L392) 与 [fixedRateTask](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/scheduling/annotation/ScheduledAnnotationBeanPostProcessorTests.java#L117) 对应 EX22–EX23。[ChunkOrientedStep](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/step/item/ChunkOrientedStep.java#L1133) 与 [回滚时 update 次数断言](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/step/item/ChunkOrientedStepTests.java#L424-L445) 对应 EX24–EX27。四份文件逐一与下文稳定版比对相同。Kx 使用有限范围读取和持久 CAS，禁止 writer 在提交外刷出不可回滚内容。

## 公开契约

```csharp
public sealed record JobRequest(string JobId, string Definition, int Version,
    byte[] Payload, long DueUnixMs, int Priority);
public sealed record Checkpoint(int Schema, byte[] Data);
public sealed record StepInput(string JobId, string StepId, int Attempt,
    long Fence, Checkpoint? Prior, byte[] Payload, JobLease? Lease);
public sealed class JobLease {
    internal JobLease(); // 仅由运行时从已确认的抢占构造
    public long JobRevision { get; }
    public long UntilUnixMs { get; }
    public void Require(IAtomicWriter writer, long? fromInclusiveUnixMs, KxContext context);
}
public sealed record ReplyContract(string Destination, int Version, string Source, bool AllowEmpty);
public enum StepAction { Advance, Repeat, Wait, Complete, Fail, Compensate }
public sealed record StepResult(StepAction Action, Checkpoint State, long? WakeUtcMs,
    Effect? Effect, string? ErrorCode);
public interface IJobStep {
    Task<StepResult> RunAsync(StepInput input, KxContext context);
}
public enum JobState { Ready, Running, Waiting, Paused, NeedsReview,
    Compensating, Completed, Failed, Cancelled }
public sealed record JobView(string JobId, JobState State, string StepId,
    long Revision, long Fence, long? DueUnixMs, string? ErrorCode);
public sealed record JobEvent(long Number, string Kind, byte[] Data);
public enum Command { Pause, Resume, Cancel, Reschedule, Retry }
public interface IJobScheduler {
    Task<JobView> StartAsync(JobRequest request, KxContext context);
    Task<JobView> ChangeAsync(string jobId, long revision, Command command,
        long? dueUnixMs, KxContext context);
    Task<JobView> ReconcileAsync(string jobId, string effectKey, KxContext context);
    Task<JobView> SignalAsync(string jobId, string effectKey, byte[] payload, KxContext context);
}
public sealed record JobStatus(JobView View,bool CancelPending);
public interface IJobStore {
    Task<JobStatus?> ReadStatusAsync(string jobId,KxContext context);
    Task<JobView?> GetAsync(string jobId, KxContext context);
    Task<Checkpoint?> ReadCheckpointAsync(string jobId, KxContext context);
    Task<IReadOnlyList<JobEvent>> ReadEventsAsync(string jobId, long after,
        int limit, KxContext context);
}
public interface IJobWorker {
    Task<long?> NextDueAsync(KxContext context);
    Task<int> TickAsync(int limit, KxContext context);
}
public interface IJobAccess {
    ReplyContract? FindReply(string destination, int? version);
    Task<KxContext> AuthorizeReplyAsync(string jobId, string effectKey,
        ReplyContract contract, KxContext context);
    Task<KxContext> AuthorizeAsync(string jobId, string operation, KxContext context);
}
```

- JobId 使用 Messaging 的 ID，最多 64 字符。Definition、StepId、ScheduleId 同其逻辑名，最多 32。版本及 Schema 1..65535，Priority 0..9，UTC ms 0..253402300799999。所有输入复制，Payload、Checkpoint.Data、Effect.Payload 各最多 32768 字节，单个运行记录≤131072 字节，超出使用不可变对象引用。Effect.Key 取同租户唯一的逻辑操作键，1..128 个 `[A-Za-z0-9_.~-]`，不含 attempt、fence。不可序列化凭证、DI scope、流、Task 或宿主句柄。
- `[JobStep(string definition,int version,string stepId,int ordinal,int schema)]` 标注实现 IJobStep 的类，`string? Compensation` 指向同版补偿处理器的 StepId。`[CompensationStep(string definition,int version,string stepId,int schema)]` 仅登记反向步骤。顺序 1 起连续，最多 128 步。同版重复或缺号报 `KXEXECUTION001`，非法补偿/递归引用报 `KXEXECUTION002`，开放或签名错误报 `KXEXECUTION003`。Generator 只从源声明生成 `JobTable` 的元数据及强类型 switch，手写注册按相同规则验证。持久任务固定 Definition+Version；部署新版本保留旧处理器直到全部旧任务终止。缺版本或 Schema 不同转 Paused 并报 `execution.incompatible`，禁止猜测转换。
- IJobAccess 在 start、change、signal、run、read 与每个副作用发送前验证。调度服务通过宿主可信分区枚举租户，恢复时根据控制面登记的非凭据关联重新核验当前授权，返回当前调用的全新受限上下文；主体或所属租户不符、授权撤回则禁止用户逻辑和外部发送，任务暂停。每次恢复使用新的作用域，强制释放。跨分区读取不透露记录存在性。

### 原子扩展的公开出口

以下均由 Kx.Execution 定义。主包不引用实现这些协议的包。JobRuntime 两个构造器均可末尾追加 `IJobSource? source=null`，只由授权组合根注入。已有工作负载升级时先核对部署清单和活跃行，缺少对应桥禁止将含周期、分区数据的分区标为就绪。

```csharp
public static class JobWire {
    public static byte[] EncodeRequest(JobRequest request);
    public static JobRequest DecodeRequest(ReadOnlyMemory<byte> bytes);
    public static byte[] EncodeView(JobView view);
    public static JobView DecodeView(ReadOnlyMemory<byte> bytes);
}
public sealed record JobPut(RecordKey Key,long ExpectedVersion,byte[] Data,long? DueUnixMs);
public interface IJobSource {
    Task PollAsync(IJobStore jobs,IJobLauncher launcher,int limit,KxContext context);
    Task<JobPut> ReadRetryGuardAsync(string jobId,KxContext context);
}
public interface IJobLauncher {
    Task AdvanceAsync(JobPut cursor,JobView? previous,JobRequest? launch,KxContext context);
}
public sealed record WritePermit(string OutputArea);
public sealed record StepWrites(JobPut Progress, JobPut? Output);
public interface IStagedStep : IJobStep {
    StepWrites TakeWrites();
}
```

1. JobWire 仅暴露下文类别 01 与 09，严格校验并复制。EncodeView 与运行时响应共用同一编码，含 01 09 头，JobState 按声明从零递增，Revision 为正、Fence 非负且均不越过 9007199254740991，非法参数抛 ArgumentException。Tick 在拉取普通候选前只对已绑定的 source 调一次 PollAsync(this,launcher,8,context)。launcher 仅本轮、同分区、同一受权上下文可用，不作为公共服务导出。检查 cursor 只指 execution.schedule、期望版本为正、previous 为受权前任、launch 为本定义的保留实例键。JobRuntime 核对键前缀 `s.<cursor.Key.Id>.`、尾部规范 UTC 数值等于 launch.DueUnixMs，类别 07 内容由桥核验。无法访问前任或身份不符禁止提交。无源时不读周期行，保留 s. 前缀禁外部 Start。
2. AdvanceAsync 复制值后一次 execution.transition 事务，Put 游标，有前任时 RequireVersion 核对原 Job。无 launch 只提交上述检查及游标，响应为新版本。附带 launch 时重验 start 授权与定义，禁止前任非终态，原子插入类别 06、0b 和首事件，响应为 09。仅 Committed 或同操作 Duplicate 通过，Unknown 和 PendingParent 核对原操作，未决不得再创建。Conflict 报 execution.stale 交 source 重读，不得另起一次 StartAsync。周期 Retry 提交前由 source 重读当前 07 并验证 activeJobId，返回同键同内容同 Due 的 JobPut，与原 Retry 写集一并 CAS。未绑定 source 时该命令报 execution.incompatible。其余命令和普通 Retry 不调用 source。
3. StepBinding 末尾增加可选 `WritePermit? Writes=null`。仅受信组合根按冻结定义（定义名、版本、步号和 OutputArea）授予，升级时核对同版许可清单。未授权实现 IStagedStep 或授予许可却返回普通步均拒绝。只许正向首步、非补偿、持有有效租约且返回 Repeat 或 Advance 时，在步骤域内调用一次 TakeWrites 并深拷贝，域释放成功后才能提交。Progress 只准 execution.partition 区，键为当前 JobId 与 0..255 分区号的长度前缀拼接，Data 与 State.Data 逐字节一致。Output 只准许可的业务区，禁止 kx.、execution.、integration. 和其他已登记的技术区。两者 Due 必须为空。重复取值、违规写集或预算超限均按 invalid_result 拒绝，不写入页或输出。
4. 所有附写使用原步骤结果事务的同一 writer、Job/Slot 版本和唯一租约时间条件。提交后核对与普通步相同。不得将 writer 暴露给用户步骤，不得另开事务。主包保留 07/08 类型号、键和旧版对照，按需桥拥有对应记录内容的编解码、恢复与升级。普通步骤从不解释这些字节。


### 持久桥公开约定

- 持久步骤的 Lease 由运行时封装同一租户、原子域、JobId、Job Revision、槽号、槽版本、Fence 与共同截止。JobRevision 只读且等于抢占提交后的 execution.job Cell.Version，不能用 Fence、进入步骤后的读值或槽版本替代，不表明仍有写权。瞬时执行为 null。仅原步骤调用内供可信适配器使用，不可持久化。调用者须使用运行时的同一 store。Require 校验分区、作用域与存活期，向本次 writer 添加 execution.job、execution.slot 的两项 RequireVersion 及唯一的 RequireWindow(fromInclusiveUnixMs,UntilUnixMs)。过期或空区间报 execution.stale。两行任一所有权或 Fence 改变均须升版本。独立写入者仍需自身的业务 CAS 和去重，任务恢复不会撤销已提交的外部记录。
- FindReply 的 version=null 取当前合同，显式版本只查原版。组合根冻结每个 Destination 的唯一当前版本与历史表，版本 1..65535，Source 用 Messaging 逻辑名代表已验证的来源策略。同版不可改变来源或空回复语义。缺合同的新 Wait 作为 invalid_result，旧记录缺绑定时报 execution.incompatible 并暂停。等待键永不换绑。先 AuthorizeAsync(jobId,"signal",context)，读取当前租户的持久关联，对照 JobId、键与原合同，再 AuthorizeReplyAsync 核实原主体授权、传输来源与该键的回复权限。未匹配或无权统一拒绝 execution.forbidden，查重前完成，禁止从正文读取来源。内置轮询也走该校验，由宿主为对应目标的 Relay 核对者提供受限来源，外部调用者不能自称 Relay。
- Response=null 表示只接单。零字节只在 AllowEmpty=true 时可作为业务回复。未许可的空回复报 execution.empty_reply，若仍在等此键则 CAS 转 NeedsReview，保留键、快照与核对时间，不重发。已结算键仍按原始信号字节判重。
- ReconcileAsync 按 reconcile 授权，强读当前等待关联和 Relay，Tick 复用同一判定。仅因该键的 reliability.needs_review 而处于 NeedsReview 时，若 Relay 已为 Accepted/null 且未取消，则 CAS 改回 Waiting、清该错误，Due=now+30000，追加 job.progress。原本暂停仅恢复 pausedFrom，cancelPending 保持原状。保留 waitKey 和快照，不发 Signal、不执行步骤。已是 Waiting 或尚无证据时显式核对只读返回，其他错误不清除。键不符报 execution.stale。竞争时重读后按现态判断。
- 步骤发现所需内层处理器暂缺且无新副作用时可抛 KxException，Error.Code=execution.incompatible、Retryable=false。运行时在普通异常分类前识别，按原租约暂停，释放槽、抵回本次 Attempt、写 job.paused，pausedFrom=Ready（反向取 Compensating），保留输入、Prior、最近快照、游标与已确认回执。无步骤记录和新意图。恢复前由宿主在 Resume 的附加授权操作 resume 中复查实际内层定义，不影响取消授权。数据损坏不得使用此路径。

外层审批等只读版本条件可在同一原子域使用 `writer.RequireVersion(new RecordKey("execution.job",jobId),view.Revision)`，先用 IJobStore 强读并验证状态。仅核对版本，禁止外部自行改写作业。

### 检查点读取与上层恢复

`ReadStatusAsync` 与 GetAsync 共用 read 授权、缺行返回 null，在同一次 06 强读投影 View 与 cancelPending，不从 09 查重响应或 State 猜测。取消未决为 true，已结算进入 Cancelled 后为 false。

`ReadCheckpointAsync` 由 IJobAccess 每次按 read 重新核验主体和当前租户，强读最后一个已提交的 StepResult.State，返回包含独立 Data 副本的 Checkpoint。没有快照时返回 null，权限失败不能当作空快照。Wait、Complete、Fail 与其他步骤结果都在同一原子操作内保存检查点，Advance 后单独保留最后已提交步号供读取，下一步 Prior 仍为空。抢占、唤醒、过期、仅有暂存写集及 Unknown 结果均不得自行发布检查点。调用方用独立的新读确认。此接口供 [Harness](harness.md) 恢复已提交的 AgentEvent 快照，JobEvent 只表示调度元数据。

### EX28 · 按一组已授权作业查询运行状态

值班人从导入批次登记的 JobId 列表查看运行、暂停或待核任务。主包 `JobMonitor(IJobStore jobs,IClock clock)` 只借用本次作用域的受权读口，提供 `Task<IReadOnlyList<JobView>> InspectAsync(IReadOnlyList<string> jobIds,JobState? state,KxContext context)`。例如 `await monitor.InspectAsync(["load.1","load.2"],JobState.Running,verified)`。调用方限定为同一分区已有标识，首版不提供跨租户扫描，不能把当前可调度队列当作完整运行目录。

- 首次 await 前复制键，按原 JobId 规则整批校验，1..32 个，Ordinal 比较，重复即抛 ArgumentException。未知状态值同样拒绝。按输入顺序串行调用 GetAsync，逐项检查停止条件，复用现有 read 验权和强读。未找到的已授权键不返回，state 为空时返回全部非空视图，否则仅返回匹配状态。一次拒绝、取消、读失败即丢弃整份结果，不再继续取后续项。返回只读副本，不读取检查点正文或事件数据。
- 每条是独立读取时的 Revision，不承诺跨键同一时点。查询不得 Tick、收回租约、续期、重启或恢复作业。运维操作必须另走 ChangeAsync，使用选中行的 Revision 并重新授权，版本竞争后刷新列表，禁止按新版本自动重复原命令。恢复窗口内保留原 JobId，终态能重新查询。
- [同版批次查询](batch.md) 由 Batch.Execution 的 BatchMonitor 实现 InspectBatchAsync，原 EX28 的进度校验与混合修订负例不变。JobMonitor 只返回 JobView。

没有作业号时可在受信维护域显式构造 `JobCatalog(IAtomicStore store,IJobAccess access,IClock clock)`。store 必须同时实现 ICellKeys，缺能力构造报 execution.incompatible，不能把空目录当通过。主包公开 `sealed record JobPage(IReadOnlyList<JobView> Items,string? NextId)` 与实例方法 `Task<JobPage> ListActiveAsync(string definition,int version,string? afterId,int limit,KxContext context)`。定义及版本同 JobRequest，afterId 为 null 或合法 JobId，limit=1..32。逐页先以 `AuthorizeAsync(definition,"job.list",context)` 授予本分区该定义的列举权，检查停止，调用一次 `KeysAfterAsync("execution.job",afterId,limit+1,context)`。仅处理前 limit 个键，按原顺序逐个以 read 核准后强读 06 和定义快照 0b，返回定义及版本均相符且非 Completed、Cancelled、Failed 的只读视图，含 Paused 与 NeedsReview。多读到一键才以最后检查的键作 NextId，即使本页零匹配也要继续。拒权、损坏、读失败丢弃全页。不得 Tick、写账、披露输入或读取检查点。游标与租户、资源、定义和版本同存，跨页非快照，变更后从头扫。

回退前停止新启动、管理 Retry 与变更，禁用未来调度，等在途提交核清。按部署保留的历史定义版本清单逐页核验未终止实例所需的定义和 Schema，目录在强读时核对 06 与 0b 的 JobId、定义和版本，由同一 JobCatalog 提供 `Task<bool> MatchesAsync(string jobId,long revision,IJobDefinitions candidate,KxContext context)`。按 read 重新核权，强读 06、0b、06，两次 Job 版本均须等于选中修订，缺行或版本变化报 execution.stale。对照 0b 的步骤名和顺序、Schema、补偿关系及对应 Schema 与 candidate.Find 的冻结定义，缺定义或任一不符返回 false，不解析用户步骤。装配方另核对仍允许 Retry 的 Failed，未覆盖的版本保留。缺失、扫描不完整或分区变更禁止切换。应用侧按受控清单为版本登记静态探针（如 `jobs.load.v1`），用检查完成后的同代结论返回 Up、缺失 Down、未核清 Unknown。由有权限的运维调用 [InspectReadyAsync](diagnostics.md)，仅在内部报告定位失败版本。不将数据库全扫放入健康请求，Execution 不引用探针包。

参照 [SimpleJobExplorer.findRunningJobExecutions](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/repository/explore/support/SimpleJobExplorer.java#L205-L216) 及 [testFindRunningJobExecutions](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/repository/JobRepositoryIntegrationTests.java#L41-L52)。保留 Spring Batch 查询与控制分离，限已授权分区的给定键或按定义分页发现。

### EX30 · 活步骤心跳与中断

`JobLease` 增加 `public Task HeartbeatAsync(int ordinal,KxContext context)`。仅在本轮受权步骤内显式 await，ordinal 是本次租约内从 1 连续递增的报告序号，取 1..4，禁止并发调用。没有定时器或自动续租。长工作在可恢复边界返回 Repeat，或 Wait 等待外部工作完成。例中处理两段可重算数据，第一段结束执行 `await input.Lease!.HeartbeatAsync(1,context)`，两段都结束才交 StepResult。崩溃时允许两段重算。可独立提交的每段应各返回一次 Repeat。

```csharp
public sealed record JobHeartbeat(long JobRevision,long Fence,int Ordinal,long AtUnixMs);
public sealed class JobHeartbeatReader {
    public JobHeartbeatReader(IAtomicStore store,IJobAccess access,IClock clock);
    public Task<JobHeartbeat?> ReadAsync(string jobId,KxContext context);
}
```

- 按当前域重新核对 run、租户和停止条件。取时钟 t，校验 0≤t<UntilUnixMs。用原 JobLease.Require(writer,t,context) 及独立技术操作 `execution.pulse`、IIdSource 新键，CAS 单独的 `execution.pulse` Cell，Id=JobId、Due=null。Request 为 s JobId 后跟本次完整页，Response 为空字节。页为 `01 0d, l JobRevision, l Fence, b ordinal, l AtUnixMs`。同租约必须接上前号，后继首次报告可覆盖较旧租约的页并将号重置为 1，不能覆盖更新租约。先强读页取得版本，首次按 0 插入。Ordinal 只描述本租约内顺序，报告时间不用作抢占依据。例 (3,1,1,5000) 为 `010d00000000000000030000000000000001010000000000001388`。本页不带正文，永远不改 Job、槽、事件、截止或检查点。每次计一次技术提交与一个操作键，未用此功能的执行零额外读写。
- 参数越界或本域乱序报 ArgumentException，重入报 InvalidOperationException。持有者被暂停、取消、替换或截止，守卫失配报 execution.stale。提交未知只核对本次 Operation，未能确定报 execution.heartbeat_unknown。两种情况均令该次租约在本地失效，步骤即使捕获异常也不能再提交，运行器丢弃结果、不开新意图。若仍 Running，按原截止恢复。撤权按既有暂停规则。客户端取消只影响本次调用，持久取消必须显式 ChangeAsync。并发控制命令先提交时，迟到步骤和心跳均不得覆盖命令。
- Reader 在 read 授权下强读 06、0d、06。修订变更报 execution.stale，未运行、已到期、没有报告或仅有旧租约报告返回 null，只有当前 Running 且两标识相等返回副本。未来修订、同版错 Fence、越界字段或 AtUnixMs≥该租约截止报 execution.corrupt。无权、存储失败不能当 null。监控不可根据漏报直接改派或认定外部操作未发。

### EX31 · 分页核对、重放范围与补偿

```csharp
public sealed record HistoryPage(long ThroughRevision,long After,IReadOnlyList<JobEvent> Events);
public sealed class JobHistory {
    public JobHistory(IJobStore jobs);
    public Task<HistoryPage?> ReadAsync(string jobId,long after,long? throughRevision,
        int limit,KxContext context);
}
```

调用 `await history.ReadAsync("j",0,null,16,context)`，后续传回前页 After 和 ThroughRevision。每页重走 GetAsync 的 read 授权。首轮取该 Job 当前 Revision 冻结上界，续页不得超过读到的 Revision。after 在 0..上界，limit=1..64，数值域错报 ArgumentException。首轮未找到返回 null，续页目标丢失或上界倒退报 execution.stale。恰到上界返回空页。其余调用一次 ReadEventsAsync，取 min(limit,上界−after)。数量必须足、编号从 after+1 逐一连续，逐条按 04 校验 Kind、Data、首项 job.started 只在 1 出现。缺页、重复、跳号、错键或尾字节均报 execution.corrupt 并丢整页。After 为交付末号，空页保持入参。返回独立只读快照。宿主将游标与租户、资源代际、JobId、权限视图一起保存，换域废弃。业务投影按这些标识和 Number 去重，整页确认后推进，失败重读原页。新事件另开一轮，从旧上界开始。

只可回放已提交的调度元数据。04 不包含业务输入、等待回复或结果，不能重建完整 06、复跑步骤或重发意图。恢复依次核对 06、0b、被引用的 03 与仍在等待的 0c，损坏隔离，历史不得填补缺失证据。步骤依赖由同一 Job 的 Advance 或受信号约束的 Wait 表达。正向 A、B 已完成，C 发起补偿后先执行 undoB，确认后才运行 undoA。反向 Wait 的有效 Signal 使同一反向步骤再次可领取，保留 compensating 和 reverseOrdinal，不能误走 C。B 的补偿位和新游标同批提交，重放此前事件不改变位图。反向失败进 NeedsReview，禁止用正向 Retry 跳过。取消有未决意图时先核实终局，绝不暗中触发补偿。补偿若需外调，同样用独立稳定 Effect.Key 和 Outbox。

### 普通任务启动操作的核验

对普通 IJobScheduler.StartAsync，含 EX32 的工作投递，可信宿主先绑定原租户和工作分区，再核验原始请求和当前读取权限。创建事务用 `new Operation("execution.start", request.JobId, JobWire.EncodeRequest(request))`，与初始 Job、首事件及状态行一起提交，响应为 JobWire.EncodeView 的初始 09。保持原 Due，不包含传输 receipt 或重试时间。调度器保留的周期键走 AdvanceAsync 专用事务，不套此操作。

授权恢复者在相同 IAtomicStore 调 LookupAsync，用完整原始 01 而非重建当前请求。Duplicate 且响应为同 JobId、Revision=1 的初始视图只证明受理，必须另读现态和停机事实。Conflict 为异帧，报 execution.conflict 并隔离；null 仅说明此刻没有可见凭证；响应损坏、未决或存储不可达均不证明未执行，不得释放旧槽。调度身份不得向不受信调用者提供查重接口。

### EX32 · 冷启动和多个 Worker 投递

```csharp
public sealed class JobRequestCodec : IMessageCodec<JobRequest> {
    public JobRequestCodec();
    public byte[] Encode(JobRequest body);
    public JobRequest Decode(ReadOnlyMemory<byte> bytes);
}
public sealed class JobStartHandler : IMessageHandler<JobRequest> {
    public JobStartHandler(IJobScheduler jobs);
    public Task<Settlement> HandleAsync(Delivery<JobRequest> delivery,KxContext context);
}
```

以上两类归 Kx.Execution，组合宿主显式引用 Messaging、Execution、Core。接收 Worker 的 JobRuntime 还要装配既有的 Reliability、Resilience 和已验证的存储，使用云队列和 Alarm 才加各自桥和 Cloudflare.Runtime。绑定例中 inbound、outbound 来自受信部署连线，resolve 为本条域的 `Func<KxScope,IJobScheduler>`。

```csharp
var codec = new JobRequestCodec();
var table = MessageTable.Create(b => {
    b.Reason("execution.conflict");
    b.Input<JobRequest>(inbound, "execution.start", 1, codec,
        scope => new JobStartHandler(resolve(scope)));
    b.Output<JobRequest>(outbound, "execution.start", 1, codec);
});
```

1. 发送端按稳定租户、分区和业务键固定 JobId、全量 JobRequest 与完整封套。Codec 只委托 JobWire 的 01，坏输入解码抛 FormatException 供隔离。接收者只接受上述 Kind 和版本，Envelope.Id=JobId，保留 `s.` 不对外开放。错头、错号或保留键按 messaging.malformed 隔离。入口先验证分区、来源和租户，正文不能决定路由。一次只 await StartAsync，确认初始提交或相同重复才 Ack。相同租户 JobId 异请求走 Quarantine(execution.conflict)，未决和暂缺定义 Retry(5)，PendingParent 先过外层门，权限失败按拒权终止本次处理。不会将重投当 Retry 命令，也不会在 Handler 内 Tick。既有 Batch 的直接启动 Effect 仍用独立键、01 请求和 09 回复，不套这个队列封套。
2. 每次冷启按同一受信分区重建资源、授权和定义表，读取持久状态。队列入口确认启动后由宿主刷新 Alarm，失败保留已提交结果，用静态分区的 Cron 补扫。扫描事件和 Relay 发送事件分别开域。外部控制者只对已登记分区分派，JobRuntime 只管本分区四槽，不转移租约。重复通知只会争用同一 Job/Slot/事件写集。满槽停止新领取，不推高 Attempt 或阻塞等待，不影响核对已有等待项。控制面按已知 JobId 强读 ReadStatusAsync，核实终态及业务结果后自行推进依赖。扇出和跨分区汇合由上层持有，Execution 不解析依赖图、不扩容、不从平台接单回执推断已完成。
3. 当生产端只见 Accepted 或提交未知且始终找不到 Job，先验证原线路、授权和读取资源。用保存的原封套在同一去重域补投，重发时仍允许旧投递到达。丢失原字节、分区代际变化或旧键已退役则进入人工核对。已存在 Running 的孤儿按原到期条件收回，已存在 Waiting 则只核对原 Effect。终态重复只读，失败不得自动另起 ID。记录领取数、过期数、冲突数、最老到期延迟和待核数，不用租户、任务或载荷作指标标签。

**队列到 DO 的装配。** 本地已持有同一原子资源时直接用 MessageDispatch。队列事件需要进入另一对象时，组合宿主再直接引用 Messaging.Cloudflare、Execution.Cloudflare 和 Cloudflare.Runtime。宿主实现 IMessageDispatch 装在 QueueConsumer 与对象内的真实 MessageDispatch 之间。每个受信 Source 在部署清单中绑定唯一租户、工作分区、对象名、入口策略和资源代际，不根据帧正文选对象。按 [CF18](cloudflare.md) 用私有 ICfObjectRoute.InvokeAsync 做一次分派。DO 的业务账本仍是已验证的 IAtomicStore 与 IRelay，不把 ICfAtomicObject 当作 IAtomicStore，禁止对同一存储再注册第二写入协议。

- 应用命令由专用工作对象入口识别，按下文大端编码 `01 01, s source, s receiptId, u32 attempt, l deadline, d original`。来源用逻辑名，receiptId 和 attempt 同 Messaging，attempt≤Int32.MaxValue。deadline 取传入校验期限与本事件预算的较早绝对 UTC 毫秒。原帧限 120000 字节，命令还受实际路由上限约束。deadline 在 UTC 毫秒范围内，有界预算缺失时拒绝转发。非规范长度、非法字段和任何尾字节都不得进入分派。由受信入口按事件生成，永不作为 JobRequest 或去重比较字节。对象先验证私有线路、时限及本对象的分区授权，开新事件域后以原参数调用本地 DispatchAsync。确认操作后根据当前最小到期刷新本对象 Alarm。PendingParent 只允许作为尚待输出门的结果交本次对象响应，未能得到可核对的确认时返回重试，后继重投先核对原操作。
- 响应限定 `01 01` 为 Ack 或 `01 00` 为 Retry(5)，只有本地分派已完成相应处理或隔离且输出门通过才在队列侧兑现 Ack。其他字节、响应丢失及提交未知保留未确认状态，队列侧只决定 Retry(5)，不在本次处理里重调。父取消继续按 QueueConsumer 规则终止未结算条目。可恢复性依赖同一线路重投、原键查重和独立 Cron。若不能验证来源、存储能力或预算则关闭该分区入口。以上转接代码属于应用组合，不增加运行包反向引用。

对照 Temporal Server [心跳检查与进度](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/history/api/recordactivitytaskheartbeat/api.go#L73-L87)、[重试时读取心跳详情](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/tests/activity_test.go#L1214-L1238) 及 [缺段历史测试](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/frontend/workflow_handler_test.go#L2812-L2854)。Kx 固定步骤预算，恢复依据为已提交检查点，心跳只暴露租约内存活情况。

## 持久执行算法

`IAtomicStore` 的 Area 分为 `execution.job`、`execution.event`、`execution.step`、`execution.schedule`、`execution.slot`、`execution.partition`、`execution.definition`、`execution.effect` 和按需使用的 `execution.pulse`。记录使用显式版本前缀 1，网络字节序整数、u32 字节长度加 UTF-8 文本或原字节，nullable 用独立 0/1 标签，枚举按声明顺序从 0 编号，未知值拒读。复合键按 Reliability 长度前缀组合。Job 内保存最后已提交的步骤记录键、不可变定义标识、初始载荷、当前输入、优先级、状态、暂停前状态、步号、尝试、最近检查点、等待键、下一到期、租约截止、fence、是否补偿和反向游标。每次状态变化写 Job Cell（Version 即 Revision）和同版本事件 Cell（Number=Revision，Kind 为 `job.started`、`job.claimed`、`job.progress`、`job.waiting`、`job.resumed`、`job.paused`、`job.failed`、`job.review`、`job.compensating`、`job.completed` 或 `job.cancelled`；Data 只编码 StepId、Fence、Attempt 和可空 ErrorCode）。不得写入载荷。可按完整事件重建外部进度，恢复执行读取已提交状态，不重跑历史程序。

1. Start 用 `execution.start` + JobId 做 Operation 去重，Request 为完整规范化 JobRequest。相同输入返回相同初始视图，当前状态另查；相同 ID 不同输入报 `execution.conflict`。新建前须找到定义，否则 execution.incompatible 且零写入。普通与周期创建同事务插入类别 0b。立即或延期任务初态 Ready，首次 Revision=1、Fence=0、Attempt=0。消息入口 `IMessageHandler<JobRequest>` 仅在创建已确认或相同重复时 Ack。瞬时任务直接 await 同一 IJobStep、Attempt=1、Fence=0、Prior=null，限 Complete/Fail，不进入调度器，不得返回 Effect。
2. TickAsync(1..32) 对当前租户仅在装有 source 时先处理至多 8 个到期 Schedule，再从 DueAsync 取最老 64 个候选，按每等待 60 秒优先级加 1、最高 9 降序，再按到期和 ID 升序。每个候选本轮最多推进一步，返回实际获得的 job 租约数。每租户每分区固定 4 个持久槽。一次 CAS 同时写 Job、可用 Slot 与事件，设 Running、Fence+1、Attempt+1、租约 30000ms，Due 为租约截止。到期槽可被新任务取得。抢占以 RequireWindow(max(所有被替换的旧租约截止，任务原 Due),新截止) 在存储端验证，恢复耗尽的终止写以旧截止为下界、无上界。过期任务恢复按旧 Revision 和新槽的当前版本分别 CAS，不修改已被其他任务占用的槽。Slot 保存 JobId、Fence、截止和版本，后续更新同时 CAS 两份记录防止过期所有者覆盖。无法获得不阻塞。实例内通过 Resilience 仅调用一次，限时 20000ms，剩余预算小于 1000ms 不抢占。租约仅用于排他推进，禁止直接在可能重做的步骤中执行无保护写入。
3. 退出时检查当前租约未到期、Slot 所有者和 Job Revision。每次持有者回写（包括失败、延期和步骤报告的暂停）同事务对 Job 和 Slot 按抢占后的版本 Put，且 RequireWindow(null,until)。以 [Reliability](reliability.md) 存储写权下的时钟判定，等于截止即 Conflict，整组零写。原操作已提交则查重优先。控制面主动撤租无需满足旧截止。存储无法验证窗口时报 reliability.atomic_unavailable，拒绝启用持久执行。以新操作 ID 提交 Job、事件、当前步骤进度（包括终态的最后检查点）、释放 Slot 和至多一个 Effect。每个物理提交由 IIdSource 提供独立非重复技术 ID，保持到结果核对结束。Unknown 或 PendingParent 不向调用方确认进度，用相同 Operation 核对，恢复时以强读的版本和租约为准。CAS 争用者读取现状后退出，不自动重算已过期的结果。超时或崩溃依赖下次到期重取，旧写者零推进。所有外部副作用由 Outbox 单独派发。
4. 首次执行步骤 Prior=null；Repeat 将新检查点留在本步并进入 Ready，下一次 Attempt 从 1 重新计。Advance 将检查点存入独立已完成步骤 Cell，步号加一、Prior 清空，向下一步传 State.Data。最后一步 Advance 等价 Complete。Complete 可提前结束。除 Wait 外 WakeUtcMs 和 Effect 必须均空。Fail 只带已登记错误码，转 Failed。未分类异常按失败处理。明确 Retryable 且无未决副作用的步骤故障按 1、2、4、8 秒持久延期，连续第 5 次失败转 Failed，崩溃取回同样受限。重试保留上次已提交检查点与输入。
5. Wait 只能选择绝对时间或一个 Effect。前者到点重新运行本步；后者原子写入等待键、类别 0c 和意图，Waiting 无直接执行资格。`SignalAsync` 要求已核实的预期来源和相同键，使用 `execution.signal` + Effect.Key 去重，记录结果为下次 Payload，设 Ready 并清等待键，保持 Prior。不同内容同键拒绝，原信号重投返回首次结果；入队 Accepted 不能当作业务完成。Relay 以 30 秒间隔由到期扫描核对，确认最终回复才 Signal，未确认且无法安全重投转 NeedsReview，拒绝自动重试。核对完成后允许上述可信 Signal。首次写入效果等待时同批写 Cell.Due=当前 UTC 毫秒+30000，WakeUtcMs 仍为空。Tick 到点先按 waitKey 强读 Relay，不抢步骤槽。Ready、Leased 或 Accepted/null 通常只按 Revision 续查至 now+30000，已核清接单时按 ReconcileAsync 恢复 Waiting。到期核对不重新发送意图。NeedsReview 或已确认未发的 Dead 进入 Job 的 NeedsReview，保留键和原检查点，等待明确处置；未获处置不得假造成功。扫描与 Signal 竞争由 Revision 判胜，失败侧重读。暂停中的效果等待保留 waitKey 和核对时间，只可核对和保存回执。此时有效 Signal 原子保存输入，清 waitKey 与 Due，置 pausedFrom=Ready，保持 Paused；核对发现 NeedsReview 时同样保留暂停并把 pausedFrom 改为 NeedsReview。Resume 重新验权后恢复该状态，Ready 的 Due 取恢复时刻。取消已生效或 cancelPending 的分支优先。
6. Pause、Cancel 与运行者竞争同一个 Revision，Pause 保存原状态并清租约（原 Running 恢复到 Ready），Resume 仅对 Paused 有效，Reschedule 只改 Ready 或定时 Waiting 的时间。Retry 仅允许无未决副作用且未补偿的 Failed，周期实例还须满足调度桥的 activeJobId 条件，保持检查点，清失败计数。Cancel 进入 Cancelled，已确认的外部操作保留；有未决操作时写取消意图并转 NeedsReview，核对后仅记录结果并取消后续运行。Completed 与 Cancelled 永不重启。Compensate 进入 Compensating，从已完成步骤中逆序选择声明补偿者，按原步骤保存的检查点作为输入，持久保存已补偿位，每个补偿同样支持 Wait、Repeat 和 Effect，Complete/Advance 推进反向游标，补偿失败转 NeedsReview，全部结束为 Failed 且错误码 `execution.compensated`。不隐式跨库回滚。

### 适配与成本

- `IJobWorker.NextDueAsync` 是本分区受信唤醒端口。先检查停止和 `AuthorizeAsync("execution","job.scan",context)`，强读 `DueAsync("execution.job",253402300799999,1,context)`，有 source 才另读同条件的 execution.schedule。取最小 Cell.Due，均无则 null。绝不 Tick、解码 07、读 08 或借机续期。JobServices 原样转发。
- 云叶包 `Kx.Execution.Cloudflare.JobAlarm(IJobWorker worker,ICfAlarm alarm,IClock clock)` 为 sealed，每次对象事件用同分区 Worker 与该 DO 的闹钟新建。公开 `Task RefreshAsync(KxContext context)`、`Task<int> AlarmAsync(int limit,KxContext context)` 和 `Task<int> CronAsync(CronTick tick,int limit,KxContext context)`。启动、改期、唤醒或调度安装提交确认后宿主 await RefreshAsync。AlarmAsync 与经可信 Cron 分发到本对象的 CronAsync 各调用一次 TickAsync(limit,context)，随后 await RefreshAsync，返回领取数；不以 tick.ScheduledUnixMs 替代当前钟。刷新前后检查停止，每轮取 NextDueAsync 与 ICfAlarm.GetAsync，不同时按非空 SetAsync、空 DeleteAsync，随后重读两侧。仍不等最多再做两轮，失败或未收敛报告唤醒故障，保留原提交并由下一次 Cron 补扫，禁止重提原操作。单个对象只交一个调度者管理闹钟，跨分区 Cron 只访问部署清单，不转发请求句柄。
- Cloudflare 以 DO 为可发现的静态分区，`ICfAlarm` 每对象只维护最早到期时刻，完成扫描后重读最小值并设置或删除，发现并发更早任务立即重算。`CronTick` 每分钟轮巡已登记分区，补偿提交后设闹钟前崩溃、遗漏唤醒和重试耗尽。队列只是加速唤醒。`ICfWorkflow` 为独立选配唤醒后端，StartAsync 以稳定实例 ID 请求，未知结果先 GetStatusAsync，再按已核实状态 SendEventAsync 或 TerminateAsync；不转移 Job 确认权，不把外部 step 重试叠加为内部副作用重发。缺能力显式拒绝。常规 .NET 由宿主周期调用 Tick，无后台线程要求。
- `Kx.Execution.Streaming.IJobFeed.SubscribeAsync(string jobId,string? cursor,KxContext context)` 返回 `IAsyncEnumerable<StreamEvent<JobEvent>>`。ReadEventsAsync 的 after 独占、limit 1..64、按 Number 升序。每次订阅 Sequence 从 1 开始，持久编号用 JobEvent.Number，Cursor 是存储中与主体、租户、任务、过滤版本和编号绑定的稳定不透明 ID。按 [Streaming](streaming.md) 校验归属和过期。每次至多读 16 项，读到当前高水位正常结束，客户端持游标重新订阅。断连只停止读取，不能取消 Job。最小 Worker 不引入 Streaming 或任何云适配。

## 持久二进制协议 v1

`Execution` 负责作业外层编码并保留扩展类别，07 的实现归 Scheduler.Execution、08 归 Batch.Execution。只有步骤实现解释 Checkpoint.Data 与输入字节，可在应用组合根选用 Kx.Serialization 的静态 JSON 映射；调度器永不把 BLOB 转成 JSON、Base64 或平台对象。每条记录起始两个字节为版本 `01` 和下表十六进制类别。类别必须与调用入口或 Area 相符。字段依次紧密排列，无内存对齐或尾部扩展。以下记号只表示字节布局。

- `b` 为无符号 8 位，`h` 为无符号 16 位，`l` 为有符号 64 位大端，均不得经浮点数中转。布尔值仅 00/01。`s` 是大端无符号 32 位字节长度及严格 UTF-8，无 BOM、不做规范化；`d` 同长度前缀加裸字节。`?X` 为 00 或 01 紧跟 X，空字节串与 null 不同。嵌套 `d(Request)` 等包含版本和类别，未标注嵌套的子结构不带头。对整数溢出、截断、越界、冗余尾字节和未登记状态一律报 `execution.corrupt`，在按长度分配内存前先检查本条剩余量与各字段上限。版本/类别不支持报 `execution.incompatible`。两类失败都不创建新作业或发出副作用。
- 存储主键复合段以 `RecordKey.Id` 的十进制长度前缀编码。所有复合整数段用无符号十进制无前导零，步骤和事件的 Revision 固定 16 位补零以便排序。tenant 只来自表键；每次读记录严格交叉检查 JobId、步骤键、版本和当前已验证分区，不能由正文重定向。Cell.Version 从 1 递增，Due 为绝对 UTC 毫秒或 NULL，已终止 Job 无 Due。

| 类别 / 入口 | 紧密排列的字段 |
| --- | --- |
| 01 / JobRequest | `s JobId, s Definition, h Version, d Payload, l DueUnixMs, b Priority`。同时用于 execution.start 请求和 Messaging 的 `execution.start` v1 Body |
| 02 / Checkpoint | `h Schema, d Data`。Schema 由步骤声明，独立于作业版本和二进制格式版本 |
| 03 / execution.step | `s JobId, s StepId, l committedRevision, b isCompensation, h Schema, d Data, b action, ?s errorCode`，主键为 JobId+committedRevision，每次结果独立追加。action 按 StepAction，Fail 必有错误码，其他动作无错误码 |
| 04 / execution.event | `s JobId, l Number, s Kind, d Data`，主键 JobId+Number。Data 内为 `s StepId, l Fence, h Attempt, ?s ErrorCode`，无重复头 |
| 05 / execution.slot | `b number, b occupied`，仅 occupied=1 追加 `s JobId, l Fence, l until`。槽键为 1..4，空槽留行并递增 CAS 版本，不删除重建 |
| 06 / execution.job | `d(Request), d currentPayload, b state, ?b pausedFrom, h ordinal, h attempt, l fence, ?b slot, ?l until, ?l latestStepRevision, ?l priorRevision, ?s waitKey, ?s errorCode, b cancelPending, b compensating, h reverseOrdinal, ?l pausedDue, d completed, d compensated`。主键为 JobId，Revision/Due 从 Cell 读取，不重复存储 |
| 07 / execution.schedule | `s ScheduleId, d(Request), ?s CronUtc, ?l EveryMs, b Missed, b disabled, ?l highWater, ?s activeJobId, ?l nextSlot`，主键为 ScheduleId。逻辑槽取 nextSlot，Cell.Due 为扫描时间，禁用后均为 NULL。Cron 五段间单个 ASCII 空格，限 256 字节，不保存时区对象 |
| 08 / execution.partition | `s JobId, s sourceVersion, h partition, h totalPartitions, l start, l end, l next, l succeeded, l failed, ?s outputRef, b skippedCount` 后跟指定数量的 `l index, s errorCode`。主键 JobId+partition。同步保存进度与对应步骤，作为批步骤 Checkpoint.Data 的字节内容，Schema=1 |
| 09 / JobView | `s JobId, b State, s StepId, l Revision, l Fence, ?l DueUnixMs, ?s ErrorCode`，用于查重结果，不以此覆盖作业现状 |
| 0a / Signal | `s JobId, s EffectKey, d Payload`，用作信号请求比较。调用方不能反序列化整个 StepResult 控制下一步 |
| 0b / execution.definition | 主键 JobId，字段为 `s JobId, s Definition, h Version, h count`，按普通 ordinal 顺序写 count 组 `s StepId, h Schema, b hasCompensation`，标志 01 时追加 `s CompensationId, h CompensationSchema` |
| 0c / execution.effect | 主键 Effect.Key，字段为 `s EffectKey, s JobId, s Destination, h replyVersion`。与 Relay 使用相同目标，回复版本与 Job 版本独立 |
| 0d / execution.pulse | 主键 JobId，字段为 `l JobRevision, l Fence, b ordinal, l AtUnixMs`。独立观测页，不作为 Job 引用或恢复输入 |

`completed` 和 `compensated` 各恰好 16 字节，步骤 k 映射到第 (k-1)/8 字节的低位起第 (k-1)%8 位，未使用位为零。补偿集合是完成集合的子集。非补偿时 reverseOrdinal=0。只有 Running 允许持有非空 slot 和 until；二者必须同时存在，且 Cell.Due 等于 until。每个已完成步骤还需保留最后成功的步骤引用，在 `completed,compensated` 两字段之后按 completed 置位顺序追加每步的 `l committedRevision`，无额外项数。latestStepRevision 是给外部读取的快照，priorRevision 是下次本步的恢复依据；两者允许不同。加载时按键精确取一条，不扫描历史。读取当前指针后并发出现更高 Revision 不改变所读不可变页。引用缺失、引用跨 Job 或指向未来为损坏。sourceVersion、outputRef 至多 128 字节；errorCode 限 64 ASCII 字节。`start≤next≤end`、`succeeded+failed=next-start`，记录索引严格递增且属于已推进区间，failed 必须等于 skippedCount。保留最多 10 项固定错误码，无原始输入。

0b、0c 均按 expectedVersion=0 插入，版本恒 1、Due=null，保留至任务、Signal 与历史重放全部退役。0b 的 count 在 1..128，按注册规则验证。JobView 和事件用 0b 解析当前普通或补偿游标，不能从最近步骤猜测。抢占和 Resume 前逐项比较 Find 返回的 ID、顺序、Schema 和补偿。实现缺失或不匹配时只暂停一次，已暂停拒绝恢复。终态不改写。升级旧库须停写，按原部署清单和历史等待意图回填这两类记录，逐键验证后才可卸载旧绑定。缺页、字段矛盾或无可信回填来源报 execution.corrupt 并隔离，不补造记录。

### 独立字节样例与轮换

| 对象 | 完整十六进制 |
| --- | --- |
| Request(J,x,1,ff,10,3)，28 字节 | `0101000000014a0000000178000100000001ff000000000000000a03` |
| Checkpoint(2,19)，Data 为单字节 0x19 | `010200020000000119` |
| Step(J,a,2,普通,2,19,Advance,null)，30 字节 | `0103000000014a0000000161000000000000000200000200000001190000` |
| Event(J,2,job.claimed,a,1,1,null)，50 字节 | `0104000000014a00000000000000020000000b6a6f622e636c61696d65640000001000000001610000000000000001000100` |
| 槽 2 被 J 占用，栅栏 1，到期 30010 | `01050201000000014a0000000000000001000000000000753a` |

版本升级由先读后写控制。先部署同时读取旧/新格式而仍只写 v1 的实例，完成全分区读回与降级验证后再逐分区切写。已提交的事件、步骤、操作键和原始回复不可就地改写。活动状态只随下一次合法 CAS 自然升级。指针可以引用旧版本，旧格式解码器保留到所有引用、审计、重放和恢复窗口均关闭。新写开启后只能回退至双读构建。遇到未知外壳保留原始 Cell，隔离该键并报错，不能在读不懂的记录上写 Paused。能读取外壳但缺少步骤声明时才走 Paused。严禁跨 Schema 推断 Data 布局。

## 入口、转移与恢复裁决

`JobRuntime(IAtomicStore store,IRelay relay,IJobAccess access,IJobDefinitions definitions,IResiliencePipeline policy,IClock clock,IIdSource ids,KxRoot root)` 同时实现 IJobScheduler、IJobWorker、IJobStore。接口 `IJobDefinitions` 只公开 `IReadOnlyList<StepBinding>? Find(string definition,int version)`。生成与手工注册都返回冻结列表，`StepBinding(string StepId,int Schema,Func<KxScope,IJobStep> Resolve,string? CompensationId,int? CompensationSchema,Func<KxScope,IJobStep>? ResolveCompensation,WritePermit? Writes=null)` 为封闭记录，列表位置即普通步顺序，三项补偿参数全有或全无。使用授权后的上下文开作用域，等待用户代码及释放完成后才准提交结果。策略固定 MaxAttempts=1、TotalMs=AttemptMs=20000、并发与每租户上限均为 4、无排队，其余取默认。仅在预算足够且有计时能力时开始。读写缺授权先失败，运行恢复缺授权由可信控制面 CAS 暂停，发送端另核对当前授权。命令 CAS 不匹配报 `execution.stale`，不合法转移报 `execution.invalid_state`，禁止零行当成功。

| 事件 | 前置与写集 |
| --- | --- |
| ChangeAsync | revision 必须大于 0。仅 Reschedule 必有 dueUnixMs，其余必空。Pause 限 Ready、Running、Waiting、Compensating、NeedsReview；Running 同事务 CAS 释放所属槽，禁止清除已改属他人的槽。因 Pause 中止的未完成尝试不计业务失败，恢复时抵回本次 Attempt 增量。终态 Failed 只允许符合 Retry 条件的命令 |
| 定时 Wait | 写 Waiting、Due=WakeUtcMs、waitKey=null、当前输入不变、Prior 指新快照，清尝试数。到点直接参与抢占，无独立信号。暂停将原时刻存 pausedDue、清 Cell.Due；恢复时原值写回，到期可立即领取。pausedDue 只允许在 pausedFrom=Waiting 且无 waitKey 的 Paused 中非空 |
| 步骤返回 | 每种结果必须给出匹配 Schema 的 State，只有 Fail 带已登记非空错误码。错误组合转 Failed、`execution.invalid_result`，不保存无效快照或意图。Repeat 保持输入，Repeat、Advance 及有效 Signal 均清尝试数，Due=当前时刻。声明 Fail 为最终业务结果；仅抛出 Retryable 的 KxException 或可证无外调的超时进入延期。第 5 次租约崩溃到期直接写 Failed，不再抢第 6 次 |
| 反向运行 | 进入补偿时仅取已成功 Advance 的普通步，按倒序找具备补偿定义的下一项。首轮 Prior=null、Payload=对应成功检查点 Data。补偿重复或等待保持 reverseOrdinal 及 compensating=true。成功时只置该位 compensated，移向下一项，不覆盖正向成功引用。禁止嵌套 Compensate。补偿异常耗尽或显式 Fail 固定 NeedsReview，不能 Retry 普通步 |
| 等待未决效果 | LookupAsync 返回 null 视为丢失证据，暂停自动发送并报 `execution.missing_effect` 进入 NeedsReview。仅有最终业务结果的 Accepted 才能代发 Signal；Response=null 永远只接单，长度零仅在目标声明为空业务结果时才有效。Ready、Leased 只续查。NeedsReview 保留 waitKey 并每 30 秒核对，Dead 记录已证未发，保留键等待可信失败 Signal 或取消，不自动补发。人工 Resolve 后以同一等待键接续 |
| Cancel 与 Signal | 取消未决效果时 cancelPending=true、保留 waitKey 和最近检查点，取消优先于暂停或恢复。确认 Dead 或已核实的最终 Signal 只写 Cancelled、清租约/等待/标记/Due，保留结果在操作及效果记录，绝不再进入步骤。Signal 在鉴权后先按类别 0a 查重，重复即使已终态也返回最初视图，异载荷报 conflict。未匹配旧记录且键不符则拒绝 |

每次 Job 变更均有事件，定时轮询续期和 Reschedule 用 job.progress，Signal 或 Resume 用 job.resumed，重复请求不追加。事件 Number 取提交后的 Revision，普通步完成且游标前移时事件 StepId 和 Attempt 记实际执行步及其尝试次数，下一次 JobView 显示新游标。执行技术写入采用 Scope=`execution.transition`，Key 为 IIdSource 的唯一技术 ID，Request 为目标记录 Area、Id、期望版本与本次操作名（按 s、s、l、s），只用于该物理操作的核对，不得换写集复用。响应统一为类别 09 的 JobView，纯 Schedule 变更返回大端 l 新 Revision。新建 Schedule、改期和 Disable 的授权与原子安装见 [调度桥](scheduler.md)。


## 上游依据

2026-12-23 核对标签和 main。Spring Batch [v6.1.1](https://github.com/spring-projects/spring-batch/tree/20bdbb8cbccfc87355df27d0c56e6297626302eb) 的 [SimpleStepHandler.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/job/SimpleStepHandler.java)、[TaskletStep.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/step/tasklet/TaskletStep.java)、[SimpleStepHandlerTests.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/job/SimpleStepHandlerTests.java) 与 [PartitionStepTests.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/partition/PartitionStepTests.java) 所取文件在 main 同版。`testRestartCopiesPreviousExecutionContext`、`testRestartWhenSomePartitionsAlreadyCompleted` 及 [TaskletStepExceptionTests.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/step/item/TaskletStepExceptionTests.java) 的 `testCommitError` 对应 EX02/03/06。Quartz [v2.5.2](https://github.com/quartz-scheduler/quartz/tree/ed52d39452d156874afb2188c461ff0e7c90cae8) 后 main [CronTriggerImpl.java](https://github.com/quartz-scheduler/quartz/blob/25e4884408db5b862a86e202f0a526abb0f696aa/quartz/src/main/java/org/quartz/impl/triggers/CronTriggerImpl.java) 与新增 [TimeBrokerMisfireTest.java](https://github.com/quartz-scheduler/quartz/blob/25e4884408db5b862a86e202f0a526abb0f696aa/quartz/src/test/java/org/quartz/impl/triggers/TimeBrokerMisfireTest.java) 的 `cronTriggerCalculatesNextFireTimeFromSuppliedSchedulingTime` 对应 EX04，采用显式时间。Spring [v7.1.1](https://github.com/spring-projects/spring-framework/tree/e800fef560027f0508e7c82af2115d7efa446e13) 的 [CronExpressionTests.java](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/scheduling/support/CronExpressionTests.java) 提供短月与闰年边界，不承诺其六段语法。

Temporal .NET [1.23.0](https://github.com/temporalio/sdk-dotnet/tree/cf7091b0bc1514ee1a57961bc25cd5ac4c10603d) 的 main [WorkflowReplayerTests.cs](https://github.com/temporalio/sdk-dotnet/blob/90a14d25ed731a5e6b7c5249ec470640a13dbae9/tests/Temporalio.Tests/Worker/WorkflowReplayerTests.cs) 中 `ReplayWorkflowAsync_NonDeterministicRun_Fails` 对应 EX07 的版本拒绝与进度一致性校验，未实现 Temporal 代码重放。核实 [DO Alarm](https://developers.cloudflare.com/durable-objects/api/alarms/)、[Workflow 重试边界](https://developers.cloudflare.com/workflows/build/rules-of-workflows/) 与 workerd [v1.20261221.1](https://github.com/cloudflare/workerd/tree/d5599301371e2e0bc7232da1371eacdffb5c7d5f) 的 [alarm-retry-test.c++](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/alarm-retry-test.c%2B%2B)。STOR-5337 表明资源耗尽与单纯输出门失败可触发不同重试计数，EX09 必须独立观察宿主与任务尝试次数。
