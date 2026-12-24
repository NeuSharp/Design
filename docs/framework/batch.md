# Kx.Batch · 分页处理与持久重启

F37 / BA01。导入 101 项，每次至多 50 项。按 [Spring Batch](https://docs.spring.io/spring-batch/reference/step/chunk-oriented-processing.html) 分开读取、处理、输出和提交。只做有限页变换时只引用 `Kx.Batch` 与 [Core](core.md)。要让进度与业务输出一起持久化才加入 `Kx.Batch.Execution`，直接依赖 Batch、Core、[Execution](execution.md) 和 [Reliability](reliability.md)。无定时器、无 Scheduler、无云 SDK。按区批作业也能由普通一次性请求启动。

Kx.Batch、Kx.Batch.Execution 各自声明唯一 `[assembly: AssemblyMetadata("Kx.Generation","1")]`。生成时只检查当前路径实际使用的运行库，未选桥不需安装或探测。

## 公开契约

以下属 Kx.Batch。Reader 返回指定不可变版本的精确范围，处理器是纯函数，输出由宿主显式接收。主包无数据库键、无作业表。

```csharp
public sealed record ChunkRange(string JobId, int Partition, long Start, long End);
public sealed record Skipped(long Index, string Code);
public sealed class InvalidItemException(string code) : Exception {
    public string Code { get; } = code;
}
public interface IItemReader<T> {
    Task<IReadOnlyList<T>> ReadAsync(string version, long start, int count, KxContext context);
}
public interface IItemProcessor<T,U> { U Process(T item); }
public sealed record PageState(string JobId, string SourceVersion, int Partition,
    int TotalPartitions, long Start, long End, long Next, long Succeeded,
    IReadOnlyList<Skipped> Skipped);
public sealed record Page<U>(ChunkRange Range, IReadOnlyList<U> Items, PageState After);
public interface IPageSink<U> {
    Task WriteAsync(ChunkRange range, IReadOnlyList<U> items, KxContext context);
}
public static class Pages {
    public static PageState Start(string jobId,string sourceVersion,long length,
        int partition = 0,int totalPartitions = 1);
    public static Task<Page<U>> ReadAsync<T,U>(PageState before,int size,bool skipInvalid,
        IItemReader<T> reader,IItemProcessor<T,U> processor,IClock clock,KxContext context);
    public static Task<PageState> CopyAsync<T,U>(PageState before,int size,bool skipInvalid,
        IItemReader<T> reader,IItemProcessor<T,U> processor,IPageSink<U> sink,
        IClock clock,KxContext context);
}
```

以下循环用于内存预览。以内存输出做预览，reader、processor 和 sink 为上述三个接口的实例。

```csharp
var cursor = Kx.Batch.Pages.Start("load.7","s7",101);
while (cursor.Next < cursor.End)
    cursor = await Kx.Batch.Pages.CopyAsync(cursor,50,false,reader,processor,sink,clock,verified);
```

1. JobId 为 1..64 个 `[A-Za-z0-9_.~-]`，Pages.Start 与 Batch.Request 拒绝保留前缀 s.。ReadAsync 与 CopyAsync 可处理形如 `s.<scheduleId>.<unixMs>` 的已绑定 PageState，scheduleId 完整匹配 `[a-z][a-z0-9_.-]{0,31}`，从最后一点分出规范无前导零的 UTC 毫秒，0..253402300799999。这只授予纯分页能力，不授予作业启动权。sourceVersion 为严格 UTF-8 1..128 字节，length 为 0..Int64.MaxValue，p=TotalPartitions 为 1..256，i 为 0..p−1。用 `q=length/p,r=length%p,b(i)=q*i+(r*i)/p`，整数向下取整，范围 [b(i),b(i+1))。初始 Next=Start、Succeeded=0、Skipped 为空。每次读前复核所有字段，0≤Start≤Next≤End，Succeeded 非负且等于 Next−Start−Skipped.Count，跳过表最多 10，索引严格递增且在已处理范围内。禁止用溢出的 length*i。手写参数、Size 超出 1..100 或状态非法在读前抛 ArgumentException。
2. ReadAsync 首个 await 前复制状态和跳过表。读前、每次处理前和输出前调用 context.ThrowIfStopped(clock)。取 min(size,End−Next)，空页返回空范围和原状态副本，零读取。非空只读一次，Count 必须完全匹配，少或多均报 batch.source_changed，处理器零调用。按索引顺序处理，元素按不可变值约定，集合只读副本。只有处理器抛 InvalidItemException、Code 匹配 `[a-z][a-z0-9_.-]{0,63}` 且 skipInvalid=true 才按绝对索引计入累计坏项。第 11 项报 batch.skip_limit，整页失败。其余异常和取消原样传播。页面 Range 含跳过项，Items 排除它们，After.Next 是排他尾界。调用者持有的 before 不变。
3. CopyAsync 在 ReadAsync 成功后仅对非空 Items 调用一次 sink，成功后返回 After。失败不返回新位置，不能据此推断外部写入未发生。只用于内存或能按 JobId、分区和范围验证重复的接收端。遇到未知写结果先核对，禁止无条件重送。非持久预览可用循环，受限事件只做单页。持久桥只调用 ReadAsync，不用 CopyAsync 先刷外部结果。

## 持久桥的公开契约

Kx.Batch.Execution 拥有 ChunkAttribute、ChunkStep、Batch.Request、BatchProgress、IBatchProgress、BatchMonitor 与同库 writer。例中 `Pages` 为业务 writer 类型，与上节静态类同名时通过 `Kx.Batch.Pages` 调用分页函数。这里的 Job、Step 属 Execution。

```csharp
using Kx.Core;
using Kx.Batch;
using Kx.Batch.Execution;
using Kx.Execution;
using Kx.Reliability;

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

```csharp
public sealed record ChunkWrite(RecordKey Key, long ExpectedVersion, byte[] Data);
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

应用在可信分区显式导出 IJobScheduler 为 Jobs，IBatchProgress 为 Progress。

```csharp
var request = Batch.Request("load.7", "load", 1, "s7", 101);
var created = await App.Jobs(scope).StartAsync(request, scope.Context);
var page = await App.Progress(scope).ReadAsync(created.JobId, 0, scope.Context);
```

- Batch.Request 先调用 Kx.Batch.Pages.Start 取得初始状态，以类别 08 编码为 JobRequest.Payload，Next=Start、成功数和失败数均为 0、跳过表为空、OutputRef=null。定义名、版本、优先级和 Due 由 JobWire.EncodeRequest 做同一校验，重投必须保持相同初始字节。仓库只持有该输入副本，后续进度仅从已提交的 Prior 读取。
- 定时分区由应用给 Schedule 配置 `Batch.Request("load","load",1,"s7",101,dueUnixMs:10000)` 等模板。首步私有适配只在非空运行时 Lease 下读取 StepInput.JobId。普通实例须等于初始 08.JobId。若为保留槽号，则解析并核对其中 scheduleId 等于初始 08.JobId，先校验模板为零进度，再复制初始状态只替换 JobId 为精确槽号。JobRequest 原载荷不变。每轮均复核绑定，续页 Prior、分区键、PageState、ChunkRange、OutputRef 归属和进度查询只认实际实例，错号报 execution.corrupt，零调用。外部 StartAsync 不能提交槽号。无须读取 07。
- `ChunkAttribute(int ordinal,string stepId,Type reader,Type writer)` 标在具体 Job 类上，每版至多一个且限第一步。Schema=1。公开可设 int Size=50，bool SkipInvalid=false，Type? Processor=null，string? OutputArea=null（实取 batch.output）。无 Processor 时 T=U，生成恒等处理器。否则检查 IItemReader&lt;T&gt;、IItemProcessor&lt;T,U&gt;、IItemWriter&lt;U&gt; 唯一闭合匹配。按已有 Execution/JobTable 的 StepBinding 入口和编号登记，所有者和组件按具体类型补 Scoped 槽，显式同键实现优先。序号冲突报 KXEXECUTION001，类型、签名或值错误报 KXEXECUTION003。声明仅生成解析委托，运行前不构造组件。JobTable.Create 的具体组件委托之后固定追加 `Func<KxScope,IAtomicStore> store, Func<KxScope,IClock> clock`，只传一次，取当前步骤域实例。算法、输出区、跳过策略或页大小变化须升 Job 版本，旧定义保留至排空。
- `ChunkStep<T,U>(IItemReader<T> reader,IItemProcessor<T,U> processor,IItemWriter<U> writer,int size,bool skipInvalid,string outputArea,IAtomicStore store,IClock clock)` 为 sealed，实现公开 IJobStep 与 IStagedStep。只在 Lease 非空且 Partition 数据合法时运行。首次从 Payload、续页从 Prior 取类别 08，校验源、分区边界和初始约束。batch.source_changed 与 batch.skip_limit 分别转 execution.source_changed、execution.skip_limit，不发输出。Writer 只同步构造至多一个有版本条件的业务 Put，不进行 I/O。仅允许绑定的 OutputArea，排除所有技术区。Key.Id 至多 128 字节。有输出的页将 OutputRef 写为 ChunkWrite.Key.Id 原值，不含 Area 或编码前缀。Area 来自同版本冻结定义，全跳过或空页不调用 Writer，沿用上一输出引用（无则 null）。成功时 State.Data 与分区 Put.Data 为相同字节。未到 End 返回 Repeat，否则 Advance，空分区也提交零进度。永不向调用者提前报告进度。
- 使用 `StepBinding` 的可选 Writes 许可，分区键由 `JobId + partition` 按 Reliability 十进制长度前缀连接。首次要求不存在，续页按原键强读并逐字节比较 Prior。首次已有、续页缺失或内容不同时先强读 `store.ReadAsync(new RecordKey("execution.job",input.JobId),context)`，Cell.Version 与 input.Lease.JobRevision 不等报 execution.stale，已缺行或仍同版报 execution.corrupt。均零输出，禁止以 Fence 代替 Version。一次性 TakeWrites 交还分区页和可选输出，原子提交由 Execution 负责。不得在提交前调用另一次 Commit 或 JobLease.Require，不能抢先刷输出。预算与所有步骤写集合计，超限不自动缩页。每次恢复重验身份，不持有跨事件 reader、事务或 scope。
- 复用 execution.partition 类别 08，固定 `01 08, s JobId, s sourceVersion, h partition, h totalPartitions, l start, l end, l next, l succeeded, l failed, ?s outputRef, b skippedCount` 后跟 skippedCount 组 `l index, s errorCode`，failed=skippedCount，Due=null。字段编码见 Execution 公开 v1 契约。整个载荷限 32768 字节，缺页、计数不符、非法索引或尾字节报 execution.corrupt，未知版本报 execution.incompatible。无 DTO、连接句柄或跳过原文。双读发布时不得修改旧版本缩放或分区算法。禁用桥前排空或将仍有旧定义的作业暂停并保留所有页。
- `ProgressStore(IAtomicStore store,IJobAccess access)` 实现 IBatchProgress，每次按 read 重新验权，按 JobId 和 partition 强读单页，未提交为 null，跨租户拒绝。末步不会抹掉最后一页。监控只在确认后记录进度，按定义、步骤、状态计耗时、读数、成功、跳过、冲突和滞后，禁止用输出或任意源版本做标签。

### 分区协同与同版观测

- 每个分区一个稳定子 JobId，单独提交，可独立并行。多区模板取 1..48 字符父 ID，子 ID 用 `<parent>.p.<i>`，Effect.Key 用 `<parent>.start.<i>`，由父任务逐号发 Wait(Effect) 交给幂等启动端，载荷用 JobWire.EncodeRequest。独立启动端对 StartAsync 确认返回的初始视图调用 JobWire.EncodeView 作为 EffectReply.Response。父步用 JobWire.DecodeView 解码已授权信号，核对等待键、对应子 ID、Ready、首步名、Revision=1、Fence=0、初始 Due、无错误。错误来源拒收；已入账的错号或非法 09 报 execution.invalid_result，不前移、不用同键重发，交人工核查。只认已验证来源返回的对应 JobView 创建回执，Accepted/null 留在 Waiting。确认后写入下一分区号，全部启动后用定时 Wait 每 30000ms 读一轮，每次最多 16 个 Job，按号续游标。已完成分区不再启动，暂停或待核状态保留汇合，Failed 或 Cancelled 终止父作业并报 execution.partition_failed。只累加已完成区，全部完成且 Next=End 方可 Complete。父检查点 Schema=1，数据顺序为大端 u16 已确认启动数、u16 当前汇合号、i64 累计成功数、i64 累计跳过数，未完成区停在当前号，不提前累加。跨域输出另用显式 IJobStep 以稳定键 Wait，确认前保存原偏移，只在可信业务回执到达后推进。禁止把跨域操作当作同库 Writer。
- `BatchMonitor(IJobStore jobs,IBatchProgress progress)` 提供 `Task<BatchObservation?> InspectBatchAsync(string jobId,int partition,KxContext context)` 与 `sealed record BatchObservation(JobView Job,BatchProgress? Progress)`。两个端口来自同一授权域和存储。JobId、分区 0..255 先校验，越界抛 ArgumentException。依次强读 GetAsync、ReadAsync、GetAsync，各自验权并检查停止。首读 null 直接返回 null，末读消失或 Revision 改变报 execution.stale 并丢弃结果。页的 Partition 必须一致且小于 TotalPartitions，否则 execution.corrupt。同版才返回，尚未落页时 Progress=null。无跨分区瞬时快照。保留 EX28 全部混读负例。

### 旧记录交接

复用原区名、键、版本和类别，不复制或清空行。以下字段顺序紧密排列，b、h、l 依次是无符号 8 位、无符号 16 位、有符号 64 位，整数均大端。布尔只取 00 或 01，枚举按声明从 0 起。s 和 d 均为大端 u32 字节数加原内容，s 必须严格 UTF-8、无 BOM、无规范化。?X 用 00 表示空，01 后紧随 X 表示有值。先校验剩余长度和字段上限再分配，截断、溢出、尾部或不合法标签均报 execution.corrupt，未知版本或类别报 execution.incompatible，保留原行且零写入。类别 08 开头两个字节是十六进制 01 08，JobId 与 partition 按 “十进制字符数_段值” 拼接，整数段不补零。例如 load.7 的第 0 区键为 `6_load.71_0`。分区首次提交 Version=1，后续跟随 Cell 版本递增。旧库切换时逐项比对 08 与对应最后一次分块步骤的 State.Data，末步完成不改变分区页。

### BA06 · 分区先后完成与孤儿恢复

沿用现有父步骤与 BatchMonitor。父检查点的“当前汇合号”取 0 起的第一个未累计分区。所有启动得到合法 09 之前，当前汇合号、累计数均为 0。完成数严格取已连续确认的区间 [0,当前汇合号)。一轮从该号开始按序 await InspectBatchAsync，最多 16 个。只有同版 Completed 且页号、总分区数、SourceVersion、Start、End 与初始分区相符、Next=End、成功与跳过之和恰等本区长度，才累加并前移。已确认完成却缺页、越界或累计溢出报 execution.corrupt，零新检查点，隔离受损记录。跨修订只丢本轮观察，下一轮从已提交号再读。先完成的后续区无需重跑，也不能填补前面的缺口。

| 三个子任务均已确认启动，源 s7 长 6，每区 2 项 | 下一次父检查点 Data，固定 20 字节 |
| --- | --- |
| 2 已完成，0 未完成 | `0003000000000000000000000000000000000000` |
| 0 已完成且跳过 1，1 仍在运行 | `0003000100000000000000010000000000000001` |
| 1 和 2 均成功且未跳过 | `0003000300000000000000050000000000000001` |

- 已有启动意图而父尚无回执，只核对原效果，须由原启动端按相同请求查重取回初始 09。当前 JobView 不能合成首次响应。若子已执行而父失联，子提交仍有效。父恢复从已提交游标重读，未收到授权确认前不累计。09 已确认却查不到子时先核验资源与租户，仍缺视为损坏，禁止重建空子任务。暂停、取消父任务不隐式撤销独立子任务或外部输出。需要终止子时授权控制者按清单逐个 ReadStatusAsync、ChangeAsync(jobId,revision,Command.Cancel,null,context) 和复查 CancelPending，保留已提交页，竞争后重新判断，未决意图交既有核对流程。
- 旧持有者在读取、构造输出或提交回执之前失联，后继只根据已提交 08 与 03 选择下一页。心跳、临时输出、内存页计数均没有写权。分区内恢复依赖同资源强读与原租约 CAS。资源不同的子任务由上层提供指向已核验分区的组合适配，单区 08 只由当地运行器写，父只消费已确认的观察。普通多区 Batch 不安装跨分片控制器，不在 Batch 中另建依赖图或跨库事务。

参照 Temporal [完成前缀记账](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/worker/batcher/activities.go#L150-L166) 和 [第 3 页先结束的恢复测试](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/worker/batcher/activities_test.go#L1774-L1815)。Kx 以持久子进度和父检查点保留同一前缀约束。

## 行为依据

[ChunkOrientedStep.java · doRead](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/step/item/ChunkOrientedStep.java#L913) 与 [ChunkOrientedStepTests.java · testReadNoMoreThanAvailableItemsInSequentialMode](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/step/item/ChunkOrientedStepTests.java#L199) 对照有限末页。[doSkipInProcess](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/step/item/ChunkOrientedStep.java#L1034-L1042) 与 [testProcessSkipCountAccuracyInSequentialMode](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/step/item/ChunkOrientedStepTests.java#L577-L612) 对照累计跳过。[ChunkOrientedStep.java · doWrite](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/step/item/ChunkOrientedStep.java#L1133) 与 [ChunkOrientedStepTests.java · testItemStreamUpdateStillOccursWhenChunkRollsBack_bugReproduction](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/step/item/ChunkOrientedStepTests.java#L424) 按回滚时零更新的断言裁定进度。[PartitionStep.java · withCompletedPartitions](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/main/java/org/springframework/batch/core/partition/PartitionStep.java#L150) 与 [PartitionStepTests.java · testRestartWhenSomePartitionsAlreadyCompleted](https://github.com/spring-projects/spring-batch/blob/c6d67d9c8cf287f4f86932c6593f58d29c0b41f6/spring-batch-core/src/test/java/org/springframework/batch/core/partition/PartitionStepTests.java#L278) 对照重启后继续汇合已完成分区。Kx 限制读写页长，按确认的偏移与版本恢复。
