# Kx.Integration · 静态路由、拆分与聚合

主包引用 [Core](core.md)、[Messaging](messaging.md)。连接器通过已注册逻辑端点收发固定版本的消息，图中只有有限且可静态验证的节点。`Kx.Integration.Reliable` 直接引用 Core、Integration、Messaging、[Reliability](reliability.md) 与 [Resilience](resilience.md)，只提供输入选图、单次准入与 Outbox 提交。只有持久 Join 加 `Kx.Integration.Groups`，直接引用 Core、Integration、Integration.Reliable、Messaging、Reliability、[Execution](execution.md)、[Scheduler 及 Scheduler.Execution](scheduler.md)，拥有持久分组、带租约过期和扫描进度。不存在指向宿主、HTTP 或商业连接器目录的强制依赖。

Kx.Integration、Kx.Integration.Reliable、Kx.Integration.Groups 各自声明唯一 `[assembly: AssemblyMetadata("Kx.Generation","1")]`。生成时只检查当前路径实际使用的运行库，未选桥不需安装或探测。

## 业务入口 · 静态 IntegrationFlow

worker 项目复用 [Counted](messaging.md) 的正文契约。为外部源 incoming 增加一个可靠消费者，只转发正货架号，转换后按大小分别发到 bulk 或 shelf。写一个有类型的表达式即可生成完整 RoutePlan。此处 Route 与源是两个不同的逻辑名。

```csharp
using Kx.Integration;

[IntegrationFlow("supply", 1, Source = "incoming", Reliable = true)]
internal static partial class Supply {
    internal static FlowEnd Build() => Flow.From<Counted>()
        .Filter(InUse)
        .Map(Normalize)
        .Choose(Bucket, "bulk", "shelf");

    internal static bool InUse(Counted v) => v.Bin != 0;
    internal static Counted Normalize(Counted v) => new((byte)Math.Min((int)v.Bin, 100));
    internal static int Bucket(Counted v) => v.Bin >= 50 ? 0 : -1;
}
```

不需要队列订阅时，省略 Source 和 Reliable 即可得到直发计划。将末端改成 `.To("shelf")` 得到单目标，或 `.Multicast("audit","shelf")` 得到两路扇出。给同一类型换图时更换版本，同一输入三元组只保留一个当前订阅。历史图作为无新输入绑定的计划保留，仍可处理旧组和重放。

```csharp
public static class Flow {
    public static Flow<T> From<T>();
}
public sealed class Flow<T> {
    public Flow<T> Filter(Func<T,bool> test);
    public Flow<U> Map<U>(Func<T,U> convert);
    public Flow<U> Split<U>(Func<T,IReadOnlyList<U>> split);
    public Flow<T> Join(Func<IReadOnlyList<T>,IReadOnlyList<int>,T> reduce,
        int timeoutMs, Expiry expiry = Expiry.Reject);
    public FlowEnd Choose(Func<T,int> select, params string[] targets);
    public FlowEnd Multicast(params string[] targets);
    public FlowEnd To(string target);
    public FlowEnd Discard();
}
public sealed class FlowEnd { internal FlowEnd(); }
```

### 编译、装配与回执

1. `IntegrationFlow(string route,int version)` 标记非泛型顶层 static partial 类，`string? Source` 默认 null、`bool Reliable` 默认 false。唯一的 `internal static FlowEnd Build()` 只允许上面形式的表达式体。Flow 系列是源码声明语法，成员直接调用时抛 NotSupportedException，生成计划不调用 Build，不在运行时保存或解释链。Roslyn 只读取有此标记的表达式，在语义回调内核对实际方法符号，提取扁平值模型。回调必须为唯一可访问、无重载的静态方法组，纯函数，禁闭包、服务捕获、动态参数、分支建图。目标和时间为编译期常量。复杂 DAG 仍写 RouteGraph，二者进同一验证和发射管线。
2. From 只声明入口类型。每个正文 T 取唯一 MessageContract 的 Kind、Version、Body、Codec，Destination 不参与路由。Filter 和 Map 转为 IRouteOperation，框架掌握所有封套字段。Choose 和 Multicast 按实参顺序生成终端 Send，最后的 Choose 目标为默认。Split 后只接受零到多个 Map、一个 Join 和 To。Join 先按排序后的 Index 解码，调用一次 reduce，再以同一输出 codec 编回。EmitPartial 自动补特殊类型输出。所有方法的参数和返回类型按符号精确检查，未声明类型不推断 JSON。名称固定 `n01` 起，按调用顺序递增，末端展开的 Send 紧接其后，From 不占号。示例图为 n01 Filter → n02 Map → n03 Choose → n04/n05 Send。然后统一执行原 Kahn 编号、路径展开、ID 计算和全部目标预算检查。
3. `Features/Integration` 在声明类的 RoutePlan 角色内生成嵌套 RoutePlan.Create、操作适配器和静态输出清单。Boot 的 worker 组合根按图版本集合并冻结 codec 实例与 RouteOutputs，复用现有 Bind、Frame 与消息原帧入口。合并后同三元组输出只登记一次，同类型却不同 codec 或不同实例拒绝，DTO 发送器与 raw 输出的合并按 [提交后事件](reliability.md) 的规则，由应用生成代码完成。直发只需 IConnector、IClock 和默认容量 128 的 MemoryGroupStore，明确绑定优先。可按 route 和版本为每图导出 IRoute，例 `[KxExport("SupplyRoute",typeof(IRoute),Key="supply.1")]` 后 `await App.SupplyRoute(scope).RunAsync(frame,scope.Context)`，frame 是原始 Envelope<byte[]>。
4. Source 要求 Reliable=true 且应用显式引用 Integration.Reliable。生成的单入口按输入三元组占用 Messaging 注册键，重复报 KXMESSAGING001。由 MessageDispatch 先校验来源和契约，桥用 Delivery.Original 还原原始字节，不能把 DTO 重编码。桥为持久图登记静态隔离码，并按本文末尾的 RouteResult 结算表处理。持久装配复用同分区 store、授权、时钟、Relay 和一次尝试策略。只有带 Join 的可靠图才自动登记本租户共用的 `integration.groups` v1、唯一 scan 步和一分钟 Coalesce 调度，由 Integration.Groups 用 [IScheduleControl](scheduler.md) 安装。无扫描能力或缺历史绑定诊断具体图与版本，禁止改走直发。订阅接收 Messaging 的完整 1..128 位 ID，正文超限在入口隔离为 integration.limit，不截断。
   对有 Source 的可靠订阅，先核验当前来源、租户和消息契约，输入 Id 长度≤48 时再以 `Operation("integration.input", key, original)` 固定首次选图。key 按 Reliability 长度前缀依次拼接已验证 Source 和输入 Id，最多 118 个 ASCII 字符。original 取 Delivery.Original 完整副本。使用同分区 IAtomicStore 提交空写集，Response 为下文类别 06 的当前图标识。Committed 和 Duplicate 都只用已提交的 Response，重验原图权限、输入契约与冻结版本后才调用该图的 RunAsync，禁止按当前版本另建一次输入。Conflict 隔离为 integration.input_conflict。未确认时仅核对原 Operation，未决返回 Retry(5)，尚无路由效果。缺旧图保留登记，告警并 Retry(5)，禁止转发新版。登记成功本身不能 Ack。旧版已入列但 Ack 失败时由同版操作查重，分片中断按原组继续。此步骤由消息桥执行，直接指定版本的 IRoute 调用仍按版本独立。升级前须将历史已接收输入按可信来源和原帧回填登记，无法证明来源的旧入口须先停止接收新流量，再排空重投与隔离重放。

   长 ID（49..128）由 Integration.Reliable 的订阅适配器归一化。以 Source、完整原 Id 两段长度前缀作 RecordKey("integration.input",id)，最长 199 位，在受信分区先强读。缺行时由 IIdSource 取全租户唯一的 32 位小写十六进制技术号，拼接 `~`、该号与 16 个零成 49 位内部根号 k。长度特意比手工根号多一位，以防相撞，分组和派生号仍在键上限内。以 `Operation("integration.long",k,original)` 提交，唯一写是 Put 上述键、期望版本 0、数据为下文类别 07、无 Due，Response 仍为类别 06。原帧与选图、根号映射同一事务，禁止仅保存短键或截断正文。技术号非法报 integration.incompatible，重复分配、写竞争或响应丢失一律强读映射，未确认不派发，Retry(5)。

   对已存在或刚提交的映射先核对类别、版本 1 和 49 位规范根号，再以映射中的 k 和本次完整原帧 LookupAsync 原操作。仅确定 Duplicate 后用其 06 选择原图；异帧 Conflict 隔离，缺记录、坏映射和无旧版本停发告警，Retry(5)。复用原图内部执行路径，以 k 作该图操作键、派生根号和 GroupId，输入信封、查重 Request、首跳 CausationId 及缺省 CorrelationId 仍取完整原值，禁止重编码或再登记。Join 的父字段沿用 GroupId。此映射和短输入登记同寿命，分区内不复用。先部署双读者再允许长输入，回退前先停长输入并排空。手工 RunAsync 与 DirectRoute 保留原限制。

   上述长短两路由 ReliableRoute 公开实例方法 `Task<RouteResult> ReceiveAsync<T>(Delivery<T> entry,Func<string,int,KxContext,Task<ReliableRoute?>> authorize,KxContext context)` 统一执行。MessageDispatch 的生成订阅入口在验证本条来源和授权后调当前图的此方法，由其解析 Original 的封套与原始正文副本，重核 Id、Kind、Version 与输入一致。authorize 按已提交 06 的图名、版本、本条上下文重验后返回本域实例。缺图返回 null，越权拒绝，两者均不运行用户函数、不确认。回传图须同名同版、同一 store 和兼容输入，错配报 integration.incompatible。外层沿用路由结算表，不能绕过该入口直接调 RunAsync。

5. 负例 `.Split(Parts).Filter(InUse).To("shelf")` 即使 Parts 返回正确列表也因未闭组报 KXINTEGRATION001。把 Source 留在直发图或目标改为运行时变量同报 001。Map 到无 MessageContract 的类型报 002，17 目标报 003。定位首个非法节点，故障图与依赖表停发，独立图仍可生成。诊断可按 Route、Version、节点名、固定结果和错误码统计过滤、分流、等待、积压、过期和冲突。禁止把 GroupId 和正文当指标标签，Staged 不能上报 Delivered。

[IntegrationFlowDefinition 的 filter 和 transform](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/main/java/org/springframework/integration/dsl/IntegrationFlowDefinition.java#L56-L100) 与 [testLambdas](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/test/java/org/springframework/integration/dsl/flows/IntegrationFlowTests.java#L300-L320) 的放行和过滤行为对应 IN19–IN23。两文件稳定标签与 main 逐字节相同。Kx 固定生成节点、静态方法组和目标，保留手写图作为等价对照。

## 公开接口

```csharp
public sealed record Part(string GroupId, int Index, int Count, Envelope<byte[]> Message);
public enum Expiry { Reject, EmitPartial }
public enum GroupState { Open, Released, Expired }
public sealed record GroupKey(string Route, int Version, string Node, string GroupId);
public sealed record Group(GroupKey Key, long Revision, long UntilUnixMs, int Count,
    GroupState State, IReadOnlyList<Part> Parts);
public interface IGroupStore {
    Task<Group?> ReadAsync(GroupKey key, KxContext context);
    Task<bool> SaveAsync(Group next, long expectedRevision, KxContext context);
}
public interface IFilter<T> { bool Accept(Envelope<T> message); }
public interface ITransform<T,U> { U Map(Envelope<T> message); }
public interface ISplitter<T,U> { IReadOnlyList<U> Split(Envelope<T> message); }
public interface IAggregate {
    byte[] Join(IReadOnlyList<Part> ordered, IReadOnlyList<int> missing);
}
public sealed class RouteType {
    internal RouteType(string kind, int version, Type body, Type codec,
        object instance, Action<ReadOnlyMemory<byte>> validate);
    public void Validate(ReadOnlyMemory<byte> bytes);
    public string Kind { get; }
    public int Version { get; }
    public Type Body { get; }
    public Type Codec { get; }
}
public sealed record RouteOutput(string Destination, RouteType Type);
public interface IConnector {
    Task<Receipt> SendAsync(string destination, Envelope<byte[]> message, KxContext context);
}
public enum RouteState { Filtered, Waiting, Delivered, Staged, Partial, Quarantined }
public sealed record RouteResult(RouteState State, IReadOnlyList<Receipt> Receipts,
    string? ErrorCode);
public interface IRoute {
    Task<RouteResult> RunAsync(Envelope<byte[]> input, KxContext context);
    Task<RouteResult> AcceptAsync(string node, Part part, KxContext context);
}
```

主包带 `MemoryGroupStore(IClock clock,int capacity=128)`，仅限当前实例内短生命周期处理。`ReadAsync` 读取快照副本，`SaveAsync` 以版本为 0 新建，其他值做 CAS，每次递增 1。重复与超时语义与持久版相同，但不跨实例保证去重。持久实现必须在同一事务中完成组变更与意图写入，禁止复用独立两次 Save/Send。叶包入口 `ReliableRoute(IRoutePlan plan,IAtomicStore store,IResiliencePipeline policy,IClock clock,IIdSource ids,RouteOutputs outputs,IReliableGroups? groups=null)` 实现 IRoute，主包 `DirectRoute(IRoutePlan plan,IGroupStore groups,IConnector connector,IClock clock,RouteOutputs outputs)` 实现 IRoute。`IRoutePlan` 为生成或手写静态表，只有 `string Route`、`int Version`、`IReadOnlyList<RouteNode> Nodes` 三个 getter。

过期入口按能力分开。DirectRoute 提供 `Task<RouteResult> ExpireAsync(GroupKey key,long revision,KxContext context)`。Integration.Groups 的 DurableGroups 仅提供 `Task<RouteResult> ExpireAsync(GroupKey key,long revision,JobLease lease,KxContext context)`，必须使用当前扫描步骤的非空 StepInput.Lease，不提供绕开租约的公共重载。消息接收按下文的分片时窗独立裁决。

### IN25 · 按图决定程序集和装配

- 直发不建可靠端口。只有 Join 使用 MemoryGroupStore，无 Join 的重载 `DirectRoute(IRoutePlan plan,IConnector connector,IClock clock,RouteOutputs outputs)` 不分配组容器，传入带 Join 图立即拒绝。纯图验证、RouteMap、RouteType.Validate 和字节复制由主包公开提供，Validate 每次只验证副本，不泄露 codec 实例。派生 ID 由主包按“ASCII 字符数、下划线、原段”逐段连接，使用相同线路格式无需引用 Reliability。
- Reliable 显式开启才装可靠桥。可靠无 Join 时 groups 必须为空，AcceptAsync 在任何读取前拒绝，不解析 IJobScheduler、JobLease、调度器或扫描服务。IResiliencePipeline 仅用于一次可中断强读，MaxAttempts=1、ReadOnly，其余 Options 默认。显式调用者须注入同样受限的策略。CAS 争用按原表重读，策略不得包住提交、重放、消息结算或输出。Staged 由 Relay 后续派发，接受消息无需启动 Worker。
- `Kx.Integration.Reliable.IReliableGroups` 公开 `IRoutePlan Plan { get; }`、`bool Matches(IRoutePlan plan,IAtomicStore store,RouteOutputs outputs)` 与 `Task<RouteResult> AcceptAsync(string node,Part part,KxContext context)`。可靠 Join 必须绑定 `Kx.Integration.Groups.DurableGroups(IRoutePlan plan,IAtomicStore store,IClock clock,IIdSource ids,RouteOutputs outputs)`，并将同一实例交给 ExpireGroupsStep。同一授权域内组合根按冻结 Plan、store、outputs 的同一实例构造两端，禁止混用租户、版本或原子域。DurableGroups.Matches 对构造时保存的三者分别作 ReferenceEquals，全部相同才为 true。ReliableRoute 在复制节点之前核对 Plan 身份并调用 Matches，失败立即报 integration.incompatible，零 I/O。扫描另开域时重建本域适配器，ExpireGroupsStep 也核对每个 DurableGroups 的 store 与本次完全相同。ReliableRoute 负责原始输入选图、查重、纯变换和按序送片。DurableGroups 复验节点、分片和版本，独占 01..03 分组数据、组 CAS、归并和终态意图，使用 04 回复。类别 05 游标归 Groups，06 首次选图及 07 长输入映射归 Reliable。缺失桥、扫描能力或注册不匹配报 integration.incompatible，缺编译期公开类型报 KXINTEGRATION001。无 Join 且仍有旧版 Open 时保留旧桥和旧图至全部关闭。
- 仅持久 Join 的组合根将唯一 `integration.groups` 定义（版本 1、步骤 scan、Schema=1、无补偿）合并进 JobTable。缺项时模板以部署生效时刻向上对齐 UTC 整分钟为 Due，JobId 和 Definition 同名，Payload 空，Priority=0，EveryMs=60000、CronUtc=null、Coalesce。应用按 Scheduler 的先读后建流程向同一个 IScheduleControl 安装，不要求用户声明 DurableSchedules，也不改变用户本地调度语义。已有 07（含建表竞争后重读）取原模板 Due，校验 UTC 整分钟并逐字段核对其余字段与载荷，任一不符报 execution.conflict。跨部署不重算 Due、不改 revision、高水位、在途、nextSlot 或禁用位。禁用后重装不复活。与用户同名注册报 KXEXECUTION001。无可恢复唤醒禁止就绪。参考 [Spring Integration 聚合组过期](https://docs.spring.io/spring-integration/reference/aggregator.html)，将到期决策与唤醒拆开。重启后重新读取版本和截止，不能仅凭旧事件释放。

### 路由定义与执行

`RouteNode(string Name,NodeKind Kind,string[] Next,string? Target,IRouteOperation? Operation,int TimeoutMs,Expiry Expiry,RouteType Input,RouteType Output)` 为 sealed record。NodeKind 按顺序为 Filter、Map、Choose、Multicast、Split、Join、Send、Discard。`IRouteOperation` 提供 `IReadOnlyList<Envelope<byte[]>> Apply(Envelope<byte[]> input)`、`int Select(Envelope<byte[]> input)` 及 `IAggregate? Reducer` getter。生成 `RoutePlan` 实现 IRoutePlan，适配器使用已显式声明的 IMessageCodec 和泛型处理器，Select 仅供 Choose，Reducer 仅供 Join，其他节点未使用的方法抛 NotSupportedException。通过 `[RouteGraph(string route,int version)]` 标记 partial 类，`[RouteStage(string name,NodeKind kind,string[] next)]` 标记静态属性，属性提供 IRouteOperation，Send、Discard、Multicast 节点使用返回 null 的属性。具名参数 Target、TimeoutMs、Expiry 静态传入。另要求 string InputKind、int InputVersion、Type InputBody、Type InputCodec，输出同名换为 Output 前缀。除 Map、Split 外 Output 可整体省略并取 Input，显式提供时须一致。Map、Split 必须给齐四项。手工表与生成表都复制并验证。发布新图时保留旧版实例直到最后一个旧组关闭。

类型声明在属性求值前即可读取。Body 与 Codec 均须封闭，Codec 实现 IMessageCodec<Body>，手写表用 `RouteTypes.Create<T,C>(string kind,int version,C codec) where C : class,IMessageCodec<T>` 构造 RouteType（仅此工厂可调用其内部构造器）。codec 为已配置的非空、封闭、无可变共享状态实例，构造时捕获 `bytes => { _ = codec.Decode(bytes); }`，不使用反射构造。生成图以 `RoutePlan.Create(…)` 显式接收各具体 codec 单例，按完整元数据名 Ordinal 排序去重，依次命名 codec0、codec1 等，生成调用同一工厂。节点与 RouteOutputs 对同一 (Kind,Version,Body,Codec) 必须持有同一实例，出现不同引用装配报 integration.type。逐边比较四元组，汇合处所有入边必须一致。缺项、矛盾、开放类型生成时报 KXINTEGRATION002，手写构造时报 integration.type。封套的 Kind、Version 和经声明 codec 可解码的正文在运行时另验，禁止执行 Apply 或 Select 探测类型。

组合根用 `RouteOutputs.Create(IReadOnlyList<RouteOutput> entries)` 复制并冻结唯一输出表，重复或冲突报 integration.type。`void Bind(IMessageBindings bindings,IMessageCodec<byte[]> raw)` 对每个三元组登记一次 Output<byte[]>，raw 只复制已编码正文，避免二次 DTO 编码。进入节点前以 Input.Validate 核验独立副本，每个变换结果与 Join 返回值在入下游、写墓碑、入列或直发前以 Output.Validate 核验，部分结果复用同一实例。FormatException 产生 Quarantined/integration.type，无确认、无关闭、无输出；其他异常按处理故障传播。该表同时驱动连接器目标与可靠桥 Frame 目的地登记，后者每个 Destination 一次。两种构造器均用 `bool Contains(string destination,RouteType type)` 核对全部 Send（含未命中的边）；EmitPartial 的唯一后继另查 Kind=integration.partial、Version=1、Body 与 Codec 沿用 Join 输出的登记。缺任何项即 messaging.unbound，零用户处理和发送。

| 节点 | 算法 | 明确失败路径 |
| --- | --- | --- |
| Filter / Map | 各一条出边。Filter 只返回原消息或空，Map 只返回一个相同链根的新版本消息 | 错误类型、编解码或条数不符时零发送 |
| Choose | Select 返回从 0 开始的出边序号，-1 选择最后一条显式默认边 | 其他越界值报 `integration.route` |
| Multicast | 按声明顺序遍历 2..16 条不同边，每个分支使用独立字节快照 | 预演所有纯处理器通过后才准发 |
| Split | 恰好一条出边，最多 16 个结果，按声明输出顺序编号 1..N；空时 Filtered | 不能动态追加项或改变 N；必须对应唯一 Join |
| Join | 等齐或显式超时处理，强制后继为一个 Send，避免闭组后再发生无保护的多阶段写 | 重复、越界、缺项见下节 |
| Send / Discard | 均无出边。Send 的 Target 为已注册逻辑端点；Discard 记录过滤计数 | 禁止从消息拼 URL、凭据或运行期方法名 |

- Route 和节点名都匹配 `[a-z][a-z0-9_.-]{0,15}`，Version 1..65535。唯一入度零的根，最多 32 节点。生成时按 Ordinal 检查重名、未注册引用、不可达节点、环、多入口、出度、类型/codec 和最大路径展开数。禁止嵌套拆分、拆分后分叉与过滤、多个拆分共享 Join。拆分支路只允许 Map 至 Join。保证每次输入最多 16 次终端发送或分片。为避免在直发后出现后续未提交分组，含 Split 的路径与独立 Send 路径之间仅允许 Choose，禁止在 Split 上游使用 Multicast。图非法 `KXINTEGRATION001`，类型非法 `KXINTEGRATION002`，展开超限 `KXINTEGRATION003`。生产路径是静态 switch 或直接委托，无脚本解释、反射、在线图编译或全局单例状态。
- 手工 RunAsync 外部输入 ID 限 1..48 个 Messaging ID 字符，原始 Body 最多 32768 字节。节点间保留 CorrelationId（空时用根 ID）、CausationId 指向直接父 ID，CreatedUnixMs 保留最初事件时间；派生 ID 依次对 Route、无前导零的版本十进制、根 ID、两位节点序号、两位分支号、两位片号做 Reliability 的长度前缀组合。节点拓扑排序的并列项按 Ordinal 升序；分支序号按 Next 声明顺序深度优先从 1 静态编号，不随重试或已完成分支变化。两位数左补 0，片号 00 表示非分片（含 Join 输出）。最终 ID 不得超过 128 字符，处理器不能覆写追踪和身份。发送上限按完整编码帧计算，持久桥的单个帧最多 32768 字节。
- DirectRoute 按顺序发送，收到 NotSubmitted 或 SubmittedUnknown 立即停止，返回 Partial、截至失败项的有序回执和 `integration.incomplete`。禁无条件重发成功分支。全部成功为 Delivered，过滤或丢弃为 Filtered。连接器适配器每次调用由装配根验证身份和逻辑目标。外部响应驱动后续处理时，新输入通过订阅进入另一路由。长时补偿交给 Execution，周期性触发交给 Scheduler。

### 分片、持久聚合与过期

1. Split 将原输入 ID（长订阅用已登记内部根号）作为 GroupId，Part.Index 从 1 开始。对外只在同一已部署版本、同一 Join 的 `AcceptAsync` 接受经授权的离散分片。固定 GroupId、Count 和 Kind/Version，1≤Index≤Count≤16。每个编码后分片最多 4096 字节。按租户及完整 GroupKey 隔离。第一片确定 `UntilUnixMs=now+TimeoutMs`，超时范围 100..86400000 毫秒，不随新片续期。IClock 显式传入，过期比较使用 now≥until。
2. 以 Index 为唯一槽，重复且整帧相同只返回 Waiting，不推进 Revision。重复槽不同内容、总数或类型改变均 Quarantined，错误 `integration.part_conflict`，不污染原组。排序只看 Index，不按到达时间。到齐时一次 CAS 由 Open 转 Released 并生成 Join 结果。CAS 失败重读，最多 4 次，之后返回 `integration.contended` 可重试。Reducer 必须无 I/O、确定且无共享状态，竞争下可重复计算。最终只提交一个结果。
3. 到期优先于最后一片，旧版过期触发只重读最新状态。默认 Reject 转 Expired，保存缺失索引与 `integration.expired`，输出数 0。显式 EmitPartial 将已到片按序和缺号列表传入 Join，使用单独注册的 `integration.partial` Kind 作为输出并标记 Expired。关闭后保留不可再打开的墓碑；任何迟到片都不再改变结果，已关闭重投走重复响应。内存模式容量含墓碑，满时拒绝新组 `integration.capacity`，避免悄然丢去重。
4. 可靠模式下本次未产生分片的主输入按 Scope=`integration.<route>.<version>` 和输入根号（长订阅取 k）做查重；有输出时同一 Operation 写全套 Effect 并返回 Staged，过滤或空分片时返回 Filtered。发送时使用 Output.Id 作为 Effect.Key，已编码的完整帧为 Effect.Payload，Destination 与 Send 的 Target 相同，目标 Sink 登记为原帧转发。仅当本次路径产出非空分片时按 Index 逐片走相同持久 AcceptAsync，最后一片与聚合意图同事务；中断重投时全部分片 ID 必须保持。每个组以 `integration.group` 区的独立 Cell 保留整个组，ID 为长度前缀组合 GroupKey，Due 等于过期时刻。每个片的去重按组、索引与消息 ID 归属，操作键为 IIdSource 分配的独立技术 ID，CAS 保证同分片不会重复落库；闭组事务同时写墓碑、清 Due、入单个聚合意图。意图发送者按 [Reliability](reliability.md) 核对，只有已配 Inbox 的目标声明可安全重投。可靠扇出只承诺全批原子入列，Staged 的 Receipts 为空。Relay 按 due、key 独立领取和核对，单项未知不阻塞其他项，不重跑图或回退直连。仅 DirectRoute 按声明顺序发送并遇未知即停。
5. 每租户注册一个每分钟执行的 Scheduler.Execution Schedule，扫描最多 32 组 Due，逐项使用当前租约 ExpireAsync。其余积压按持久游标在后续轮次继续；100ms 是逻辑截止，无低延迟唤醒承诺。Resilience 仅包装单次可中断读取/连接准入，禁自动重发未确认分支。过期并发与最后一片共用同一 CAS。过期发出后重启也不能再次产出。

### E04 · 截止判定与扫描进度

- 以存储持写权时的时钟裁决。分片新建、补片、正常闭组都在组 Put 和可选 Enqueue 同一提交 RequireWindow(null,until)。在 199 读取、截止 200、到 200 才判定时整组 Conflict，重读 Open 后按过期处理，禁止接纳新片。新建时若尚无记录，重新取时计算截止。由消息触发的过期用 RequireWindow(until,null)。直发内存版在 SaveAsync 的同一临界区核验时钟与版本。
- 由扫描触发的过期使用 `lease.Require(writer,group.UntilUnixMs,context)`，在同一次提交核对 Job 和 Slot 的原版本、组 Put 版本、[组截止,租约截止) 与可选意图。不得另加时间条件。无能力报 reliability.atomic_unavailable。旧租约 Conflict 时停止扫描，禁止改用消息入口。仅组版本已变返回 Waiting；不明结果按原 Operation 核对。跨版扫描器 `ExpireGroupsStep(IAtomicStore store,IReadOnlyList<DurableGroups> routes,IClock clock,IIdSource ids) : IJobStep` 按各实例的只读 `IRoutePlan Plan` 预建唯一 Route、Version 索引。
- 每次扫描步骤读 `integration.scan` 的单格 `groups`，缺失或空闲取 through=now、after=null，续页沿用持久上界和游标。调用 `DueAfterAsync("integration.group",through,after,32,context)` 一次，按原顺序处理。缺旧图或损坏组只告警，原字节、版本与 Due 不变，仍计作已检查。满页存最后检查的原始 (Due,Id)，短页（含空页）存空闲态。新插在游标前的记录留待下一轮。按读到的版本（首次 0）Put 游标，同批 lease.Require(writer,null,context)。技术 Operation 的 Scope=integration.scan，Key=新技术 ID，Request 为大端 l 旧版本跟新游标字节，Response 为空字节。提交确认后才返回 Complete、Schema=1 的游标副本。过期提交与游标提交分开，断电可重扫，已提交墓碑阻止再输出。失租或未核清时不得前移游标。

### IN24 · 发布前比较两张路由图

业务从单目标改成分流前，部署程序应能审查每条边和实际目标。主包公开 `sealed record RouteMap(string Route,int Version,IReadOnlyList<RouteLink> Links)` 与 `sealed record RouteLink(string Name,NodeKind Kind,string InputKind,int InputVersion,string OutputKind,int OutputVersion,IReadOnlyList<string> Next,string? Destination,int TimeoutMs,Expiry Expiry)`。DirectRoute 与 ReliableRoute 各提供 `public RouteMap Describe()`。这是两种具体实例上的只读入口，IRoute 无需增加成员。持久桥复用主包同一快照工厂。

1. 构造完成时从已经复制且通过校验的计划生成快照。每个节点一行，Links 用原 Kahn 顺序，Next 保留声明次序，包括默认分支在内。Send 的 Destination 为逻辑目标，其余为 null，终端 Next 为空。只含静态元数据，节点、目标和边使用精确大小写，不暴露端口、使用者、正文、CLR 类型名或回执。所有集合冻结。读取快照不调用任何处理器、codec、时钟、调度器、连接器和存储。
2. 部署夹具按 Route 和 Version 锁定首次通过验收的 RouteMap。按字段值和列表位置逐项比较，禁止使用 record 对列表的引用相等判定。同版任何一项漂移都拒绝发布，报告首个不同的节点与字段。新增版本要保留旧图供历史投递、未关闭组与延迟任务，复用 IN23 的选择记录。相同拓扑不证明业务函数和编码兼容，仍须按原帧分别重放语义样本。

参照 [IntegrationGraphServer.buildGraph](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/main/java/org/springframework/integration/graph/IntegrationGraphServer.java#L183-L210) 及 [IntegrationGraphServerTests.test](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/test/java/org/springframework/integration/graph/IntegrationGraphServerTests.java#L106-L127)。采用 Spring Integration 的节点和连线视图，仅从已验证的静态计划导出。

## 二进制分组与升级

分片的消息始终使用 [Messaging](messaging.md) 的原始封套。可选 Kx.Serialization 只在应用提供的 IMessageCodec 内映射 DTO。聚合存储禁止重编码内层 DTO，原帧做字节比较，避免属性顺序或数字转换改变重复判定。v1 各类记录以版本号 01 和类别各占一个字节开头。`b/h/l` 分别为 u8、u16、i64 大端；`s` 为 u32 大端字节数跟严格 UTF-8，`d` 同长度前缀跟原字节，禁止 BOM、无效字符、溢出和尾随内容。普通 GroupId 限 48 个字符。长订阅的内部 GroupId 例外，必须符合 49 位规范根号，持久分组、墓碑和扫描均须支持，外部离散分片不接受保留根号。

| 类别 | 完整布局 |
| --- | --- |
| 01 / 持久组 | `s Route, h Version, s Node, s GroupId, l Revision, l UntilUnixMs, b Count, b State, h receivedMask, b storedCount`，再按 Index 递增写 storedCount 个 `b Index, d envelope`。receivedMask 的最低位代表第 1 片 |
| 02 / 独立 Part | `s GroupId, b Index, b Count, d envelope`。外层订阅绑定确定 Route、Version 与 Node，不允许分片指定处理器 |
| 03 / 聚合操作请求 | `s Route, h Version, s Node, s GroupId, l expectedRevision, b reason`，reason=0 后跟 `d(Part)`，reason=1 为受信过期任务，无其他字段 |
| 04 / 持久路由回执 | `b state, b hasCode`，仅 hasCode=1 追加 `s code`，错误码最长 64 ASCII 字节。仅存 Filtered=0、Waiting=1、Staged=3、Quarantined=5，不存尚未确认的供应商 Receipt |
| 06 / 订阅首次选图回执 | `s Route, h Version`，只接收已登记的图名和正版本。操作的租户、来源和原帧决定归属，不使用宿主 receiptId 或投递次数 |
| 07 / 长订阅根号映射 | `s k`，49 个 ASCII 字符，匹配 `~[0-9a-f]{32}0{16}`。不保存原帧副本，原帧由 integration.long 的 Request 保管 |
| 05 / 扫描游标 | `b active`，00 后无字段，01 后为 `l through, l due, s id`，0≤due≤through，id 为原 RecordKey.Id，最多 384 个 ASCII 字符。该 Cell 的 Due 恒为 null |

组主键由 Route、Version 的无前导零十进制、Node、GroupId 按 Reliability 长度前缀组合。读取时必须核对租户、键和 Cell.Version。State=0 为 Open，此时 Cell.Due 必须等于 UntilUnixMs，storedCount 等于置位数，1 至 Count-1；片号与置位一一对应。首片本身完整时直接写闭组。State=1 为 Released，掩码为 Count 个低位全 1；State=2 为 Expired，掩码仍为原值，缺号取 Count 内的补集。两个终态都清空到期索引、storedCount=0、无内层帧。闭组返回空 Parts，墓碑永不恢复为 Open。终态重投只读原结果，不比较已丢弃的正文。过期部分结果通过已提交的 Outbox 原始帧恢复，禁止重新执行 Reducer。

解码按输入长度与各字段上限先验证，再复制帧；单个组数据上限 66560 字节。类型或版本未知报 `integration.incompatible`，字段矛盾报 `integration.corrupt`，均停止发送并保留原记录。直接模式先保存终态再发；若发送结果丢失，报告 Partial，无法跨实例恢复，业务要求恢复时只允许装配 ReliableRoute。可靠模式的每个预演阶段累加全部输出预算（含操作输入和回复），超出 16 项或 512 KiB 在首笔意图前报 `integration.limit`，不拆成独立事务规避约束。

### 字节对照

下表的帧是 MSG01 的 25 字节消息。Route=r、Version=1、Node=j、GroupId=A。时间为 200 的数字样本省略业务入口时钟，以便独立解码。

| 样本 | 完整十六进制 |
| --- | --- |
| 第 2 片，共 3 片，38 字节 | `010200000001410203000000194b584d010141016b00010000000000000000000000000001ff` |
| v1 组仅第 2 片，Revision=1，70 字节 | `010100000001720001000000016a0000000141000000000000000100000000000000c8030000020102000000194b584d010141016b00010000000000000000000000000001ff` |
| 另一组的两片完整墓碑，Revision=2，40 字节 | `010100000001720001000000016a0000000141000000000000000200000000000000c80201000300` |

轮换时按旧 GroupKey 固定 Route.Version、Join 语义、超时参数和目标映射。先发布同时识别旧新版本的读取器，按原始 GroupKey 交给原图完成。新流量明确选择新图，过期扫描器按键派发版本。撤掉旧图的前提是旧版没有 Open 或未决意图且所有绑定旧图的输入均已结束重投、死信与隔离重放窗口，墓碑与旧字节读取器长期保留。新二进制格式只在所有桥可双读后启用，不就地重编码旧帧。若重启时缺版本，隔离待处理组，禁止按新超时计算、补发或覆盖旧组。

## 图编译、输出与操作结果

- 节点先按 Kahn 算法从 01 连续编号，每次从剩余入度为零的节点中取名称 Ordinal 最小项。Choose 至少 2 条最多 16 条不同出边，最后一条必为默认。每条从根到终端的路径按深度优先预先编号，包含未命中和 Discard 路径，最多 16 条。每次节点访问按从根到此节点已经走过的完整路径前缀，取其所有静态终端路径编号的最小值作本节点分支号。后续 Choose 不回改祖先 ID，汇合仍保留入边历史，终端取本路径号。Join 的 TimeoutMs 必填，Expiry 缺省 Reject；其余节点 TimeoutMs=0、Expiry=Reject。仅 Send 允许非空 Target。拓扑、类型、数量和目标全部验证后再调用用户处理器。
- Filter 和 Choose 只转发，不改变消息 ID。Map 与 Split 的 Apply 输出仅提供 Kind、Version 和 Body，框架覆写其余元数据。生成泛型适配器按 Output 取 Kind 和 Version，必须显式注册对应新正文 codec，不能与同一端点的已有正文类型冲突。Join 接口只返回字节，完整输出取第一片 Kind 与 Version，部分输出固定 `integration.partial` v1。按已收到的最小 Index 选代表，输出 CorrelationId 取该片关联或 GroupId，CausationId=GroupId，CreatedUnixMs 取代表片。各片时间、关联（缺省取 GroupId）必须一致。外部分片还要求已授权组来源与唯一可达的 Join 路径。Send 始终派生新的终端 ID，非 Join 的直接父为上游消息，Join 输出紧邻 Send 时沿用聚合的父字段。最终 ID 用 Send 节点号与片号 00，避免不同分支共用逻辑键。
- DirectRoute 不保存任意扇出历史。连接器抛错或回执 Id 不符视为该项 SubmittedUnknown，加入预期 ID 后停止。Partial 后禁止自动重入，要求恢复的调用在装配时使用可靠模式。直发闭组前用 SaveAsync 写终态，重投该终态不能推断已送达，返回 Partial 和 `integration.incomplete`，零新发送。Reject 墓碑统一返回 Quarantined 与 expired。可靠模式中 Released 和 EmitPartial 墓碑重投返回 Staged，所有未发送状态的 Receipts 均为空。过期扫描找不到组、组尚未到期或 revision 已改变时不写，返回 Waiting，下一轮依据最新 Due 再查。
- 所有可靠输入以完整原帧作为 Operation.Request，先 LookupAsync。冲突隔离 integration.input_conflict，未知只核对；命中非 Waiting 的 04 立即返回。首次仅按本次 Choose 选中的路径完成纯预演，禁止按全图是否包含 Split 选择提交。命中独立 Send 或扇出时意图与 Staged 同一提交；过滤、丢弃、空 Split 提交空写集和 Filtered；仅非空分片在第一片前以同一 Scope、输入根号、原帧提交空写集与 Waiting。竞争 Duplicate 按原 04 处理。只有 Waiting 需重新产生同一非空分片序列并按索引续办，若重算不再命中非空分片则以 integration.incompatible 停发告警、Retry(5)。重启时以墓碑决定终态；即使图把两个不同输入变为相同输出，也不能接受同根 ID 的不同正文。Split 结果为空按 Filtered 处理。独立片操作用 Scope=`integration.group`，Request 为类别 03。只在确认版本竞争或分片跨过时间边界时重读重判，最多尝试 4 次，耗尽抛 Retryable 的 `integration.contended`。Unknown 或 PendingParent 先核对原操作，未决时抛 `integration.pending`，不转直发，不凭未确认写入 Ack。消息桥将 Waiting、Filtered、Staged、Delivered 映射为 Ack，Quarantined 映射同码隔离，pending 与 contended 映射 Retry(5)。禁止以 DirectRoute 作为需要自动重试的订阅者。

## 研究对照

2026-12-23 核对 Spring Integration 稳定 [v7.2.1](https://github.com/spring-projects/spring-integration/tree/d19a4d3576dc73b76bcdf7c61d9c1b804ed7de98) 与 main。[RecipientListRouter.java](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/main/java/org/springframework/integration/router/RecipientListRouter.java) 和 [RecipientListRouterTests.java](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/test/java/org/springframework/integration/router/RecipientListRouterTests.java) 的 `sendFailureOnMiddleRecipientTriggersExceptionByDefault`、`routeToDefaultChannelNoSelectorHits` 映射 IN02/03。[AbstractCorrelatingMessageHandler.java](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/main/java/org/springframework/integration/aggregator/AbstractCorrelatingMessageHandler.java)、[SequenceSizeReleaseStrategy.java](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/main/java/org/springframework/integration/aggregator/SequenceSizeReleaseStrategy.java) 与 [AggregatorTests.java](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/test/java/org/springframework/integration/aggregator/AggregatorTests.java) 的 `shouldRejectDuplicatedSequenceNumbers`、`testShouldNotSendPartialResultOnTimeoutByDefault` 映射 IN04/05，[ConcurrentAggregatorTests.java](https://github.com/spring-projects/spring-integration/blob/bcb54c568cbf2732789e774f757843d8acf4c611/spring-integration-core/src/test/java/org/springframework/integration/aggregator/ConcurrentAggregatorTests.java) 的同键并发关闭映射 IN06。抽查上述文件在标签和 main 一致，Kx 的锁边界换成 CAS，禁止持锁等待网络。

Apache Camel 公开标签 [camel-4.24.0](https://github.com/apache/camel/tree/7a4dea081f45adffc997ee6dfac03268da4e3104) 与 main 对照。[AggregateProcessor.java](https://github.com/apache/camel/blob/8c843aac1b076dafe4d44be2105ab4bdb21ed48a/core/camel-core-processor/src/main/java/org/apache/camel/processor/aggregate/AggregateProcessor.java) 的完成、乐观冲突和恢复状态与 [AggregateDiscardOnTimeoutTest.java](https://github.com/apache/camel/blob/8c843aac1b076dafe4d44be2105ab4bdb21ed48a/core/camel-core/src/test/java/org/apache/camel/processor/aggregator/AggregateDiscardOnTimeoutTest.java) 的 `testAggregateDiscardOnTimeout` 对应 IN05/07。main 增加了读取 Exchange 属性以判断完成的路径，Kx 不接收消息内强制闭组标志，闭组只由计数和受信时间触发。仅按行为独立编写规格，未引入 Java 运行时。
