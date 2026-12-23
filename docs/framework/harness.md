# Kx.Harness · 有界 Agent 循环和可恢复步骤

主包依赖 [Core](core.md)、[AI](ai.md)、[Streaming](streaming.md)。只处理运行约束、调用意图、状态和事件。企业工具许可、付费、审批决定、会话保留和客户配置留在宿主。Harness 不引用 HTTP、SignalR 或 Cloudflare，不执行模型生成的任意代码。持久执行由可选桥接 [Execution](execution.md) 与 [Reliability](reliability.md)。

## 公开协议

### HA-15 · 让购物助手回答第二个问题

沿用 [AI 模板](ai.md) 的 Cart、Quote、Sales 和 ToolCatalog。在 Shop 增加以下定义。在静态工厂中取生成目录的声明不执行工具，演示策略同时用于运行期授权。

```csharp
internal static class ShopAgents {
    [KxAgent("cart", 1)]
    internal static Definition CartAgent() => new("cart", 1, "金额单位为分",
        Sales.Demo, new Kx.AI.Generated.ToolCatalog(new SalesPolicy())
            .Definitions.Where(t => t.Name == "subtotal").ToArray(), [], 128);
}
namespace Kx.Generated {
    [KxExport("CartAssistant", typeof(Assistant))]
    internal static partial class App {
        [KxProvide("sales.agent", KxLife.Scoped)]
        internal static Assistant BuildAssistant(IModelRouter models, IToolPolicy policy,
            ISessionStore store, IContextPolicy counting, [KxFrom("run")] IIdSource ids,
            IClock clock, KxContext verified)
            => new("cart", 1, Kx.Harness.Generated.AgentTable.Create(), models,
                   new Kx.AI.Generated.ToolCatalog(policy), store, counting, ids, clock, verified);
    }
}
```

模板中的 SalesPolicy 只批准当前已验证演示主体的 subtotal，目录构造不读取任何身份。业务入口从当前作用域借用助手，调用 `await App.CartAssistant(scope).AskAsync("s7", 0, "两件各三分", new Budget(2, 1, 0, 2048, until), scope.Context)`。只有 Completed 才展示 Text 并用返回的 Revision 提交下一问。下一问可来自新的请求和 scope，同一存储按原会话分区加载。

* 主包提供 `Assistant(string agent, int version, IReadOnlyList<Definition> definitions, IModelRouter models, IToolCatalog tools, ISessionStore store, IContextPolicy counting, IIdSource ids, IClock clock, KxContext verified, IMemory? memory = null, IReadOnlyList<IAgentHook>? hooks = null)`。默认 EmptyMemory 和空钩子。模板 ai 切片配隔离会话存储、脚本模型专用上界和 run 键 ID 源。生产必须提供模型适用的可信上界、账户级唯一 ID 和授权存储。显式替换仅作用于相应端口，工具策略不可省略。禁止复用模型 SDK 的自动历史、审批或工具循环。
* `Task<Turn> AskAsync(string sessionId, long expectedRevision, string question, Budget budget, KxContext context)` 返回 `sealed record Turn(string RunId, Phase Phase, long Revision, string? Text, string? Code)`。入口拒绝空白、身份错配、无效预算或未部署版本，校验工具定义与冻结目录一致。由 ids 分配 RunId，构造 User Text 和 Start，交同一 AgentMachine、AgentDriver 与单次 LocalAgent。仅 Completed 映射到修订加一和最终文本。其他终态及 Suspended 保持传入修订、Text=null、Code 取事件码。冲突由用户重新读取历史决定是否另发新问，取消透传。需跨请求恢复、审批或写外部资源的路径选择下节持久模式，模板本地助手限 Pure 工具，拒绝有副作用的定义。
* 核读 [HarnessAgent 组合入口](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Harness/HarnessAgent.cs#L167-L232) 与 [管道测试](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Harness.UnitTests/HarnessAgentTests.cs#L345-L379)，把组装集中在 Assistant。HA-15 的首问必须观察到模型两次、工具一次和追加一次，追加失败不能交付模型的最终文本。

### HA-16 · 提交后离开页面，再取本轮结果

持久项目增加 Kx.Harness.Execution。模板扩展示例只改应用装配，将导出改为 Scoped 的 `DurableAssistant`。该桥提供以下方法，部署时由宿主绑定一份助手名及版本，不让前端提供作业 ID、版本、审批内容或租户。

```csharp
var runs = App.CartRuns(scope);
var job = await runs.SubmitAsync("q17", "s7", 1, "再加一件", budget, scope.Context);
// 下次请求重新验证、开 scope，以 job.JobId 定位
var answer = await App.CartRuns(nextScope).ReadAsync(job.JobId, nextScope.Context);
```

1. 桥内 `DurableAssistant(string agent, int version, IRunRegistry registry, IJobScheduler scheduler, IJobStore jobs, ISessionStore sessions, ISnapshotObjects objects, IRunBinding binding)`。公开 `Task<JobView> SubmitAsync(string requestKey, string sessionId, long expectedRevision, string question, Budget budget, KxContext context)` 和 `Task<Turn> ReadAsync(string runId, KxContext context)`。requestKey 为单次提交的业务幂等键，使用 SessionId 文法。宿主提供 `IRunRegistry` 的 `Task<Registration> ReserveAsync(string requestKey, SessionKey session, int version, long expectedRevision, string question, Budget budget, KxContext context)` 与 `Task<Registration> FindAsync(string runId, KxContext context)`。Registration 为 `sealed record Registration(Start Start, long CreatedUnixMs)`。
2. Reserve 在已核验主体、租户和会话下，按 requestKey 唯一保存原请求规范字节、由宿主生成的 RunId、创建时间、压入授权上限后的 Start 与下文 RunGrant，原子查重。相同输入取原登记，异载荷报 harness.conflict。找回登记仍须重验当前权限。ValidateAsync 后用 AgentWire.Encode(Start) 和既定 start 封装构造 `JobRequest(runId,"harness.run",1,payload,created,0)`，仅经 scheduler.StartAsync 提交。登记后崩溃可同键补交，提交失联先按原 JobId 查证，再按原请求幂等恢复。成功只表示已登记作业。推进、审批、未知回执的恢复走下文 E05。
3. ReadAsync 先 Find、核对当前身份与登记并 Validate，再读作业。无终态只给状态摘要，Waiting 等进行态通过已授权的 IJobStore.GetAsync 或 IAgentFeed 查询，ReadAsync 对尚未完成者报 harness.pending，对 NeedsReview 返回 Suspended。失败与取消无正文。Completed 只用 ReadCommittedAsync(原会话,runId,context) 取对应修订及末条 Assistant，缺失或错配报 harness.snapshot。将该次读取结果交给主包的 `public static Turn Assistant.CommittedTurn(string runId, long expectedRevision, History? committed)`。expectedRevision 取登记中 Start.ExpectedRevision。主包验证历史修订恰为 checked(expectedRevision+1)，本轮从 User 开始、调用与结果配对、末条为只有一个非空 Text 的 Assistant，返回 Turn(runId,Phase.Completed,committed.Revision,末条文本,null)。缺失、溢出或不匹配统一报 harness.snapshot。桥只处理 History 和 Turn，不读取属于 AI 的 Messages、Part 或 Start.Input，保持关闭传递项目引用时也能编译。禁止从最新一轮猜答复。订阅断开不取消作业。HA-16 在下一轮也已提交后重读旧 RunId，仍应返回旧答复。

### HA-17 · 重新连接后仅查询运行进度

用户关闭页面后从另一设备返回，只需查询原运行进度，无需重发问题、恢复整个模型上下文或读出工具参数。持久桥 Kx.Harness.Execution 增加 `sealed record RunProgress(string RunId,JobState State,long JobRevision)` 和 `DurableAssistant.GetProgressAsync(string runId,KxContext context)`，返回 `Task<RunProgress>`。例如 `var progress = await App.CartRuns(scope).GetProgressAsync(id,scope.Context);`。JobRevision 仅指作业行修订，不传给 SubmitAsync 作为会话版本，也不能代替订阅游标、审批凭证或租约。

1. RunId 先按本页格式校验，非法时抛 ArgumentException。随后使用与 ReadAsync 相同的 FindAsync、受信主体和租户比对、登记版本与 ValidateAsync，再按 read 强读 IJobStore.GetAsync。失去授权、跨主体或找不到登记在对外边界统一报 harness.denied。已授权但登记尚无作业行时返回 harness.pending 错误，交原登记的恢复流程核对，不在查询过程中补交。作业 ID 错配、Revision 小于 1 或未知状态报 harness.snapshot，取消和存储错误原样传播。
2. 直接报告作业状态，不解码检查点、不调用模型、工具、Relay 或会话读取。Waiting 可能包含多种等待原因，不能自动推断为审批。NeedsReview 指示需要独立核查。Completed 仍须经原 ReadAsync 核验指定运行的已提交回复，读不到时禁止用最近会话补齐。中断查询仅取消本次读取。重复查询不写事件、不推进步骤、不改变原授权截止时间，未完成的旧运行继续保留原版本读取路径。

参照 [StreamingRun.GetStatusAsync](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Workflows/StreamingRun.cs#L32-L35) 及 [Checkpoint_Resume_WithPendingRequests_RunStatusIsPendingRequestsAsync](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Workflows.UnitTests/CheckpointResumeTests.cs#L435-L483)。参照 Microsoft Agent Framework 的恢复后状态读取，绑定 Kx 的原运行和当前授权。

### HA-18 · 普通助手、持久助手和需要人工批准的助手

| 安装次序 | 权责和最小验证 |
|---|---|
| Kx.Harness → Core、AI、Streaming | 本地 Assistant、AgentMachine、AgentDriver、会话和版本 1 字节。无外部审批、本地仅 Pure。注入一个本地目录即可跑 HA-15，无模型供应商 SDK 依赖 |
| 需要断线恢复时再装 Kx.Harness.Execution → Harness、Execution、Reliability、Core、Streaming、Messaging | 登记与恢复、检查点核验、作业步骤、逐键绑定、普通收发和进度查询。只使用手动作业服务，既无定时或批处理包，也无任何批准队列。HA-16、HA-17 在此独立运行 |
| 只有需要外部批准时加 Kx.Harness.Approvals → Harness、Harness.Execution、Execution、Reliability、Core、Messaging | 持久决定、到期扫描、收件核对、approved 和 signal 两种派发。Messaging 仅用于 SubmissionState。审批人身份与权限由宿主核定。无需 MCP 或模型 SDK。即使已批准，最终目录仍须按当前身份执行 IToolPolicy |
| 远端工具可再选装 [MCP](mcp.md) | 组合根只替换既有 IToolCatalog，SDK、发现和受控传输归目录。AI 产生候选和验证输入，不能生成批准决定。远端 input_required 不触发第二次批准或重发 |

主包提供 `sealed class IntentValidator(IReadOnlyList<Definition> definitions)`，由应用将与 AgentMachine 相同的部署表深复制冻结，公开 `string Validate(Snapshot state, Intent pending)` 和 `void ValidateResult(Snapshot state, Intent pending, Result result)`。Validate 先执行 ReadBinding，再逐帧按名称、版本匹配完整 Definition 的版本 1 字节。根等于 session.Agent，子须为父当前槽声明的 child_ 目标且输入相符。验证 phase、预算、当前 pending 与参数全部一致，工具取栈顶 calls[index]，按该帧声明及 AI 的 Bind 重新规范化并比对调用。返回栈顶 Agent 名，不能用根名称替代。缺精确部署版报 execution.incompatible，帧、槽、定义或字节矛盾报 harness.snapshot。ValidateResult 复用 Validate，仅收工具原键成功 Result 的单个同名同 Id 的合法结果 Part，或空载荷加已登记终局错误，拒绝 harness.unknown。两方法不做 I/O、不扣预算、不执行 Apply 或钩子。

共享的是生产端口和原意图字节，不在审批桥里重新解释模型消息。`AgentWire.ReadTool(Intent intent)` 返回主包 `sealed record ToolBinding(string ToolName, string CallId, long DeadlineUnixMs)`，按既有 harness.tool 格式校验整份意图后投影，非工具或非法字节报 harness.snapshot。持久桥公开下文的 RunGrant、`IRunGrants.ResolveAsync`，另提供如下签名。所有集合和 payload 在跨异步边界前深复制。

```csharp
public sealed record CheckedEffect(string RunId, int DefinitionVersion, string FrameAgent, long Revision,
    long UntilUnixMs, bool RequiresApproval, ToolBinding? Tool, Effect Original, KxContext Acting);
public sealed class IntentGuard {
    public IntentGuard(string partition, IRunGrants grants, IJobAccess access,
        IJobStore jobs, ISnapshotObjects objects, IClock clock, IntentValidator validator,
        IReadOnlyList<(string Agent, int Version, string Tool, bool RequiresApproval)> rules);
    public Task<CheckedEffect> CheckAsync(Effect original, KxContext context);
    public Task VerifyReceiptAsync(Effect original, KxContext context);
    public Task VerifyResultAsync(Effect original, byte[] response, KxContext context);
}
```

IntentGuard 执行下文 E05 的分区、授权、读检查点、比对、复读及截止计算，返回前再次检查取消和当前授权。Tool 在目标为 harness.tool 时由 Guard 对已展开的意图调用 ReadTool 得到，其他目标一律 null 且 RequiresApproval=false。Original 仍保留原始封装，审批桥不再次读对象。Acting 是本次复核出的原主体上下文，仅限本次 I/O，不持久化。VerifyReceiptAsync 仅供已授权的收件核对者使用，按 E05 相同规则执行双读，但只接受同一原键的 NeedsReview 和同一 Revision。它既不返回 Acting，也不放行任何派发。CheckAsync 仍只接受 Waiting。FrameAgent 取 Validate 返回值，规则查询使用 (FrameAgent,DefinitionVersion,ToolName)。原意图和本轮作业版本绑定，UntilUnixMs 为下文新建时的最小绝对截止，非审批工具忽略审批专用截止。由宿主核对 rules 与完整部署表，按 Agent、Version、Tool 唯一，缺行拒绝，改变审批要求必须换版本。未装审批桥时只允许全表 false，出现 true 或已有未完成审批必须拒绝该部署版本，禁止静默改走普通工具路径。普通宿主只经 Guard 向 AgentEffectSink 转交已检查的原键和 Acting，不能向业务注入底层 sink。无审批包的本地助手由组合根拒绝带需审批声明的目录。

可选桥命名空间 `Kx.Harness.Approvals`，只引用上表直接边。每个存储分区装配一个 ApprovalBridge，持有受信的本分区依赖。公开调用约定如下。

```csharp
public enum Decision { Deny, Allow }
public sealed record PendingAction(string OperationId, long Version, long UntilUnixMs,
    string ToolName);
public sealed record PendingPage(IReadOnlyList<PendingAction> Items, DueCursor? Next);
public interface IApprovalAccess {
    Task AuthorizeAsync(string operationId, string action, KxContext context);
}
public sealed class ApprovalBridge : IEffectSink, IEffectVerifier {
    public ApprovalBridge(IntentGuard guard, AgentEffectSink inner, IApprovalAccess access,
        IAtomicStore store, IJobScheduler jobs, IRelay relay, IClock clock);
    public Task<PendingPage> ListPendingAsync(DueCursor? after, int limit, KxContext context);
    public Task DecideAsync(string operationId, long expectedVersion, Decision decision,
        KxContext context);
    public Task ReconcileReceiptAsync(string operationId, KxContext context);
    public Task<int> SweepAsync(KxContext context);
}
```

审批人在新的已认证 scope 中使用宿主提供的本分区桥。无需提交人交出 JobId 或运行授权。

```csharp
var page = await approvals.ListPendingAsync(null, 32, reviewer);
var item = page.Items.Single(); // 样例只有一条，决定由审批人另行提供
await approvals.DecideAsync(item.OperationId, item.Version, decision, reviewer);
```

- ListPendingAsync 先以 `AuthorizeAsync("harness.approval","list",context)` 独立核定本分区全部待办摘要及游标可见权。无权看全分区即拒绝，不遍历。list 不授予 decide。首游标 null，后续只用同分区上一页 Next，按原键文法及 0..253402300799999 的 Due 校验，不作权限凭证。limit 限 1..32，非法参数报 ArgumentException。一次 `DueAfterAsync("harness.approval",253402300799999,after,limit,context)` 取含未来待办的候选页，按 Due、Id 升序强读，同版本且仍 Pending、租户一致、有效截止未到才返回原操作键、Cell.Version、记录内有效截止和静态工具名。不得输出身份、参数、描述、凭证、对象或回复。满页的 Next 取最后一个扫描项而非最后一个返回项，空结果也可续页，未满则 null。多页不保证同一快照，重扫从 null 开始。返回前复查 list 与停止，读失败不交部分结果。只列存储候选，不读取业务对象或调用模型；决定时重新核定更短的期限、授权、当前作业和冻结意图，过期、撤权或并发决定不得批准。

- 上述签名只列新增成员。SendAsync、VerifyAllAsync 完整遵守 Reliability。Relay 按分区经延迟解析的路由把已登记目标交给桥，构造阶段不启动轮询。分区来自受信接线，IApprovalAccess 对 `decide`、`reconcile`、`sweep` 分别授权，扫描使用固定分区操作名 `harness.approval`。拒绝先于任何读写。人工入口只能提交原键、版本和枚举决定。决定校验未定义枚举报 harness.invalid，版本冲突时重读，同一已完成决定幂等返回，异决定报 harness.conflict。批准并不授予审批人的权限。恢复与核对均按 E05 原主体另验。
- SendAsync 先按目标分类。普通原键经 CheckAsync，非审批转发给 inner 一次，需审批只写 Pending。approved 子键只在 Allowed 时从元数据还原原键、原标志和原意图，重新 CheckAsync 并验证原审批记录及有效期，直接调用 inner 一次，禁止递归进入收件路径。signal 子键须先按 E05 核实原收件，再按已持久化结果调用 SignalAsync。VerifyAllAsync 只证明原审批收件，其他目标返 null，由宿主按固定目标和已绑定的工具规则给普通目标及 approved 子键另接各自的证明器。禁止收件证明失败时回落到另一证明器。收件核对仅允许本分区审批记录与原始效果均可验证且状态满足 E05 的情况。不得把“已收件”当成“已执行”。
- 首次 Pending 的效果键与完整字节固定。所有状态改变遵循 E05 的规范 Operation 字节。Key 按 Reliability 的分段规则串接原 operationId、旧 Cell.Version 的正十进制、目标状态名，三段各带十进制字符数和下划线。失联先以原 Operation 查已提交响应，禁止重新计算截止或 Due。到期及核对按同一 Cell 版本 CAS，按下文推进。SweepAsync 取一次 now，使用固定分页游标扫描，返回本次成功改变的记录数。批准、拒绝、到期和核对均由宿主独立触发，普通运行不装任何扫描器。
- [Microsoft Agent Framework 绑定并消费请求](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ApprovalResponseBindingChatClient.cs#L370-L425) 及[重复批准测试](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/ChatClient/ApprovalResponseBindingChatClientTests.cs#L568-L593) 按记录过的请求匹配决定，匹配后消费。这里用持久键、版本和原始意图共同绑定，跨实例也不得让旧批准再次生效。

### 基础类型与规则

以下位于 Kx.Harness。Message、Part、Tool、Model、Tokens、Reply 和 Request 使用 Kx.AI 定义。状态机由唯一逻辑执行者推进，订阅者只有读取权。

```csharp
public sealed record SessionKey(string Agent, string SessionId);
public sealed record Budget(int Decisions, int Calls, int Depth, long Tokens, long DeadlineUnixMs);
public sealed record Definition(string Name, int Version, string Instructions, Model Model,
    IReadOnlyList<Tool> Tools, IReadOnlyList<string> Children, int MaxOutput);
public sealed record Start(SessionKey Session, string RunId, int Version, long ExpectedRevision,
    Message Input, Budget Limit);
public enum Phase { Preparing, ModelPending, ToolPending, ChildPending, Committing,
    Completed, Failed, Cancelled, Suspended }
public sealed record Snapshot(int Schema, byte[] Data);
public sealed record Intent(string OperationId, string Target, byte[] Payload, bool ReusableKey);
public sealed record Result(string OperationId, byte[] Payload, string? ErrorCode);
public sealed record AgentEvent(long Number, Phase Phase, string? OperationId, string? Code);
public sealed record Transition(Snapshot State, AgentEvent Event, Intent? Next, Message? Output);
public interface IAgentMachine {
    Transition Begin(Start start, KxContext context);
    Transition Apply(Snapshot state, Result result, KxContext context);
}
public interface IAgentDriver {
    Task<Result> ExecuteAsync(Intent intent, KxContext context);
}
public interface IAgentFeed {
    IAsyncEnumerable<StreamEvent<AgentEvent>> ReadAsync(
        string runId, string? cursor, KxContext context);
}
public sealed record History(long Revision, IReadOnlyList<Message> Messages);
public interface ISessionStore {
    Task<History> LoadAsync(SessionKey key, KxContext context);
    Task<History?> ReadCommittedAsync(SessionKey key, string runId, KxContext context);
    Task<long> AppendAsync(SessionKey key, string runId, long expectedRevision,
        IReadOnlyList<Message> messages, KxContext context);
}
public interface IMemory {
    Task<IReadOnlyList<Message>> RecallAsync(SessionKey key, Message input, KxContext context);
}
public interface IContextPolicy {
    IReadOnlyList<Message> Compose(History history, IReadOnlyList<Message> recalled, Message input);
    long UpperBound(Request request);
}
public interface IAgentHook {
    Task<bool> BeforeAsync(Intent intent, KxContext context);
    Task AfterAsync(Intent intent, Result result, KxContext context);
}
```

实现为 `AgentMachine(IReadOnlyList<Definition> definitions, IClock clock)` 和 `AgentDriver(IModelRouter models, IToolCatalog tools, ISessionStore sessions, IMemory memory, IContextPolicy policy, IReadOnlyList<IAgentHook> hooks, IClock clock)`。本地 `LocalAgent(IAgentMachine machine, IAgentDriver driver)` 提供 `Task<Transition> RunAsync(Start start, KxContext context)`，循环至 Next=null，出错留下最后一次已知状态，不自动跨进程恢复。IAgentFeed 由外层状态记录器实现，不能因订阅才驱动本地 Run。手写定义和生成定义共享验证。可选生成入口 `[KxAgent(string name,int version)]` 即 KxAgentAttribute，限用户声明的可访问静态无参返回 Definition 的非泛型方法。生成 `Kx.Harness.Generated.AgentTable.Create()` 返回 IReadOnlyList<Definition>，按名称和版本排序，拒绝重复、签名非法（KXHARNESS001/002），装配时检查键与返回值一致。

## 状态、预算和错误

1. 所有存储键必须包含由入口验证的 TenantId 和 SubjectId，两者缺失均报 `harness.identity`。逻辑会话键还含 Agent、SessionId，运行键为宿主分配的 RunId，在共用任一供应商账户的全部分区内唯一，不能由模型或外部请求指定，读取再核对主体。RunId 使用 32 位非零小写十六进制。Agent 名称限 `[A-Za-z0-9_-]{1,58}`，以便加上 `child_` 前缀后仍满足 AI 名称上限。SessionId 限 `[A-Za-z0-9_-]{1,64}`。同一个 Definition 的工具与子任务合计不超过 16，集合内全名唯一。Begin 校验版本>0、输入仅为 User 文本、ExpectedRevision≥0。固定每轮一个在途意图，序号从 1 开始，稳定键为 `h.<runId>.<十进制意图号>`，重启和租约变更都不重编。全部时间取 UTC Unix 毫秒，运行截止取父预算、Start.Limit 和子预算的最小值，每次执行前重新检查，不延长已存截止。当前宿主调用的短时截止只约束本次 I/O，持久运行的长期上限取 Start.Limit 内的截止，写入快照后只减不增。
2. 首个运行预算必须显式传入，允许配置的最大值如下。Decisions=16 次模型请求、Calls=32 次工具或子任务、Depth=3 层子任务、Tokens=65536，四项不可为负，Decisions、Tokens 必须为正。整个调用树共享计数，每次模型派发预留一个 Decision 和相应 token，每次工具或子任务派发预留一个 Call，prepare 与 commit 不扣模型预算。全部预留在派发前一次性写入，重启不重新扣减。某项预算耗尽只禁止继续消耗该项的意图，已有回执结算与最终提交仍可执行。下一意图将超限时进入 Failed/`harness.budget`。每次模型调用前由策略提供包含工具 schema 的可信输入上界，负数或无法保证时报 `harness.uncounted`，禁止按字符猜测。要求 checked(上界+MaxOutput)≤剩余预算且≤Model.Window。完成后仅按已知、非负且不超过各自预留的 Input、Output 归还差额，未知保留相应预留，超额即停止并标 `harness.overrun`，不掩盖实际观察值。
3. Preparing 首个 `harness.prepare` 意图加载会话，比较 Revision，冲突报 `harness.conflict`，再 Recall 至多 8 条只读参考消息。策略 Compose 顺序为固定 Instructions、已提交历史、去掉系统角色的参考材料（作为不受信数据包装进 User 文本）、当前输入。空间不足先丢最末参考材料，再按时间删最旧完整轮次，禁止拆开调用/结果。保留当前输入、系统指令及本次未完成整轮，仍超限则失败。准备结果携压缩后的请求及 UpperBound，后续每次推理前复用 prepare 进行再计数，使用已保存的历史和记忆版本，不重复采集。默认无记忆返回空数组。摘要扩展仅能以同一会话修订替换旧完整轮次，修订改变则丢弃旧摘要。
4. ModelPending 对应 `harness.model`。模型由 IModelRouter 选定，只接受完整 Reply。Completed 进入 Committing，Filtered/Limit 失败，Calls 按 Part 原顺序逐个处理，禁止调用半段参数。每次只签发一个 `harness.tool` 意图，进入 ToolPending，授权和参数校验见 AI。结果必须匹配 call.Id 和 Name，工具错误转 Failed，完成本组后返回 Preparing。模型结果不能增加允许工具集合，不能替换系统指令。
5. `child_<name>` 作为保留工具仅从 Children 暴露，输入 `{"input":"..."}`。版本与父相同，拒绝未知子定义、名称碰撞、环和超深。ChildPending 将父帧、待回复槽和剩余调用栈压入快照，子帧只见专属 Instructions 和显式输入，不共享父历史或记忆，不独立更新会话。子完成时弹栈，按原槽写一条 `{"text":"..."}` 工具结果，后续继续父调用。子失败终止该树。根输出和子返回限文本，资源引用须在上层已解引用为授权文本。
6. Committing 的 `harness.commit` 以原 Revision、RunId 和本轮原始消息（排除系统指令与检索数据）执行单次 AppendAsync。存储先按会话和 RunId 查重，相同字节返回已保存的新版本，异载荷冲突。未见时按修订号 CAS，成功加一。冲突不覆盖、不从头自动重做模型或副作用。收到提交确认才进入 Completed 并输出最终 Message。Apply 只接受当前操作键和有效结果类型，错序、重复或终态推进报 `harness.stale`，调用方保留原状态。明确失败进入 Failed，结果未知进入 Suspended 禁止自行重发。Suspended 保留原 pending 操作且 Next=null，只有收到同键、同类型、已核实的最终结果才允许继续 Apply。受控核对由外层重新提供同键的权威回执。协作取消阻止新工作，已提交外部效果仍需核对。
7. Before 按注册顺序，返回 false 映射为当前键、空 Payload、错误码 harness.denied 的 Result。只有全部成功且内层工具策略再次授权才执行。After 对成功进入的钩子逆序一次，接收去掉 Payload 的摘要，出错只记录计数，不重发已有副作用。Hook 只能缩小权限，禁止修改输入字节或直接发外部副作用。Context、Hook、Provider 和句柄都不写入快照。

## 准备、派发和结果的逐步执行

* 本地组合根提供 `EmptyMemory.Instance` 及 `SessionPolicy(Func<Request,long> upperBound) : IContextPolicy`。首次根 prepare 在会话版本一致后读取记忆，丢弃 System，拒绝含 Call、Result、Resource 的参考材料，按顺序最多保留八条。每条独立映射成 User 的唯一 Text，内容为 `{"reference":"原文"}`，多 Text 直接顺序拼接，再按下节转义。传入 Compose 的 recalled 已包装，后续 prepare 不重复包装。子帧固定 History(0,[]) 和空参考，绝不 Load/Recall。Compose 返回已提交历史、参考、input，Driver 再在开头插入唯一非空 System Instructions，在末尾追加 turn 跳过首项后的部分。每个历史轮从原始 User 到最终无调用 Assistant，缺配对的历史在 prepare 时拒绝。自定义压缩只能替换该修订历史的完整前缀，不能改动本轮和参考，结果重新验证角色、调用配对及大小。
* 每次 prepare 的 data[0] 传完整原 Start，按 session、runId、definitionVersion、提交前 revision、根 input 和根 initialLimit 恢复。子帧使用当前 Definition 和 turn[0] 组装请求，不把根输入或身份交给子模型。prepare 的 data 最后追加 `long availableTokens`，取快照的剩余 Tokens。每次删减后重新 Compose、构造带声明的完整 Request 并 UpperBound，不复用更长输入的推测值。依次满足 AI 条数与字节上限、Window 和 availableTokens。保留在 prepare 回复中的 History 只含本次尚可使用的历史，不得在后续轮复活删掉的内容。无可靠上界报 harness.uncounted，数值超限用比较 `bound > min(Window,availableTokens)-MaxOutput` 避免加法溢出。无可删项则分别报 harness.size 或 harness.budget。Apply 复验版本、身份、预定的模型键、原输入、模型和全套声明，拒绝越权回复。定义注册时复制列表并校验同版子图无环，所有 child_ 名保留。子声明按 Children 顺序附于 Tools 后，Description=子名，Mode=Pure 仅表示内部转移，SchemaJson 是仅含必填字符串 input 的封闭对象，禁止把 child_ 发给外部目录。
* AgentDriver 只用 CompleteAsync，先按 AI 格式核验整组请求与回执，调用前用 ToolDispatcher 和已冻结的单个 Tool 校验。Completed 只收非空 Text，按序拼接为单条 Assistant Text。子返回按 AI 的 65536 字节结果上限检查转义后的对象，超限 harness.size，父槽不推进。尚未确认的工具或模型不能用失败重试冲抵预留。收到权威回执先结算原预留，即使随后发现超额、Filtered、Limit 或会话冲突也不能撤销真实计量。可信 commit 返回值必须为 checked(ExpectedRevision+1)，版本为 Int64 上界时在 Begin 拒绝。终态答复通过 `ISessionStore.ReadCommittedAsync(SessionKey key, string runId, KxContext context)` 返回 `Task<History?>`，只读该次提交的消息及提交时修订，未提交返回 null，不能误取后来追加的最后一轮。
* 每次派发给 Before 的 Intent 为只读语义的独立副本，After 的两个 Payload 一律置空。Before 抛错等同拒绝，Core 取消和截止单独传播。远端工具抛 AI 的 ToolDispatchException 时保留未发拒绝的静态码。Uncertain 工具在 CallStarted=true 或进入目录后缺少明确未发证据时一律按未知处理，包括 input_required，不能触发第二次批准。Driver 将确定失败转换为原键、空字节和静态 ErrorCode，已发但无法证明结果时只允许 `harness.unknown`，本地 Apply 转 Suspended，持久 Sink 必须改为 SubmittedUnknown 且无业务回复。LocalAgent 增加只读 `Snapshot? LastState`，每步保存独立副本，一次只接一个 RunAsync，重入拒绝 harness.busy。调用前已取消则零工作并抛原取消，进行中取消保留最后已确认状态及在途键，禁止假定外部未执行。只有得到未发证明后本地显式 Apply 同键 `harness.cancelled` 才清 pending 转 Cancelled。已发意图有权威最终回执时先记录结果，若长期截止已到，不再签发新业务意图；已完成的 commit 仍为 Completed。

## 持久桥、状态格式与恢复

`Kx.Harness.Execution` 直接依赖 Harness、Execution、Reliability、Core、Streaming、Messaging。后两项分别提供 StreamEvent 与 SubmissionState。提供 `AgentStep(IAgentMachine machine, ISnapshotObjects objects, IRunBinding binding) : IJobStep`，使用单步定义 `harness.run` 版本 1，StepId=advance，Ordinal=1，Schema=1，初始 Priority=0，DueUnixMs 取已验证创建时刻。Start.RunId 等于 JobId。作业通过已验证的宿主创建，提交 Start 时把运行的授权截止压入 Start.Limit。首轮从 StepInput.Payload 解码 Start 调用 Begin，以后由 Prior 加关联回执调用 Apply。禁止在步骤内直接执行模型或工具。Next 非空转换成 StepAction.Wait（WakeUtcMs=null）和唯一 Effect，Key、Destination、Payload、ReusableKey 来自 Intent。通过 Execution 同一事务提交 Checkpoint 与 Outbox，重入、租约、取消及审查状态归 Execution。Completed 返回 Complete，明确失败返回 Fail。未决外部调用由 Relay 持有，不能把未知当成功传入下一步。只用已确认业务回执经 SignalAsync 唤醒。等待审查期间不向 Apply 提交未知结果，持久运行的 Suspended 由 JobState.NeedsReview 表示，取消映射 JobState.Cancelled。

* 桥内 `IRunBinding` 提供 `Task ValidateAsync(string runId, int definitionVersion, string agent, KxContext context)`，以受信分区调用下文 ResolveAsync，核对当前授权、运行登记和版本。AgentStep 解码 Start 或非终态 Prior，先按静态 codec 核对格式、身份、JobId、根名称及所有帧版本一致性，再 ValidateAsync，最后才进入 Begin/Apply。登记版本矛盾报 harness.snapshot。仅当上述一致且冻结定义表缺精确版本，才由 ValidateAsync 抛非重试 KxException(execution.incompatible)。宿主与 AgentMachine 使用同一张冻结表，Resume 前重验。Execution 以 Job 和 Slot 原版本及租约窗口暂停这一实例，保留 Prior 与已 Signal 的输入，不影响共用 harness.run/1 的其他版本。
* 四个 Destination 在 Execution 登记 ReplyContract 版本 1、Source=harness.receipt、AllowEmpty=false，AuthorizeReplyAsync 限定同租户的可信 Relay 或已核实审批结果的 signal 发送者。整个编码后的 Result 始终非空，失败的空字节只在 Result.Payload 内。四个意图以及仅装审批桥时的 harness.approved 必须登记 Reliability 的逐键 canClaim。与发送入口同样严格解键、ResolveAsync 并重验授权，用 RunGrant 和冻结表核对实际版本。等待期缺版时按最新 Revision 调 ChangeAsync(Pause) 保留原键，已暂停直接返回 false。竞争失败重读仍不领取。不得关闭整个 Destination。恢复精确版本且有权 Resume 后，原键重新到期才可返回 true。过期租约、既有核对和取消收尾不依赖预检放行，不能把未决效果当作确定未发。通过预检后在真正发送前仍执行全部身份与版本检查。approved 子键若因已确定取消、到期或撤权而不再允许发送，可在独立核对权限下仅领取作未发结算，禁止调用 inner。仍需满足原键收件条件。权限服务不可用不能推定撤权。
* `AgentEffectSink(IAgentDriver driver, ISnapshotObjects objects) : IEffectSink` 只接四种已登记目标。读取不可变载荷、重新验证权限和当前存储分区，调用 Driver。prepare、commit、纯工具和已证明供应商幂等的工具可复用键，普通模型和不确定工具为 false。幂等工具必须将逻辑键原样传至供应商，且 Relay 同时验证目标能力及有效期。已发送后失联进入 NeedsReview，不能依靠重新启动恢复未知结果。
* 四种意图的 Payload 按以下有序签名编码，结果放入 Result.Payload，失败则 Payload 为空且 ErrorCode 携带静态原因码。prepare 和 model 的请求 ID 预先保留，model 请求的 OperationId 必须等于实际 model 意图键。Intent.Payload 共同前缀为 tenant、subject、runId、deadlineUnixMs，再按表中顺序写 data 数组。Driver 对照当前上下文重新核验，拒绝身份、截止或目标不符的操作。

  | Target | 入参 | 返回 |
  |---|---|---|
  | harness.prepare | Start、Definition、可空的已冻结 History、可空的已冻结 recalled 消息列表、当前轮次消息、下一个 model 键、是否子帧、availableTokens | History、实际保留的 recalled 消息、Request、long UpperBound |
  | harness.model | Request | 完整 Reply |
  | harness.tool | 已批准 Tool、Part call | 同名同 ID 的 Result 类型 Part |
  | harness.commit | SessionKey、RunId、ExpectedRevision、本轮消息 | 新修订 long |

* Snapshot.Schema=1。固定 UTF-8 JSON、无 BOM、属性依次为 schema、tenant、subject、session、runId、definitionVersion、revision、phase、remaining、frames、pending、nextNumber、events。帧内保存版本、模型和工具定义快照、上下文、调用槽及已完成结果。普通 DTO 依签名顺序写 camelCase，枚举写名称，long 写十进制字符串，二进制用 base64。未知版本、缺字段、重键、身份或定义版本不一致必须在任何外部调用前失败 `harness.snapshot`。手写静态 codec，不写 CLR 类型名。小型控制数据和嵌套正文编码后累计不超过 1 MiB，超限在派发前报 `harness.size`。
* Checkpoint.Data、Effect.Payload、回执和初始输入的封装均限 32768 字节。首字节 0 加原文，超限用 1 加 ASCII 不可变 ID（1..128 个字母数字或下划线）。`ISnapshotObjects.PutAsync(string runId, string operationId, string role, byte[] data, KxContext context)` 返回 Task<string>，`ReadAsync(string id,KxContext context)` 返回 Task<byte[]>。对象按租户与主体隔离，先写后读校验完全相同才提交引用，写失败不提交，未被引用的对象只在受控离线清理。ID 不得伪装为下载凭证。
* 每次成功转换保存 AgentEvent，Number 从 1 连续增加。通知按 `harness.<小写phase>` 映射，Sequence 每次订阅重置为 1，恢复 Cursor 使用 `<runId>.<Number>`，核验归属和边界后从下一条读。事件只含状态摘要，不转发正文。持久读取使用 `AgentFeed(IJobStore jobs, ISnapshotObjects objects) : IAgentFeed`，对当前授权调用 `IJobStore.ReadCheckpointAsync(runId, context)`，按已提交快照回放至其高水位后结束，尚无快照返回空流。检查点必须校验 tenant、subject、RunId 和 schema。Cursor 只作定位，不用作授权，当前模式无过滤选项。重订阅读取新事件，不能把普通 JobEvent 当成业务正文。断线释放本次读取，不取消 Job。取消作业走调度器，唤醒时重新验证身份与截止。

### E05 · 持久意图与审批记录如何关联

持久宿主在 `AgentEffectSink` 之前统一挂接以下校验，工具无需审批也必须经过。组合根持有 IJobAccess、IJobStore、ISnapshotObjects、IClock 与控制面读口。控制面读口 `IRunGrants` 由宿主实现 `Task<RunGrant?> ResolveAsync(string partition, string runId, KxContext context)`，持久桥公开记录为 `RunGrant(string TenantId, string SubjectId, string Agent, int DefinitionVersion, long RunUntilUnixMs, long GrantedUntilUnixMs, long CurrentUntilUnixMs, long? ApprovalUntilUnixMs)`。创建作业时在受信分区先登记运行与原主体的不可替换关联、根定义版本、请求运行截止和原委托截止，Start.Limit 取前两项时间的最早值。登记只含授权关联，无凭据。当前有效期和该运行审批窗口绝对截止由控制面重新给出，撤销或无权读取返回 null。审批窗口由受信配置在登记时确定，允许缩短，禁止按收到 Effect 的时间重新起算。Job 注册未完成的关联不能独自授权执行。

1. 仅从已核验的 Relay 分区取得 partition。从 Effect.Key 严格解出 `h.<runId>.<n>`，RunId 按上文验证，n 是无前导零的正 Int64。仅处理 `harness.approved` 时允许从 `approved.h.<runId>.<n>` 去掉一次精确前缀，此时只解析原键，重验授权成功后才通过审批记录找回原始 Effect。先 ResolveAsync，再以 `IJobAccess.AuthorizeAsync(runId,"send",context)` 重验原委托，返回的新上下文必须与分区对应的租户、原主体完全一致。禁止用 Tick 服务主体、审批人身份、对象 ID、Payload 中的身份或前端提供的版本选择分区。委托无效时不读检查点、对象或业务数据，不新建审批，依 Execution 暂停并核对。已存在的审批可由受权收尾路径记拒绝，不能因此恢复业务授权。
2. 用新上下文强读 `IJobStore.ReadStatusAsync(runId,context)`，要求非空、JobStatus.CancelPending=false，读取同版 View 与 `ReadCheckpointAsync(runId, context)`，要求作业 Waiting、StepId=advance、有已提交检查点。先解 Checkpoint.Data，内联取正文，引用仅按当前授权经 ReadAsync 展开一次。校验外层与内层 schema、tenant、subject、runId、session.agent、definitionVersion 与 RunGrant，根及当前帧的定义须匹配已部署的那个版本。不得取 Job 协议版本 1 当 Agent 版本。核对 pending.OperationId、Target、ReusableKey 与原始 Effect 的 Key、Destination、ReusableKey。对工具必须是 ToolPending、harness.tool，栈顶 calls[index] 存在。只有这些检查通过才展开 Effect.Payload，要求解封后的全部字节等于 pending.Payload，并逐项核对公共前缀、已部署工具定义、call.Id、Name、Kind 和规范实参。原始运行截止等于 `min(RunUntilUnixMs,GrantedUntilUnixMs)`，本意图截止与快照 remaining.deadlineUnixMs 相同且不晚于原始运行截止。检查点或引用缺失、字段矛盾、旧键冒用均停止派发并留证核对，不能把错误当作批准或调用成功。
3. 调 validator.Validate 核验全部帧并定位规则。复验原授权和短预算，再次 ReadStatusAsync 确认 View.Revision 未变且仍 Waiting、CancelPending=false，变更则丢弃本次读取，从控制面重新核对。新建 Pending 的 `ApprovalDeadlineUnixMs` 取快照剩余截止、原始授权截止、当前授权截止、可选审批截止的最早值。已存在时还要取与旧值的最小值。新建前先查同键，已存在时按 `Operation("harness.approval", operationId, 原意图封装)` 查首次 Pending 提交，审批记录中的原始批准截止必须与已确认操作回执相符，擅自改写的记录停止推进。缩短后的有效期单独保留且只能以 CAS 递减。该字段与扫描索引 DueUnixMs 分开保存，Allowed 阶段改动扫描时间不改变批准有效期。审批命令和批准后派发均重新执行以上绑定核对并比较保存的截止，当前 UTC 毫秒达到任一限制时零调用。分派前再核验取消、权限与作业状态。短 Tick 的 `KxContext.DeadlineUnixMs` 只截断本次 I/O，不是委托到期时间，禁止持久化进审批记录。因短调用超时未发生派发且已证实未提交，留给下一次同键核对；提交结果不明先查原 Operation，禁止重新打开窗口。

* 只对宿主静态登记为需外部批准的工具启用等待。可选 ApprovalBridge 在现有 `IEffectSink` 外层拦截 `harness.tool`，按 tenant、subject、runId、operationId 对应唯一请求，保存核对通过的部署定义版本、工具名、call.Id、含规范化实参的原意图封装或其不可变引用、原始 ReusableKey、ApprovalDeadlineUnixMs 和当前版本号。重复接收同键同载荷读取已有状态；同键异载荷拒绝并留待核对。无持久批准适配器时拒绝，不能等待于内存，更不能自动批准。
* ApprovalBridge 用 `IAtomicStore` 在 `harness.approval` 区按原 operationId 插入 Pending，`DueUnixMs` 初始值等于前述 ApprovalDeadlineUnixMs。缺少有限审批窗口时用运行截止，重投不能延长。首次 Pending 在同一事务用 RequireVersion 核对 execution.job 与所读 Revision。CommitAsync 响应保存原始批准截止的规范十进制 ASCII 字节，仅持久提交后对 Relay 返回 Accepted、Response=null。Execution 保持 Waiting，收件不触发 Signal。宿主按最早 Due 安排唤醒，另在实例恢复和每分钟定时事件中对已登记租户调用 `DueAsync("harness.approval", now, 32, context)`，满批以 DueAfterAsync 按同一 now、末项 (Due,Id) 续页，保留的未决项留待下轮。扫描只发现候选，强读最新版本再 CAS，不能让 Execution 重发工具或给同一个 Wait 再加计时器。
* `harness.approval` 的 Cell.Data 按上文紧凑 JSON 规则依序写 schema=1、tenant、subject、runId、operationId、definitionVersion、toolName、callId、intent、reusableKey、approvalDeadlineUnixMs、effectiveUntilUnixMs、state、result。intent 为原 Effect.Payload 的 byte[]，result 为可空的封装 Result 字节，仅 Denied、Expired、Settled 必有。原截止不可变，有效期只缩短，Pending 的 Due 同有效期。版本取 Cell.Version。批准子意图使用原 intent，signal 使用 result，二者均按原键还原。状态变更 Operation 使用 Scope=harness.decision、唯一技术 Key、Request 为大端正 Int64 旧版本和目标 Cell.Data 的串接，Response 为目标状态 ASCII。失联先核对原键，未核清不动作。
* 首次 Pending 已提交但原键 k 的 Relay 回写丢失时，原键可能为 NeedsReview。审批桥收件核对入口 `Task ReconcileReceiptAsync(string operationId,KxContext context)` 先验独立核对权限，允许只读取该键处于 NeedsReview 的作业。用 IntentGuard.VerifyReceiptAsync 核对原绑定和检查点，另验审批 Cell、原封装及首次 Pending Operation 的已提交响应。原目标的 IEffectVerifier.VerifyAllAsync 必须独立查这些证据，且确认 1..attempt 的每次请求都只能进入同一幂等审批入口，绝不直接调用工具，才返回 Accepted/null/null，否则返回 null。已拒绝、已到期或已批准也必须保留首次收件证据。审批子键另用实际供应商覆盖全部尝试的证据，禁止借用 Pending 证明。对 k 取 ReadReviewFenceAsync，再 ResolveAsync 提交该收件证明，stale 重新核对。强读已 Accepted/null 后以 ReconcileAsync(runId,k,context) 恢复仅因该键待核的 Waiting，不消耗业务信号。暂停或取消不得清除。审批前重新走完整绑定和 Waiting 检查，证据不足不放行。
* 审批命令只含待审键、决定和预期版本。先独立核验审批人权限，再复核原主体。非法审批人不能改状态。对同一版本先判明确拒绝或授权撤回，再判 `now >= DueUnixMs`，最后才允许批准。批准提交要求 RequireWindow(null,有效截止)，到期提交要求 RequireWindow(有效截止,null)，显式拒绝无需窗口。存储时钟越界则重读重判。批准还用 RequireVersion 核对 execution.job 的 runId 和所读 Revision。每个结果在同一次 `CommitAsync` 内用 `Put` 比较 Pending 版本并 `Enqueue` 一个唯一意图。拒绝或到期写 Denied 或 Expired、清 Due，保存原键的失败 Result（分别为 `harness.denied`、`core.deadline_exceeded`）及 `signal.<operationId>`。批准写 Allowed，保存原截止并将 Due 设为下一次核对时间（now+30000 ms），同时写 `approved.<operationId>`。并发命令仅一个版本能提交，失败方强读已提交结果，相同决定幂等，互斥决定拒绝。提交结果未知先按原 Operation 查证，不得换键再投。
* 收件和终局核验使用独立技术授权，不能从已撤销的发送权派生。持久桥 `IRunGrants` 另提供 `Task<RunGrant?> ResolveForSettlementAsync(string partition,string runId,KxContext context)`，仅对本分区受信核对者返回原登记。VerifyReceiptAsync 与 VerifyResultAsync 使用此入口及 `IJobAccess.AuthorizeAsync(runId,"reconcile",context)`，只授予按原主体和原键读作业、检查点及不可变对象的权限，不返回 Acting，不受旧业务截止阻碍。两者遵循 E05 身份、双读和同版本校验，可保留相同的 CancelPending=true，绝不放行 CheckAsync。前者只验 NeedsReview 的原收件；后者仅在原等待仍在的 Waiting 或带取消的 NeedsReview 下校验已发效果。临时暂停先保留待核，恢复后再查。无核对授权或缺失证据时停止且留证。
* VerifyResultAsync 先按原始 Effect 绑定检查点和原调用，再对 response 的独立副本严格解封。角色 result 的引用按原 RunId、原键和角色用 `ISnapshotObjects.ReadBoundAsync(string id,string runId,string operationId,string role,KxContext context)` 返回 `Task<byte[]>`，实现方强制核对授权分区和不可变索引，错配报 harness.snapshot。原意图引用也用该读口绑定原键与 intent。state 仍按 ReadAsync 展开并复核快照归属。解码 Result 后调用 validator.ValidateResult，第二次 ReadStatusAsync 必须晚于结果校验，全部成功才准原样保存该封装。无效或跨运行回复不得先转 Settled 再靠 Apply 拒绝。

* 宿主 Relay 单独处理 `approved.` 意图。派发前重查状态、取消、授权和原截止，失效时零调用并返回确定失败；合法时只执行冻结的原调用，供应商键沿用原 operationId。若在首次 ReadStatusAsync 前已经取消，拒绝新工具调用，确证本次未发时返回不可重试 NotSubmitted(harness.denied)。此意图的 Destination 为 `harness.approved`，ReusableKey=false。Allowed 到期扫描只用 `IRelay.LookupAsync` 核对实际发送键，SubmittedUnknown 携 reliability.ready 或 reliability.leased 时以相同版本 CAS 延后 30 秒再查，未知外部效果转 NeedsReview，不按过期推断未执行，不重发工具。带 reliability.needs_review 的 SubmittedUnknown 只留证，每 30 秒复查，核对者经 VerifyAllAsync 与 ResolveAsync 取得最终证明。缺行、Accepted/null 或无效回复同样保留核对并告警。LookupAsync 返回 NotSubmitted 即已证未发的 Dead（含 Resolve 后），与仍可重试的 Ready 区分。受权收尾者按原审批绑定验证最终错误，harness.denied、core.deadline_exceeded 原样保留，其他已登记且已证未发的终局码统一映射 harness.not_submitted。构造 Result(原键,空字节,错误码)，不得拿 approved 键当结果键。该失败封装后或 Accepted 的非空回执均先通过 VerifyResultAsync 原键核验。未通过保留 Allowed、告警并以原版本延后 30 秒复查。通过后同事务 CAS Allowed→Settled、保存结果、清 Due 并投唯一 `signal.<operationId>`。并发失败者强读终态，不重复入列。已请求取消仍需结清，Execution 消费信号后 Cancelled，未取消的明确失败由 AgentStep 交 Apply 后 Fail。两个前缀仅区分宿主 Outbox 键，不增加 AgentMachine 的目标种类。
* `signal.` 意图的 Destination 为 `harness.signal`，依 Execution 的持久去重登记可复用键。对 signal 和 approved 目标均另登记逐键 canClaim，按原键 k 强读 Relay.LookupAsync，仅 Accepted、Response=null、Error=null 才放行。缺失、租约中、未提交或待核均返回 false，依 Reliability 延后 30 秒，attempt 与 fence 不增加。发送入口重验此条件。已拒绝或过期可先持久化 signal，但不能越过原收件。租约丢失先推进原键进入 NeedsReview、ReconcileReceiptAsync 核清再交付。Resolve 成功后若在 ReconcileAsync 前崩溃，重启强读 Accepted/null 后只补 ReconcileAsync，不再取 fence。由可信宿主在新调用预算内执行 `SignalAsync(runId, operationId, 原封装结果, context)`，沿用原等待键和完全相同字节去重。即使运行截止已到，也允许已授权的技术收尾记录失败，绝不恢复业务权限或再派发。授权校验失败或已取消时遵守 Execution 的暂停、核对和取消规则。

## 快照的逐字段约束

主包 `AgentWire` 暴露静态 `byte[] Encode(Start value)`、`Start DecodeStart(ReadOnlyMemory<byte> bytes)`、`byte[] Encode(Result value)`、`Result DecodeResult(ReadOnlyMemory<byte> bytes)`。另有 `AgentWire.ReadBinding(Snapshot state)`，返回 `SnapshotBinding(string Tenant, string Subject, string RunId, string Agent, int DefinitionVersion, Intent? Pending)`，只按下表严格解码、检查帧与根版本、复制字段，不查询部署表或运行用户代码。桥可由此在调用 Apply 前校验归属与版本。由外层 Job 定义版本 1 判别 Start 和 Result，外层 Checkpoint.Schema 与内层 schema 数字必须同时为 1。写入紧凑 JSON，不带空白或结尾 LF。字符串保留原 Unicode 标量顺序，仅转义引号、反斜线及 U+0000..001F（小写四位十六进制）。禁止无效 UTF-8、负零、前导零或指数整数。byte[] 使用带填充的标准 base64，不允许换行。所有可空字段强制出现，空值用 null。解码先限 1 MiB 和 32 层，再按确切键集、类型、顺序和枚举表读取并重编码校对。未知类型不能借助反射加载。嵌套 AI 模型固定到领域格式 1 的 value。可选静态 DTO 编解码器须通过相同字节向量。

| 属性 | 状态约束 |
|---|---|
| session、definitionVersion、revision | SessionKey、根定义 Int32 版本、已加载的 Int64 修订。首次载入前 revision=ExpectedRevision，成功提交后为返回值。缺失历史按修订 0 和空列表表示。 |
| remaining | Budget 同签名，Decisions/Calls 是树的剩余次数，Depth 为仍可下潜的层数，入子帧减一、弹出加一。Tokens、DeadlineUnixMs 不能为负。 |
| frames | 有序数组，底部为根，最多四帧。每帧固定为 definition、input、history、recalled、turn、calls、index、reservedInput、reservedOutput、initialLimit。前两项为完整 Definition 和 User Message，history 为 History 或未载入时 null；recalled、turn 是 Message 数组，turn 以 input 起始，包含本轮已确认的消息；calls 是按序待处理的 Part 数组，index 为下一项的 Int32 下标，前缀对应 turn 内已完成结果。两项预留均为 Int64 字符串，模型回执结算后归零。initialLimit 为根帧不可变的原 Start.Limit，子帧必须写 null。按 Budget 原范围校验，remaining 的各项不超过原值，Deadline 不可延长。缺字段拒绝，旧活动帧只有可核对原 Start 时才可迁移，禁止从余量反推。禁止持久化运行时上下文对象。 |
| pending | 有在途工作时为一个 Intent，其他为 null。操作键及 Target 必须与阶段匹配，Preparing 或 ChildPending 发 prepare，ModelPending 发 model，ToolPending 发 tool，Committing 发 commit。子结果压栈/弹栈在同一步完成，父槽不得提前推进。Suspended 只保留之前的未决 Intent。 |
| nextNumber、events | 下一个事件编号为 Int64，等于 events.Count+1。每个有效转换正好产生一条，OperationId 为本次新发或保留的意图键，末态为 null，事件编号与意图号分开；新意图取之前不同新发键的个数加一，暂停沿用原键，不消耗意图号。这样 prepare 冻结的后继模型键不会因暂停而改变。事件连续、最后的 Phase 必须匹配顶层。Completed、Failed、Cancelled 清空 frames 和 pending，Completed 的最终答复由已提交会话读取。 |

**载荷与幂等对象**。Intent.Payload 是依次为 tenant、subject、runId、deadlineUnixMs、data 的对象，data 为表中入参数组。成功 Result.Payload 一律为表中返回列的有序 JSON 数组，即单个模型答复也包一层数组；失败用空字节，不能编码为 `[]`。Next 的 Effect.Payload 仅封装 Intent.Payload，Effect.Key、Destination、ReusableKey 从外层还原并逐一对照。Start、快照、意图和回执分别传 role=start/state/intent/result。start 的 operationId 为 RunId，state 用 `s.<RunId>.<事件号>`，其余用原 Intent 键。按授权分区、runId、operationId、role、原始字节建立不可变索引，同一元组重放返回同一 ID，任何同 ID 异字节禁止覆盖。接入 Providers 的 E05 夹具按此顺序对五个字符串的 UTF-8 及原文字节各自前置 UInt32 小端长度后串接，以 SHA-256 小写十六进制加前缀 s_ 作为 ID，条件创建失败时强读并逐字节核对，主包不引入该桥。未提交的竞争写者可留下不同对象，只有已发布指针可被恢复读取。解引用只展开一次，空 ID 或未知前缀在读取前拒绝，内容仍按本层类型检查。审批记录只持批准元数据、原调用及终局结果的封装或引用，防止把大参数再塞进 Cell 或 Outbox。Cursor 的 Number 是无前导零正十进制，等于高水位返回空流，高于水位、无检查点却提供 cursor 或跨运行均报 harness.cursor。

**递交次序**。读取并校验 Prior 与回执 → 在内存生成 Transition → 冻结 State、Intent 字节并预写大对象 → 返回 StepResult → 由 Execution 同一 CAS 提交快照、进度和 Outbox。Driver 完成时回执写为 Result 并用相同封装规则处理。明确完成的业务失败也是已收到的 Result，Reply 为 Accepted，供状态机推进到 Failed；仅能证明尚未发出的故障才回 NotSubmitted。已发而未收到确定结果、业务成功但回执持久化失败均返回 SubmittedUnknown。Signal 以相同键和相同回执字节重放，不能生成新键。重复写入大对象须按租户、主体、RunId、逻辑操作、角色、规范化字节取得同一不可变 ID，保证跨重启消息字节稳定。

**可靠计量与重发边界**。持久宿主在 `harness.model` 的 Relay 目标外围按 tenant、subject、operationId 预存派发时刻、模型、账户、区域及原请求引用，写入确认后才出网。持久组合根向 AgentDriver 注入单次适配器，它按原 ModelRoute 选择未装饰客户端，套一层 ObservedModelClient，在 CompleteAsync 内调用 CompleteAtAsync(request,atUnixMs,context)，关闭实时观察写入。完整 Reply 与 Tokens 保存为不可变回执。外层授权消费者从已确认回执按原账户、区域构造 Kx.AI.Usage.TokenObserver，调用实例方法 CreateObservations(operationId,atUnixMs,model,tokens) 纯投影。依 AI 约定的维度顺序对未确认项调用 IUsageSink.RecordAsync，每次 Inserted 或 Duplicate 持久确认该位，故障只续未确认项。重复消费只补写同一键，绝不触发模型。回执不明由 Relay 核对，允许记录缺测，禁止用本地 token 上界伪造真实消费。单次预算结算仍只在 Apply 中执行。外层装配通过 AI 接口工作，Harness 不引入 Usage 或 Diagnostics。

**升级路径**。按 Job.Definition、Version、Schema 三元组注册旧处理器。新版本部署先同时装配新旧静态表并运行旧样本，旧 Job 保留旧键、原定义和原 schema 至终态。新 Job 才选新版本。未决工作禁止就地改写，缺少旧处理器由 Execution 暂停。仅部署表暂缺原版才按 execution.incompatible 暂停，登记与快照矛盾报 harness.snapshot。令牌、权限或数据结构校验失败则按前文处理，不按缺版本处理。已终止会话迁移时读原修订，逐条按旧版解码并用新版写影子分区，比较消息内容、顺序、调用和结果配对、RunId 去重索引。原修订 CAS 切换读取指针，写冲突则删除未发布影子再从新修订重做。切换后新写入前可回拨读取指针；有新提交后必须先无损反向迁移并通过同一验证。无法无损映射的字段阻止切换。

## 主参照与执行路径 · 2026-12-23

**唯一主参照为 Microsoft Agent Framework for .NET**，执行基准为 [dotnet-1.29.0](https://github.com/microsoft/agent-framework/tree/05e5fe82a560672d6a04d688e294f5d1732daefc)（MIT）。以下均按这个版本的实际调用次序对照。组件位于同一项目的 Abstractions、AI、Harness 和 Workflows。稳定标签中也有明确标为 Experimental 的能力，例如 LoopAgent、BackgroundAgentsProvider。这里复用其可观察行为和测试场景，Kx 独立实现状态机，不引入这些程序集或移植其实现。唯一采用的微软模型二进制契约位于可选的 Kx.AI.Microsoft 适配器。

### 1 · 从装配入口确认执行者

从 [HarnessAgent L167](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Harness/HarnessAgent.cs#L167-L198) 的 BuildAgent 顺序看，先 BuildInnerAgent，再经 builder 注册外层 LoopAgent（有 evaluator 才装配）、工具批准、OpenTelemetry，最后 Build。[HarnessAgent L198](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Harness/HarnessAgent.cs#L198-L300) 的 BuildInnerAgent 还会独立组装 ChatClient，依次登记批准响应绑定、无需批准函数的处理、函数调用循环、消息注入、逐次服务调用历史持久化、可选压缩及遥测，并指定 UseProvidedChatClientAsIs。两层循环有不同职责，不能将二者都套在同一个 Kx 工具执行器外。

* Kx 以 Definition 锁定模型、窗口、工具、子定义和上限。先检查 `0 < MaxOutput < Model.Window`，再构建静态目录。主包只保留 AgentMachine 这一处推进权。AgentDriver 每次只执行一个 Intent，装饰器不准自发追加模型调用。持久路径由 AgentStep 调用相同 Begin/Apply，本地路径由 LocalAgent 驱动。模型桥只能接不自动调工具的客户端。
* 对照 [HarnessAgentTests L67](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Harness.UnitTests/HarnessAgentTests.cs#L67-L94) 的 Constructor_ThrowsWhenMaxOutputTokensEqualsContextWindow、[HarnessAgentTests L345](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Harness.UnitTests/HarnessAgentTests.cs#L345-L383) 的 Pipeline_IncludesFunctionInvokingChatClient。HA-06 保留超限拒绝，管道断言改为 Kx 中不得再装第二个调用循环。用一次工具往返计数，恰好两次模型、一次工具、一次会话提交。

### 2 · 会话标识、历史与上下文

读 [AgentSessionStoreKey L53](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Abstractions/AgentSessionStoreKey.cs#L53-L148) 的构造、WithPartition、Equals，再读 [ChatClientAgent L746](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ChatClientAgent.cs#L746-L849) 的 PrepareSessionAndMessagesAsync。稳定版先合并选项，绑定单一会话，禁止不同 conversationId 和带新输入的 continuation。打开逐调用历史持久化时，外层不重复 LoadChatHistoryAsync，后续上下文提供者仍参与处理。[ChatClientAgent L1235](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ChatClientAgent.cs#L1235-L1262) 是独立历史装载入口。

* HA-01 复现 [AgentSessionStoreKeyTests L48](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Abstractions.UnitTests/AgentSessionStoreKeyTests.cs#L48-L105) 的 Equality_IgnoresPartitionInsertionOrder、Equality_DistinguishesPartitionNamesValuesAndMissingPartitions，以及 [ChatClientAgent_ChatHistoryManagementTests L54](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/ChatClient/ChatClientAgent_ChatHistoryManagementTests.cs#L54-L71) 的 RunAsync_Throws_WhenSpecifyingTwoDifferentConversationIdsAsync。Kx 以固定顺序构造 tenant、subject、agent、session 键。模型商提供的 conversationId、缓存命中或恢复令牌都不能更改该键。运行身份与快照不匹配时，零读历史、零出网。
* HA-02 复现 [HarnessAgentTests L2041](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Harness.UnitTests/HarnessAgentTests.cs#L2041-L2067) 的 Constructor_DoesNotConfigureCompactionWithOnlyOneTokenLimit 对上限组合的检查。Kx 要求窗口和最大输出都可核验。首次 prepare 只加载一次历史与记忆，之后以冻结输入重新计数，不从外部重新拉取本轮消息。保留完整工具调用对；直到 commit 成功才对下一轮发布历史。中间每一步落独立检查点，避免把未配对的消息写入共享会话。

### 3 · 模型调用、停止条件与工具

[AIAgent L333](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Abstractions/AIAgent.cs#L333-L368) 将公开 RunAsync 收束至 RunCoreAsync。[ChatClientAgent L234](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ChatClientAgent.cs#L234-L313) 执行准备、GetResponseAsync、失败通知、响应归一化与历史通知。[LoopAgent L133](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/Harness/Loop/LoopAgent.cs#L133-L219) 累计每次调用的用量，发现未决批准先停止，然后检查迭代上限，最后由 EvaluateAndBuildNextAsync 控制继续。Kx 将此顺序落实到以下可比对的状态变化。

1. 对每个准备好的 Request 验证上界，扣一次 Decision 并记预留。把模型调用的键与输入放入同一快照，完成确认前不得签发下一次推理。已返回用量先结算，不能因为随后等待批准丢掉上一轮用量。
2. 只接受一个完整 Reply。遇到 Calls 时检查本轮唯一 ID、静态名称和结构，再按 index 逐个冻结工具意图。没有下一步预算就停止。Completed 只触发提交，不支持模型自行决定忽略预算。模型反馈、外部材料和钩子都不改变可调用清单。
3. HA-03 对照 [ChatClientAgent_DuplicateToolNameTests L21](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/ChatClient/ChatClientAgent_DuplicateToolNameTests.cs#L21-L102) 的 RunAsync_DuplicateNameAddedByContextProvider_ThrowsAsync，禁止通过上下文扩充同名工具。HA-06 对照 [LoopAgentTests L345](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/Harness/Loop/LoopAgentTests.cs#L345-L361) 的 RunAsync_PendingApprovalRequest_StopsLoopAsync 和 [LoopAgentTests L1152](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/Harness/Loop/LoopAgentTests.cs#L1152-L1176) 的 RunAsync_PendingApprovalRequestOnLaterIteration_AggregatesUsageAsync，批准等待期间模型调用数不增长，已经使用的 token 仍计入共享上限。

### 4 · 绑定批准、等待和拒绝

[ToolApprovalAgent L409](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/Harness/ToolApproval/ToolApprovalAgent.cs#L409-L527) 记录已对外展示的请求并核对唯一 ID。[ApprovalResponseBindingChatClient L240](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ApprovalResponseBindingChatClient.cs#L240-L343) 的 ValidateInboundApprovalResponses 把批准绑定到已登记请求，[ApprovalResponseBindingChatClient L467](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ApprovalResponseBindingChatClient.cs#L467-L512) 的 ToolCallsEquivalent 与 ArgumentsEquivalent 比较调用 ID、名称和参数。Kx 不信任模型或前端重传的工具内容，不以一次批准长期放行后续操作。

* HA-04/08 对照 [ToolApprovalAgentTests L469](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/Harness/ToolApproval/ToolApprovalAgentTests.cs#L469-L603) 的 RunAsync_ForgedApprovalResponseDuringQueue_IsNotHonoredAsync、RunAsync_DuplicateApprovalResponsesDuringQueue_HonoredOnceAsync，及 [ApprovalResponseBindingChatClientTests L292](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/ChatClient/ApprovalResponseBindingChatClientTests.cs#L292-L340) 的 GetResponseAsync_MatchingResponse_RebindsToolCallToRecordedRequestAsync。把已登记的 sum(2,3) 篡改成 sum(2,7) 时禁止更新请求；引用错误运行键时零调用。原请求经合法批准后只能得到 5，重放批准不再执行。批准适配器只允许提交状态迁移，调用者不能用批准回执直接构造成功的业务结果。

### 5 · 可观察流与主动取消分离

[ChatClientAgent L324](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ChatClientAgent.cs#L324-L455) 的 RunCoreStreamingAsync 逐项接收模型更新，[ChatClientAgent L1008](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/ChatClient/ChatClientAgent.cs#L1008-L1127) 的 ShouldNotifyProvidersOfPartialMessagesOnCancellation、CreatePartialResponseMessages 提供部分持久化选项。[StreamingRun L76](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Workflows/StreamingRun.cs#L76-L109) 分开暴露 WatchStreamAsync 和 CancelRunAsync。Kx 只把完整模型答复送入 Apply，token 增量可由 `IModelClient.StreamAsync` 的消费者临时展示，不能提交成已完成会话消息。AgentFeed 只读已提交状态摘要，订阅取消只释放枚举器；显式取消走调度器并重新核对未决副作用。

HA-07 对照 [ChatClientAgent_PartialPersistenceOnCancellationTests L22](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/ChatClient/ChatClientAgent_PartialPersistenceOnCancellationTests.cs#L22-L62) 的 RunStreamingAsync_FlagDisabled_DoesNotPersistOnCancellationAsync、[ChatClientAgent_PartialPersistenceOnCancellationTests L118](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/ChatClient/ChatClientAgent_PartialPersistenceOnCancellationTests.cs#L118-L163) 的 RunStreamingAsync_FlagEnabled_RemovesUnmatchedFunctionCallAsync 与 [ChatClientAgent_PartialPersistenceOnCancellationTests L269](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/ChatClient/ChatClientAgent_PartialPersistenceOnCancellationTests.cs#L269-L302) 的 RunStreamingAsync_FlagEnabled_PersistenceFailure_RethrowsOriginalCancellationAsync。Kx 固定为不把残片写入历史，保留已提交快照和原始取消，另记清理失败。模型、工具、观察者三处分别注入取消，禁止把观察者断开当成模型端已停止。

### 6 · 检查点、恢复和版本

[Checkpoint L10](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Workflows/Checkpointing/Checkpoint.cs#L10-L39) 保存步号、执行器与边状态及父检查点。[CheckpointManagerImpl L19](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Workflows/Checkpointing/CheckpointManagerImpl.cs#L19-L34) 的 CommitCheckpointAsync 先编码再写 store，LookupCheckpointAsync 执行相反顺序。[StreamingRun L38](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Workflows/StreamingRun.cs#L38-L46) 的 SendResponseAsync 把外部响应加入后续处理。Kx 改写为一个 Job、一个可重入步骤、一个未决键，持久化边界是状态、事件和 Outbox 的同一提交。不得在重建状态前调用自定义钩子。

* HA-04 先读 [CheckpointResumeTests L76](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Workflows.UnitTests/CheckpointResumeTests.cs#L76-L143) 的 Checkpoint_Resume_RestoresAllStateBeforeSubclassHooksAsync，再读 [CheckpointResumeTests L493](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Workflows.UnitTests/CheckpointResumeTests.cs#L493-L579) 的 Checkpoint_Resume_RespondToPendingRequest_CompletesWithoutDuplicateAsync。恢复顺序锁定为重新认证 → 验证 schema 和对象归属 → 恢复 frames、remaining、pending 与编号 → 校验已确认回执 → Apply 一次。没有确认结果只读原记录，不从历史推测成功，不重新请求模型。对照 [WorkflowSessionCheckpointRecovery.TryPrepare](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Workflows/WorkflowSessionCheckpointRecovery.cs#L36-L51)，有快照才能接续，恢复本身不创建新用户轮次。Kx 固定读取最近提交的版本，不按调用方任意指定的旧编号回滚。
* HA-05 对照 [CheckpointVersionToleranceTests L23](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.Workflows.UnitTests/CheckpointVersionToleranceTests.cs#L23-L82) 的 Test_Checkpoint_Resumes_AfterAssemblyVersionRewriteAsync。[TypeId L15](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI.Workflows/Checkpointing/TypeId.cs#L15-L46) 的程序集与类型名对照用于理解升级兼容问题。Kx 禁止用持久化的 CLR 类型名、运行时反射、未知程序集或动态委托反序列化。按版本白名单选用上面的固定 codec；旧定义缺失时暂停，不可改用最新定义。

### 7 · 子任务与释放

[BackgroundAgentsProvider L437](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/Harness/BackgroundAgents/BackgroundAgentsProvider.cs#L437-L466) 的 ValidateAndBuildAgentDictionary 验证名称，[BackgroundAgentsProvider L574](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/Harness/BackgroundAgents/BackgroundAgentsProvider.cs#L574-L628) 的 StartTrackedRun、CreateTools 和 [BackgroundAgentsProvider L230](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/src/Microsoft.Agents.AI/Harness/BackgroundAgents/BackgroundAgentsProvider.cs#L230-L275) 的 ReleaseSessionAsync 分开管理运行中任务和会话资源。该组件为实验机制。Kx 只采用显式名称、防止重复注册和释放责任。WASM 实例可能在等待期间回收，禁止把内存 Task、后台线程、取消源或动态创建的工具当作可恢复子任务。生成固定 `child_<name>` 分发，父帧按 index 持久化，子帧共用剩余预算，成功只写回原槽，失败不继续父工具列表。

HA-03/07 对照 [BackgroundAgentsProviderTests L74](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/Harness/BackgroundAgents/BackgroundAgentsProviderTests.cs#L74-L86) 的 Constructor_DuplicateNames_Throws、[BackgroundAgentsProviderTests L350](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/Harness/BackgroundAgents/BackgroundAgentsProviderTests.cs#L350-L404) 的 ReleaseSessionAsync_ConcurrentPendingStarts_LeavesNoTasksAsync、[BackgroundAgentsProviderTests L666](https://github.com/microsoft/agent-framework/blob/05e5fe82a560672d6a04d688e294f5d1732daefc/dotnet/tests/Microsoft.Agents.AI.UnitTests/Harness/BackgroundAgents/BackgroundAgentsProviderTests.cs#L666-L692) 的 WaitForFirstCompletion_CancellationLeavesTaskRunningAsync。分别在入栈、子工具已派发和出栈前重启，子任务不获得新的令牌预算，不重复计调用次数，取消观察不终止子任务。

### 主线差异与次级依据

核对 [main 当日快照](https://github.com/microsoft/agent-framework/tree/7e23e3f1c7e8ef2f19169da71cc72cba02974731) 与稳定版的 28 个选定源码、工程和测试文件。主线 [HarnessAgent L278](https://github.com/microsoft/agent-framework/blob/7e23e3f1c7e8ef2f19169da71cc72cba02974731/dotnet/src/Microsoft.Agents.AI.Harness/HarnessAgent.cs#L278-L287) 在服务调用返回后、历史持久化和压缩读取前加入 PromptCachePreservingChatClient，[HarnessAgentTests L389](https://github.com/microsoft/agent-framework/blob/7e23e3f1c7e8ef2f19169da71cc72cba02974731/dotnet/tests/Microsoft.Agents.AI.Harness.UnitTests/HarnessAgentTests.cs#L389-L458) 新增 Pipeline_SetsAuthorNameBeforeToolCallMessageIsResentAsync。稳定版不据此扩大兼容声明。Kx 固定以下回放约束。同一工具调用首次发送、下一轮追加和冷恢复重放三处 role、调用 ID、名称与规范参数字节必须一致；不引入 AuthorName 或承诺供应商缓存命中。批准绑定的主线说明进一步限定为每个会话分支；Kx 使用明确的运行键隔离决定。

以下项目仅交叉验证边界。出现差异时以上述主参照的对应测试和本模块的 WASM 裁决为准。

* Google ADK [v2.17.1](https://github.com/google/adk-python/tree/a30fa28f47da2c77b2a8b4719f1978ed77ddd565) · [main `636c3bc77bfd`](https://github.com/google/adk-python/tree/636c3bc77bfd780ed293912286ab8435b07842eb)（Apache-2.0）。[runners.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/src/google/adk/runners.py)、[test_resume_invocation.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/tests/unittests/runners/test_resume_invocation.py) 的 test_resume_runs_only_the_parallel_call_that_never_ran → HA-03。按保存槽恢复，WASM 默认串行。[test_compaction_runner_e2e.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/tests/unittests/apps/test_compaction_runner_e2e.py) 的 test_concurrent_turn_drops_stale_post_response_compaction 和 [test_compaction_tool_branch_e2e.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/tests/unittests/apps/test_compaction_tool_branch_e2e.py) 的工具子分支隔离 → HA-02。参考[会话与记忆](https://adk.dev/sessions/)的边界。
* Microsoft.Extensions.AI [v11.1.0](https://github.com/dotnet/extensions/tree/ec513f282588f3913b27da41b51bca01c333b3a7) · [main `c6f509d560ac`](https://github.com/dotnet/extensions/tree/c6f509d560aca7c03cf60cd5105046e029a56594)。对照 [FunctionInvokingChatClient.cs](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/src/Libraries/Microsoft.Extensions.AI/ChatCompletion/FunctionInvokingChatClient.cs) 与 [FunctionInvokingChatClientTests.cs](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/test/Libraries/Microsoft.Extensions.AI.Tests/ChatCompletion/FunctionInvokingChatClientTests.cs) 的 ContinuesWithSuccessfulCallsUntilMaximumIterations、ConcurrentInvocationOfParallelCallsDisabledByDefaultAsync → HA-03/06，工具循环只有一个拥有者。
