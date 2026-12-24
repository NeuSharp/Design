# Kx.Parallel · 跨 Worker 的分片、归并和增量重算

**PL01 · F40 · E23。** CRM 应用登记一次按客户号奇偶分组的金额规则。作业从指定快照切出 50、50、1 行，即使第二片丢回复或最小片先完成，读端也只看见完整的 5151。将第 51 行金额从 51 改为 61 后，用新快照发起第二次运行，复用首尾两片，只换中间片及受影响的归并结果，得到 5161。原结果仍可按原键读取。相同租户重复提交相同运行只返回同一个进度。

只做分片预览和纯计算时安装 `Kx.Parallel`，直接引用 [Core](core.md)。要持久运行才加 `Kx.Parallel.Execution`，直引 Core、Parallel、[Execution](execution.md)、[Reliability](reliability.md)、[Messaging](messaging.md)。Worker 应用另选 `Kx.Parallel.Cloudflare`，直引 Core、Parallel、Parallel.Execution、Cloudflare.Runtime、Messaging、Messaging.Cloudflare、Providers、Providers.Cloudflare、Execution、Reliability。命名空间与包名一致。三个程序集各有一条 `[assembly: System.Reflection.AssemblyMetadata("Kx.Generation","1")]`。不需要中心常驻进程、线程池、JVM、数据库路由插件、计费系统或云管理令牌。按页写业务表用 [Batch](batch.md)，这里的操作者只变换数据，不直接对外生效。

## 公开契约

以下为公开 C# 声明，类成员省略实现。BCL 用 System、System.Collections.Generic、System.Threading.Tasks。主包只额外导入 Kx.Core。枚举从零连续。每个入口在第一次异步让出前冻结可变参数，数组、嵌套集合和结果逐层复制。注册表、时钟、端口、算子为借用引用。禁止跨事件持有上下文和绑定。

```csharp
public sealed record ParallelSnapshot(string Id, long Rows, string Digest);
public sealed record ParallelStage(string Id, string Rule, int Version,
    IReadOnlyList<string> Inputs, int Buckets);
public sealed record ParallelLayout(string Name, int Version,
    IReadOnlyList<ParallelStage> Stages, int ChunkRows, int FanIn);
public sealed record ParallelRequest(string RunId, string Name, int Version,
    ParallelSnapshot Snapshot, string? BaseRunId = null);
public sealed record ParallelBounds(int Active, int PageBytes, long BufferBytes,
    long ReadBytes, long WriteBytes, int Subrequests, int MaxSplits, long MaxTasks);
public sealed record ParallelSlice(long First, long End);
public sealed record ParallelRow(string Input, long Index, string Key, byte[] Value);
public sealed record PartialValue(string Key, byte[] State);
public interface IParallelRule {
    IReadOnlyList<PartialValue> Map(ParallelRow row);
    byte[] Merge(string key, ReadOnlyMemory<byte> left, ReadOnlyMemory<byte> right);
}
public sealed class ParallelPlan {
    public ParallelPlan(ParallelLayout layout, ParallelBounds bounds,
        IReadOnlyDictionary<string,IParallelRule> rules, IClock clock);
    public ParallelLayout Layout { get; }
    public ParallelBounds Bounds { get; }
    public string Digest { get; }
    public long Count(long rows);
    public ParallelSlice Slice(long rows, long ordinal);
    public int Bucket(string stage, string key);
    public IReadOnlyList<PartialValue> Map(string stage, IReadOnlyList<ParallelRow> rows,
        KxContext context);
    public IReadOnlyList<PartialValue> Merge(string stage,
        IReadOnlyList<IReadOnlyList<PartialValue>> ordered, KxContext context);
    public static byte[] Encode(IReadOnlyList<PartialValue> sorted);
    public static IReadOnlyList<PartialValue> Decode(ReadOnlyMemory<byte> bytes);
}
public sealed record ParallelAttempt(string RunId, string OperationId, string AttemptId,
    string? ParentAttemptId, long AtUnixMs, long UntilUnixMs, long Rows,
    long ReadBytes, long WriteBytes, int Subrequests);
public enum AttemptAdmission { Waiting, Granted, Started, Replay, Denied, Unknown }
public enum AttemptEnd { Aborted, Completed, Failed, Unknown }
public sealed record ParallelUsage(ParallelAttempt Attempt, AttemptEnd End, long? Rows,
    long? ReadBytes, long? WriteBytes, int? Subrequests);
public interface IParallelPolicy {
    Task<AttemptAdmission> ReserveAsync(ParallelAttempt attempt, KxContext context);
    Task<AttemptAdmission> StartAsync(ParallelAttempt attempt, KxContext context);
    Task RecordAsync(ParallelUsage usage, KxContext context);
}
```

持久桥导入 Kx.Core、Kx.Parallel、Kx.Execution、Kx.Messaging、Kx.Reliability。应用提供受信登记、按范围读的快照和目标分区表。单机也可把同一个控制器传给步骤作 IParallelLink。每个处理事件通过其本次绑定构造实例。

```csharp
public enum ParallelState { Planning, Running, Paused, Checking, Cancelling,
    Cancelled, Failed, Published }
public enum ParallelCommand { Pause, Resume, Cancel, Reconcile, Split }
public sealed record ParallelView(string RunId, long Revision, ParallelState State,
    long Total, long Completed, long Reused, string? Result, string? ErrorCode);
public sealed record ParallelNode(long First, long End, string Digest,
    IReadOnlyList<string> Children);
public interface IParallelCatalog {
    Task<ParallelPlan> AuthorizeAsync(ParallelRequest request, string operation,
        KxContext context);
    Task<ParallelNode> InspectAsync(ParallelSnapshot snapshot, ParallelSlice range,
        KxContext context);
    Task<IReadOnlyList<ParallelRow>> ReadAsync(ParallelSnapshot snapshot,
        ParallelSlice range, KxContext context);
    IReadOnlyList<string> Destinations(string stage, long ordinal);
}
public interface IParallelBlocks {
    Task CreateAsync(string id, ReadOnlyMemory<byte> data, KxContext context);
    Task<byte[]> ReadAsync(string id, KxContext context);
}
public sealed class AtomicBlocks : IParallelBlocks {
    public AtomicBlocks(IAtomicStore store);
    public Task CreateAsync(string id, ReadOnlyMemory<byte> data, KxContext context);
    public Task<byte[]> ReadAsync(string id, KxContext context);
}
public interface IParallelRuns {
    Task<ParallelView> StartAsync(ParallelRequest request, KxContext context);
    Task<ParallelView> GetAsync(string runId, KxContext context);
    Task<ParallelView> ChangeAsync(string runId, long revision, ParallelCommand command,
        string? jobId, KxContext context);
    IAsyncEnumerable<PartialValue> ResultsAsync(string runId, KxContext context);
}
public interface IParallelLink {
    Task<byte[]> InvokeAsync(ReadOnlyMemory<byte> request, KxContext context);
}
public interface IParallelProbe {
    Task<JobStatus?> ReadAsync(string destination, string jobId, KxContext context);
    Task<JobView> CancelAsync(string destination, string jobId, long revision,
        KxContext context);
    Task SealAsync(string destination, JobRequest request, long revision,
        KxContext context);
}
public sealed class ParallelControl : IParallelRuns, IParallelLink {
    public ParallelControl(IAtomicStore store, IParallelCatalog catalog,
        IParallelBlocks blocks, IParallelProbe probe, IClock clock);
    public Task<ParallelView> StartAsync(ParallelRequest request, KxContext context);
    public Task<ParallelView> GetAsync(string runId, KxContext context);
    public Task<ParallelView> ChangeAsync(string runId, long revision, ParallelCommand command,
        string? jobId, KxContext context);
    public IAsyncEnumerable<PartialValue> ResultsAsync(string runId, KxContext context);
    public Task<byte[]> InvokeAsync(ReadOnlyMemory<byte> request, KxContext context);
    public Task<int> PumpAsync(int limit, KxContext context);
}
public sealed class ParallelWork : IJobStep {
    public ParallelWork(IAtomicStore local, IJobStore jobs, IParallelCatalog catalog, IParallelLink control,
        IParallelBlocks blocks, IClock clock, IParallelPolicy? policy = null);
    public Task<StepResult> RunAsync(StepInput input, KxContext context);
    public Task<int> RecoverAsync(int limit, KxContext context);
    public Task SealAsync(JobRequest request, long revision, KxContext context);
}
public sealed class ParallelEffects : IEffectSink {
    public ParallelEffects(IMessageBus bus, IParallelLink control, IClock clock);
    public Task<EffectReply> SendAsync(Effect effect, KxContext context);
}
```

云桥另导入 Kx.Parallel.Execution、Kx.Cloudflare.Runtime、Kx.Providers.Cloudflare、Kx.Messaging.Cloudflare。QueueBus 经消息分发表装配为 IMessageBus，QueueConsumer 继承逐条结算语义。入口只接受宿主预绑定的对象名。

```csharp
public sealed class ObjectLink : IParallelLink {
    public ObjectLink(ICfObjectRoute route, string objectName, string routeId, IClock clock);
    public Task<byte[]> InvokeAsync(ReadOnlyMemory<byte> request, KxContext context);
}
public sealed class R2Blocks : IParallelBlocks {
    public R2Blocks(R2Store store, IClock clock);
    public Task CreateAsync(string id, ReadOnlyMemory<byte> data, KxContext context);
    public Task<byte[]> ReadAsync(string id, KxContext context);
}
```

## 在 jobs 中使用规则

以下类只需主包与 BCL。示例输入以九字节表示奇偶标志与大端 i64 金额，客户号是稳定的行键。检查原始合法性由来源完成。算子不得根据线程、当前时间、随机数、遍历哈希表次序或实例缓存改变结果。IParallelRule 按阶段 Id 唯一登记，Rule 和 Version 锁定代码语义及状态编码。只能从应用静态表选择，拒绝远端表达式、反射加载、动态编译和捕获请求的闭包。

```csharp
public sealed class CrmRule : IParallelRule {
    public IReadOnlyList<PartialValue> Map(ParallelRow row) =>
        [new PartialValue(row.Value[0] == 1 ? "odd" : "even", row.Value[1..])];

    public byte[] Merge(string key, ReadOnlyMemory<byte> left, ReadOnlyMemory<byte> right) {
        var data = new byte[8];
        var sum = checked(System.Buffers.Binary.BinaryPrimitives.ReadInt64BigEndian(left.Span)
                        + System.Buffers.Binary.BinaryPrimitives.ReadInt64BigEndian(right.Span));
        System.Buffers.Binary.BinaryPrimitives.WriteInt64BigEndian(data, sum);
        return data;
    }
}
```

授权入口已取得 s1、s2 的快照描述符。下列两次提交来自两个事件，第二次在首个结果发布后。GetAsync 返回 Published 前不读结果。单次启动只登记请求，禁止用请求内循环轮询等待。

```csharp
var plan = new ParallelPlan(new ParallelLayout("crm", 1,
    [new ParallelStage("totals", "amount", 1, [], 1)], 50, 2),
    new ParallelBounds(2, 8192, 262144, 65536, 65536, 32, 4, 100000),
    new Dictionary<string,IParallelRule> { ["totals"] = new CrmRule() }, clock);
var middle = plan.Slice(101, 1); // [50,100)
var first = await runs.StartAsync(new ParallelRequest("crm-1", "crm", 1, s1), verified);
var next = await runs.StartAsync(new ParallelRequest("crm-2", "crm", 1, s2, "crm-1"), verified);
```

jobs 模板选中 Parallel.Execution 后，在应用源生成一份 `[JobStep("parallel.work",1,"run",1,1)]` 转发类，构造注入本域 ParallelWork，RunAsync 原参转发。复用 [JobTable](execution.md) 和 execution.start v1 消费者，导出 IParallelRuns、ParallelControl、ParallelWork，按当前分区分别触发 PumpAsync、Worker.TickAsync、RecoverAsync、Relay.PumpAsync。手写模式给同样的定义表和槽。每个绑定只在其对应事件中解析。不存在并行声明时不生成步骤、队列、对象入口或调度。宿主部署器按受信分区清单配置 alarm、队列和失唤醒补扫；生成版本、资源与实际装配不匹配应在启动前拒绝。业务只交快照与静态规则。模板不自行生成 SharpFlare 的平台绑定。

## 确定性计划、数据与边界

1. RunId、BaseRunId 为 1..32 个 `[a-z0-9-]`，同租户唯一。Snapshot.Id、Key 为 1..128 个 `[A-Za-z0-9._~-]`。Name、Id（阶段）、Rule 为 `[a-z][a-z0-9_.-]{0,31}`，版本 1..65535。字符串区分大小写、禁止归一化。快照行数 0..9007199254740991，索引从 0 起。所有计数和金额 checked，耗尽不回绕。空参数抛 ArgumentNullException，无效配置、范围和枚举抛 ArgumentException。持久错误为 KxException 和下述静态 parallel.* 码，默认 Retryable=false，只有已确认未派发的瞬态故障 parallel.transient 可重试。每次 I/O、每行、提交及重试前执行 ThrowIfStopped。已提交事实不因之后取消消失。
2. 1..32 个阶段，依赖 0..8 个不同的已登记 Id，恰有一个终点。按入度为零的最小 Ordinal Id 逐个取出，依赖列表也排序，环、缺边、重复、未知规则、额外规则或多终点拒绝。根阶段消费同一份快照。后继等所有前驱均封版后，把其结果按前驱 Id、桶号、键顺序串接，Index 重新从零编号，Input 是前驱 Id。源行 Input 固定空串。多入边同键分别调用 Map，规则可以标记来源并合并状态。无自动笛卡尔积。每条边固定版本，阶段依赖令牌是全部有序前驱清单 Id。多根或独立分支可以交错就绪。布局变更必须升版。
3. ChunkRows 1..4096，FanIn 2..8，Buckets 为 1..256 的二次幂。Count 为整商加余数非零位，Slice 的序号在 [0,Count) 内，左端为序号乘 ChunkRows，右端取剩余数和 ChunkRows 较小值加左端。Count(0)=0，空快照发布空清单，无数据任务。ReadAsync 精确返回区间内逐行连续索引，唯一行键由快照登记者核验，缺行、额外行、错版本、乱序或字节不符报 parallel.snapshot。不可把动态查询的页码当快照。
4. Map 每次接收同一逻辑叶内连续、升序的至多 ChunkRows 行，单行产出 0..16 项。相同 Key 必须有封闭、结合且交换的 Merge，首值直接采用，空组缺席。数值状态由登记者证明在输入上界内所有中间结果均可表示。溢出报 parallel.overflow。浮点重排、取首个到达项、直接合并平均值的规则不得登记。先按输入序和产出序局部折叠，按 Key Ordinal 唯一升序返回。Merge 的外层取 1..FanIn 份这样的有序输入，按键多路归并，等键依次按子序号折叠。空输入列表作为一份空流有效。不同执行顺序的规范结果必须相同。主包在一页内执行，超页报 parallel.budget，持久层在页边界续作，不能攒完整组。
5. Bucket 取 Key 的 ASCII 字节 FNV-1a 32 低位，初值 2166136261，逐字节异或后无符号回绕乘 16777619，再与 Buckets−1 按位与。与 Worker 数无关。每叶只扫描一次，按桶、键排序，写稀疏桶目录与局部状态。每桶的同一层按连续序号每 FanIn 个子槽建父槽，末组仅一项则原引用上提，缺键或空桶也有显式空标志。父序号为子序号整除 FanIn。每层槽数按 Count 的同一上取整规则求出，直到一槽。只生成至少一项非空且有两个以上子槽的归并任务；全空区间由目录证明后上提。各桶可并进，最终只归并目录。超大单键由各叶先合并后逐层降为一个固定大小状态，禁止将全部原行拉给单个消费者。局部页满时先写有序页，按原页序每 FanIn 份再作外部归并，串接为唯一有序结果。单条值、单条状态或单行展开超限直接拒绝，不能把超大列表藏进状态。
6. Bounds 是每次部署的硬上界。Active 1..4096，PageBytes 1024..65536，BufferBytes 至少为 (FanIn+3)×PageBytes，其余读写、子请求和总任务上界为正，MaxSplits 0..16。与宿主已核验的更小上限共同生效。BufferBytes 约束编码后的活跃输入页、归并游标页、输出和暂存副本，物理内存另取实测对象头、解码与运行时峰值预留。读写与子请求按一次步骤计，总任务含拆分、修复与续页。先算下界，逐次原子扣额后才能扩展，超额报 parallel.budget。每个消费流最多一个未完成读取，所有页按需拉取，满页先写、核实、记游标，再读下一页。合并长组时每输入仅保留一页和当前位置，以最小未读键为界，未合完的键不交付。输出达到页界即关闭本页，持久保存各输入的页号和行内偏移及已完成输出链。消费方提前停止或取消，await 释放当前体、枚举器和作用域，停止预读。

## 规范字节和增量水位

* 固定 v1 编码。b 为单字节，i 为大端 i32，l 为大端 i64，d 为大端 u32 长度及原字节，s 为严格 UTF-8 的 d，向量为大端 u32 项数及顺序元素，? 前置 b=0 缺失或 1 存在。所有整数禁止经过 JS 浮点转换。哈希 H 对每个入参分别写 d 再串接，求 SHA-256 小写 64 位 hex。字符串入参取 UTF-8，数字入参取不带前导零的十进制 ASCII。摘要仅作内容寻址和核对；登记时保存原字节，同键异字节报 parallel.conflict 并隔离。
* 布局字节按 s Name、i Version、阶段向量（s Id、s Rule、i Version、s 输入向量、i Buckets）、i ChunkRows、i FanIn，按规范顺序，Digest=H("layout",布局字节)。运行请求为 s RunId、s Name、i Version、s Snapshot.Id、l Rows、s Digest、?s BaseRunId。每个源叶字节为行向量，行取 s Input、l Index、s Key、d Value。叶摘要 H("leaf",First,End,叶字节)，内部节点 H("node",First,End,有序子摘要向量编码)，空根 H("empty")。单叶内部另有用于拆分证明的二叉索引。为允许独立复算，单行叶使用上述叶字节。多行叶将 First+(End−First)/2 左右子区间的摘要按两项向量代替叶字节，递归到单行。每个原叶为此索引的根。以同一分片和扇入构造来源树，单子直接上提。InspectAsync 只接收该树实际存在的区间，返回半开界限和有序子摘要，单行叶无子，多行原叶及其多行子区间给出二叉索引的两项。业务增量比较到原叶即止，只有重规划继续下钻。Snapshot.Digest 来自获准使用的不可变清单，必须从根逐层验至当前叶，不能自行相信变更列表。
* Encode 与 Decode 处理一个规范页，内容为 `(s Key,d State)` 向量。严格按 Key 升序且不可重复，State 为 1..65535 字节，整页至多 65536 字节且持久时还受 PageBytes 约束。拒绝非法长度、重复、逆序、超限、错 UTF-8、尾随字节和截短，检查后才分配，报 parallel.encoding。空页为四个零字节。块 id=H("block",原字节)，含内部目录在内始终按授权分区隔离。数据页按顺序尽量装满完整项，下一项放不下才换页。桶内页目录从叶向上每 FanIn 个连续项合并，项编码为 l 首行号、l 排他尾、s 首键、s 末键、s 块 id、i 字节数。最后一页允许较短。独子上提。桶目录为按 i 桶号递增的 `(i 桶号,l 条数,?s 目录根)` 向量，空桶条数零且无根，超单页按相同扇入建树，内部条目改用 i 首桶、i 排他尾、s 块 id。目录也按块存放。读端逐级验证内容、序号、连续区间、键界与总行数。
* BaseRunId 必须指向同租户、同授权数据域、同布局且 Published 的前序，不能指向自己。两份源树同形时成对比较已核验的范围与摘要，相等即引用整棵旧子树并固定保留权，不读取其原行。不同只下钻相异子树。脏叶用新状态整体替换旧状态，等价于撤回旧贡献再加新贡献，完全删除的组也必须消失。没有逆运算的规则仍正确。行数变化时重新生成源分片，逐个完全匹配范围与摘要才复用。后继对规范化前驱输入做同样检查，不能按旧桶号直接复用。缺前序授权或清单损坏报 parallel.base，重新全量须新请求且省略 BaseRunId。重放相同运行不会再次累加。
* 控制面为每组保存预期子位掩码、已接收掩码、各子修订和目录根。逐位 CAS，重投同位同证据无变化。全部预期位齐且上游版本一致才使父就绪。未齐的最小区间起点是本阶段的完成水位，后面的完成不能填洞。跨层结清按目录区间与掩码校验，禁止仅按已完成数量或队列空闲判断。长流以一串已封口快照递进，下一运行显式指定前序，迟到修正另建一版，禁止改写已发布窗口。

## 应用可核验的启动与停止

**查证整场启动。** 每套部署的受信路由按租户和 RunId 唯一绑定控制分区，分区在原储存命名空间内保持独占，迁移时先封写再完整搬迁。固定部署与权限分区由该存储实例和原租户共同限定，规则版本由已授权的原布局摘要限定。提交和恢复都用同一原始请求，IParallelCatalog.AuthorizeAsync 分别校验 start 或 recover，并在读取前重验 read。部署不得把同一租户的一个 RunId 发给两个可写分区。任何路由变更先按原登记强查。

StartAsync 同一事务保存 Planning 与操作 `new Operation("parallel.start", request.RunId, bytes)`。bytes 依次为 b=1、s 原 TenantId、s 原 ParallelPlan.Digest、d 上文运行请求，响应为 s OperationId。获授权的组合宿主在原控制存储调用 IAtomicStore.LookupAsync，普通应用只用 IParallelRuns。Duplicate 必须校验响应并 GetAsync 读当前视图，重放同 Start 也读现态。Conflict 报 parallel.conflict 并隔离。null 时若原提交仍可到达则继续核对，只有排除在途、仍有排他启动意图和有效授权才可同请求再送。无操作凭证却已有运行、回执损坏、PendingParent、Unknown、不可达都保留待决，不放行分片、退款或改键。未授权请求和未知运行读统一 parallel.forbidden。

**取消与拆分的外部断言。** F40 夹具在受信队列出口保留解码 JobRequest 的 JobId 和完整原帧，用 GetAsync 读最新运行 Revision。对同一 [0,50) 未封口叶，Cancel 传 null，Split 传该 JobId。按当前版本调用 ChangeAsync，过时一律 parallel.stale，重新读取后按以下裁决。每档另起运行，不用内部表做夹具接口。

| 发出命令的时点 | 控制端应看到什么 | 何时可以继续 |
| --- | --- | --- |
| 已送且 Job 已建，尚无物理尝试 | 先停止原任务，以原 execution.start 和终止版本经 SealAsync 确认，无治理票可还 | 独立 stopped 核销控制槽一次，未确认受理保持待查 |
| 已开工，或写块后尚无 done | 冻结旧 Job，停机事实不全仍占用，旧块不可见 | 控制票与分片票分开。实际运行票核销一次，stopped 只清自己的一槽 |
| 有 done 但控制端未接受成功 | 冻结与回报按同一任务版本竞争。冻结先赢时留原报告供核销，不记父位 | 不另发 stopped。带策略按胜出 AttemptId 和原报告核销，无策略确认停机后随报告核销 |
| 已承认成功 | Split 对已成功叶报 parallel.stale，不再拆分。Cancel 仍可在发布前禁止发布，不能撤回已发布结果 | 只结清原有票据，重放不二次归还 |

取消须等全部未决结清才转 Cancelled，绝不启动子任务。拆分只有在旧任务核销后才可登记 [0,25)、[25,50) 两个新 Job 并按预算获新票，旧代迟到不补父位。

## 控制、投递与恢复

**归属和持久表。** 每个运行由一个已授权的控制分区持有发布权。不同运行可在不同分区，作业的计数、租约与输出分散到已登记的工作分区。IParallelCatalog.AuthorizeAsync 依据当前已验证主体、租户、部署和原始业务授权校验 start、read、change、plan、dispatch、work、report、recover 权限，返回唯一同版计划。服务身份只可代表原已批准分区。未知运行与无权读取统一 parallel.forbidden。每次跨区调用重新验权，消息中的租户、摘要或对象名都不是授权凭据。所有 Cell 使用 [Reliability 原子语义](reliability.md)，同租户使用以下 Area。字段按表内顺序，枚举取 b，布尔仅 b=0/1。版本由 Cell.Version 提供，计时由 Cell.DueUnixMs 提供。持久值前置 b=1，除请求与布局外不在业务请求中写入可变时钟。

| Area 与 Id | Data 和所有权 |
|---|---|
| parallel.run / RunId | 控制区，d 请求、d 布局、s 部署版本、s 原授权登记号、b 状态、l 计划代、l 任务总额度已用、?s 规划游标块、?s 汇总目录块、?s 错误码。运行 Revision 为此行版本，进度由目录统计，不作 CAS 令牌 |
| parallel.group / GroupId | 控制区，s RunId、l 代、s 阶段、i 桶、i 层、l 序号、b 预期、b 已收、子向量（l 修订、?s 清单）、l 总叶、l 完成叶、l 复用叶。未收位置修订为零且无清单。GroupId=H("group",RunId,代,阶段,桶,层,序号) |
| parallel.task / JobId | 控制区，d 工作描述、s 目标、b 状态、l 修订、?s 结果块、?s 错误、l 到期复核次数、?d 原 JobWire、?s 胜出 AttemptId、?d 原报告、b 已核销、b 停发原因、?l 目标终止版本、?d 原 stopped。状态依次为 Ready、Sent、Recorded、Replaced、Stopped、Stopping。停发原因 0 无、1 取消、2 拆分、3 故障。工作描述与目标创建后不可变，Sent 起固化 JobWire。胜出尝试与完整的动作 1 内层字节同有同无，stopped 为独立的动作 3 内层字节 |
| parallel.slot / SlotId | 控制区，s RunId、i 槽号、?s JobId。SlotId=H("slot",RunId,槽号)。按需插入，放回仍需旧版本。未知停机的任务保留槽 |
| parallel.try / AttemptId | 作业区，s JobId、ParallelAttempt 各字段（四个 s，第四可空，五个 l，一个 i）、b 阶段、?d 用量、?s 输出游标块、?s 错误、?s 停机证明块、?s 策略核销证据块。用量取 b End、?l Rows、?l ReadBytes、?l WriteBytes、?i Subrequests |
| parallel.open / JobId | 作业区，d 工作描述、?s 未闭合 AttemptId、?s 最后已闭合 AttemptId、?s done 所属 AttemptId、b 已封口、?l 目标终止版本。首次登记按版本 0 插入，后续每次更换或清空指针都比较 JobId、原指针和版本。不得删除 |
| parallel.stop / JobId | 作业区，d 原 JobWire、l 目标终止版本、b JobState、?s 最后已闭合 AttemptId、s 停机证明块、d 原 stopped。只插入一次，与 open 的最终封口和停机回执意图同事务 |
| parallel.done / JobId | 作业区，d 工作描述、s AttemptId、d 报告。同 JobId 只创建一次，后续重入从此恢复 |
| parallel.block / 块 id | 共享数据区，原始块字节，内容格式由读取位置决定。AtomicBlocks 用 expectedVersion=0 插入，已存在或回复丢失强读逐字节复核，不可覆盖 |

OperationId=H("op",TenantId,RunId)。工作描述取 d 请求、s 布局摘要、l 代、s 阶段、b 类别（0 叶、1 归并、2 拆分后的局部归并）、i 桶（叶为 −1）、i 层、l 序号、l First、l End、s 拆分路径（初始空，向左、右各追加 0、1）、l 修订、s 输入清单块。JobId=H("job",OperationId,工作描述)。所有状态转移用范围 `parallel.<动作>` 和 H(动作,行 Id,旧版本) 为操作键，原请求含固定部署、授权分区和规范动作字节，重复执行先核查同操作；创建运行特例以 RunId 为 Key。业务输入不同即冲突。每次写集含意图、守卫合计不超 16 项、512 KiB，同一旧版本的不同操作分别按动作区分，竞争落败重读。单元上限遵守更小的后端限额。工作描述、完整 Link 内层和 JobWire 消息各限 16384 字节，首次派发前按最大报告和 stopped 的实际封装长度预检，过大引用清单，绝不直接携带数据页。多批更新用持久游标，只有最后一次 CAS 开放后续阶段。

规划游标块固定为 s 布局摘要、s 快照根、i 阶段下标、i 层、l 下一序号、i 下一桶、?s 当前输入目录、?s 已建目录。归并游标块为 s JobId、s 输入根、各输入的（l 页号、i 页内偏移）向量、?s 已完成输出目录、l 输出项数。输入根、目录代或 JobId 不符报 parallel.stale。补扫位置每个 area 以 parallel.scan 区同名键保存，Data 为 ?l due、?s id（同空或同在），到页尾两者复空。

1. **登记。** StartAsync 核验请求、预算、能力与前序保留权，按 `parallel.start` 注册 Planning、代 1、due=now。重复同请求查最新视图，异值 parallel.conflict。PumpAsync 与 RecoverAsync 每次 limit=1..32，按 DueAfterAsync 的 due、Id 分页，一次最多推进 limit 个单元，返回成功推进数，保存续扫位置，轮末从头补扫。控制面只逐页建立必要的目录、槽和任务，不能一次枚举全部计划。规划游标绑定冻结布局与来源根。Running 期间 Total 为源阶段逻辑叶数之和，Completed 含 Reused，均按实际已承认的源叶计，拆分不增加原逻辑叶数。进度同时重验运行代际，允许滞后，不得超计。只有 Published 才填 Result。
2. **调度。** 就绪的封口归并优先于新叶，同类按阶段拓扑、层、序号、桶、路径排序。每发一项原子核验运行版本、就绪依赖、空闲槽及剩余额度，写 Sent 与槽并 Enqueue。目标从 Destinations 的已授权有序逻辑名中选择，第一项优先对应数据所在存储或同分区，其余按部署顺序，不可跨禁区。Destinations 只返回本次已获准且有容量的目标。新任务登记时选首个获准且有容量的目标，缺可用目标则持久延期，已登记目标不改。有效窗口取 Active、可用分区、预留内存、累计读写与请求额度的最小许可量，无槽不领新输入。只在模板配置的目标内扇出。Cloudflare 自行调度与扩容，不轮询实例数、不锁定机房、不以 CPU 核数切片。
3. **报文。** 派发的 Effect.Key=JobId，Destination 为静态工作队列，Payload=JobWire.EncodeRequest(new JobRequest(JobId,"parallel.work",1,工作描述,首次登记的到期毫秒,0))。ParallelEffects 只处理登记的工作目的、`parallel.report` 和 `parallel.stopped`。后两者直接将 Effect.Payload 作为 Link 内层交付，只有对端确认相同报告或停止证据才算 Accepted。工作队列按原字节还原强类型 JobRequest，发送 execution.start v1，Envelope.Id=JobId，CreatedUnixMs=冻结的 DueUnixMs，关联及父 Id 空，禁止二次封装。只有已验证跨重启去重能力才设 ReusableKey。队列接受只更新投递事实。由 [EX32](execution.md) 启动作业，消息提交结果不明时按同键核查，不能分配替代 JobId。
4. **执行。** IParallelLink 的二进制请求为 b 版本 1、b 动作、s JobId、d 内容。0 为核准，内容为工作描述；1 为报告，内容为 b 策略标记、d 描述、s AttemptId、?s 结果清单块、?s 错误码，后二者恰有一项存在。动作 2 为归还通知，内容为 s AttemptId。动作 3 为 stopped，内容为 d 工作描述、l 目标终止版本、b JobState、?s 最后已闭合 AttemptId、s 停机证明块。响应为 b 版本 1、b 裁决（0 拒绝、1 可运行、2 已登记、3 已替换、4 暂停），无尾字节。检查调用者、来源分区、JobId、部署、代、修订、依赖、目标、运行状态。否决禁止计算；暂停返回 StepAction.Wait，WakeUtcMs=now+1000。已替换或已登记同报告可 Complete。Stopping 且无报告时拒绝新开工，由调度方取消或以固定 parallel.stopped 结束为 Failed，不能返回 Complete。未确认报告返回不确定，不得伪造已收。工作区先强查 parallel.done，有记录只核对原结果与报告，不再调用算子。作业必须持有当前 StepInput.Lease，调用其 Require(writer,null,context) 与本区 CAS 同提交，禁止再加第二个时间窗。长归并每次只推进一段，提交不可变页与游标后返回 Repeat，Checkpoint Schema=1、Data 为 s 游标块。丢检查点可按原输入重算纯页，不能把暂存块当终局。
5. **回报与发布。** 末页核验后在作业区同时提交租约守卫、open 的 done 所属尝试、parallel.done、用量待送和 `parallel.report` 意图（Key=H("report",JobId)，Payload 为动作 1 请求）。提交确认后 StepAction.Complete，Schema=1、Data 为 s 清单块。失败报告同理，传固定码并返回 Fail。控制区核对来源、原描述、根、范围和部署登记的策略标记（装策略为 1，否则为 0），按任务版本和运行版本同事务保存胜出 AttemptId 与原报告。Sent 收到有效成功报告改 Recorded 并更新父位；失败报告或运行已取消、任务已 Stopping 时只留证，不记父位。叶有多个桶时只更新叶目录，其余依赖按游标投影逐桶 CAS。重放须与整份原报告逐字节相等，不同则 parallel.conflict 并隔离。归还规则见下节。父归并读取并校验全部子页。只有全部任务核销后才能用当前代、运行版本、终点桶封版目录根一次 CAS 发布。ResultsAsync 首次 MoveNext 再验权并绑定结果，未发布报 parallel.pending，按桶、键升序拉取，每页重验权限和内容，损坏报 parallel.corrupt，已交付前缀不能视为完整成功。
6. **失联。** 每次不确定提交保留 Operation 与原字节，独立新域 LookupAsync，PendingParent 还须通过外层输出门。相同 Duplicate 等同已提交；明确回滚后才可按旧前提重试。Sent 每 30 秒经 IParallelProbe 用目标分区的 IJobStore.ReadStatusAsync 核对。未建立且未决时由 [Relay](reliability.md) 按同键处理；已确认入队后连续三次仍无记录，或已完成但没有报告，进入 Checking，核查隔离队列、原任务、done 和报告意图。重投必须同目标、同原帧、同持久去重资格。任务失败有未决写也先 Checking，绝不据超时判定未执行。恢复完成后用原证据重新推进。作业的超时、重试间隔、软心跳和取消由 Execution 管理，控制面不叠加第二层盲重试。工作区在重抢步骤时强读同 JobId 的 open 指针与 done，禁止以到期扫描为空证明无活动尝试。尚有一项未核清则只允许 RecoverAsync，步骤定时 Wait，不重新开工。
7. **重规划。** ChangeAsync 先重验运行 Revision，过时报 parallel.stale。Split 仅接受当前未封口叶的 JobId，其他命令该参必须空。实际读预算不足也可由控制器根据已确认的 parallel.budget 叶报告触发同一转换。冻结与成功报告竞争同一 task 版本，先进入 Stopping 则禁止记父位。待下节停机核准或原有报告核销后，再 CAS 原叶 Replaced、修订递增、登记拆分游标。以 First+(End−First)/2 向下取整作唯一切点。两子走新的路径与 JobId，局部二路归并回原槽，分别检查不重叠、无空洞与旧叶来源证明。旧报告不得占位，同一份已存原报告重放仍返回已登记，其他尚无胜出者的旧请求返回已替换。若先封口成功则拆分失败。长度 ≤1、超过深度或总量上限转 Failed。已封版子树丢失则 Checking，核对后仍缺时在未发布运行中升代，只保留重新验明的无关子树，丢弃受影响祖先引用并按原布局重建。已发布损坏只能恢复同字节副本或开新运行。
8. **人工控制。** Pause 从 Planning 或 Running 进入 Paused，禁止新派发与发布，已获准的报告可落盘。Resume 仅从 Paused 恢复，按规划游标是否完结回到 Planning 或 Running。Cancel 从任一非终态转 Cancelling，关闭派发，逐项经 IParallelProbe.CancelAsync 转发到目标 IJobScheduler.ChangeAsync 与当前 Revision 取消未停作业，待所有已发送、未知写、回调、槽和已开始的外部工作结清才转 Cancelled。Reconcile 仅用于 Checking 或 Cancelling，未有独立证据保持原状态，确认后恢复相应流程。不可恢复的确定性错误写入 Cancelling 的 ErrorCode，停发、排空再 Failed。三个终态不可改写。迟到报告不复活任务。历史键和被前序、游标或读租约引用的块均禁止删除。

### 报告归还和无结果停机

1. 每次获准的物理尝试在任何准入或算子调用前，以 JobLease.Require 加 open 版本条件同事务登记 try 和未闭合指针。open 已封口或已有 done 时禁止新登记。每 JobId 最多一个未闭合尝试，重抢只可核对原指针。所有 done 写必须 CAS 同一 open，验证当前指针、未封口与本次租约。独立恢复只能在证明全部子调用和清理已停、原票已核销后，用 try 与 open 的旧版本同事务置 Closed、保存最后已闭合号、清掉对应指针，禁止按旧尝试清新指针。
2. **有 done。** 无策略且工作及全部下游已经停止时，可在写 done 的事务中闭合尝试，控制区收报告时一并核销。有策略的末次尝试在 RecordAsync 确认后才发动作 2。控制区必须已有同一 JobId 的完整原报告且胜出 AttemptId 匹配。未收报告返回 0，原发送者保留 Recording，等报告确认再重送。错号零写，已匹配的重复归还返回 2。首次核销以 task 和仍属该 JobId 的 slot 双版本 CAS 置已核销并清槽。即使运行已转 Cancelling 或任务转 Stopping，匹配报告也只按上述流程核销并保留原证据，绝不补父位。动作 2 确认后才关闭对应 try。收到 done 的一方即便外层 Job 后来变为 Cancelled 也不能改发 stopped。
3. **无 done。** Cancel、Split 或故障排空对已发任务先 CAS 到 Stopping 并保存原因，禁止新核准。未创建意图的 Ready 直接停发，不造 Job。已发但目标记录未知时先按 EX32 取证，必要时补投原帧至同一去重域，目标禁开工。核明目标后经 probe.CancelAsync 用当前版本取消仍可取消的作业，独立强读终止状态。仅接受 CancelPending=false 的 Cancelled 或 Failed，后者须由受信调度方先封禁 Retry。Completed 没有 done 属于证据矛盾，保持 Checking。控制区将终止版本写入 task，再调用 IParallelProbe.SealAsync，按原目标、原 JobRequest 和该版本转发给工作区 ParallelWork.SealAsync。调用只负责发起恢复，成功返回也不能清槽。
4. **工作区封口。** SealAsync 在新授权域以 recover 权限核对部署、目标、来源和调用身份，强查 `execution.start` 的 JobId 和完整 JobWire。用同原子域 IJobStore.ReadStatusAsync 核实上述状态和 Revision，以 `RequireVersion(new RecordKey("execution.job",request.JobId),revision)` 加 open CAS 写封口标识、终止版本和到期恢复时间。不需要旧 JobLease，不可写入执行状态。步骤从未进入时按版本 0 补空指针行。并发发现已登记 done 则仅恢复原报告和核销。尚有活动指针时先持久封住所有新派发，等 RecoverAsync 按原尝试确停和核销。无活动指针后重查终止版本、封口、无 done 及未决写已清。停机证明块按 s JobId、l 终止版本、?s 最后闭合号、s 受信目标封口登记号、s 已停子调用清单根、?s 策略核销证据块编码，未开工也须有目标封口与空清单证明。最后用同一终止版本守卫、open 版本和最后 try 的 Closed 版本（存在时）原子确认封口、插入 stop、Enqueue `parallel.stopped`（Key=H("stopped",JobId)，Payload 为动作 3）。任何竞争均从原键重核，禁止写成功结果、父位或伪造 done。
5. **控制区收停机证据。** 动作 3 只受理原目标的 Stopping、无胜出报告、终止版本匹配且仍占原槽的任务。复核 probe 的终态、授权证明块及最后闭合号；摘要本身不授予权限。按 task、slot 版本同事务保存 stopped 原字节、置 Stopped、标记已核销并释放该槽。停发原因决定继续拆分或排空。相同字节即使槽已重用、任务已换代也只返回 2，不再清槽。异值、错目标、错版本或已有 done 证据拒绝并核查。动作 2 和 3 不能互代。两个分区的封口、重投与核销均留墓碑。

## 物理尝试、背压与成本

1. 无论是否装策略，所有分片物理尝试都取 AttemptId=H("attempt",OperationId,JobId,StepInput.Fence)，同租户同 Job 同抢占只有一个，换抢占用新号。ParentAttemptId 只指向同一操作中已登记的真实发起者，独立根为空，缺证据不得声称已关联。AtUnixMs 取首次登记时刻，UntilUnixMs 取租约和受信任务截止的较早值，治理组合再与 AtUnixMs+60000 取最小值。Rows 是最多读取的行数，ReadBytes、WriteBytes、Subrequests 是本次批准上限，含读回与恢复预留。每次开工先核验硬上界、窗口、剩余截止和内存，每次调用前逐项扣额并保存关联意图。未知或零容量不启动。
2. try 阶段依次编码为 Reserving、Starting、Running、Recording、Blocked、Closed。无策略时直接在有效租约下登记 Running。装策略时先登记 Reserving 和 due，再调用 ReserveAsync。重复同号同量只核对原裁决。Granted 后持久化原许可与 Starting，只有唯一 StartAsync 返回 Started 且 Running 已在租约下确认才运行。重复 Started 属适配器违约。Replay、Unknown、意外返回或启动回执丢失转 Blocked，禁止再开工或自动放号。Waiting 确认撤排后作业定时 Wait 至 now+1000，确定 Denied 且仍持租约时以 parallel.denied 登记失败报告和本地 Aborted，再按下表收尾；失租则只保留 Aborted，禁止补写业务报告。任何物理重试均要新抢占，不能延长旧号。
3. 先把已证实的 Completed、Failed 或 Aborted 及已知用量持久化为 Recording，未知量记 null。结果意图与末次用量待送同事务。非末页也须记游标和用量。装策略时 RecordAsync 成功才允许闭合；有报告的末次还需确认动作 2。回调不明时独立授权事件 RecoverAsync 按 due 从原号核对，不盲目重做。未能证明已停的操作保持 Blocked、占槽、运行 Checking，先以 Unknown 通知策略，补证后同号追加一次明确终局，不覆盖此前证据。回调同号同内容幂等。失租者只可追加停止证据，不能提交业务结果。原始意图、证据、回调和去重键至少保留到重放窗口关闭。

### 可选容量策略的核销

应用按 [Governance](governance.md) 静态绑定原池、代际、调度身份、Partition 和 Region。Demand.Key=AttemptId，Slots=1。适配器为每个 AttemptId 持久记录完整 Demand、唯一受理者、各次申请发出与应答、原 Permit、Pressure、任务封口、目标停机证明和核销结论，回调重入不替换原输入。失联只按原池原代调用 CheckAsync，禁止用重复 Request 探测。原部署或凭证无法复核时保持待核。

| 观察 | 必须完成的动作 |
|---|---|
| 首次 Request 返回 Denied/records 或 Denied/queue，确证未登记且无其他在途或未知申请 | 持久化拒绝回执与 Aborted。RecordAsync 只在本地查重确认，不调 Cancel。冷启动即使已有余量也不复用该号申请 |
| Waiting、未启动的 Granted，或申请是否落库未知 | 先封闭该号后续启动，截止前用原 Demand 撤排。Cancel 满表 Denied 不代表撤销，继续保留并按原号核对。Check 给 Denied/governance.missing 仍可能有迟到申请。已过原截止用 Check，不重试过期 Cancel。只有得到 Retired 的原池终止证据或已持久推进时钟下界的 Retired/governance.absent，另确认没有目标受理可能，才按 Aborted 核销 |
| Start 未确认或 Check 给 Running、Blocked | 禁止补启动。若仍 Granted，撤排与在途 Start 按原池事务次序判胜。已启动则封闭目标后续接收，等待所有子调用和清理结束，核实原票与停机证明 |
| Finish 回执丢失 | 首发前已保存原 Permit、Pressure、封口和已受理工作停机证明。重开用 Check，Running 或 Blocked 且原票逐字段匹配才以同票同压力重送 Finish。Retired/retired 或跨截止 Retired/governance.absent 时，另核验原授权、原票、目标封口和停机证据才关闭，不再扣槽或补采样。单独 stale、expired、missing、本地超时或 Job 终态均不足以关闭 |

### 用量与商业入口

[Usage](usage.md) 的 ResourceAttempt 按实际物理调用登记。批次 invocation 使用独立操作号和尝试号，另存批次与各项的多对多关联，只计一次整批 CPU。分片不能充当上游 Worker、队列投递或其他同批项的父。只有分片实际发起的下游调用才把它登记为父，每次对象、SQL 或队列调用独立取号，重投计量回执复用原号和原时间。保留失败与未采用的计算，业务字节、行数、耗时均不能推算收费 CPU。

组合应用按 [Credits](credits.md) 在启动整场运行前，用已授权的 InspectAsync 对照前序根，固定快照、布局、保留权与报价。商业 Operation=OperationId。控制尝试为 H("control",OperationId,序号)，从 1 起。正额报价预留后，只有取得商业首次发送权的控制尝试可对整场发起一次 StartCredit。若启动许可丢回复且钱包仍 Held，必须先封旧写权、核清旧票、证实未发商业启动，才允许下一控制代按版本竞争首次发送权。确认首次 Started 后按控制行旧版本、原票与截止排他登记运行启动意图，才允许提交 parallel.start。失联核对原商业操作与启动意图，重放 Started 不赋予二次启动权。控制调用确停并封口后立即归还控制票，随后才放行分片。分片策略只负责物理配额，不调用商业账本。

Published 后 Total−Reused 是净新增逻辑源叶数。首次报价已证实空快照或全复用且按约定为 Free 时，零账本请求、一次控制启动、零数据票；全部复用直接引用已封存结果，不派发虚拟归并。已按获准正额上限启动，封版时才确认全命中则用同一 Started 执行一次 `new SettleCredit(operation, 0, proof)`。其他已启动履约按冻结报价结算一次。无付费组合时没有商业依赖。

## Cloudflare 部署与回退

- [CF18–CF20](cloudflare.md) 的宿主绑定将 ObjectLink 调用转给已配置的 ICfObjectRoute.InvokeAsync，取消取本次 KxContext.Cancellation。每次调用使用下列私有外层。错误保留 NotSubmitted 与 SubmittedUnknown 区别，跨对象绝无事务。区域是可撤销的部署提示，只有合法目标可进入候选表。通过 QueueBus、QueueConsumer 逐条结算，处理完成后释放本次作用域。不同 Worker 激活间不传句柄。正式部署只有宿主工程直接引用 SharpFlare 运行时绑定；并行包禁用自建 JS、全局回调、线程池、Task.Run、阻塞等待和后台续租。
- **ObjectLink 线路。** 仿 [EX32](execution.md)，每个 routeId 是部署端固定的 1..64 字节 Messaging 逻辑名，唯一绑定私有来源、调用身份策略、授权租户、工作区、控制对象名和资源代际。组装 ObjectLink 时按该登记核验 objectName。内层永不选址。宿主以本次事件预算和入站可信截止中较早者建立有界 KxContext。外层命令固定为十六进制 `50 4c 01`、s routeId、l DeadlineUnixMs、d 原 Link 内层，沿用本页大端编码。DeadlineUnixMs 必有且在 0..253402300799999 范围，now ≥ deadline 即过期。内层至多 16384 字节，整个命令字节数为 19+线路字节数+内层字节数，不得超过 16467、CF18 的 262144 和已核验宿主限额三者最小值。入口先验私有线路、身份、版本、对象、代际、总长、精确 EOF 及期限，重开授权域并把本地截止收紧到传入值，再次检查停止后才调用 ParallelControl.InvokeAsync。禁止从正文重建身份。响应固定 `50 4c 01` 加 d 原两字节裁决，共 9 字节且仍受宿主限额约束。输出门通过前不确认。截短、错裁决、提交后断线或回执不明时保留未知，先按原目标和操作号强核；确认可重投才在新的有界事件中重建外层，保持原线路与完整内层不变。外层时限不参与业务去重，也不延长作业租约。
- 小清单与小结果可使用共享、隔离、可强读的 AtomicBlocks。R2Blocks 按 [P9、P10](providers.md) 在专属租户前缀使用 `parallel/v1/<id>`，要求 CreateOnly、AbortBeforeCommit、StrongReadAfterWrite、ConditionalRead。逐页 Create，成功或已存在均独立强读、校验完整内容与长度，严格 EOF 后释放体；结果不确定先核对原键，绝不 HEAD 后无条件写。区间读取仅在 Section 能力通过时按精确 ObjectInfo 执行。条件冲突、错版本、缺片或内容漂移不得发布。禁止以覆盖式大对象完结替代只创建。未证明这些能力的部署关闭对应路径，不在一次运行中自动换存储。
- 变更规则、布局、报文或绑定时先部署双读者，再启用新版本。回退先停新单和重规划，逐目标核对在途 Job、意图、回调、被保留的前序根与可读版本，未清前保留旧入口及处理器。切换只改变新单登记，已发布结果不改写，未有证据的分区单独隔离。验证过重放窗口结束、读租约清空、引用计数核对和归档后才允许离线清除孤块，运行键保留墓碑。
## 分布式执行的依据

主要参照 Apache Ballista 的[执行者丢失处理](https://github.com/apache/datafusion-ballista/blob/617a67c88a86c158f509efdfd7699934101a5c4a/ballista/scheduler/src/state/execution_graph.rs#L1552-L1567)与[重置回归测试](https://github.com/apache/datafusion-ballista/blob/617a67c88a86c158f509efdfd7699934101a5c4a/ballista/scheduler/src/state/execution_graph.rs#L2519-L2563)。调度者持有依赖、代次和发布权，执行者只能提交候选。失联先核对已封存页，丢失未发布输入才撤回受影响后继，旧代保留停止回执权。CF 上以控制对象、Queue 与临时执行事件承接，不部署常驻执行器。

[DataFusion](https://github.com/apache/datafusion/blob/536bc4a6dec9901b005e36e42dde4014a57d52f2/datafusion/physical-plan/src/repartition/mod.rs#L225-L241) 提供先预留再增长的内存边界。[Rayon](https://github.com/rayon-rs/rayon/blob/599425d4a4c64714632817f48496dbc53f656a90/src/iter/fold_chunks.rs#L110-L118) 对照局部折叠语义。[Timely](https://github.com/TimelyDataflow/timely-dataflow/blob/7e81cdeeb1588f15707e9b210b3c32c4c4fabcc1/timely/src/progress/frontier.rs#L533-L554) 与 [Differential](https://github.com/TimelyDataflow/differential-dataflow/blob/f9ccd506f45f0802bebee17c806bcbba19c221d5/differential-dataflow/src/consolidation.rs#L116-L136) 分别约束完成前沿和重复贡献抵消。任意 Merge 不假设有逆函数，重建变化叶的祖先，保持未变子树引用。
