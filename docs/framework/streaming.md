# Kx.Streaming · 可取消的事件流

用途是让本地消费者、Execution、模型调用与 Harness 使用一种有界拉取约定。HTTP/SSE、Hub、持久日志和队列在外层。NuGet `Kx.Streaming → Kx.Core`，不传递 JSON、网络、Channel、数据库、DI 生成器。保持普通方法返回 `IAsyncEnumerable<T>` 的能力，仅需可观察事件语义的地方才引入此包。

## 订单列表逐项返回 · S-Orders

业务已有可取消仓库读取 `IAsyncEnumerable<OrderDraft> Follow(KxContext context)` 时，在 [OrdersController](http.md) 增加下列方法即可按项发 SSE。Orders 是应用服务，OrderDraft 见 [Serialization](serialization.md)。单次 HTTP 请求不需要另写推送循环。

```csharp
[HttpEndpoint("GET", "/events", "orders.events")]
[RequireAccess("orders.events", "orders.read")]
public IAsyncEnumerable<OrderDraft> Events(KxContext context)
    => orders.Follow(context);
```

下文两个 Events 重载中，单参固定 kind 为 "item"，显式 kind 走相同检查。该方法只投影，直连 consumer 用 `StreamPump.CopyAsync(StreamPump.Events(values),sink,clock,context)`。生成的 HTTP 入口把 Events 的结果直接交 SseWriter，Hub 入口直接枚举一次 Guard，RPC 仍由显式接口提供事件形状。已是 StreamEvent 的序列永远不再套 Events。入口未引用 Streaming 时仅针对用到事件的声明报错，普通 HTTP 不变。

* 调用时拒绝 null 源，按 Kind 规则检查常量，跨传输保留 kx.end。返回单次投影，二次领取报 streaming.consumed。投影先取得枚举 token，首次 Move 才调用 source.GetAsyncEnumerator(token)。每个 Move 只等待一次底层 Move，true 后只读一次 Current，序号从 1 递增，Kind 固定，Cursor=null。在 long.MaxValue 后仍允许最后一次读到 false，若为 true 则抛 streaming.sequence，不访问溢出项 Current。不缓存历史，不提前探测终点，不建第二份链接。失败、break、取消均由外层 Guard 驱动 Dispose，投影把 Dispose 转交源一次。
* 只对直接返回 `IRecoverableStream<OrderDraft>` 的 HTTP 方法启用恢复。空 Last-Event-ID 等价 null，重名或非法值报 streaming.cursor。其他返回形状收到非空位置在取服务前报 streaming.unsupported。恢复源工厂按已经核准的租户、主体、资源和过滤器创建，执行 `ReadAfter(cursor,context)`，惰性读取见下文。Hub 与 RPC 通过请求记录的显式 Cursor 传位置，禁止从连接 ID 猜测。只拿到序号的旧版本客户端不能把序号当作恢复位置。
* 请求作用域由传输入口持有到流关闭。仓库把 GetAsyncEnumerator 收到的 token 传给等待中的存储读取，源用 async iterator 时标注 [EnumeratorCancellation]。独立使用 Guard 时，调用者也要在循环退出时等待释放。空流、业务终态、传输取消三者分别记账，宿主没有断线通知或无法停止读取时不得宣称支持可取消长流。

## 发布面与所有权

**S-Isolation · 谁需要事件协议。** 普通 IAsyncEnumerable 或 Memory 的应用无需安装此包。只需要有序事件、重放约束和取消时选装 Streaming 与 Core。源决定业务游标和可恢复性，消费端决定何时确认，StreamPump 只保证本次订阅的次序、取消和清理。重放存储、队列确认、持久检查点、网络写入与格式化均留在调用方。HTTP GET、RPC 的 POST SSE 由 SseWriter 独占出站 Guard，Hub 由本次选择的 HubMethods 或 RpcHubStreams 二选一。消费端调用 CopyAsync 时交原始序列，已被外层守护的序列不再交给 CopyAsync。原生字节上传继续使用各自的读写端口，不额外分配 StreamEvent。取消上游只影响该次调用，不得据此提交或删除检查点。

以下为签名清单，方法体省略。类型均位于 `Kx.Streaming`。

```csharp
public readonly record struct StreamEvent<T>(
    long Sequence, string Kind, T Value, string? Cursor = null);

public interface IRecoverableStream<T>
{
    IAsyncEnumerable<StreamEvent<T>> ReadAfter(string? cursor, KxContext context);
}

public interface IStreamSink<T>
{
    Task WriteAsync(StreamEvent<T> item, KxContext context);
}

public static class StreamPump
{
    public static IAsyncEnumerable<StreamEvent<T>> Events<T>(IAsyncEnumerable<T> source);
    public static IAsyncEnumerable<StreamEvent<T>> Events<T>(IAsyncEnumerable<T> source, string kind);
    public static Task<byte[]> CollectBytesAsync(IAsyncEnumerable<ReadOnlyMemory<byte>> source,
        int maxBytes, IClock clock, KxContext context);
    public static Task<long> CopyAsync<T>(IAsyncEnumerable<StreamEvent<T>> source,
        IStreamSink<T> sink, IClock clock, KxContext context);
    public static IAsyncEnumerable<StreamEvent<T>> Guard<T>(
        IAsyncEnumerable<StreamEvent<T>> source, IClock clock, KxContext context);
}
```

* 每次调用 Guard 产生仅可枚举一次的序列，重复 GetAsyncEnumerator 抛 `streaming.consumed`。要再次订阅，重新调用源工厂和 Guard。每次订阅只取一次底层枚举器。不缓存或暗中重新枚举一次性源。空源合法。CopyAsync 在 Guard 之上串行写入，成功返回写入数，异常不返回部分成功数。调用者拥有 sink，Pump 拥有本次枚举器及 link。sink 在任务成功前须消费或复制缓冲引用。
* Sequence 是**本次**订阅从 1 开始的连续正 Int64，与业务持久序号分离。先校验再传给消费者，出现跳号、倒退、重复或上限后还有值即 `streaming.sequence`。到达上限后仍能正常结束。Kind 按 ASCII `[a-z][a-z0-9_.-]{0,63}` 全串校验，错误为 `streaming.kind`。Value 使用 T 的可空性，调用者选择已知闭合类型。序号跨 JS 使用十进制字符串。
* 无恢复能力的源全部 Cursor 为 null。支持恢复的源每项携带 `[A-Za-z0-9._~-]{1,512}` 不透明定位符。首项确定模式，混用、非法字符、超长或连续两项同一非空值为 `streaming.cursor`。通用层不比较字典序、不持有历史集合。恢复源以已核验的租户、主体、订阅资源、过滤条件和模式版本为订阅键。保留期内同一订阅的同一持久事件跨快照、进程和重订阅必须复用同一 Cursor，不同事件不得共用，位置裁剪后禁止复用旧标识。恢复请求经原操作重新鉴权，按已验证 tenant、subject、订阅资源、过滤条件、模式版本校验归属。非法或不属于当前订阅统一 `streaming.cursor`，已过保留期为 `streaming.expired`，不支持恢复却提供游标为 `streaming.unsupported`。不泄露其他订阅是否存在。
* ReadAfter(null) 从现存最早可读事件开始，ReadAfter(c) 跳过 c 对应项。先在存储边界取得高水位 H 和订阅位置，用持久序号顺读至 H，再从 H 后读取。通知仅唤醒重读，不能作为唯一的新增事件来源。遇保留窗口越过尚未读出的持久位置则失败。外部提交游标必须晚于业务消费成功，断开后允许重复，业务侧按订阅键和 Cursor 持久去重，应用副作用与去重记录原子提交或使用等价幂等键。不得以 Value 或本次 Sequence 去重。无限实时流结束只说明订阅关闭，业务终态应有领域事件。Execution、Reliability 或应用拥有存储与重放实现。
* 事件序列不编码通用“出错事件”或“完成项”。正常为 MoveNextAsync=false，协作取消为 OperationCanceledException，预算为 `core.deadline_exceeded`，领域错误保留 KxException。外层必须屏蔽其他异常消息。流订阅取消只释放本次读取资源，对独立作业的取消须走作业命令。

### S-Product 有界拼接一次性字节流

小型预览需要一次取得完整内容；上传、下载和无限流仍使用逐项消费。Kx.Streaming 的 StreamPump 增加 `public static Task<byte[]> CollectBytesAsync(IAsyncEnumerable<ReadOnlyMemory<byte>> source,int maxBytes,IClock clock,KxContext context)`。只处理字节源，调用者不必实现 sink，不引入 HTTP 或缓冲池依赖。

* 调用时检查非空参数及 maxBytes 属于 0..1048576，超界 ArgumentOutOfRangeException。按 `Guard(Events(source),clock,context)` 单次订阅。空源成功返回空数组。每项允许借用到下次 Move 或释放前。每次读取后立即核对该片长度不大于剩余额度，将有效切片复制入私有缓冲后才能请求下一项。早期片段绝不保留源的 Memory 引用。
* 最多接收 4096 项，空片算一项。恰满字节或项数时仍须探测结束。收到第 4097 项或首次超字节数立即以 streaming.overflow 退出，不读取后继，不交付前缀。取消、截止、源错误与清理优先级按 Guard 和 CopyAsync。只在完整结束且释放成功后公开结果。零长度返回 Array.Empty，其他结果为独立、准确长度的数组。
* 首个非空合法片段才分配 maxBytes 大小的目标，等长时直接交付，不足时只复制一次已用前缀。目标与结果同时存活的有效数组容量不超过两倍 maxBytes，不包括调用者持有的输入。消费者必须显式选限额，不能用该 API 隐式缓冲 SSE 或长流。

## 拉取、取消与故障优先级

| 转换 | 动作 | 验收不变量 |
| --- | --- | --- |
| 未开始 → 首次 Move | 先 `enumeratorToken.ThrowIfCancellationRequested()`，再 `context.ThrowIfStopped(clock)`，两者均通过才以 `context.Link(enumeratorToken, null)` 建 lease，复查 lease.Context，再用其 Cancellation 创建源枚举器 | 链接失败未访问数据源。若源工厂已抛，仍释放 lease |
| 可读 → 等待一项 | 每次读取前后复查预算和取消，每个 ValueTask 只 await 一次。true 后验证元数据，false 进入收尾 | 同一枚举器并发 Move 或读取期间并发 Dispose 由外壳拒绝 `streaming.busy`，不损坏原状态 |
| 已取项 → 等待 sink | 复查停止，再 await WriteAsync，再复查。写成功才允许请求下一项 | 同时在途至多一项，零预读，不并发写。传输层自己对编码后的字节设限 |
| 任一活动态 → 收尾 | 退出、break、取消、异常均先 await 枚举器 DisposeAsync，再释放 lease。仅一次，重复已完成的 Dispose 为空操作 | 已关闭 Move 返回 false。Current 仅成功 Move 后到下次 Move 或释放前有效，其余抛 InvalidOperationException |
| 收尾失败 | 原始异常优先，清理异常只作受控诊断。仅清理失败则传播清理异常 | 禁止覆盖已确认的写失败，禁止再请求一项 |

适配器把断线 token 与父上下文 link 到枚举完成，梳理写端被阻塞时的取消路径。协作取消依赖底层 I/O 实现，禁止通过丢弃未完成任务伪造停止。不可暂停的回调源用单生产者单消费者、至多 16 项且累计至多 65536 字节的有界队列，首次超过任一上限时中止上游并以 `streaming.overflow` 结束，释放未交付项，禁止静默丢弃。能控制拉取的源直接串行，不加此队列。WebSocket 宿主接受写入不代表远端已消费。

## 依据与边界

2026-12-23 核读 [Reactive Streams 1.0.4](https://github.com/reactive-streams/reactive-streams-jvm/tree/944163a4b2477a2bebaaada86b0ba910b6302f2f) 与 [主线 PublisherVerification](https://github.com/reactive-streams/reactive-streams-jvm/blob/a625d3aba756e9842ad1291a5b73f5db280b6168/tck/src/main/java/org/reactivestreams/tck/PublisherVerification.java)。吸收需求量、顺序、完成、取消可重复和回收约束。每次 Move 代表最多一项需求，不实现 Java 的 request(n)、Scheduler 或 TCK 二进制兼容。[Spring WebFlux 返回流](https://docs.spring.io/spring-framework/reference/web/webflux/controller/ann-methods/return-types.html) 与 [7.1.1 后主线写入器](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-web/src/main/java/org/springframework/http/codec/ServerSentEventHttpMessageWriter.java) 体现按项刷新与未消费缓冲释放，传输行为见 [HTTP](http.md)。

NetWasm [v0.17.1 枚举契约](https://github.com/zion-sati/NetWasm/blob/v0.17.1/src/NetWasm.CoreLib/Collections/Generic/IAsyncEnumerable.cs)、主线 [MoveNextAsync](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/src/NetWasm.CoreLib/Collections/Generic/IAsyncEnumerator.cs) 与 [取消链接](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/src/NetWasm.CoreLib/Threading/Cancellation.cs) 具有必要签名。Guard 采用显式枚举器以检查重入。源端 async iterator 如在发布后 lowering 失败，适配层改用同接口的显式状态机重跑；BCL 签名、取消、异步释放任一缺失则该宿主流能力不通过。当前只用 N 的锁定 NetWasm 产物判定 Worker 兼容性。后续编译器保持公开接口，独立验证适配器。CoreCLR 源码检查不能代替发布探针。

## 跨协议的编码与位置

单一事件 `StreamEvent<string>(1,"item","月","c7")` 在不同介质的投影如下。事件只持有值，不提供默认 JSON 反射入口。通过应用组合根传入的强类型编解码器只处理 Value。若使用独立 Kx.Serialization，先将该值的 Encode 结果校验为单一 UTF-8 JSON 值，再直接嵌入目标对象。不得把已编码的 JSON 再包成另一段字符串。

| 字段 | SSE | Hub 的 item | 持久源 |
| --- | --- | --- | --- |
| Sequence | data.sequence 为 "1" | sequence 为 "1" | 重开后从 1 重算，不写成永久事件 ID |
| Kind | event 为 item | kind 为 item | 稳定的业务类别。跨 SSE 与 Hub 的操作一律保留 kx.end 给 SSE 终态 |
| Value | data.value 为 `"\u6708"` | value 为 `"\u6708"` | 源自行维护类型版本，禁止用连接协商版本替代 |
| Cursor | id 为 c7 | cursor 为 "c7" | 仅在业务消费成功时确认 c7，epoch 变化由源重新检查 |

阅读交付点有三种。**源读出**后只在当前订阅内增加候选序号。**写入成功返回**后增加 CopyAsync 成功写数；它不修改持久位置。**消费确认**由业务订阅方单独提交。通用 Pump 不持有编码器。若 sink 在 WriteAsync 内编码，须区分进入方法、向宿主提交、方法成功返回三个观测点。源读取成功但编码失败时应先停写再释放，记录失败的候选序号，禁止对剩余源继续 Move。若写出已经确定成功又遇到取消，Cancel 终止后续工作，不把已写数据改判为未发送。重放以最后持久确认的位置为准。

不可暂停源队列的容量单位是回调已经交付的、不可变的有效载荷字节，不按 CLR 对象大小或数组容量推测。回调只能提供未编码对象时，须先由宿主声明并执行有界编码，无法给出字节上界则注册失败 `streaming.unsupported`。同时满足项数和字节数两个上限才可入队，在途写占用仍计入上限，当前块由桥枚举器持有，写结算后仍可重读 Current。仅在下一次取得读取权的 Move 开始或 Dispose 时清除 Current、归还该块并扣减额度一次。对第一个溢出拒绝入队、停止上游、清空未发项并释放，已交给宿主的写等待真实结算。取消与溢出竞争时，首个已登记的终止原因获胜。所有清理动作都只执行一次。

## 从订阅到恢复的执行次序

1. Guard 构造时只保存参数，GetAsyncEnumerator 以一次性门取走订阅权，尚未 Move 就 Dispose 也不可再次领取。打开响应、订阅 SDK、获取存储读事务均推迟到首次实际 Move。源的 Get 抛错由源自身回收已取得的局部资源。Guard 只释放已成功交接的枚举器。已打开的响应在交给惰性读取器前必须一直有外层所有者。
2. 每次 Move 首先独占读取状态，清除旧 Current，再进入源。源返回 true 只读取一次底层 Current，将值存入局部变量。校验后再次检查停止，随后在同一状态转换里发布当前值和序号。重复读取 Current 不重复运行用户 getter。Guard 只复制事件结构，Value 为借用的内存时有效期止于下一次 Move 或 Dispose，留存须由消费者复制。CopyAsync 和 SseWriter 自己包 Guard，上游传未经包装的业务源。自定义消费者直接枚举 Guard。
3. 取消回调只发出停止信号，由持有读取权的路径收尾，不在回调栈 Dispose 或执行用户代码。等待中的 I/O 须使用已链接 token。实际 I/O 错误优先保留；无操作错误时在检查点按取消、截止、元数据错误顺序裁定。读取期间取消后返回 true 的值也不得发布。外部释放和内部收尾共享一次性关闭状态。无论源 Dispose 是否失败都在 finally 释放 Guard 内部 lease 并清空 Current。CopyAsync、SseWriter 和其他消费循环捕获首个操作错误，显式等待 DisposeAsync，再以原堆栈抛出主错。禁止用会覆盖写错误的隐式收尾。外层若以另一 lease 开 scope，还要依次尝试关闭 scope、外层 lease，最后才释放宿主父源。
4. 恢复源必须有按持久位置的有序索引和保留水位。先检查归属，再区分位置无效与过期。取 H 时同时读取最早仍可恢复的边界和通知代数。短读事务只取下一项并复制，交付前关闭事务，不在下游慢写期间持有读锁。过滤后的持久号可以不连续。过期判定依据存储明确的裁剪边界，禁止按序号缺口猜测。H 读尽后先登记下一次唤醒，再复读水位，发现增长即取消登记并继续拉取。无增长且未终止才等待。可能丢通知的源由适配器每 1000 ms 或更短剩余预算复查一次，即使通知丢失也不会永久停在 H。没有计时能力时只允许提供可原子等待版本变化的可靠存储。两者都没有则拒绝注册实时恢复能力，有限快照仍可独立使用。退出时注销唤醒并释放本次等待。
5. 不可暂停回调桥由宿主提供，入队前在同一个临界区检查剩余字节和剩余项数，先占额度再复制。取消订阅、归还缓冲、完成等待者均在锁外执行。同步退订触发的迟到回调只能归还其持有的资源。完成信号排在已入队数据之后，失败或取消则清空未发项，任一终态后不得复活。
6. 回调桥与**宿主专用消费循环**共享一个终止状态。首个失败（含 overflow）或取消在上述临界区登记，唤醒等待读取者。循环直接枚举 Guard，每次取下一项前在同一临界区检查终止并取得本次读取权，锁外才 Move。写在途时发生溢出，等待写结算，再检查已登记的主因，抛 `KxException`（`streaming.overflow`），不再 Move，finally 等待 Guard.DisposeAsync 触发桥归还最后一块。因停源引出的取消或后续写错只作诊断，已确认写仍计一次。正常完成排在队尾，允许排空后 Move 得 false。通用 CopyAsync 只能观察 Move、Write 与上下文，不能从一次写成功推断私有队列已溢出。
