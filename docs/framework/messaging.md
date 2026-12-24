# Kx.Messaging · 发送、投递与逐条确认

`Kx.Messaging` 仅引用 [Core](core.md)。`Kx.Messaging.Cloudflare` 直接引用 Core、Messaging、Kx.Cloudflare.Runtime，绑定队列名称、宿主提交状态和逐条确认。订阅在部署时声明。发布者不需要数据库、路由图或常驻消费者。持久去重和投递恢复见 [Reliability](reliability.md)。

Kx.Messaging 各自声明唯一 `[assembly: AssemblyMetadata("Kx.Generation","1")]`。生成时只检查当前路径实际使用的运行库，未选桥不需安装或探测。

## MSG20 · 最小发送路径

仅由应用绑定已授权 transport、clock、ids 与下例 CountCodec。显式装配无需 worker、生成器、隔离库或消息处理器。保留 [Spring 发送模板](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-messaging/src/main/java/org/springframework/messaging/core/AbstractMessageSendingTemplate.java#L86-L107) 的目标选择和提交分离。默认目标来自静态契约，传输层仍须确认权限和实际配额。

```csharp
var codec = new CountCodec();
var table = MessageTable.Create(b => b.Output<Counted>("stock","bin.counted",1,codec));
var bus = new MessageBus(table,transport,clock);
var counts = new MessageSender<Counted>(bus,"stock","bin.counted",1,clock,ids);
var receipt = await counts.SendAsync(new Counted(7),verified);
```

`Kx.Messaging.MessageSender<T>(IMessageBus bus,string destination,string kind,int version,IClock clock,IIdSource ids)` 为 sealed，实现 IMessageSender&lt;T&gt;，参数按本页协议校验。普通 DTO 生成工厂返回此实现。与持久原帧共用目标时改由应用生成的适配器先编码，否则不得双重注册。只发消息的装配中 Input、Reason、IQuarantine、订阅者实例、Relay、策略、调度、SQL 与云队列适配均为零。只注册本地事件时也不构造 MessageTable 或 MessageBus。订阅消费与隔离是另一个入口，单条回执不证明消费成功。连接返回不明时向调用者保留原 Id 与 SubmittedUnknown，禁止自动提升级别或启用后台重试。

## 业务入口 · 发一条消息或通知本地订阅者

在 worker 模板里加入以下声明即可生成收发端。例中货架号按一个无符号字节传输，0 是不参与盘点的占位值。外部真实队列、可信租户映射、死信和隔离库由部署提供。只需要进程内通知时，保留 EventListener 与 IEventPublisher 即可。

```csharp
using Kx.Core;
using Kx.Messaging;

[MessageContract("bin.counted", 1, typeof(CountCodec), Destination = "stock")]
public sealed record Counted(byte Bin);

public sealed class CountCodec : IMessageCodec<Counted> {
    public byte[] Encode(Counted value) => [value.Bin];
    public Counted Decode(ReadOnlyMemory<byte> bytes) =>
        bytes.Length == 1 ? new(bytes.Span[0]) : throw new FormatException();
}

public sealed class Stock(IEventPublisher events) {
    public static bool Physical(Counted value) => value.Bin != 0;

    [MessageListener("stock", When = nameof(Physical))]
    public Task Receive(Counted value, KxContext context) =>
        events.PublishAsync(value, context);

    public int Seen { get; private set; }

    [EventListener(Order = 10)]
    public Task Count(Counted value, KxContext context) {
        Seen++;
        return Task.CompletedTask;
    }
}

public sealed class Counter(IMessageSender<Counted> stock) {
    public Task<Receipt> Report(byte bin, KxContext context) =>
        stock.SendAsync(new Counted(bin), context);
}
```

Seen 仅用于观察本次发布的通知次数，下一次发布重新计数。发送返回 Receipt，只有 Accepted 表示已入队。若业务要求核对重投，首次发送前用 Create 保存同一个封套和不可变正文。写库存并在提交后通知多个订阅者见 [原子消费与提交后事件](reliability.md)。直接调用 PublishAsync 不登记持久意图。

```csharp
public interface IMessageSender<T> {
    Envelope<T> Create(T body, string? correlationId = null, string? causationId = null);
    Task<Receipt> SendAsync(T body, KxContext context);
    Task<Receipt> SendAsync(Envelope<T> message, KxContext context);
    Task<IReadOnlyList<Receipt>> SendBatchAsync(
        IReadOnlyList<Envelope<T>> messages, KxContext context);
}
public interface IEventPublisher {
    Task PublishAsync<T>(T value, KxContext context);
}
```

- `MessageContract(string kind,int version,Type codec)` 标单个封闭 DTO，可选 `string? Destination` 默认 null。只声明输入不用配输出。每个 T 至多一个默认目标，多个目的地或同类型多版沿用显式 MessageOutput 和 IMessageBus。读取引用 DTO 时只访问声明参数可达的公开契约。Codec 由同一用户声明确定，要求实现 IMessageCodec<T>。无参纯类直接构造单例，有参数则注入同类型单例，显式绑定优先。选 JSON 时用 [静态 codec 桥](generators.md)，不推断版本。Create 从 IIdSource 与 IClock 取一次新 ID 和 UTC，继承链由调用方给出，要保留重投依据时先 Create 并冻结 DTO，再发送同一个 Envelope。SendAsync(body,context) 等价 Create 后转交现有 MessageBus，带封套的重载先核对 Kind 与 Version，错配报 messaging.invalid。发送器无隐式重试、编码缓存或批次切分。
- `MessageListener(string source)`、`EventListener()` 标在具体类的 public 或 internal 非泛型实例方法上，均可设 `string? When`，缺省通过。取同类唯一可访问的 `static bool Predicate(T value)`，直接生成调用。禁止异步、重载、捕获服务、脚本表达式。消费签名为 `Task Handle(T value,KxContext context)` 或 `Task<Settlement> Handle(Delivery<T> delivery,KxContext context)`，前者正常结束自动 Ack，后者保留逐条决定。条件均作用于正文，在来源、授权、解码后且调用实例方法前求值，false 只计过滤并 Ack，异常走处理故障。无状态队列对相同原帧可重复调用。每个源、Kind、Version 只能有一个入口，条件不充当分流器。要多目标独立确认时走持久事件或 [集成路由](integration.md)。
- EventListener 仅允许 `Task Handle(T value,KxContext context)`，T 为不可变事件类型，可无消息契约。按 PublishAsync 的闭合 T 精确匹配，不按运行时派生类型扩展。生成器取 `int Order` 默认 0，从小到大串行 await，同序按所有者完整元数据名和方法签名 Ordinal。发布器以应用提供的受信 `Func<KxContext,KxScope> openScope` 和调用时的已验证上下文为每次发布开一个独立域，本次订阅者共享它，结束或异常均 await 释放。不可借用发布者尚未提交的资源。无订阅正常完成，false 跳过本项，第一处异常或停止立即向调用方传播，后续不再执行，先前调用不会撤销。禁止监听器递归发布同一事件，需继续派生的持久处理按显式路由建模。无工作线程、静态事件列表或环境事务。
- worker 的默认装配从声明类补 Scoped 槽，EventPublisher 仅持有受信开域工厂，按需补闭合发送器、MessageTable、MessageBus 与接收端。显式相同服务和 Key 的绑定替换默认实现，不能覆盖重复线路。若使用导出，在同标 KxApplication 与 KxComposition 的 App 上加 `[KxExport("Counts",typeof(IMessageSender<Counted>))]`，用 `await App.Counts(scope).SendAsync(new Counted(7),scope.Context)`。只发消息无需 IQuarantine，只发本地事件无需 transport、IIdSource 或持久包。缺消费者隔离或真实目标配额时相应入口不可就绪，拒绝无声降级。除原构造器外 MessageDispatch 接受第二参数改为 `Func<KxContext,KxScope> openScope` 的重载，逐条用已授权上下文开域并负责释放，原构造器传 root.OpenScope。不得捕获启动域或复用上一条资源。
- [Boot](boot.md) 的 worker 项目只对显式选择的入口加默认装配，手写合成不变。生成仍归 `Features/Messaging` 的 `MessageDispatch`，所有者 @assembly。将监听方法和可选 Reliability 标记归一为输入记录，发送契约归一为输出记录，再与手写标记一同检查。原 Bind 只登记 Input/Output，方法入口对应私有嵌套适配器，工厂参数按用户所属类型与原 handler 一起排序，同类共用工厂。事件分派生成同文件内部类 LocalEvents，按 T 直接比较和调用，工厂以当前域延迟解析，构造发布器时不解析订阅者。Boot 将这些槽纳入同轮组合模型，不扫描 DLL 或生成树。无 Boot 也可显式注入 Bind 和 CreateEvents 的工厂。仅引用 Messaging 时不产生 Reliability 或 Integration 符号。
- 自动装配只向已标记的唯一 App 提交 [CompositionInput](generators.md)。消费类和本地订阅者按具体类型去重，以 Scoped 默认绑定和延迟解析请求交给组合根，进入可达集合。根向生成的 Bind 和本地发布器工厂传入 `static scope => scope.Get(对应槽)`，处理器在各自授权域才解析。若 Stock 依赖 IEventPublisher，创建发布器时只保存静态委托与受信开域工厂，不得立即构造 Stock 或捕获 resolver。开域工厂由模板从本事件的 [RequestResources](boot.md) 显式提供，调用级借用。含可靠路由的源还须按 [首次选图](integration.md) 固定重投归属。表内每个输入三元组只占一个登记。生成的业务入口与显式绑定都使用同一个表。

- 负例 `[MessageListener("stock")] public Task Again(Counted v,KxContext c) => Task.CompletedTask;` 与示例共存报 KXMESSAGING001，命中同一输入键。把 When 改为 `"Bin > 0"`、把参数换成 object 或返回 async void 报 KXMESSAGING002，定位参数或方法，不发半张表。运行期按 source、kind、version、调用结果记录计数，区分 filtered、failed、quarantine_pending、ack 和 retry，不用原帧、消息 ID 或用户字段作指标标签。

[Spring 事件说明](https://docs.spring.io/spring-framework/reference/core/beans/context-introduction.html) 对照固定的 [processEvent](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/main/java/org/springframework/context/event/ApplicationListenerMethodAdapter.java#L256-L290) 和 [conditionDoesNotMatch、orderedListeners](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-context/src/test/java/org/springframework/context/event/AnnotationDrivenEventListenerTests.java#L588-L622)。这两份文件在下列稳定版与 main 逐字节相同。MSG14–MSG18 固定静态谓词、串行完成与逐条结算的边界。

## 公开契约

```csharp
public sealed record Envelope<T>(string Id, string Kind, int Version, string? CorrelationId,
    string? CausationId, long CreatedUnixMs, T Body);
public sealed class Delivery<T> {
    public Delivery(Envelope<T> message, string source, string receiptId, int attempt,
        ReadOnlyMemory<byte> original);
    public Envelope<T> Message { get; }
    public string Source { get; }
    public string ReceiptId { get; }
    public int Attempt { get; }
    public ReadOnlyMemory<byte> Original { get; }
}
public enum SubmissionState { NotSubmitted, SubmittedUnknown, Accepted }
public sealed record Receipt(string Id, SubmissionState State);
public enum Decision { Retry, Ack, Quarantine }
public readonly record struct Settlement(Decision Decision, int DelaySeconds, string? Reason);
public interface IMessageHandler<T> {
    Task<Settlement> HandleAsync(Delivery<T> delivery, KxContext context);
}
public interface IMessageCodec<T> {
    byte[] Encode(T body);
    T Decode(ReadOnlyMemory<byte> bytes);
}
public sealed class ByteArrayCodec : IMessageCodec<byte[]> {
    public ByteArrayCodec();
    public byte[] Encode(byte[] body);
    public byte[] Decode(ReadOnlyMemory<byte> bytes);
}
public interface IMessageBus {
    Task<Receipt> SendAsync<T>(string destination, Envelope<T> message, KxContext context);
    Task<IReadOnlyList<Receipt>> SendBatchAsync<T>(string destination,
        IReadOnlyList<Envelope<T>> messages, KxContext context);
}
public interface IQuarantine {
    Task<SubmissionState> StoreAsync(string source, string receiptId,
        ReadOnlyMemory<byte> original, string reason, KxContext context);
}
public interface IMessageDispatch {
    Task<Settlement> DispatchAsync(string source, string receiptId, int attempt,
        ReadOnlyMemory<byte> original, KxContext context);
}
```

1. 源与目标是已注册的逻辑名，`[a-z][a-z0-9_.-]{0,63}`。应用在装配时提供目标到 provider 的只读映射。消费端按 `(source, Kind, Version)` 选择唯一处理器和 codec，发布端按 `(destination, Kind, Version, T)` 选 codec。`[MessageBinding(string source,string kind,int version,Type codec)]` 标在实现单个 `IMessageHandler<T>` 的具体类，允许多条。`[MessageOutput(string destination,string kind,int version)]` 标在实现单个 `IMessageCodec<T>` 的具体类。生成普通分发表与显式实例注入，禁按消息字符串加载类。手写实现走相同端口。重复三元组报 `KXMESSAGING001`，开放泛型、版本非法、codec 类型不符报 `KXMESSAGING002`。版本必须精确匹配，升版先部署双读，再换发送版本，过期窗口清空后才删旧读者。
2. `Id` 为生产者分配的逻辑消息 ID，重投保持不变。新事件取新 ID，父 ID 进 CausationId，链根放 CorrelationId。三个 ID 有值时均为 1..128 个 `[A-Za-z0-9_.~-]` 字符。Kind 同目标正则，Version 在 1..65535，时间 0..253402300799999。来源、宿主 ReceiptId、Attempt（首投 1）属于本次投递。接收时每条建立单独已验证上下文；绑定租户由宿主入口验证且必须与路由授权一致。载荷内的身份声明无权设置 SubjectId/TenantId。共享队列无可信租户映射时不得派发租户处理器。
3. 队列二进制封套按顺序写入固定魔术字 `4b 58 4d 01`、Id、Kind、u16 版本、CorrelationId、CausationId、i64 Unix 毫秒、u32 负载字节数和原始 payload。整数均大端；字符串用 u8 字节长度加 ASCII 内容，0 仅用于两个 nullable 字段。精确消费，禁止尾字节。DTO 由版本化 codec 编解码，主包内置的 ByteArrayCodec 编解码都复制有效切片，空数组与非文本均合法，Encode(null) 抛 ArgumentNullException，生成与手绑都可显式传 `new ByteArrayCodec()`，不传 CLR 类型名。先冻结与校验整个批次，再做首次异步操作，拒绝重复 ID、未注册输出和越界长度。零条直接返回空列表。接收端检查长度和版本后再分配，非法帧交隔离端口，禁止将原文写入日志。
4. 默认产品限制每帧 120000 字节，每批 100 条，总计 240000 字节，绑定限制更低时取最小值。超限报 `messaging.limit`，非法输入 `messaging.invalid`，绑定缺失 `messaging.unbound`，均零发送。每次 API 最多一次 provider 提交，不自动拆批或重发。返回按输入顺序逐条 Receipt，缺失或无法归属的提交回执为 SubmittedUnknown。Cloudflare 单个批次把一个 `Submission` 逐项映射。Accepted 只说明供应方接收。派发前取消按 Core 抛出，派发后即使取消也先保留已知结果，否则返回 SubmittedUnknown。由持久调用方决定再投。

### MSG19 · 发布前确认新旧消息都有人接收

订单团队要在队列仍有旧消息时把 stock 从 v1 切到 v2。部署程序读取手写或生成的同一张表，无需启动处理器。主包公开 `sealed record MessageEndpoint(string Binding,string Kind,int Version)`。`MessageTable.Inputs()` 和 `Outputs()` 各返回 `IReadOnlyList<MessageEndpoint>`，Binding 分别为 Source 与 Destination。按 Binding、Kind 的 Ordinal 顺序和数字版本升序，返回不可修改的快照。只读装配结果，不构造服务、不调用 codec 或队列。重复线路仍在建表时拒绝。

- `MessageRollout.MissingReaders(string destination,string source,IReadOnlyList<MessageEndpoint> required,IReadOnlyList<MessageEndpoint> inputs)` 为纯静态方法，返回 `IReadOnlyList<MessageEndpoint>`。每条部署连线单独调用。部署方提供经核验的目标与源映射，required 为该目标的当前、候选、可回退发送器及仍有未结算帧版本的并集。先验证四参和所有条目，再按目标筛选、三元组去重。无对应目标或非法元数据抛 ArgumentException。按 Source、Kind、Version 精确检查该份接收表，返回缺失项，Binding 改写为 source，顺序同 Inputs。每条待启用输出都必须有已核验连线，逐个在役接收版本和可回退接收版本均需结果为空。集合不得含凭证、类型全名和消息样本。
- 先部署双读，验证每个队列有 v1 和 v2，再切发送。出现缺项拒绝该批发布，继续保留原装配。停用最后一个 v1 发送器后，仍要核清未提交 Outbox、可重放记录、在途投递与死信保留窗口。无证据时始终保留 v1。枚举只证明存在声明，兼容性仍须重放真实旧帧。

参照 [JmsListenerEndpointRegistry.getListenerContainerIds](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-jms/src/main/java/org/springframework/jms/config/JmsListenerEndpointRegistry.java#L87-L105) 及 [createWithDuplicateEndpointId](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-jms/src/test/java/org/springframework/jms/config/JmsListenerEndpointRegistryTests.java#L41-L47)。沿用 Spring JMS 的唯一登记和可枚举端点，Kx 按静态线路和版本审查升级。

### MSG21 · 乱序输入和死信补投

按实体连续处理时，生产者显式选择以下 Kx.Messaging 正文。每条流在同一租户内固定生产者、逻辑线路和版本，Stream 为 1..48 字符的逻辑名，Number 为 1..9007199254740991，Data 限 32768 字节。无顺序要求的现有封套保持不变。队列本身无需提供顺序承诺。

```csharp
public sealed record SequencedBody(string Stream,long Number,byte[] Data);
public sealed class SequenceCodec : IMessageCodec<SequencedBody> {
    public SequenceCodec();
    public byte[] Encode(SequencedBody body);
    public SequencedBody Decode(ReadOnlyMemory<byte> bytes);
}
```

```csharp
var item = new Envelope<SequencedBody>("x.2","k",1,null,null,0,
    new SequencedBody("x",2,[0xff]));
var receipt = await bus.SendAsync("q",item,verified);
```

在 MessageTable 明确登记该线路输入和输出的 SequenceCodec。正文按 `01, u8 Stream 字节数, ASCII Stream, i64 Number, u32 Data 字节数, Data` 紧密排列，多字节整数大端，不允许尾字节。数组每次复制，先验剩余长度与上限。非法编码参数抛 ArgumentException，解码非法抛 FormatException。示例全帧为 `4b584d0103782e32016b00010000000000000000000000000010010178000000000000000200000001ff`。Id 固定为 Stream、点和无前导零十进制 Number，用最后一个点拆分。到达顺序、ReceiptId、Attempt 与关联 ID 均不能替代 Number。生产端在同一提交分配下一个连续序号并保存可重发的完整原帧，禁止先分号后落帧或重投时重编码。手工发送示例只演示线上字节。

- 需要持久保序时由组合宿主显式安装 [Reliability 的 OrderedInbox](reliability.md)。受信线路在进入处理器前固定租户及流归属。队列收到 2、1、3 时仍按到达顺序逐条结算。Ack 证明该帧已经由收件端持久接管，业务写入与连续高水位另行确认。禁止为一个缺口阻塞整批、信任上次进程内排序、按收到时间改号或跳过缺号。只装 Messaging 时没有自动重排。
- 对死信、隔离和缺号补投，运维先冻结来源、原队列、租户、版本、原帧与处置单的对应关系，使用 MSG19 核验旧版读者，重新验权。宿主以原可信 source、原 receiptId 和原帧调用一次 IMessageDispatch.DispatchAsync，attempt 为本次受控投递次数。原 receiptId 不可得时在处置单登记一个独立且稳定的维护回执，不得伪称平台回执。拒绝不明来源、线路已换属和原字节丢失。隔离重放仍可能再次隔离，因此 Ack 只能结束本次分派。只有受信收件账本确认原帧且业务高水位已覆盖，才能关闭顺序恢复单。Retry、提交未知或权限失效保留原证据，不自动循环。重复处置不删原件、不重置重试预算。无保序账本的消费须另有独立业务提交证明。

参照 Temporal [重入队确认后清理死信](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/worker/dlq/workflow.go#L315-L338) 和 [重入队不可重试错误](https://github.com/temporalio/temporal/blob/3d5633b060526deb3c357ed5158a7518b1004c45/service/worker/dlq/workflow_test.go#L268-L310)。本契约不删除宿主死信，也不内置跨租户搬运。

## 消费循环与宿主

`Kx.Messaging.Cloudflare.QueueConsumer.RunAsync(ICfDelivery delivery, KxContext context)` 返回 `Task`。以 `ICfDelivery.Queue` 为 Source，按 Items 顺序单条处理，ReceiptId 为 QueueItem.Id，先检查本批宿主 ID 唯一。每条结束释放作用域。Ack 要求零延迟、Reason 为空；Retry 延迟 0..86400 秒并受已验证宿主上限约束，0 表示立即允许；Quarantine 要求零延迟和固定错误码。无效决定视作处理错误。Quarantine 及解码失败调用 `IQuarantine.StoreAsync`，按来源和宿主 ID 去重，只有 Accepted 才能 Ack。应用启动若缺隔离端口直接失败。未知版本用 `messaging.unsupported_version`，损坏帧用 `messaging.malformed`。

每条记录从 Open 转为 Ack 或 Retry 一次。普通处理异常、隔离未确认、无效决定都转 Retry(5)，不影响后续条目。外层取消、宿主 Ack/Retry 抛错或 ID 重复时立即让批处理失败，保留之前已经确认的条目，不发第二个互斥决定。禁默认依赖成功返回自动确认、后台异步投递和批量 Ack。部署绑定必须配独立死信队列，测试配置重试上限 3，禁止死信指回本队列。真实投递可重复、乱序或超过保留期，消费有副作用时先做 Inbox 原子写。

## 编码选择、读写兼容与恢复

`MessageDispatch` 从源声明静态绑定 `IMessageCodec<T>`。内层格式由 `(source,kind,version)` 唯一决定，禁止自动猜测正文。应用若选择 Kx.Serialization，将静态 DTO 编解码器包在自己的 IMessageCodec 内，只替换 Body；通用包不引用 JSON 实现。独立 codec 负责拒绝不支持的 DTO 版本、字段与坏输入，原始字节 codec 允许空数组和非文本。向队列发出的是一个完整二进制帧，批次保持各帧物理边界，不额外拼接、不经 JS 字符串或 JSON 数组转换。

| 对象 | 完整帧十六进制 |
| --- | --- |
| A/k/v1，时间 0，空关联与父 ID，单字节 ff | `4b584d010141016b00010000000000000000000000000001ff` |
| B/k/v2，关联 A、父 A，时间 1，空正文 | `4b584d010142016b000201410141000000000000000100000000` |

投递端按最小头、字段边界、Kind/Version、总长、正文解码、已验证上下文、处理器顺序检验。外层封套版本未知走 `messaging.unsupported_version`，完整帧与逻辑 ID 保留在隔离库。DTO 增删必需字段、数值表示变化或序列化器切换均注册新 Version，旧版双读路径保留至活跃队列、死信、Outbox 与重放窗口同时清空。回滚保留双读器，禁止用新模型重编码旧持久帧后复用原 ID。恢复隔离帧先复核来源、权限和消费者版本，按原帧投递；明确要转换正文时作为新事件，另分配 ID，CausationId 使用旧 ID。

## 可装配入口与主机翻译

```csharp
public sealed record MessageLimits(int FrameBytes, int Count, int TotalBytes);
public interface IMessageTransport {
    MessageLimits? GetLimits(string destination);
    Task<IReadOnlyList<Receipt>> SubmitAsync(string destination,
        IReadOnlyList<ReadOnlyMemory<byte>> frames, KxContext context);
}
public interface IMessageBindings {
    void Reason(string code);
    void Input<T>(string source, string kind, int version, IMessageCodec<T> codec,
        Func<KxScope,IMessageHandler<T>> resolve);
    void Output<T>(string destination, string kind, int version, IMessageCodec<T> codec);
}
```

- 以 `MessageTable.Create(Action<IMessageBindings> bind)` 同步运行一次装配，返回封闭的 MessageTable，不得再改。生成的 `internal static class Kx.Generated.MessageDispatch` 提供 `internal static void Bind(IMessageBindings bindings, …)`。其余形参先为具体 codec 实例，再为 `Func<KxScope,H>` 处理器工厂。每组按具体类型去重并按完整元数据名 Ordinal 升序排，参数依次命名 codec0、codec1、resolve0 等。只发 Input、Output 调用，各按逻辑名、Kind、数值版本升序。同一 codec 双读又用于输出时只传一次。应用另调 Reason 登记业务静态码。不同 T 复用同一个输出三元组同样拒绝，避免在线路上产生歧义。codec 是无共享可变状态的纯函数。处理器通过 scope 解析，归该作用域所有。实例入口为 `MessageBus(MessageTable table,IMessageTransport transport,IClock clock)` 和 `MessageDispatch(MessageTable table,KxRoot root,IQuarantine quarantine,IClock clock)`。
- 有本地订阅即在同一个 Kx.Generated.MessageDispatch 生成 `internal static IEventPublisher CreateEvents(Func<KxContext,KxScope> openScope,IClock clock, …)`，余参为每个 EventListener 所属具体类型一份 `Func<KxScope,T> resolve0` 等，按完整元数据名 Ordinal 升序去重，与 Bind 的编号独立。只保存委托与时钟，发布时先检查停止再开域。纯本地程序不必构造 Bind、transport、消息表或 Boot。示例可手传 `var events = Kx.Generated.MessageDispatch.CreateEvents(root.OpenScope,clock,scope => scope.Get(stockSlot));`，stockSlot 的 Scoped 工厂延迟取得同一发布器，完成两者装配后才允许首次 PublishAsync。无本地订阅无需生成该方法。
- 可选可靠输入的声明与阶段见 [Reliability 的业务入口](reliability.md)。`InboxListener(source,consumer)` 和 `SqliteInboxListener(source,consumer)` 只用已标记的实例方法，Bind 在普通输入工厂后按需依次追加 `Func<KxScope,IAtomicStore> store` 和 `Func<KxScope,ISqliteAtomicStore> sqliteStore`，没用到的形参省略。非 SQL 适配器在本条授权域构造 `new InboxHandler<T>(consumer,store(scope),(entry,w) => { if (Owner.WhenPredicate(entry.Message.Body)) owner.Apply(entry,w); })`。此处 owner 来自该域工厂，无 When 时直接调用，首参为 T 时传 Body。叶入口以相同 consumer、Id、Original 构造 Operation，调用 CommitSqliteAsync，响应空字节。谓词须在 stage 内。Committed/Duplicate 为 Ack，Conflict 为 Quarantine(reliability.conflict)，其余 Retry(5)，PendingParent 须先过外层提交门。调用 Bind 的外层只登记一次 Reason("reliability.conflict")。AfterCommit(consumer) 不占队列输入，AfterCommitTo(destination) 合并 Frame 输出；四种声明只在存在对应包和声明时核验。主包不引用两种持久类型。AfterCommit 与 AfterCommitTo 使用的 CreateCommitted、CreateSink 工厂及签名由同一 [可靠业务入口](reliability.md) 规定，不能为每个包另发一张表。
- `QueueBus(IReadOnlyDictionary<string,ICfQueue> queues,IReadOnlyDictionary<string,MessageLimits> limits)` 实现传输层，复制同键集合的逻辑目标和三个正上限，缺项或非正值拒绝装配。GetLimits 同步无 I/O，未登记返回 null。非空批次先查目标，再逐项取绑定与产品限额较小者后进行整批校验；空批直接返回。1 条使用 SendAsync，2..100 条使用 SendBatchAsync。按名字转换 Submission 或 CfPortException.Observation，每项返回对应帧 Id。其他传输允许乱序回执，以 Ordinal Id 还原，重复项即使值相同也标未知，无法识别的 ID 不匹配任何条目。已交传输后无证据的异常整批未知。禁止仅凭 HTTP 状态推断未提交。单发等价于长度 1 的批次。
- `QueueConsumer(IMessageDispatch dispatch,IClock clock,IReadOnlyDictionary<string,int> maxDelaySeconds)` 仅接收已由绑定入口核验的批次。启动时复制每个源的最大延迟秒数，缺项或小于 5 拒绝启用，未知来源整批拒绝。Ack 与 Retry 必须传入本批的原 QueueItem 对象，快照保留其引用，绝不以相同 Id 重建对象。调用宿主前按 min(86400,该源上限) 复核，越界决定替换为 Retry(5,null)，不得对已经调用的宿主结算再补一次。部署按实际 Queue 名登记 Source，必须符合逻辑名约束，无动态别名。共享入口无法证明整批同一已授权租户时拒绝整批。先快照全部条目并验证来源、宿主 ID（非空、严格 UTF-8 1..512 字节且无 NUL）、唯一性、Attempts≥1；任何元数据错误在首个结算前失败。每条以 `context.Child(default,null)` 建新上下文，DispatchAsync 用 OpenScope 再解析处理器，await 释放后才返回决定。外部直接调用 DispatchAsync 同样要求可信来源及合法元数据。
- DispatchAsync 在首个 await 和解码前取得完整原帧快照。Delivery 构造器复制该快照，Original 每次返回独立副本，含帧头，禁止 DTO 重编码。codec 只收到另拷的正文切片，隔离用未修改原帧。合法帧最短 24 字节，超上限走 `messaging.limit`，未知 Kind 走 `messaging.unknown_kind`，已知 Kind 未登记版本走 unsupported_version，坏 DTO 走 malformed。codec 仅用 FormatException 表示坏正文，其他异常按处理故障。Reason 按 `[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*` 全串核对，默认登记 messaging.limit、messaging.unknown_kind、messaging.unsupported_version、messaging.malformed。重复、非法码装配失败。应用组合 Inbox 时显式登记 reliability.conflict。未登记码返回 Retry(5,null)，零隔离写。Quarantine 的 Reason 为已登记静态码，Retry 的 Reason 允许 null 或静态码，Ack 必须为 null。DispatchAsync 内部完成隔离，只返回 Ack 或 Retry，消费循环不再隔离。隔离唯一键为可信租户分区内的 (source,receiptId)，原字节不同时拒绝覆盖、Retry(5) 并告警。处理期间发生父取消或截止立即终止，同一条尚未调用宿主结算时由供应商重投；已明确完成的条目维持原决定。

## 研究对照与限制

2026-12-23 获取，链接锁定源码提交。Spring Framework 稳定 [v7.1.1](https://github.com/spring-projects/spring-framework/tree/e800fef560027f0508e7c82af2115d7efa446e13)，main 的 [MessageHeaders.java](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-messaging/src/main/java/org/springframework/messaging/MessageHeaders.java) 与 [MessageBuilderTests.java](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-messaging/src/test/java/org/springframework/messaging/support/MessageBuilderTests.java) 在抽查文件与标签相同。`idHeaderValueReadOnly`、`createIdRegenerated` 对应 MSG01/02。转用固定字段隔离业务与传输身份，重发时保留生产者 ID。

workerd 稳定 [v1.20261221.1](https://github.com/cloudflare/workerd/tree/d5599301371e2e0bc7232da1371eacdffb5c7d5f) 与 main 同提交。[queue.c++](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/queue.c%2B%2B) 中 ack/retry 冲突按已有决定处理，[queue-error-codes-test.js](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/tests/queue-error-codes-test.js) 覆盖带/不带错误头的单条与批次 503，[queue-metadata-test.js](https://github.com/cloudflare/workerd/blob/d5599301371e2e0bc7232da1371eacdffb5c7d5f/src/workerd/api/tests/queue-metadata-test.js) 验证缺省指标，映射 MSG04/05/08。参考 [至少一次投递](https://developers.cloudflare.com/queues/reference/delivery-guarantees/)、[批次与部分确认](https://developers.cloudflare.com/queues/configuration/batching-retries/) 和 [队列限制](https://developers.cloudflare.com/queues/platform/limits/)。产品上限留出封装余量，不能据此断言任意配置通过。发布必须复验实际绑定。
