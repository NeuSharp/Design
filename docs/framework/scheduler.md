# Kx.Scheduler · 从周期声明到单次唤醒

F36 / SC01。每分钟查一次状态只需要 `Kx.Scheduler` 与 [Core](core.md)。选用 [Spring 调度](https://docs.spring.io/spring-framework/reference/integration/scheduling.html) 的周期声明、触发时间与调用分离，宿主提供可验证的时间和唤醒事件。部署后要求跨实例排他、持久停用、重启补槽时显式装配 `Kx.Scheduler.Execution`。持久步骤会等待、延期或超时，单凭这些功能无需引入 Scheduler。

## 公开契约

```csharp
using Kx.Core;
using Kx.Scheduler;

public sealed class Probe {
    [Scheduled("watch", EveryMs = 60000)]
    public Task Observe(KxContext context) => Task.CompletedTask;
}
```

生成器可选。手写等价入口如下，clock、openScope 和 verified 来自宿主已授权分区，Probe 不持有跨事件资源。

```csharp
var watch = new Trigger("watch", EveryMs: 60000);
var local = new LocalSchedule(watch, 60001, clock, openScope,
    scope => new Probe().Observe(scope.Context));
var result = await local.TickAsync(verified);
```

Kx.Scheduler、Kx.Scheduler.Execution 各自声明唯一 `[assembly: AssemblyMetadata("Kx.Generation","1")]`。生成时只检查当前路径实际使用的运行库，未选桥不需安装或探测。

以下均属 Kx.Scheduler。时间均为 UTC Unix 毫秒，范围 0..253402300799999。ID 完整匹配 `[a-z][a-z0-9_.-]{0,31}`。

```csharp
public enum Misfire { Skip, Coalesce, CatchUp }
public sealed record Trigger(string ScheduleId, long EveryMs = 0,
    string? CronUtc = null, Misfire Missed = Misfire.Coalesce, long FromUnixMs = 0);
public sealed record Slots(long? Fire, long? HighWater, long? Next);
public sealed class UtcSchedule {
    public UtcSchedule(Trigger trigger);
    public long? First(long effectiveUnixMs);
    public Slots Select(long nextSlot, long nowUnixMs);
}
public sealed class LocalSchedule {
    public LocalSchedule(Trigger trigger, long effectiveUnixMs, IClock clock,
        Func<KxContext,KxScope> openScope, Func<KxScope,Task> invoke);
    public Task<Slots> TickAsync(KxContext context);
}
```

1. `ScheduledAttribute(string scheduleId)` 只标具体类可访问的非泛型实例方法 `Task M(KxContext context)`，每方法一个。公开可设属性与 Trigger 的后四项同名、同类型和默认值，另有 int Version=1，范围 1..65535。EveryMs=0 表示未设，已设须 1000..最大时刻，与非空 CronUtc 恰选一种。拒绝非法枚举。声明冲突报 KXEXECUTION001，签名、时间源或非法表达式报 KXEXECUTION003，手写等价错误在构造或参数检查时抛 ArgumentException，零调用。
2. CronUtc 限 256 个 ASCII 字节，五段各隔一个空格，分 0..59、时 0..23、日 1..31、月 1..12、周 0..6，0 为周日。每段允许单独的 `*`、`*/n`（1..该段宽度，从最小值起），或非空逗号列表，元素为数字或升序闭区间 a-b。数字仅十进制，可有前导零，区间不环绕，重复合并。日或周至少一段为字面 `*`。无秒、名称、宏、时区、DST 或 L/W/#。编译成位集，跳至匹配月、日、时、分，不按分钟遍历长积压。以 2000..2399 验证至少一个合法日期。First 取 ≥max(effective,From) 的首个整分钟匹配或 From+k×EveryMs（k≥0），超出时间域返回 null，不能溢出回绕。
3. Select 要求 nextSlot 为本规则的合法槽。未来槽返回 (null,null,nextSlot)。仅一槽到期时三种策略都执行。积压至少两槽，Skip 全跳，Coalesce 执行最后一槽，CatchUp 执行首槽。HighWater 为本次消费的最后一槽，含跳过，Next 严格取其后第一槽，耗尽为 null。间隔用差值整除计算，Cron 用反向位集求 ≤now 的末槽，再正向取后继，禁止按积压槽数循环。时钟回拨不能重置游标。
4. LocalSchedule 一实例只服务一个受信租户分区和一条规则，宿主按分区创建、复用和丢弃，禁止跨租户复用。首次调用在实例内绑定 context.TenantId（含 null），异租户拒绝。先检查停止条件。并发 Tick 用非阻塞单飞保护，重入抛 InvalidOperationException。每次选槽读一次时钟，不睡眠。无到期返回本次 Slots，已耗尽返回三项 null。Skip 只推进。应调用时开独立 scope，再检查停止，进入用户方法前推进本地游标，await 调用并 await 释放，最后释放单飞保护。开域前失败保留原槽，进入后异常或取消向上传播，不自动重试。无落盘，实例重建或多个实例可能重做，不用于不可重复写。记录定义、策略、调用或跳过数、滞后和异常类别，不记录主体。
5. 生成保留唯一 `Features/Execution` 和 `Kx.Generated.JobTable`。无持久标记时生成 `internal static IReadOnlyList<LocalSchedule> CreateLocal(long effectiveUnixMs,IClock clock,Func<KxContext,KxScope> openScope, …)`，后接按所属类完整元数据名 Ordinal 去重排序的 `Func<KxScope,T> resolve0` 等。按 ScheduleId 升序建立 LocalSchedule，调用时才解析 Scoped 实例。每个宿主事件按顺序 Tick，各自 await，首次异常中止本轮。没有作业则不发 IJobDefinitions、InstallAsync 或任何持久类型。与手写 Job 混用也只把显式持久项交给 Job 入口。

## 持久桥的公开契约

仅显式 `[assembly: Kx.Scheduler.Execution.DurableSchedules]`（无参、程序集级、限一次）将当前程序集的 Scheduled 全部切为持久模式，引用关系本身不启用。此时这些项不进 CreateLocal。下列类型归 Kx.Scheduler.Execution，桥直接引用 Core、Scheduler、[Execution](execution.md) 与 [Reliability](reliability.md)。桥不实现 Job 解释器或事务引擎。

```csharp
public sealed record Schedule(string ScheduleId, JobRequest Template, string? CronUtc,
    long? EveryMs, Misfire Missed);
public interface IScheduleReader {
    Task<(Schedule Value,long Revision,bool Disabled)?> ReadScheduleAsync(
        string scheduleId,KxContext context);
}
public interface IScheduleControl : IScheduleReader {
    Task<long> PutScheduleAsync(Schedule schedule, long revision, KxContext context);
    Task DisableAsync(string scheduleId, long revision, KxContext context);
}
```

- `ScheduleStore(IAtomicStore store,IJobAccess access,IClock clock,IIdSource ids)` 实现 IScheduleControl 与 Execution 的 IJobSource。按租户及 ScheduleId 调用 AuthorizeAsync，操作名固定 read、schedule.put、schedule.disable、schedule.scan，启动实例另按 jobId 做 start。读返回模板副本。0 版只新建，更新、禁用须当前正版本。相同版本并发一胜，其余 execution.stale。所有变更都保留既有高水位和在途项。复用 execution.transition 及类别 07 原行，只有本桥读写其内容，纯模板操作响应取新版本大端 i64。Schedule.Template 由 Execution 的 JobWire 编解码，Cron 时 EveryMs=null，间隔时 CronUtc=null。显式 Put 的模板 Due 是最早基准，间隔相位由此锚定。Disable 同事务置 disabled、清 nextSlot 和 Cell.Due。当前正 revision 的显式管理 Put（含重交相同模板）才可重新启用，严格在高水位之后重算第一个合法槽并同时写 nextSlot 与 Cell.Due；无合法槽仍禁用。禁用期间错过的槽继续按 Missed 处理，禁止重置高水位或删除在途实例。
- 生成持久模式时每个方法贡献同名同版定义、唯一 run 步、Schema=1，正常完成交空 Complete，按步骤域解析所属类，与普通定义共同查重。模板 JobId=ScheduleId，Payload 空、Priority=0，仅新装时 Due 用 From 和冻结部署时刻计算 First，时域耗尽报 execution.time_range。生成 `JobTable.InstallAsync(IScheduleControl control,long effectiveUnixMs,KxContext context) : Task`。应用导出 `[KxExport("Schedules",typeof(IScheduleControl))]`，安装调用 `await JobTable.InstallAsync(App.Schedules(install),effectiveUnixMs,install.Context)`。按 ID 升序先读再按 0 创建缺项。并发争用重读。已有行只用首次安装的 Template.DueUnixMs 作为候选 Due，校验不早于 From 且符合当前相位或 Cron，绝不按新部署时刻重新对齐。相位相同且 From 变化后仍覆盖原锚点，单凭 07 无法判别，生成定义变更 From 必须提升 Version，由发布清单比较原声明。其余模板按字段与载荷字节比较，相同则不写，保留原进度和禁用位。不同模板报 execution.conflict，由管理入口携 revision 显式替换。移除先 Disable，不删除行。分区安装事件与 Worker 独立，缺授权、强读、原子时窗或可恢复唤醒禁止就绪。
- 类别 07 固定 `01 07, s ScheduleId, d(Request), ?s CronUtc, ?l EveryMs, b Missed, b disabled, ?l highWater, ?s activeJobId, ?l nextSlot`。原始编码、主键、旧枚举次序使用 Execution 公开 v1 规则。ScheduleId 作键，检查模板与 ID、槽合法性、下界及高水位关系，旧 activeJobId 可属更新前规则。误把下一检查时间当成槽会跳过积压。Tick 调用 PollAsync 时从 execution.schedule 取到期前 8 行，按 Due、Id 顺序，读取前任用 IJobStore.GetAsync，缺引用报 execution.corrupt。按当前规则用模板 Due 作 From，Select 返回 Fire 时以模板副本替换 JobId 为槽 ID、DueUnixMs 为 Fire，其他字段原样复制。提交前检查 Fire 未被 highWater 覆盖，必须等于本轮选择结果。高水位仅在本次消费时更新，未耗尽时 Cell.Due 置为 Next。由 IJobLauncher 原子创建，禁止先 StartAsync 后写进度。Skip 或仅续查也走相同提交口。Retry 经 ReadRetryGuardAsync 返回同一记录的保版写集。
- 每槽 ID 为 `s.<scheduleId>.<unixMs>`，时间无前导零。Disable 不取消在途。定时导入不用 Scheduled 的空载荷方法。由应用直接安装一个 Schedule，Template 取 [Batch.Request](batch.md) 且模板 JobId 与 ScheduleId 相同。槽化只改外层 JobId、Due，Payload 保留模板原字节，Batch.Execution 在授权首步把内部进度绑定到实际槽 ID。两桥互不解析对方的载荷。规则所用 nextSlot 是未消费的首槽。重启复用原值，更新只按新规则重算未消费部分。按以下规则交接原 EX04、EX17、EX21、EX22、EX23、EX27 的调度验收。

调度表以 nextSlot 表示尚未处理的逻辑时间，Cell.Due 仅为下一次检查时间。启用时二者均非空，禁用时均空。生成、更新和恢复用严格晚于 highWater 且不早于模板 Due 的最早有效槽，保留在途 activeJobId。高水位包含创建与 Skip 跳过的最后一槽。每次只对照当前时间计算最早、最新、下一槽，无逐毫秒枚举。先读 Schedule 再读 activeJobId，对相同 Schedule 版本 Put，若有前任还以 RequireVersion 核对该 Job。周期 Retry 从实例 ID 最后一个点切出时间并去掉 s. 前缀定位 Schedule，要求 activeJobId 仍指向该 Failed 实例，否则 execution.invalid_state。以同一事务 Put 原 Schedule（数据、检查时间不变，仅版本递增）、Ready Job 和事件。扫描与 Retry 竞争失败方重读，失去指向不能重试，禁止仅凭旧 Job Revision 复活。前任非终态时不消费槽，单次 CAS 仅把 Cell.Due 调至 now+1000，释放首批候选位置。完成、失败或取消的旧实例均算终止，读取后清 activeJobId 再按积压规则推进。新实例首次创建和相应 Schedule 更新共用一次提交。周期任务前缀 `s.` 禁止外部 Start，实例不再另写外部 start 操作键。周期无后续合法时刻则自动禁用。任一租约或续查时间运算越界拒绝写入，报 `execution.time_range`。

### 旧记录交接

复用原区名、键、版本和类别，不复制或清空行。以下字段顺序紧密排列，b、h、l 依次是无符号 8 位、无符号 16 位、有符号 64 位，整数均大端。布尔只取 00 或 01，枚举按声明从 0 起。s 和 d 均为大端 u32 字节数加原内容，s 必须严格 UTF-8、无 BOM、无规范化。?X 用 00 表示空，01 后紧随 X 表示有值。先校验剩余长度和字段上限再分配，截断、溢出、尾部或不合法标签均报 execution.corrupt，未知版本或类别报 execution.incompatible，保留原行且零写入。d(Request) 含完整 01 01 头，用 JobWire.EncodeRequest 和 DecodeRequest 处理。Missed 顺序 Skip=0、Coalesce=1、CatchUp=2。原 07 升级时先停止旧扫描者，核对每个游标、模板、检查时间和在途关联，由新桥按原 Version 继续，回退禁止重建低水位。

### SC06 · 多入口补扫

同一受信租户、计划和资源的持久 07 只有一个。普通请求按 IScheduleControl 安装后，宿主确认提交并调用 [JobAlarm.RefreshAsync](execution.md)。云事件可选的 Alarm、Cron 和队列提醒都要落入已登记分区，在各自事件域重建同一 JobRuntime 和 ScheduleStore，检查授权、停止与实际剩余预算，再走 IJobWorker.TickAsync。Cron 传入的计划时间和消息到达顺序只用于诊断。不得用旧事件的时间重新算 Fire 或在入口直接运行 Scheduled 方法。常规宿主仍可只调 TickAsync，单机 LocalSchedule 保持原语义。持久桥不引用云端或消息实现。

以 `ScheduleId=w`、EveryMs=10000、模板 Due=10000、Coalesce、highWater=null、nextSlot=10000、07 版本 7 为初态。多个 Worker 在 now=35000 看见相同游标，唯一胜者写 `s.w.30000`、首事件、定义与 07 版本 8，activeJobId 指向该实例，highWater=30000、nextSlot=Due=40000。败者只重读，不把 stale 当成另一次触发。创建提交后、设置下一闹钟前退出，后继先查持久最小到期，由 Cron 补扫。若 Job 是过期 Running，按原实例的步骤租约恢复，不能让下一槽代替它。

| now | 持久观察与选择 |
| --- | --- |
| 40000 | 前任仍 Waiting 或 NeedsReview，只顺延检查时间到 41000。highWater、activeJobId、nextSlot 保持 |
| 39000 | 即使旧事件声称已到 50000，检查时间未到，零提交 |
| 61000 | 前任已终态，从未消费槽 40000 开始。Coalesce 只创建 60000，Skip 消费至 60000 但零创建，CatchUp 只创建 40000。三组分别用相同初态验收 |
| 61000 再触发 | CatchUp 若新前任未结束，不再创建 50000。前任已终态才可在新一轮领取下一槽 |

时间选择不消耗步骤重试预算。一次扫描同计划最多选一槽，过载只留下积压，不调高并行度。报告到期滞后、跳过数、前任阻塞次数和争用次数。撤销入口权限先禁新安装和扫描，保留 07 及在途任务。恢复后按原模板和高水位重算，禁止降级至会遗失游标的本地入口。

对照 Temporal [缓冲重叠处理](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/worker/scheduler/buffer.go#L57-L92) 与 [前任运行时保留全部候选](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/worker/scheduler/buffer_test.go#L94-L102)。Kx 通过 nextSlot 隐式保留积压，前任终止后再做 Misfire 选择，不维护无限队列。

## 行为依据

[ScheduledAnnotationBeanPostProcessor.java · processScheduledTask](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/main/java/org/springframework/scheduling/annotation/ScheduledAnnotationBeanPostProcessor.java#L392) 与 [ScheduledAnnotationBeanPostProcessorTests.java · fixedRateTask](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/scheduling/annotation/ScheduledAnnotationBeanPostProcessorTests.java#L117) 验证声明只登记一次。[CronExpression.next](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/main/java/org/springframework/scheduling/support/CronExpression.java#L229-L250) 和 [leapYearSpecificDate](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/scheduling/support/CronExpressionTests.java#L412-L423) 用于核对排他后继和闰年。[CronTriggerImpl.java · updateAfterMisfire](https://github.com/quartz-scheduler/quartz/blob/25e4884408db5b862a86e202f0a526abb0f696aa/quartz/src/main/java/org/quartz/impl/triggers/CronTriggerImpl.java#L394) 与 [TimeBrokerMisfireTest.java · cronTriggerCalculatesNextFireTimeFromSuppliedSchedulingTime](https://github.com/quartz-scheduler/quartz/blob/25e4884408db5b862a86e202f0a526abb0f696aa/quartz/src/test/java/org/quartz/impl/triggers/TimeBrokerMisfireTest.java#L46) 提供可注入观察时刻的积压参照。Kx 的 Coalesce 保留最新到期槽的身份，禁止改用当前时间代替。
