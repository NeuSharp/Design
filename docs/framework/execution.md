# Kx.Execution · 任务调度、持久步骤与恢复

Kx.Execution 直接依赖 [Core](core.md)、[Messaging](messaging.md)、[Reliability](reliability.md) 与 [Resilience](resilience.md)。由应用把步骤声明注册成有序定义，宿主事件独立推进。调度器按时间创建实例，Worker 负责一次受限推进，存储是唯一进度依据。`Kx.Execution.Cloudflare` 仅依赖 Core、Execution、Cloudflare.Runtime，`Kx.Execution.Streaming` 仅依赖 Core、Execution、Streaming。业务工作流设计器、规则计算和租户授权策略不进执行内核。

## 业务入口 · 定时任务和分块作业

jobs 模板由宿主提供授权、时钟、分区资源和唤醒入口。只要定时执行一次检查，就声明一个 Scheduled 方法。要按需运行可恢复的多步作业，声明 Job 和按序的 Step。下例把版本化货架清单按页写入同库。每页可重算，输出与检查点一同提交。

```csharp
using Kx.Core;
using Kx.Execution;
using Kx.Reliability;

public sealed class Health(IJobStore store) {
    [Scheduled("watch", EveryMs = 60000)]
    public async Task Observe(KxContext context) {
        _ = await store.GetAsync("load.7", context);
    }
}

[Job("load", 1)]
[Chunk(1, "copy", typeof(Bins), typeof(Pages), Size = 50, OutputArea = "pages")]
public sealed class Load {
    [Step(2, "finish")]
    public Task<StepResult> Finish(StepInput input, KxContext context) =>
        Task.FromResult(new StepResult(StepAction.Complete,
            new Checkpoint(1, input.Payload), null, null, null));
}

public sealed class Bins : IItemReader<byte> {
    public Task<IReadOnlyList<byte>> ReadAsync(string version, long start,
        int count, KxContext context) {
        if (version != "s7") throw new InvalidOperationException();
        return Task.FromResult<IReadOnlyList<byte>>(
            Enumerable.Range(checked((int)start), count).Select(i => checked((byte)i)).ToArray());
    }
}

public sealed class Pages : IItemWriter<byte> {
    public ChunkWrite Write(ChunkRange range, IReadOnlyList<byte> items) =>
        new(new RecordKey("pages", $"{range.JobId}.{range.Start}"), 0, items.ToArray());
}
```

在 App 导出 `[KxExport("Jobs",typeof(IJobScheduler))]` 和 `[KxExport("Progress",typeof(IBatchProgress))]` 后，已验证域中的业务调用如下。例用同一 due=0 表示立即可领，重复请求不能换成新的当前时刻。

```csharp
var request = Batch.Request("load.7", "load", 1, "s7", 101);
var created = await App.Jobs(scope).StartAsync(request, scope.Context);
var page = await App.Progress(scope).ReadAsync(created.JobId, 0, scope.Context);
```

```csharp
public sealed record ChunkRange(string JobId, int Partition, long Start, long End);
public sealed record ChunkWrite(RecordKey Key, long ExpectedVersion, byte[] Data);
public interface IItemReader<T> {
    Task<IReadOnlyList<T>> ReadAsync(string version, long start, int count, KxContext context);
}
public interface IItemProcessor<T,U> { U Process(T item); }
public interface IItemWriter<T> {
    ChunkWrite Write(ChunkRange range, IReadOnlyList<T> items);
}
public sealed record BatchProgress(string SourceVersion, int Partition, int TotalPartitions,
    long Start, long End, long Next, long Succeeded, long Failed, string? OutputRef);
public interface IBatchProgress {
    Task<BatchProgress?> ReadAsync(string jobId, int partition, KxContext context);
}
public static class Batch {
    public static JobRequest Request(string jobId, string definition, int version,
        string sourceVersion, long length, int partition = 0, int totalPartitions = 1,
        long dueUnixMs = 0, int priority = 0);
}
```

### 从声明到唯一 JobTable

- `Scheduled(string scheduleId)` 标记可访问实例方法 `Task Run(KxContext context)`。属性 `long EveryMs` 默认 0 表示未设，与 `string? CronUtc` 恰选一项。可设 `Misfire Missed` 默认 Coalesce、`long FromUnixMs` 默认 0、`int Version` 默认 1。生成同名定义和唯一 run 步，Schema=1，正常完成返回空 Complete。调度模板 JobId 用 scheduleId，Priority=0，Payload 为空。无参照时间的固定间隔也锚定 Unix 纪元，便于冷启动后复算，首次安装以宿主明确给定的部署生效时间为下界，取不早于该下界的首个逻辑槽作为模板 Due。重启复用原 Due。首次安装窗口不执行生效时间之前的历史任务。要求多次执行安全，需外调时用显式步骤的 Wait。声明与普通 Job 的定义键共同查重。
- jobs 部署入口生成 `Kx.Generated.JobTable.InstallAsync(IJobScheduler scheduler,long effectiveUnixMs,KxContext context) : Task`。按租户授权后、ScheduleId 升序对缺失项逐一 PutScheduleAsync(revision:0)。增加 JobRuntime 实现的可选读取口 `IScheduleReader.ReadScheduleAsync(string scheduleId,KxContext context) : Task<(Schedule Value,long Revision,bool Disabled)?>`，安装时要求 scheduler 同时实现该接口，缺失报 execution.incompatible，零写。按 read 授权，读取类别 07 副本。安装前先读，已存在且声明与原模板一致则保留高水位、活跃实例和禁用状态，比较时只对同一部署清单冻结的 effectiveUnixMs 计算 Due。并发创建争用重读。不同模板报 execution.conflict，显式受权 PutScheduleAsync 携原 revision 才更新。部署移除声明不删除持久行，先 Disable。启动只装配，不隐式枚举租户或改写部署配置。模板提供已登记分区的安装事件、单次 Tick 和 Pump 调用，不构造常驻计时器。
- `Job(string definition,int version)` 标记具体类，`Step(int ordinal,string stepId)` 标公开或 internal 的非泛型实例 `Task<StepResult> Run(StepInput input,KxContext context)`，Schema 默认 1，Compensation 可引用原有反向步骤。`Chunk(int ordinal,string stepId,Type reader,Type writer)` 标在 Job 类上，首版每个分区作业限一个、必须在第一步，Schema 固定 1。Size 默认 50，范围 1..100。可设 `Type? Processor`，默认要求读写 T 相同，指定时须唯一匹配 IItemProcessor<T,U> 到 IItemWriter<U>。SkipInvalid 默认 false。Reader、Processor、Writer 和声明类均按具体类型补 Scoped 槽，显式同键绑定优先。生成 JobTable 的私有适配器、按定义名和数值版本排序的 Find、Ordinal 顺序的 StepBinding、独立 Schedule 模板表。与原 IJobStep 共享唯一序号和补偿检查。无 Boot 仍可手写 StepBinding。
- jobs 只合成一份 Scoped JobRuntime，多个接口指向同一实例，显式存储、准入与时钟优先；缺强读、时间窗、授权或唤醒能力不启用持久任务。构造器允许末参换为 `Func<KxContext,KxScope> openScope`，Root 重载转发 root.OpenScope。每次恢复重新授权开域。负例 `[Scheduled("watch", EveryMs=1000, CronUtc="* * * * *")]`、Size=101、异步 void、读写泛型不匹配均报 KXEXECUTION003。相同步号或调度 ID 报 001，反向环报 002。禁止从配置动态加载类型。改分片算法、步语义或布局须另发版本，保留旧 JobTable 项。

在有 KxApplication 的应用里，Execution 按 [组合输入](generators.md) 交给 App 的是原始声明、无键默认绑定和内部解析请求。由 Core 在 App 的槽工厂内调用 `Kx.Generated.JobTable.Create(…)`，返回 IJobDefinitions。参数按 Job 声明类、步骤类、定时方法所属类、分块组件及补偿类的具体闭合类型合并去重，按完整元数据名 Ordinal 排序，依次为 `Func<KxScope,T> resolve0` 等。没有显式绑定时为这些类型补 Scoped 槽。每个请求都作为内部入口保留对应槽，传入 `static scope => scope.Get(对应槽)`。JobTable 只在已重新授权的步骤域调用这些委托，禁止直接引用 App 私有槽、捕获 resolver、在建表时解析实例。如此 Health 的 IJobStore 取自步骤域，不与构建定义表形成构造环。Core 直接调用 JobTable 时声明对 Execution/@assembly 的 Requires，JobTable 只引用运行库与用户类型。无 App 时也可以显式传入相同委托。

模板显式绑定同分区 IAtomicStore、IRelay、IJobAccess、IResiliencePipeline、IIdSource 和 `Func<KxContext,KxScope>`。后者由 [Boot 请求门面](boot.md) 的 Scoped 工厂取得，本事件持有者以 host 和本分区资源创建，重新核验后为每次调用打开独立域并注入对应门面。JobRuntime 用此委托重载，由生成工厂显式构造。IJobScheduler、IJobWorker、IJobStore、IScheduleReader、IBatchProgress 均以 Scoped 工厂返回本域的 JobRuntime。部署、扫描与中继分别导出 Jobs、Worker、Relay，后两项声明为 `[KxExport("Worker",typeof(IJobWorker))]` 和 `[KxExport("Relay",typeof(IRelay))]`。以下三行分别属于三个已授权的事件，事件结束前必须等所有借用者退出。

```csharp
await JobTable.InstallAsync(App.Jobs(install), effectiveUnixMs, install.Context);
var claimed = await App.Worker(tick).TickAsync(16, tick.Context);
var pumped = await App.Relay(send).PumpAsync(16, send.Context);
```

### 一个分区的一次推进

1. Batch.Request 校验非空 sourceVersion、length≥0、分区号 0..p−1。用商和余数计算下文的左右界，禁止乘法溢出。初始 Payload 就是类别 08，next=start、两计数为 0、无输出或跳过项。启动时比对 JobId 与初始约束。首次取 Payload，Repeat 只取已提交的 Prior。空区直接 Advance，保存零进度页，不调用 reader 或 writer。否则取 `min(Size,end-next)`，请求一次不可变版本上的精确范围，返回条数不符报 execution.source_changed，禁止把短页当结束。
2. 按原序处理。仅 Processor 显式抛出的 `InvalidItemException(string code)` 可在 SkipInvalid 时按下文计数，其他异常不跳。第 11 个坏项使整页失败，保留原已提交偏移。Writer 只构造一项应用 Cell 写入描述，range 是包含跳过项的半开区间，items 仅含有效项。全跳过时不调 Writer。Key 禁用技术区，分区输出以受信定义固定的业务 Area 为限，生成声明可设 `string? OutputArea`，默认 batch.output。ExpectedVersion 服从 Put。复制后验证总预算，输出引用取 Key.Id（≤128 字节，Area 由定义固定），无输出保留旧引用。页大小不因争用或重试而自动改变。
3. 生成表构造运行库提供的封闭 `ChunkStep<T,U> : IJobStep`，只有这个内置适配器可在当前步骤实例内暂存已经复制的 ChunkWrite，返回普通 StepResult。运行器只向内置分块适配器取一次该副本，释放域后在原有步骤结果的同一 stage 增加一次可选业务 Put 和一次分区 Put。分区页首次 expectedVersion=0，以后强读页版本并核对其数据与 Prior 逐字节相等才可更新，缺失或不符报 execution.corrupt。版本冲突整组撤销，旧 fence 零输出。不得另开 Commit、绕过窗口或调用 JobLease.Require 再次核对正被 Put 的行。还未到 end 返回 Repeat，到达返回 Advance。分区 Cell 与对应步骤 Checkpoint.Data 均为完全相同的类别 08。跨域 Writer 不允许伪装成本地 Put，按原 IJobStep 使用 Wait(Effect)，保存原偏移，收到已验证业务确认后才推进。
4. IBatchProgress 由同一运行时按 read 验权后精确读取分区 Cell，未提交返回 null，跨租户拒绝。按分区分别汇总各自最新已确认计数，不承诺跨区瞬时快照。示例偏移依次 50、100、101，结束步骤不会抹掉最后一页。暂停、Retry、重新授权和丢回执都走已有状态机。诊断按定义、步骤与状态记录耗时、读数、成功数、跳过数、滞后与抢占冲突，仅在确认后发进度，拒绝正文、输出内容或任意源版本作为标签。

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
public enum Misfire { Skip, Coalesce, CatchUp }
public sealed record Schedule(string ScheduleId, JobRequest Template, string? CronUtc,
    long? EveryMs, Misfire Missed);
public interface IJobScheduler {
    Task<JobView> StartAsync(JobRequest request, KxContext context);
    Task<JobView> ChangeAsync(string jobId, long revision, Command command,
        long? dueUnixMs, KxContext context);
    Task<long> PutScheduleAsync(Schedule schedule, long revision, KxContext context);
    Task DisableAsync(string scheduleId, long revision, KxContext context);
    Task<JobView> ReconcileAsync(string jobId, string effectKey, KxContext context);
    Task<JobView> SignalAsync(string jobId, string effectKey, byte[] payload, KxContext context);
}
public interface IJobStore {
    Task<JobView?> GetAsync(string jobId, KxContext context);
    Task<Checkpoint?> ReadCheckpointAsync(string jobId, KxContext context);
    Task<IReadOnlyList<JobEvent>> ReadEventsAsync(string jobId, long after,
        int limit, KxContext context);
}
public interface IJobWorker {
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

### 持久桥公开约定

- 持久步骤的 Lease 由运行时封装同一租户、原子域、JobId、Job Revision、槽号、槽版本、Fence 与共同截止。瞬时执行为 null。仅原步骤调用内供可信适配器使用，不可持久化。调用者须使用运行时的同一 store。Require 校验分区、作用域与存活期，向本次 writer 添加 execution.job、execution.slot 的两项 RequireVersion 及唯一的 RequireWindow(fromInclusiveUnixMs,UntilUnixMs)。过期或空区间报 execution.stale。两行任一所有权或 Fence 改变均须升版本。独立写入者仍需自身的业务 CAS 和去重，任务恢复不会撤销已提交的外部记录。
- FindReply 的 version=null 取当前合同，显式版本只查原版。组合根冻结每个 Destination 的唯一当前版本与历史表，版本 1..65535，Source 用 Messaging 逻辑名代表已验证的来源策略。同版不可改变来源或空回复语义。缺合同的新 Wait 作为 invalid_result，旧记录缺绑定时报 execution.incompatible 并暂停。等待键永不换绑。先 AuthorizeAsync(jobId,"signal",context)，读取当前租户的持久关联，对照 JobId、键与原合同，再 AuthorizeReplyAsync 核实原主体授权、传输来源与该键的回复权限。未匹配或无权统一拒绝 execution.forbidden，查重前完成，禁止从正文读取来源。内置轮询也走该校验，由宿主为对应目标的 Relay 核对者提供受限来源，外部调用者不能自称 Relay。
- Response=null 表示只接单。零字节只在 AllowEmpty=true 时可作为业务回复。未许可的空回复报 execution.empty_reply，若仍在等此键则 CAS 转 NeedsReview，保留键、快照与核对时间，不重发。已结算键仍按原始信号字节判重。
- ReconcileAsync 按 reconcile 授权，强读当前等待关联和 Relay，Tick 复用同一判定。仅因该键的 reliability.needs_review 而处于 NeedsReview 时，若 Relay 已为 Accepted/null 且未取消，则 CAS 改回 Waiting、清该错误，Due=now+30000，追加 job.progress。原本暂停仅恢复 pausedFrom，cancelPending 保持原状。保留 waitKey 和快照，不发 Signal、不执行步骤。已是 Waiting 或尚无证据时显式核对只读返回，其他错误不清除。键不符报 execution.stale。竞争时重读后按现态判断。
- 步骤发现所需内层处理器暂缺且无新副作用时可抛 KxException，Error.Code=execution.incompatible、Retryable=false。运行时在普通异常分类前识别，按原租约暂停，释放槽、抵回本次 Attempt、写 job.paused，pausedFrom=Ready（反向取 Compensating），保留输入、Prior、最近快照、游标与已确认回执。无步骤记录和新意图。恢复前由宿主在 Resume 的附加授权操作 resume 中复查实际内层定义，不影响取消授权。数据损坏不得使用此路径。

外层审批等只读版本条件可在同一原子域使用 `writer.RequireVersion(new RecordKey("execution.job",jobId),view.Revision)`，先用 IJobStore 强读并验证状态。仅核对版本，禁止外部自行改写作业。

### 检查点读取与上层恢复

`ReadCheckpointAsync` 由 IJobAccess 每次按 read 重新核验主体和当前租户，强读最后一个已提交的 StepResult.State，返回包含独立 Data 副本的 Checkpoint。没有快照时返回 null，权限失败不能当作空快照。Wait、Complete、Fail 与其他步骤结果都在同一原子操作内保存检查点，Advance 后单独保留最后已提交步号供读取，下一步 Prior 仍为空。抢占、唤醒、过期、仅有暂存写集及 Unknown 结果均不得自行发布检查点。调用方用独立的新读确认。此接口供 [Harness](harness.md) 恢复已提交的 AgentEvent 快照，JobEvent 只表示调度元数据。

### EX28 · 按一组已授权作业查询运行状态

值班人从导入批次登记的 JobId 列表查看运行、暂停或待核任务。主包 `JobMonitor(IJobStore jobs,IClock clock)` 只借用本次作用域的受权读口，提供 `Task<IReadOnlyList<JobView>> InspectAsync(IReadOnlyList<string> jobIds,JobState? state,KxContext context)`。例如 `await monitor.InspectAsync(["load.1","load.2"],JobState.Running,verified)`。调用方限定为同一分区已有标识，首版不提供跨租户扫描，不能把当前可调度队列当作完整运行目录。

- 首次 await 前复制键，按原 JobId 规则整批校验，1..32 个，Ordinal 比较，重复即抛 ArgumentException。未知状态值同样拒绝。按输入顺序串行调用 GetAsync，逐项检查停止条件，复用现有 read 验权和强读。未找到的已授权键不返回，state 为空时返回全部非空视图，否则仅返回匹配状态。一次拒绝、取消、读失败即丢弃整份结果，不再继续取后续项。返回只读副本，不读取检查点正文或事件数据。
- 每条是独立读取时的 Revision，不承诺跨键同一时点。查询不得 Tick、收回租约、续期、重启或恢复作业。运维操作必须另走 ChangeAsync，使用选中行的 Revision 并重新授权，版本竞争后刷新列表，禁止按新版本自动重复原命令。恢复窗口内保留原 JobId，终态能重新查询。
- 需要某个分块作业的同版进度时调用 `Task<BatchObservation?> InspectBatchAsync(string jobId,int partition,KxContext context)`，返回 `sealed record BatchObservation(JobView Job,BatchProgress? Progress)`。要求 jobs 同时实现 IBatchProgress，否则抛 NotSupportedException。先按 JobId 规则和分区 0..255 校验，越界抛 ArgumentException。顺序强读 GetAsync、同实例 IBatchProgress.ReadAsync、GetAsync，每次独立 read 授权并检查停止条件。首读缺失返回 null。末读丢失或 Revision 改变报 execution.stale，丢弃本次进度，调用方另行刷新。进度存在时要求 Partition 匹配且小于 TotalPartitions，损坏报 execution.corrupt。两次视图同版才返回首视图和对应已提交进度，尚未落页时 Progress=null。每个作业和分区分别验收。

参照 [SimpleJobExplorer.findRunningJobExecutions](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/repository/explore/support/SimpleJobExplorer.java#L205-L216) 及 [testFindRunningJobExecutions](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/repository/JobRepositoryIntegrationTests.java#L41-L52)。保留 Spring Batch 查询与控制分离，限制为本分区给定的一批作业。

## 持久执行算法

`IAtomicStore` 的 Area 分为 `execution.job`、`execution.event`、`execution.step`、`execution.schedule`、`execution.slot`、`execution.partition`、`execution.definition`、`execution.effect`。记录使用显式版本前缀 1，网络字节序整数、u32 字节长度加 UTF-8 文本或原字节，nullable 用独立 0/1 标签，枚举按声明顺序从 0 编号，未知值拒读。复合键按 Reliability 长度前缀组合。Job 内保存最后已提交的步骤记录键、不可变定义标识、初始载荷、当前输入、优先级、状态、暂停前状态、步号、尝试、最近检查点、等待键、下一到期、租约截止、fence、是否补偿和反向游标。每次状态变化写 Job Cell（Version 即 Revision）和同版本事件 Cell（Number=Revision，Kind 为 `job.started`、`job.claimed`、`job.progress`、`job.waiting`、`job.resumed`、`job.paused`、`job.failed`、`job.review`、`job.compensating`、`job.completed` 或 `job.cancelled`；Data 只编码 StepId、Fence、Attempt 和可空 ErrorCode）。不得写入载荷。可按完整事件重建外部进度，恢复执行读取已提交状态，不重跑历史程序。

1. Start 用 `execution.start` + JobId 做 Operation 去重，Request 为完整规范化 JobRequest。相同输入返回相同初始视图，当前状态另查；相同 ID 不同输入报 `execution.conflict`。新建前须找到定义，否则 execution.incompatible 且零写入。普通与周期创建同事务插入类别 0b。立即或延期任务初态 Ready，首次 Revision=1、Fence=0、Attempt=0。消息入口 `IMessageHandler<JobRequest>` 仅在创建已确认或相同重复时 Ack。瞬时任务直接 await 同一 IJobStep、Attempt=1、Fence=0、Prior=null，限 Complete/Fail，不进入调度器，不得返回 Effect。
2. TickAsync(1..32) 对当前租户先处理至多 8 个到期 Schedule，再从 DueAsync 取最老 64 个候选，按每等待 60 秒优先级加 1、最高 9 降序，再按到期和 ID 升序。每个候选本轮最多推进一步，返回实际获得的 job 租约数。每租户每分区固定 4 个持久槽。一次 CAS 同时写 Job、可用 Slot 与事件，设 Running、Fence+1、Attempt+1、租约 30000ms，Due 为租约截止。到期槽可被新任务取得。抢占以 RequireWindow(max(所有被替换的旧租约截止，任务原 Due),新截止) 在存储端验证，恢复耗尽的终止写以旧截止为下界、无上界。过期任务恢复按旧 Revision 和新槽的当前版本分别 CAS，不修改已被其他任务占用的槽。Slot 保存 JobId、Fence、截止和版本，后续更新同时 CAS 两份记录防止过期所有者覆盖。无法获得不阻塞。实例内通过 Resilience 仅调用一次，限时 20000ms，剩余预算小于 1000ms 不抢占。租约仅用于排他推进，禁止直接在可能重做的步骤中执行无保护写入。
3. 退出时检查当前租约未到期、Slot 所有者和 Job Revision。每次持有者回写（包括失败、延期和步骤报告的暂停）同事务对 Job 和 Slot 按抢占后的版本 Put，且 RequireWindow(null,until)。以 [Reliability](reliability.md) 存储写权下的时钟判定，等于截止即 Conflict，整组零写。原操作已提交则查重优先。控制面主动撤租无需满足旧截止。存储无法验证窗口时报 reliability.atomic_unavailable，拒绝启用持久执行。以新操作 ID 提交 Job、事件、当前步骤进度（包括终态的最后检查点）、释放 Slot 和至多一个 Effect。每个物理提交由 IIdSource 提供独立非重复技术 ID，保持到结果核对结束。Unknown 或 PendingParent 不向调用方确认进度，用相同 Operation 核对，恢复时以强读的版本和租约为准。CAS 争用者读取现状后退出，不自动重算已过期的结果。超时或崩溃依赖下次到期重取，旧写者零推进。所有外部副作用由 Outbox 单独派发。
4. 首次执行步骤 Prior=null；Repeat 将新检查点留在本步并进入 Ready，下一次 Attempt 从 1 重新计。Advance 将检查点存入独立已完成步骤 Cell，步号加一、Prior 清空，向下一步传 State.Data。最后一步 Advance 等价 Complete。Complete 可提前结束。除 Wait 外 WakeUtcMs 和 Effect 必须均空。Fail 只带已登记错误码，转 Failed。未分类异常按失败处理。明确 Retryable 且无未决副作用的步骤故障按 1、2、4、8 秒持久延期，连续第 5 次失败转 Failed，崩溃取回同样受限。重试保留上次已提交检查点与输入。
5. Wait 只能选择绝对时间或一个 Effect。前者到点重新运行本步；后者原子写入等待键、类别 0c 和意图，Waiting 无直接执行资格。`SignalAsync` 要求已核实的预期来源和相同键，使用 `execution.signal` + Effect.Key 去重，记录结果为下次 Payload，设 Ready 并清等待键，保持 Prior。不同内容同键拒绝，原信号重投返回首次结果；入队 Accepted 不能当作业务完成。Relay 以 30 秒间隔由到期扫描核对，确认最终回复才 Signal，未确认且无法安全重投转 NeedsReview，拒绝自动重试。核对完成后允许上述可信 Signal。首次写入效果等待时同批写 Cell.Due=当前 UTC 毫秒+30000，WakeUtcMs 仍为空。Tick 到点先按 waitKey 强读 Relay，不抢步骤槽。Ready、Leased 或 Accepted/null 通常只按 Revision 续查至 now+30000，已核清接单时按 ReconcileAsync 恢复 Waiting。到期核对不重新发送意图。NeedsReview 或已确认未发的 Dead 进入 Job 的 NeedsReview，保留键和原检查点，等待明确处置；未获处置不得假造成功。扫描与 Signal 竞争由 Revision 判胜，失败侧重读。暂停中的效果等待保留 waitKey 和核对时间，只可核对和保存回执。此时有效 Signal 原子保存输入，清 waitKey 与 Due，置 pausedFrom=Ready，保持 Paused；核对发现 NeedsReview 时同样保留暂停并把 pausedFrom 改为 NeedsReview。Resume 重新验权后恢复该状态，Ready 的 Due 取恢复时刻。取消已生效或 cancelPending 的分支优先。
6. Pause、Cancel 与运行者竞争同一个 Revision，Pause 保存原状态并清租约（原 Running 恢复到 Ready），Resume 仅对 Paused 有效，Reschedule 只改 Ready 或定时 Waiting 的时间。Retry 仅允许无未决副作用且未补偿的 Failed，周期实例还须满足下文 activeJobId 条件，保持检查点，清失败计数。Cancel 进入 Cancelled，已确认的外部操作保留；有未决操作时写取消意图并转 NeedsReview，核对后仅记录结果并取消后续运行。Completed 与 Cancelled 永不重启。Compensate 进入 Compensating，从已完成步骤中逆序选择声明补偿者，按原步骤保存的检查点作为输入，持久保存已补偿位，每个补偿同样支持 Wait、Repeat 和 Effect，Complete/Advance 推进反向游标，补偿失败转 NeedsReview，全部结束为 Failed 且错误码 `execution.compensated`。不隐式跨库回滚。

### 调度和批处理

Schedule 每次变更 CAS 版本，0 只新建。CronUtc 与 EveryMs 必须恰有一个，后者≥1000，按初始 DueUnixMs 加自然倍数。Cron 固定 UTC 五段（分 0..59、时 0..23、日 1..31、月 1..12、周 0..6，0 为周日），支持 `*`、数字、闭区间、逗号并集和 `*/n`，日与周至少一项为 `*`。不接受秒、时区、DST、L/W/#、名称。装配期生成位集，对齐下个合法分钟，跳过不可用月、日、时，Gregorian 400 年内无解拒绝。首槽为不早于模板 Due 的首个匹配，后续严格大于前槽。

每槽 ID 固定 `s.<scheduleId>.<unixMs>`，保留这个前缀，模板 JobId 仅校验、运行时替换。Schedule 记录 nextSlot 和 activeJobId，当前实例未终止时不得重叠，恢复扫描跳过旧版本。到期只存在一个槽时执行；积压≥2 时 Skip 丢弃所有过期槽至首个未来槽，Coalesce 只取最新到期，CatchUp 按最早顺序补，每次扫描每个定义至多一个。创建实例与推进游标同一操作。Disable 只停止未来槽，不取消在途任务。重新启用不得复用已发槽，保留历史高水位。

批处理将不可变源版本、分区编号、下一条偏移、累计成功/失败数和输出引用放入检查点；每分区单独 Job，每次最多 100 条且受字节上限限制，通过 Repeat 续批。父任务为每个子任务构造稳定键并通过 Wait 交给幂等启动处理器，收到创建回执立即推进下一分区；全部创建后定时 Wait 汇合，按分区编号读取已提交进度。分区总数 1..256，分片范围按 `[floor(n*i/p),floor(n*(i+1)/p))` 计算。默认单条失败停止该分区。显式 `SkipInvalid` 的任务将不合法项索引及固定错误码随同检查点提交，最多跳过 10 条，第 11 条失败。跨原子域的批量写入必须通过幂等 Effect，只有确认后推进偏移。重启不重复已完成分区。

### 适配与成本

- Cloudflare 以 DO 为可发现的静态分区，`ICfAlarm` 每对象只维护最早到期时刻，完成扫描后重读最小值并设置或删除，发现并发更早任务立即重算。`CronTick` 每分钟轮巡已登记分区，补偿提交后设闹钟前崩溃、遗漏唤醒和重试耗尽。队列只是加速唤醒。`ICfWorkflow` 为独立选配唤醒后端，StartAsync 以稳定实例 ID 请求，未知结果先 GetStatusAsync，再按已核实状态 SendEventAsync 或 TerminateAsync；不转移 Job 确认权，不把外部 step 重试叠加为内部副作用重发。缺能力显式拒绝。常规 .NET 由宿主周期调用 Tick，无后台线程要求。
- `Kx.Execution.Streaming.IJobFeed.SubscribeAsync(string jobId,string? cursor,KxContext context)` 返回 `IAsyncEnumerable<StreamEvent<JobEvent>>`。ReadEventsAsync 的 after 独占、limit 1..64、按 Number 升序。每次订阅 Sequence 从 1 开始，持久编号用 JobEvent.Number，Cursor 是存储中与主体、租户、任务、过滤版本和编号绑定的稳定不透明 ID。按 [Streaming](streaming.md) 校验归属和过期。每次至多读 16 项，读到当前高水位正常结束，客户端持游标重新订阅。断连只停止读取，不能取消 Job。最小 Worker 不引入 Streaming 或任何云适配。

## 持久二进制协议 v1

`Execution` 负责所有外层编码。只有步骤实现解释 Checkpoint.Data 与输入字节，可在应用组合根选用 Kx.Serialization 的静态 JSON 映射；调度器永不把 BLOB 转成 JSON、Base64 或平台对象。每条记录起始两个字节为版本 `01` 和下表十六进制类别。类别必须与调用入口或 Area 相符。字段依次紧密排列，无内存对齐或尾部扩展。以下记号只表示字节布局。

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

`JobRuntime(IAtomicStore store,IRelay relay,IJobAccess access,IJobDefinitions definitions,IResiliencePipeline policy,IClock clock,IIdSource ids,KxRoot root)` 同时实现 IJobScheduler、IJobWorker、IJobStore、IScheduleReader 和 IBatchProgress。接口 `IJobDefinitions` 只公开 `IReadOnlyList<StepBinding>? Find(string definition,int version)`。生成与手工注册都返回冻结列表，`StepBinding(string StepId,int Schema,Func<KxScope,IJobStep> Resolve,string? CompensationId,int? CompensationSchema,Func<KxScope,IJobStep>? ResolveCompensation)` 为封闭记录，列表位置即普通步顺序，后三项全有或全无。使用授权后的上下文开作用域，等待用户代码及释放完成后才准提交结果。策略固定 MaxAttempts=1、TotalMs=AttemptMs=20000、并发与每租户上限均为 4、无排队，其余取默认。仅在预算足够且有计时能力时开始。读写缺授权先失败，运行恢复缺授权由可信控制面 CAS 暂停，发送端另核对当前授权。命令 CAS 不匹配报 `execution.stale`，不合法转移报 `execution.invalid_state`，禁止零行当成功。

| 事件 | 前置与写集 |
| --- | --- |
| ChangeAsync | revision 必须大于 0。仅 Reschedule 必有 dueUnixMs，其余必空。Pause 限 Ready、Running、Waiting、Compensating、NeedsReview；Running 同事务 CAS 释放所属槽，禁止清除已改属他人的槽。因 Pause 中止的未完成尝试不计业务失败，恢复时抵回本次 Attempt 增量。终态 Failed 只允许符合 Retry 条件的命令 |
| 定时 Wait | 写 Waiting、Due=WakeUtcMs、waitKey=null、当前输入不变、Prior 指新快照，清尝试数。到点直接参与抢占，无独立信号。暂停将原时刻存 pausedDue、清 Cell.Due；恢复时原值写回，到期可立即领取。pausedDue 只允许在 pausedFrom=Waiting 且无 waitKey 的 Paused 中非空 |
| 步骤返回 | 每种结果必须给出匹配 Schema 的 State，只有 Fail 带已登记非空错误码。错误组合转 Failed、`execution.invalid_result`，不保存无效快照或意图。Repeat 保持输入，Repeat、Advance 及有效 Signal 均清尝试数，Due=当前时刻。声明 Fail 为最终业务结果；仅抛出 Retryable 的 KxException 或可证无外调的超时进入延期。第 5 次租约崩溃到期直接写 Failed，不再抢第 6 次 |
| 反向运行 | 进入补偿时仅取已成功 Advance 的普通步，按倒序找具备补偿定义的下一项。首轮 Prior=null、Payload=对应成功检查点 Data。补偿重复或等待保持 reverseOrdinal 及 compensating=true。成功时只置该位 compensated，移向下一项，不覆盖正向成功引用。禁止嵌套 Compensate。补偿异常耗尽或显式 Fail 固定 NeedsReview，不能 Retry 普通步 |
| 等待未决效果 | LookupAsync 返回 null 视为丢失证据，暂停自动发送并报 `execution.missing_effect` 进入 NeedsReview。仅有最终业务结果的 Accepted 才能代发 Signal；Response=null 永远只接单，长度零仅在目标声明为空业务结果时才有效。Ready、Leased 只续查。NeedsReview 保留 waitKey 并每 30 秒核对，Dead 记录已证未发，保留键等待可信失败 Signal 或取消，不自动补发。人工 Resolve 后以同一等待键接续 |
| Cancel 与 Signal | 取消未决效果时 cancelPending=true、保留 waitKey 和最近检查点，取消优先于暂停或恢复。确认 Dead 或已核实的最终 Signal 只写 Cancelled、清租约/等待/标记/Due，保留结果在操作及效果记录，绝不再进入步骤。Signal 在鉴权后先按类别 0a 查重，重复即使已终态也返回最初视图，异载荷报 conflict。未匹配旧记录且键不符则拒绝 |

每次 Job 变更均有事件，定时轮询续期和 Reschedule 用 job.progress，Signal 或 Resume 用 job.resumed，重复请求不追加。事件 Number 取提交后的 Revision，普通步完成且游标前移时事件 StepId 和 Attempt 记实际执行步及其尝试次数，下一次 JobView 显示新游标。执行技术写入采用 Scope=`execution.transition`，Key 为 IIdSource 的唯一技术 ID，Request 为目标记录 Area、Id、期望版本与本次操作名（按 s、s、l、s），只用于该物理操作的核对，不得换写集复用。响应统一为类别 09 的 JobView，纯 Schedule 变更返回大端 l 新 Revision。新建 Schedule、改期和 Disable 独立授权，重复版本争用报 stale。

调度表以 nextSlot 表示尚未处理的逻辑时间，Cell.Due 仅为下一次检查时间。启用时二者均非空，禁用时均空。生成、更新和恢复用严格晚于 highWater 且不早于模板 Due 的最早有效槽，保留在途 activeJobId。高水位包含创建与 Skip 跳过的最后一槽。每次只对照当前时间计算最早、最新、下一槽，无逐毫秒枚举。先读 Schedule 再读 activeJobId，对相同 Schedule 版本 Put，若有前任还以 RequireVersion 核对该 Job。周期 Retry 从实例 ID 最后一个点切出时间并去掉 s. 前缀定位 Schedule，要求 activeJobId 仍指向该 Failed 实例，否则 execution.invalid_state。以同一事务 Put 原 Schedule（数据、检查时间不变，仅版本递增）、Ready Job 和事件。扫描与 Retry 竞争失败方重读，失去指向不能重试，禁止仅凭旧 Job Revision 复活。前任非终态时不消费槽，单次 CAS 仅把 Cell.Due 调至 now+1000，释放首批候选位置。完成、失败或取消的旧实例均算终止，读取后清 activeJobId 再按积压规则推进。新实例首次创建和相应 Schedule 更新共用一次提交。周期任务前缀 `s.` 禁止外部 Start，实例不再另写外部 start 操作键。周期无后续合法时刻则自动禁用。任一租约或续查时间运算越界拒绝写入，报 `execution.time_range`。

## 上游依据

2026-12-23 核对标签和 main。Spring Batch [v6.1.1](https://github.com/spring-projects/spring-batch/tree/20bdbb8cbccfc87355df27d0c56e6297626302eb) 的 [SimpleStepHandler.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/job/SimpleStepHandler.java)、[TaskletStep.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/step/tasklet/TaskletStep.java)、[SimpleStepHandlerTests.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/job/SimpleStepHandlerTests.java) 与 [PartitionStepTests.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/partition/PartitionStepTests.java) 所取文件在 main 同版。`testRestartCopiesPreviousExecutionContext`、`testRestartWhenSomePartitionsAlreadyCompleted` 及 [TaskletStepExceptionTests.java](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/step/item/TaskletStepExceptionTests.java) 的 `testCommitError` 对应 EX02/03/06。Quartz [v2.5.2](https://github.com/quartz-scheduler/quartz/tree/ed52d39452d156874afb2188c461ff0e7c90cae8) 后 main [CronTriggerImpl.java](https://github.com/quartz-scheduler/quartz/blob/25e4884408db5b862a86e202f0a526abb0f696aa/quartz/src/main/java/org/quartz/impl/triggers/CronTriggerImpl.java) 与新增 [TimeBrokerMisfireTest.java](https://github.com/quartz-scheduler/quartz/blob/25e4884408db5b862a86e202f0a526abb0f696aa/quartz/src/test/java/org/quartz/impl/triggers/TimeBrokerMisfireTest.java) 的 `cronTriggerCalculatesNextFireTimeFromSuppliedSchedulingTime` 对应 EX04，采用显式时间。Spring [v7.1.1](https://github.com/spring-projects/spring-framework/tree/e800fef560027f0508e7c82af2115d7efa446e13) 的 [CronExpressionTests.java](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/scheduling/support/CronExpressionTests.java) 提供短月与闰年边界，不承诺其六段语法。

Temporal .NET [1.23.0](https://github.com/temporalio/sdk-dotnet/tree/cf7091b0bc1514ee1a57961bc25cd5ac4c10603d) 的 main [WorkflowReplayerTests.cs](https://github.com/temporalio/sdk-dotnet/blob/90a14d25ed731a5e6b7c5249ec470640a13dbae9/tests/Temporalio.Tests/Worker/WorkflowReplayerTests.cs) 中 `ReplayWorkflowAsync_NonDeterministicRun_Fails` 对应 EX07 的版本拒绝与进度一致性校验，未实现 Temporal 代码重放。核实 [DO Alarm](https://developers.cloudflare.com/durable-objects/api/alarms/)、[Workflow 重试边界](https://developers.cloudflare.com/workflows/build/rules-of-workflows/) 与 workerd [v1.20261221.1](https://github.com/cloudflare/workerd/tree/d5599301371e2e0bc7232da1371eacdffb5c7d5f) 的 [alarm-retry-test.c++](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/alarm-retry-test.c%2B%2B)。STOR-5337 表明资源耗尽与单纯输出门失败可触发不同重试计数，EX09 必须独立观察宿主与任务尝试次数。
