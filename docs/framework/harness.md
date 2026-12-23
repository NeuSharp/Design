# Kx.Harness · 有界 Agent 循环和可恢复步骤

主包依赖 [Core](core.md)、[AI](ai.md)、[Streaming](streaming.md)。只处理运行约束、调用意图、状态和事件。企业工具许可、付费、审批决定、会话保留和客户配置留在宿主。Harness 不引用 HTTP、SignalR 或 Cloudflare，不执行模型生成的任意代码。持久执行由可选桥接 [Execution](execution.md) 与 [Reliability](reliability.md)。

## 公开协议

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

1. 所有存储键必须包含由入口验证的 TenantId 和 SubjectId，两者缺失均报 `harness.identity`。逻辑会话键还含 Agent、SessionId，运行键为租户内唯一 RunId，读取再核对主体。RunId 使用 32 位非零小写十六进制。Agent 名称限 `[A-Za-z0-9_-]{1,58}`，以便加上 `child_` 前缀后仍满足 AI 名称上限。SessionId 限 `[A-Za-z0-9_-]{1,64}`。同一个 Definition 的工具与子任务合计不超过 16，集合内全名唯一。Begin 校验版本>0、输入仅为 User 文本、ExpectedRevision≥0。固定每轮一个在途意图，序号从 1 开始，稳定键为 `h.<runId>.<十进制意图号>`，重启和租约变更都不重编。全部时间取 UTC Unix 毫秒，运行截止取父预算、Start.Limit 和子预算的最小值，每次执行前重新检查，不延长已存截止。当前宿主调用的短时截止只约束本次 I/O，持久运行的长期上限取 Start.Limit 内的截止，写入快照后只减不增。
2. 首个运行预算必须显式传入，允许配置的最大值如下。Decisions=16 次模型请求、Calls=32 次工具或子任务、Depth=3 层子任务、Tokens=65536，四项不可为负，Decisions、Tokens 必须为正。整个调用树共享计数，每次模型派发预留一个 Decision 和相应 token，每次工具或子任务派发预留一个 Call，prepare 与 commit 不扣模型预算。全部预留在派发前一次性写入，重启不重新扣减。某项预算耗尽只禁止继续消耗该项的意图，已有回执结算与最终提交仍可执行。下一意图将超限时进入 Failed/`harness.budget`。每次模型调用前由策略提供包含工具 schema 的可信输入上界，负数或无法保证时报 `harness.uncounted`，禁止按字符猜测。要求 checked(上界+MaxOutput)≤剩余预算且≤Model.Window。完成后仅按已知、非负且不超过各自预留的 Input、Output 归还差额，未知保留相应预留，超额即停止并标 `harness.overrun`，不掩盖实际观察值。
3. Preparing 首个 `harness.prepare` 意图加载会话，比较 Revision，冲突报 `harness.conflict`，再 Recall 至多 8 条只读参考消息。策略 Compose 顺序为固定 Instructions、已提交历史、去掉系统角色的参考材料（作为不受信数据包装进 User 文本）、当前输入。空间不足先丢最末参考材料，再按时间删最旧完整轮次，禁止拆开调用/结果。保留当前输入、系统指令及本次未完成整轮，仍超限则失败。准备结果携压缩后的请求及 UpperBound，后续每次推理前复用 prepare 进行再计数，使用已保存的历史和记忆版本，不重复采集。默认无记忆返回空数组。摘要扩展仅能以同一会话修订替换旧完整轮次，修订改变则丢弃旧摘要。
4. ModelPending 对应 `harness.model`。模型由 IModelRouter 选定，只接受完整 Reply。Completed 进入 Committing，Filtered/Limit 失败，Calls 按 Part 原顺序逐个处理，禁止调用半段参数。每次只签发一个 `harness.tool` 意图，进入 ToolPending，授权和参数校验见 AI。结果必须匹配 call.Id 和 Name，工具错误转 Failed，完成本组后返回 Preparing。模型结果不能增加允许工具集合，不能替换系统指令。
5. `child_<name>` 作为保留工具仅从 Children 暴露，输入 `{"input":"..."}`。版本与父相同，拒绝未知子定义、名称碰撞、环和超深。ChildPending 将父帧、待回复槽和剩余调用栈压入快照，子帧只见专属 Instructions 和显式输入，不共享父历史或记忆，不独立更新会话。子完成时弹栈，按原槽写一条 `{"text":"..."}` 工具结果，后续继续父调用。子失败终止该树。根输出和子返回限文本，资源引用须在上层已解引用为授权文本。
6. Committing 的 `harness.commit` 以原 Revision、RunId 和本轮原始消息（排除系统指令与检索数据）执行单次 AppendAsync。存储先按会话和 RunId 查重，相同字节返回已保存的新版本，异载荷冲突。未见时按修订号 CAS，成功加一。冲突不覆盖、不从头自动重做模型或副作用。收到提交确认才进入 Completed 并输出最终 Message。Apply 只接受当前操作键和有效结果类型，错序、重复或终态推进报 `harness.stale`，调用方保留原状态。明确失败进入 Failed，结果未知进入 Suspended 禁止自行重发。Suspended 保留原 pending 操作且 Next=null，只有收到同键、同类型、已核实的最终结果才允许继续 Apply。受控核对由外层重新提供同键的权威回执。协作取消阻止新工作，已提交外部效果仍需核对。
7. Before 按注册顺序，返回 false 映射为当前键、空 Payload、错误码 harness.denied 的 Result。只有全部成功且内层工具策略再次授权才执行。After 对成功进入的钩子逆序一次，接收去掉 Payload 的摘要，出错只记录计数，不重发已有副作用。Hook 只能缩小权限，禁止修改输入字节或直接发外部副作用。Context、Hook、Provider 和句柄都不写入快照。

## 持久桥、状态格式与恢复

`Kx.Harness.Execution` 直接依赖 Harness、Execution、Reliability、Core。提供 `AgentStep(IAgentMachine machine, ISnapshotObjects objects) : IJobStep`，使用单步定义 `harness.run` 版本 1。Start.RunId 等于 JobId。作业通过已验证的宿主创建，提交 Start 时把运行的授权截止压入 Start.Limit。首轮从 StepInput.Payload 解码 Start 调用 Begin，以后由 Prior 加关联回执调用 Apply。禁止在步骤内直接执行模型或工具。Next 非空转换成 StepAction.Wait（WakeUtcMs=null）和唯一 Effect，Key、Destination、Payload、ReusableKey 来自 Intent。通过 Execution 同一事务提交 Checkpoint 与 Outbox，重入、租约、取消及审查状态归 Execution。Completed 返回 Complete，明确失败返回 Fail。未决外部调用由 Relay 持有，不能把未知当成功传入下一步。只用已确认业务回执经 SignalAsync 唤醒。等待审查期间不向 Apply 提交未知结果，持久运行的 Suspended 由 JobState.NeedsReview 表示，取消映射 JobState.Cancelled。

* `AgentEffectSink(IAgentDriver driver, ISnapshotObjects objects) : IEffectSink` 只接四种已登记目标。读取不可变载荷、重新验证权限和当前存储分区，调用 Driver。prepare、commit、纯工具和已证明供应商幂等的工具可复用键，普通模型和不确定工具为 false。幂等工具必须将逻辑键原样传至供应商，且 Relay 同时验证目标能力及有效期。已发送后失联进入 NeedsReview，不能依靠重新启动恢复未知结果。
* 四种意图的 Payload 按以下有序签名编码，结果放入 Result.Payload，失败则 Payload 为空且 ErrorCode 携带静态原因码。prepare 和 model 的请求 ID 预先保留，model 请求的 OperationId 必须等于实际 model 意图键。Intent.Payload 共同前缀为 tenant、subject、runId、deadlineUnixMs，再按表中顺序写 data 数组。Driver 对照当前上下文重新核验，拒绝身份、截止或目标不符的操作。

  | Target | 入参 | 返回 |
  |---|---|---|
  | harness.prepare | Start、Definition、可空的已冻结 History、可空的已冻结 recalled 消息列表、当前轮次消息、下一个 model 键、是否子帧 | History、实际保留的 recalled 消息、Request、long UpperBound |
  | harness.model | Request | 完整 Reply |
  | harness.tool | 已批准 Tool、Part call | 同名同 ID 的 Result 类型 Part |
  | harness.commit | SessionKey、RunId、ExpectedRevision、本轮消息 | 新修订 long |

* Snapshot.Schema=1。固定 UTF-8 JSON、无 BOM、属性依次为 schema、tenant、subject、session、runId、definitionVersion、revision、phase、remaining、frames、pending、nextNumber、events。帧内保存版本、模型和工具定义快照、上下文、调用槽及已完成结果。普通 DTO 依签名顺序写 camelCase，枚举写名称，long 写十进制字符串，二进制用 base64。未知版本、缺字段、重键、身份或定义版本不一致必须在任何外部调用前失败 `harness.snapshot`。手写静态 codec，不写 CLR 类型名。小型控制数据和嵌套正文编码后累计不超过 1 MiB，超限在派发前报 `harness.size`。
* Checkpoint.Data、Effect.Payload、回执和初始输入的封装均限 32768 字节。首字节 0 加原文，超限用 1 加 ASCII 不可变 ID（1..128 个字母数字或下划线）。`ISnapshotObjects.PutAsync(byte[] data,KxContext context)` 返回 Task<string>，`ReadAsync(string id,KxContext context)` 返回 Task<byte[]>。对象按租户与主体隔离，先写后读校验完全相同才提交引用，写失败不提交，未被引用的对象只在受控离线清理。ID 不得伪装为下载凭证。
* 每次成功转换保存 AgentEvent，Number 从 1 连续增加。通知按 `harness.<小写phase>` 映射，Sequence 每次订阅重置为 1，恢复 Cursor 使用 `<runId>.<Number>`，核验归属和边界后从下一条读。事件只含状态摘要，不转发正文。持久读取使用 `AgentFeed(IJobStore jobs, ISnapshotObjects objects) : IAgentFeed`，对当前授权调用 `IJobStore.ReadCheckpointAsync(runId, context)`，按已提交快照回放至其高水位后结束，尚无快照返回空流。检查点必须校验 tenant、subject、RunId 和 schema。Cursor 只作定位，不用作授权，当前模式无过滤选项。重订阅读取新事件，不能把普通 JobEvent 当成业务正文。断线释放本次读取，不取消 Job。取消作业走调度器，唤醒时重新验证身份与截止。

## 快照的逐字段约束

主包 `AgentWire` 暴露静态 `byte[] Encode(Start value)`、`Start DecodeStart(ReadOnlyMemory<byte> bytes)`、`byte[] Encode(Result value)`、`Result DecodeResult(ReadOnlyMemory<byte> bytes)`。由外层 Job 定义版本 1 判别 Start 和 Result，外层 Checkpoint.Schema 与内层 schema 数字必须同时为 1。写入紧凑 JSON，不带空白或结尾 LF。字符串保留原 Unicode 标量顺序，仅转义引号、反斜线及 U+0000..001F（小写四位十六进制）。禁止无效 UTF-8、负零、前导零或指数整数。byte[] 使用带填充的标准 base64，不允许换行。所有可空字段强制出现，空值用 null。解码先限 1 MiB 和 32 层，再按确切键集、类型、顺序和枚举表读取并重编码校对。未知类型不能借助反射加载。嵌套 AI 模型固定到领域格式 1 的 value。可选静态 DTO 编解码器须通过相同字节向量。

| 属性 | 状态约束 |
|---|---|
| session、definitionVersion、revision | SessionKey、根定义 Int32 版本、已加载的 Int64 修订。首次载入前 revision=ExpectedRevision，成功提交后为返回值。缺失历史按修订 0 和空列表表示。 |
| remaining | Budget 同签名，Decisions/Calls 是树的剩余次数，Depth 为仍可下潜的层数，入子帧减一、弹出加一。Tokens、DeadlineUnixMs 不能为负。 |
| frames | 有序数组，底部为根，最多四帧。每帧固定为 definition、input、history、recalled、turn、calls、index、reservedInput、reservedOutput。前两项为完整 Definition 和 User Message，history 为 History 或未载入时 null；recalled、turn 是 Message 数组，turn 以 input 起始，包含本轮已确认的消息；calls 是按序待处理的 Part 数组，index 为下一项的 Int32 下标，前缀对应 turn 内已完成结果。两项预留均为 Int64 字符串，模型回执结算后归零。禁止持久化运行时上下文对象。 |
| pending | 有在途工作时为一个 Intent，其他为 null。操作键及 Target 必须与阶段匹配，Preparing 或 ChildPending 发 prepare，ModelPending 发 model，ToolPending 发 tool，Committing 发 commit。子结果压栈/弹栈在同一步完成，父槽不得提前推进。Suspended 只保留之前的未决 Intent。 |
| nextNumber、events | 下一个事件编号为 Int64，等于 events.Count+1。每个有效转换正好产生一条，OperationId 为本次新发或保留的意图键，末态为 null，事件编号与意图号分开；新意图取本次事件号，故暂停后允许意图编号跳号。事件连续、最后的 Phase 必须匹配顶层。Completed、Failed、Cancelled 清空 frames 和 pending，Completed 的最终答复由已提交会话读取。 |

**递交次序**。读取并校验 Prior 与回执 → 在内存生成 Transition → 冻结 State、Intent 字节并预写大对象 → 返回 StepResult → 由 Execution 同一 CAS 提交快照、进度和 Outbox。Driver 完成时回执写为 Result 并用相同封装规则处理。明确完成的业务失败也是已收到的 Result，Reply 为 Accepted，供状态机推进到 Failed；仅能证明尚未发出的故障才回 NotSubmitted。已发而未收到确定结果、业务成功但回执持久化失败均返回 SubmittedUnknown。Signal 以相同键和相同回执字节重放，不能生成新键。重复写入大对象须按租户、主体、RunId、逻辑操作、角色、规范化字节取得同一不可变 ID，保证跨重启消息字节稳定。

**升级路径**。按 Job.Definition、Version、Schema 三元组注册旧处理器。新版本部署先同时装配新旧静态表并运行旧样本，旧 Job 保留旧键、原定义和原 schema 至终态。新 Job 才选新版本。未决工作禁止就地改写，缺少旧处理器由 Execution 暂停。运行时收到不匹配版本属于不兼容，须暂停保留源记录；令牌、权限或数据结构校验失败则按前文处理，不按缺版本处理。已终止会话迁移时读原修订，逐条按旧版解码并用新版写影子分区，比较消息内容、顺序、调用和结果配对、RunId 去重索引。原修订 CAS 切换读取指针，写冲突则删除未发布影子再从新修订重做。切换后新写入前可回拨读取指针；有新提交后必须先无损反向迁移并通过同一验证。无法无损映射的字段阻止切换。

## 2026-12-23 依据

* Google ADK [v2.17.1](https://github.com/google/adk-python/tree/a30fa28f47da2c77b2a8b4719f1978ed77ddd565) · [main `636c3bc77bfd`](https://github.com/google/adk-python/tree/636c3bc77bfd780ed293912286ab8435b07842eb)（Apache-2.0）。[runners.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/src/google/adk/runners.py)、[test_resume_invocation.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/tests/unittests/runners/test_resume_invocation.py) 的 test_resume_runs_only_the_parallel_call_that_never_ran → HA-03。按保存槽恢复，WASM 默认串行。[test_compaction_runner_e2e.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/tests/unittests/apps/test_compaction_runner_e2e.py) 的 test_concurrent_turn_drops_stale_post_response_compaction 和 [test_compaction_tool_branch_e2e.py](https://github.com/google/adk-python/blob/636c3bc77bfd780ed293912286ab8435b07842eb/tests/unittests/apps/test_compaction_tool_branch_e2e.py) 的工具子分支隔离 → HA-02。参考[会话与记忆](https://adk.dev/sessions/)的边界。
* Microsoft Agent Framework [dotnet-1.29.0](https://github.com/microsoft/agent-framework/tree/05e5fe82a560672d6a04d688e294f5d1732daefc) · [main `7e23e3f1c7e8`](https://github.com/microsoft/agent-framework/tree/7e23e3f1c7e8ef2f19169da71cc72cba02974731)（MIT）。[AgentSessionStoreKey.cs](https://github.com/microsoft/agent-framework/blob/7e23e3f1c7e8ef2f19169da71cc72cba02974731/dotnet/src/Microsoft.Agents.AI.Abstractions/AgentSessionStoreKey.cs)、[AgentSessionStoreKeyTests.cs](https://github.com/microsoft/agent-framework/blob/7e23e3f1c7e8ef2f19169da71cc72cba02974731/dotnet/tests/Microsoft.Agents.AI.Abstractions.UnitTests/AgentSessionStoreKeyTests.cs) 的分区身份 → HA-01。[Checkpoint.cs](https://github.com/microsoft/agent-framework/blob/7e23e3f1c7e8ef2f19169da71cc72cba02974731/dotnet/src/Microsoft.Agents.AI.Workflows/Checkpointing/Checkpoint.cs)、[CheckpointResumeTests.cs](https://github.com/microsoft/agent-framework/blob/7e23e3f1c7e8ef2f19169da71cc72cba02974731/dotnet/tests/Microsoft.Agents.AI.Workflows.UnitTests/CheckpointResumeTests.cs) 的 Checkpoint_Resume_RespondToPendingRequest_CompletesWithoutDuplicateAsync 与 [CheckpointVersionToleranceTests.cs](https://github.com/microsoft/agent-framework/blob/7e23e3f1c7e8ef2f19169da71cc72cba02974731/dotnet/tests/Microsoft.Agents.AI.Workflows.UnitTests/CheckpointVersionToleranceTests.cs) → HA-04/05。采用[已完成步骤的检查点](https://learn.microsoft.com/en-us/agent-framework/workflows/checkpoints)，持久化使用显式 schema。
* Microsoft.Extensions.AI [v11.1.0](https://github.com/dotnet/extensions/tree/ec513f282588f3913b27da41b51bca01c333b3a7) · [main `c6f509d560ac`](https://github.com/dotnet/extensions/tree/c6f509d560aca7c03cf60cd5105046e029a56594)。对照 [FunctionInvokingChatClient.cs](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/src/Libraries/Microsoft.Extensions.AI/ChatCompletion/FunctionInvokingChatClient.cs) 与 [FunctionInvokingChatClientTests.cs](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/test/Libraries/Microsoft.Extensions.AI.Tests/ChatCompletion/FunctionInvokingChatClientTests.cs) 的 ContinuesWithSuccessfulCallsUntilMaximumIterations、ConcurrentInvocationOfParallelCallsDisabledByDefaultAsync → HA-03/06，工具循环只有一个拥有者。
