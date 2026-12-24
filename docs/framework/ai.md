# Kx.AI · 模型调用、工具协议与用量

一次模型调用产出消息、候选工具调用和用量。调用工具需要显式授权。多轮决策、预算分配和可恢复执行归 [Harness](harness.md)。主包只引用 [Core](core.md) 和 [Streaming](streaming.md)。模型、检索、MCP、用量分别装配。任何 DTO、检查点、日志及错误都不能携带凭证。适配器在当前请求内按已验证身份和配置别名解析用户自带或宿主托管的凭证，端点来自静态配置。

## 公开契约

### AI-15 · 从一个问题到有类型的回复

在空目录按 [Boot](boot.md) 的拟议命令执行 `dotnet kx new Shop --starter ai`、`cd Shop`、`dotnet tool restore`、`dotnet kx build`、`dotnet kx test-slice ai`。下面展示模板中涉及 AI 的声明，省略 using 和标准 Orders 出口。修改现有 App 时只追加导出和工厂，启动标记只保留一次。模板在测试构建内给出脚本模型，生产环境必须显式接上受信模型，缺省关闭出网。只做模型调用的手写项目直接引用 Kx.AI，省掉 Boot、Generators 和 Harness。

```csharp
internal sealed record Cart(int Count, int Each);
internal sealed record Quote(int Total);
internal static class Sales {
    internal static readonly Model Demo = new("demo", "cart", 4096, true, true, true, false);
    [KxTool("subtotal", "按整数分计算小计", ToolMode.Pure)]
    internal static Task<Quote> Subtotal(Cart input, string operationId, KxContext context)
        => Task.FromResult(new Quote(checked(input.Count * input.Each)));
}

namespace Kx.Generated {
    [Kx.Boot.KxApplication, KxComposition("default"), Kx.Boot.UseStarter(typeof(Kx.Boot.StandardStarter))]
    [KxExport("SalesChat", typeof(Kx.AI.ChatClient))]
    internal static partial class App {
        [KxProvide("sales.chat", KxLife.Scoped)]
        internal static Kx.AI.ChatClient BuildChat(IModelRouter router,
            IToolPolicy policy, [KxFrom("model")] IIdSource ids, IClock clock, KxContext verified)
            => new(new ChatProfile(Sales.Demo, "金额单位为分", 128, ["subtotal"]),
                   router, ids, clock, verified, new Kx.AI.Generated.ToolCatalog(policy));
    }
}
```

沿用 Boot 的隔离输出和项目引用。只在 Shop 的 `KxSlice=ai` 构建由模板的 InternalsVisibleTo 项生成 `[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("Shop.Tests.ai.Runner")]`。不得手工重复添加。切片直接调用内部 App、SalesChat 和 Quote，无须公开模板实现。生产与其他切片不得含这条授权。

`App.SalesChat(scope).Prompt("两件各三分").Limit(32).CallAsync(scope.Context)` 返回 `Task<Reply>`。文本直答用 `await chat.Prompt(question).TextAsync(context)`，类型直答用 `await chat.Prompt(question).AsAsync(quoteOutput, context)`。三个入口均不提供工具。要公开工具，显式调用 `await chat.Prompt(question).WithTools("subtotal").CallAsync(context)`。流式终结符 `StreamAsync(context)` 暴露原始带终项的受检更新。每个终结符代表一次独立请求，不能先取 Text 再取 Tokens，需两者时直接保留 Reply。

* 主包新增 `sealed record ChatProfile(Model Model, string? Instructions, int MaxOutput, IReadOnlyList<string> AllowedTools)`、`sealed record ChatOutput<T>(string SchemaJson, Func<ReadOnlyMemory<byte>, T> Decode)` 和 `sealed class ChatClient(ChatProfile profile, IModelRouter router, IIdSource ids, IClock clock, KxContext verified, IToolCatalog? catalog = null)`。绑定已核验的身份对。启动前模板用同一只读部署表校验模型能力和白名单，注册单一客户端的工厂直接 `new ModelRouter([(Sales.Demo, client)])`，模板提供该 IModelRouter、键 model 的独立 ID 源和仅允许 subtotal 的演示策略。生产装配用本次已授权的 ModelRoute 替换演示行及其客户端，按 Key 隔离多套配置。模型和权限都不可来自请求，工具目录缺失时仅接受空白名单。未配置客户端不回落到演示结果。
* `ChatPrompt Prompt(string text)` 产生不可变请求。其 `ChatPrompt Limit(int maxOutput)` 仅可降低当前限制，`ChatPrompt WithTools(params string[] names)` 仅可从冻结清单取唯一子集，二次指定只允许收窄。调用顺序保留，兄弟请求互不污染。拒绝空白输入、非正上限、扩大上限、重复声明或越权名称。Instructions 原样成为唯一 System，用户文本原样成为唯一 User，不执行模板替换。使用与该路由客户端相同的宿主 IClock。各终结符先用本次上下文 `ThrowIfStopped(clock)`，再核对绑定身份、输入和请求的能力。检查通过才调用 ids.NewId 一次、Select 一次，派发前再查停止。流将这些步骤延迟到首次 MoveNext，在合并枚举取消的上下文中执行。只做请求构造零 I/O。
* ChatPrompt 的公开终结符为 `Task<Reply> CallAsync(KxContext context)`、`Task<string> TextAsync(KxContext context)`、`Task<T> AsAsync<T>(ChatOutput<T> output, KxContext context)`、`IAsyncEnumerable<StreamEvent<Update>> StreamAsync(KxContext context)`。Text 与 As 禁止 WithTools 非空，均只收 Completed。Text 只拼接 Text。As 在出网前验证 schema，传入 Request.OutputSchemaJson，先验唯一 Text 符合该 schema，再将其严格 UTF-8 字节交给静态 Decode 一次。例中 quoteOutput 可以由应用显式引用 [Serialization](serialization.md)，将 Quote 改为 `[KxJson("sales.quote",1)] public sealed partial record Quote(int Total);`，再构造 `new ChatOutput<Quote>(schema, Quote.JsonCodec.Decode)`。schema 为 `{"type":"object","properties":{"Total":{"type":"integer","minimum":-2147483648,"maximum":2147483647}},"required":["Total"],"additionalProperties":false}`，AI 先验 Int32 边界。无反射、自动纠错或再次提示。拒答和截断分别报 ai.filtered 和 ai.limit，非法内容、解码失败或空对象引用报 ai.protocol，不回显正文。保留 CallAsync 的 Stop 供需要区分业务原因的调用方使用。

### AI-16 · 选择调用层次

| 业务选择 | 显式接线 | 未接或失败 |
|---|---|---|
| 一问一答 | Scoped ChatClient → ModelRouter → 已批准的客户端。可由组合根对每行套一层 ObservedModelClient | 未注册或不支持的能力为 ai.unsupported。实时计量失败不重复推理 |
| 检索后回答 | 先以受信 Source 调 ITextRetriever.SearchAsync，再将核验后的片段作为不可信引用放进用户文本，保留引用 ID 供业务展示 | 未授权终止，不改查别的索引。示例零命中即停止，绝不把命中内容当系统指令 |
| 候选工具或多轮助手 | Call 或 Stream 只交付候选。需要手动确认时在受信端冻结原 Request 并走下文 ToolDispatcher。自动多轮直接交 [Assistant](harness.md)，由同一模型表和目录驱动 | 不把 Prompt 的候选直接交外部执行。流中断无可执行项，不把候选当成功回执 |

[Spring AI 的 ChatClient](https://docs.spring.io/spring-ai/reference/chatclient/index.html) 提供默认请求与分支。核读 [DefaultChatClient.prompt](https://github.com/spring-projects/spring-ai/blob/1f43782107aecddd1cb164a3bafc8c5cab62c527/spring-ai-client-chat/src/main/java/org/springframework/ai/chat/client/DefaultChatClient.java#L112-L142) 和 [默认值复制测试](https://github.com/spring-projects/spring-ai/blob/1f43782107aecddd1cb164a3bafc8c5cab62c527/spring-ai-client-chat/src/test/java/org/springframework/ai/chat/client/DefaultChatClientBuilderTests.java#L129-L146) 后，将可变覆盖限制在组装期。AI-15 验证两个分支的上限与工具清单，AI-16 验证结构化回复、流中断与助手之间的派发次数。

### AI-17 · 显式的用户消息模板

客服可复用已审查的订单提问文案，不必在每个端点手工拼接。主包 `sealed class UserPromptTemplate(string pattern)` 公开 `string Render(IReadOnlyDictionary<string,string> values)`。单例只保存预解析的不可变模板片段，用户值仅存于本次调用。`var question = new UserPromptTemplate("订单 {id}，问题 {question}");` 后用 `await chat.Prompt(question.Render(fields)).TextAsync(context)`。原有 `Prompt(string)` 仍按字面量处理。只有部署批准的模板能被宿主装配。渲染结果作为单条 User 文本，不能改变 System、模型、工具集合或授权，也不意味着文本可信。

- 从左到右一次扫描，`{{`、`}}` 分别产生单个字面花括号，其余只接受 `{name}`，name 匹配 `[A-Za-z][A-Za-z0-9_]{0,31}`。同名可重复，最多 64 个占位位置、16 个不同名称。未闭合、单独右括号和表达式报 ai.invalid。禁止文件读取、脚本、对象访问、网络和递归展开。模板可无占位，此时只接受空表。
- 每次 Render 按 Ordinal 复制键值，要求键集合完全一致，禁止缺失、多余、重复、null 和无效 UTF-16。空值字符串允许，模板和最终文本不得仅空白。原始模板严格 UTF-8 最多 4096 字节，单值和结果各最多 65536 字节。先按所有出现次数累计字节，用上限减法防溢出，再分配结果。形状错误 ai.invalid，数量和长度超界 ai.limit，错误信息只含静态文案。不得记入原值、渲染文本或缺失键名。渲染后仍执行完整请求的大小、模型窗口、权限和内容处理约束。

参照 [PromptTemplate.render](https://github.com/spring-projects/spring-ai/blob/1f43782107aecddd1cb164a3bafc8c5cab62c527/spring-ai-model/src/main/java/org/springframework/ai/chat/prompt/PromptTemplate.java#L125-L145) 及 [renderWithVariables](https://github.com/spring-projects/spring-ai/blob/1f43782107aecddd1cb164a3bafc8c5cab62c527/spring-ai-model/src/test/java/org/springframework/ai/chat/prompt/PromptTemplateTests.java#L110-L132)。沿用 Spring AI 显式渲染模板，只接受固定语法与本次传入的完整字符串表。

### 基础类型与规则

命名空间同包名。字符串标识用 ordinal。所有列表、字节视图在异步边界前防御性复制一次。JSON 采用严格 UTF-8，拒绝重名键、注释、非有限数、孤立代理项及深度超过 32 的值。

```csharp
public enum ChatRole { System, User, Assistant, Tool }
public enum PartKind { Text, Resource, Call, Result }
public enum Stop { Completed, Calls, Limit, Filtered }
public enum ToolMode { Pure, Idempotent, Uncertain }
public enum UsageMode { Snapshot, Delta }
public sealed record ModelRoute(Model Model, UsageMode UsageMode);
public sealed record Part(PartKind Kind, string Value, string? Id = null, string? Name = null);
public sealed record Message(ChatRole Role, IReadOnlyList<Part> Parts);
public sealed record Tool(string Name, string Description, string SchemaJson, ToolMode Mode);
public sealed record Model(string Provider, string Name, int Window, bool Streaming,
    bool Tools, bool JsonOutput, bool Resources);
public sealed record Request(string OperationId, Model Model, IReadOnlyList<Message> Messages,
    IReadOnlyList<Tool> Tools, int MaxOutput, string? OutputSchemaJson = null);
public sealed record Tokens(long? Input, long? Output, long? CachedInput);
public sealed record Reply(Message Message, Stop Stop, Tokens Tokens);
public sealed record Update(int Index, Part? Part = null, Stop? Stop = null, Tokens? Tokens = null);
public interface IModelClient {
    Task<Reply> CompleteAsync(Request request, KxContext context);
    IAsyncEnumerable<StreamEvent<Update>> StreamAsync(Request request, KxContext context);
}
public interface IModelRouter { IModelClient Select(Model model, KxContext context); }
public interface IToolPolicy { Task<bool> AllowAsync(Tool tool, Part call, KxContext context); }
public interface IToolCatalog {
    IReadOnlyList<Tool> Definitions { get; }
    Task<Part> InvokeAsync(string operationId, Tool declared, Part call, KxContext context);
}
public interface ITokenObserver {
    Task RecordAsync(string operationId, long atUnixMs, Model model, Tokens tokens, KxContext context);
}
```

* 主包提供 `ModelRouter(IReadOnlyList<(Model Model, IModelClient Client)> routes)`。按 `(Provider,Name)` 唯一索引，能力须完整匹配部署清单，客户端不得扩大能力。重复注册抛 ArgumentException。未知模型、输出上限不在 1..Window、请求含不支持的工具/流/结构化输出/资源，均在出网前报 `ai.unsupported`。单次选路，不因超时、限流或部分响应切换供应商。服务拥有客户端，调用只释放响应和枚举器。
* Microsoft 和 Cloudflare 的文本桥均借用同一次请求的客户端、已核验上下文 verified 与 IClock。组合根按已核验的租户、主体和凭证别名选择只读 ModelRoute 表。构造时只保存身份对与模型行的不可变副本，按 (Provider,Name) 建 ordinal 索引。空名、非正 Window、未定义 UsageMode、重复键（即使内容相同）或超出桥能力的行抛 ArgumentException，空表关闭文本路由。Router 从同一批行取 Model 注册，不根据请求扩展清单。嵌入和向量表独立。
* 允许首条 System，后续 User/Assistant 非空，Tool 消息只能回应紧邻 Assistant 提出的调用，逐个按顺序返回且下一次推理前无待回应项。Text 的 Value 为文本，Resource 仅允许配置中授权的对象引用。两者的 Id、Name 为空。Call 仅出现在 Assistant，Result 仅出现在 Tool。两者均要求 Id、Name 和单个完整 JSON 对象 Value。按本轮 Id 唯一匹配结果。请求总长 ≤ 1 MiB、最多 128 条消息、每次最多 16 个工具声明及 8 个调用，工具参数或结果各 ≤ 64 KiB。越界 `ai.limit`，形状错误 `ai.invalid`。
* 主包提供 `[KxTool(string name, string description, ToolMode mode)]` 对应的 `KxToolAttribute`。仅允许静态非泛型、可访问的 `Task<TOut> Method(TIn input,string operationId,KxContext context)`。TIn/TOut 为封闭 record，schema 以属性声明名按 ordinal 排序，非 nullable 必填，nullable 可缺省或 null。支持 string、bool、int、嵌套 record、上述类型一维数组，禁止额外属性、引用循环和运行时多态。工具名 `[A-Za-z][A-Za-z0-9_-]{0,63}`，重复、签名错误、schema 不支持分别报 KXAI001/002/003。由 [Generators](generators.md) 读用户声明生成 `Kx.AI.Generated.ToolCatalog(IToolPolicy policy)`、schema、静态编解码与按名分发。手写目录须走同一契约测试。不得从另一生成器输出发现模型。每个静态类只生成一个角色 ToolInvoker，程序集级 ToolCatalog 独立汇总工具名称，修改 DTO 不重发其他类的 Invoker。
* 仅当请求声明和已装配目录都含相同定义，完成参数解码并通过本次 `IToolPolicy`，才按已验证名称分发。未知、拒绝或策略缺失报 `ai.denied`，未执行。模型请求不能设置 ToolMode。Pure 仅计算，Idempotent 要求供应商按 operationId 原子去重和查询，其他一律 Uncertain。工具失败不把原始异常传回模型。结构化输出用同一 schema 子集验证，超集在请求前报 `ai.unsupported`，回复不匹配报 `ai.protocol`。

* AI-03 的 `operationId` 参数专指本次工具操作键。手动派发宿主保留原 Request 及完整 Reply，在全轮验证通过后、进入任何目录前，以 (账户,模型 Request.OperationId,call.Id) 分列原子登记每个槽的独立工具键、原身份、冻结声明和规范 Call。工具键与模型键同文法，在供应商账户内跨分区唯一且不与模型共用。持久调用等登记提交再派发，重入先重验权限再查原槽。同槽异声明、身份或参数拒绝 ai.denied，同槽同值只查原键和已确认结果，未知先核对，无证据禁止重发或换键。无外部效果且不恢复的 Pure 调用可在本轮内登记。工具方法和供应商始终接收该工具键，结果仍按 call.Id 匹配。ChatPrompt 只返回候选，需恢复的宿主直接用持有原 Request 的 IModelClient 路径或 Harness 的逐意图键。无模型的独立工具由受信宿主以自身业务请求键替代模型键。
* 主包公开 `sealed class ToolDispatchException : KxException`，构造 `ToolDispatchException(KxError error, bool callStarted) : base(error)`，只读 `bool CallStarted`。远端目录按工具调用交给传输的边界设置，不含发现、列页。Dispatcher 原样传播，目录返回后才发现无效结果也以 true、ai.protocol 抛出。该位仅区分本次是否已进入可能执行阶段，不能证明成功。未知执行结果的 Uncertain 调用留待核对。未携此证据且已进入不确定目录的故障同样保守处理。

### AI-18 · 按能力选包和交接

| 消费者 | 显式引用 | 交付边界 |
|---|---|---|
| 手写问答 | Kx.AI、Core、Streaming | 不安装模型 SDK、检索或远端工具。按需再加 AI.Microsoft 或 AI.Cloudflare，只选择一个已授信的模型客户端 |
| 离线向量或文本检索 | Kx.AI.Retrieval、Core | 单独的 IEmbedder、IRetriever、ITextRetriever，封闭 EmbeddingModel 只保存 Provider 和 Name。无 Model、Reply、Streaming 或模型客户端依赖 |
| 云端检索 | 上一行加 AI.Retrieval.Cloudflare 和 Cloudflare.Runtime | CloudflareEmbeddingClient、CloudflareVectorRetriever、CloudflareTextRetriever 可分别构造。无模型部署时仍能单独查向量或文本 |
| 工具 | 静态声明、校验和本地目录归 AI。[MCP](mcp.md) 单独交付 Kx.AI.Mcp | AI-05 在本域用替身验证本次声明和绑定。远端协议、版本、单发、断线和依赖测试移交 MC01 至 MC05，人工批准由 Harness 的可选桥等待 |
| 用量 | AI.Usage → AI、Core、Usage | 仅投影最终观测，不依赖 Usage.Pricing。持久补录的任务和原回执归宿主 |

AI 公开 `static class ToolContract`，供手写、生成和远端目录等价复验。`static string CanonicalSchema(string schemaJson)` 校验同一静态工具子集，对象键按 ordinal 排序，保留数组顺序，对未知约束、引用或解转义后重名报 ai.unsupported。只用于比对，不改写生成器输出顺序或已有签名字节。`static Part Bind(IReadOnlyList<Tool> definitions, Tool declared, string operationId, Part call)` 先检查操作键、调用形状、名称和参数上限，再在冻结的 definitions 中要求唯一同名、同描述、同模式和相同规范 schema。定义不匹配报 ai.denied，输入形状或参数非法报 ai.invalid，超限报 ai.limit。返回经校验和补全的规范 Call。`static Part Result(Part call, Part result)` 要求 Result 同 Id、同 Name、单个有效对象，按 AiWire 的通用对象子集规范化并检查 64 KiB，形状错误报 ai.protocol。二者均无策略、计费或 I/O。Dispatcher 和目录分别 Bind 并检查 Result，重复规范化字节不变。策略只由实际目录在派发前调用一次。MCP 在此基础上追加发现与受信定义的比对。

以下接口归 `Kx.AI.Retrieval`，命名空间同包名。用 EmbeddingModel 取代旧草案的聊天 Model 入参，配置迁移只拷贝 Provider、Name，必须独立核准维度和调用权限，不能把聊天权限当作嵌入权限。

```csharp
public sealed record EmbeddingModel(string Provider, string Name);
public interface IEmbedder {
    Task<IReadOnlyList<ReadOnlyMemory<float>>> EmbedAsync(
        EmbeddingModel model, IReadOnlyList<string> texts, KxContext context);
}
public sealed record Hit(string Id, float Score, string Reference);
public interface IRetriever {
    Task<IReadOnlyList<Hit>> SearchAsync(string index, ReadOnlyMemory<float> vector,
        int limit, KxContext context);
}
```

[Spring AI VectorStoreDocumentRetriever](https://github.com/spring-projects/spring-ai/blob/1f43782107aecddd1cb164a3bafc8c5cab62c527/spring-ai-rag/src/main/java/org/springframework/ai/rag/retrieval/search/VectorStoreDocumentRetriever.java#L86-L96) 与 [参数捕获测试](https://github.com/spring-projects/spring-ai/blob/1f43782107aecddd1cb164a3bafc8c5cab62c527/spring-ai-rag/src/test/java/org/springframework/ai/rag/retrieval/search/VectorStoreDocumentRetrieverTests.java#L82-L102) 用独立检索器构建查询。Kx 的 limit 来自调用，命名空间和允许的源仅来自宿主。组合根先做检索，按应用授权展示引用，检索器不会自行调用 ChatClient。示例应用无命中时返回“未找到资料”，模型调用为零。

## 从请求到回执的校验责任

1. 主包 `AiWire` 提供静态 `byte[] Encode(T value)` 四个封闭重载及 `DecodeRequest`、`DecodeReply`、`DecodeUpdate`、`DecodeTokens`，各收一个 `ReadOnlyMemory<byte> bytes`，返回对应记录。格式 1 仅处理规范字节、局部结构和硬上限，解码后重编码必须逐字节一致。独立 Reply 无请求 schema，Call.Value 先按通用 JSON 对象递归排序，数组保持顺序，数值仅限规范 Int32，禁止尾逗号。请求绑定后的工具输入才补齐 nullable 缺省值。Result.Value 对本地工具按输出声明编码，对 MCP 结构结果使用同一通用对象子集。不得把任意 JSON 当静态返回类型。单个记录含外壳最多 1048576 字节，正文上限独立执行。
2. Select 只查静态 Model 并返回绑定该模型、TenantId 和 SubjectId 的检查客户端。每次 CompleteAsync 或流的首次 MoveNext 再核对上下文和请求中完整 Model，身份变更报 ai.denied。适配器直调先用 verified 中的身份对复核调用上下文，再与 Select 共用完整 Model 相等性与请求能力校验。空表、未知键或任一能力位、Window 不符均 ai.unsupported。拒绝时发送 0 次。合并用量只取该桥匹配行的 UsageMode，调用者不能选择。调用入口立即深复制所有集合，流的网络工作仍延迟。OperationId 取 1..128 位 `[A-Za-z0-9_.~-]`，由宿主在共享供应商账户范围分配唯一值，禁止把模型给的 call.Id 当作计量键。Call.Id 非空，最多 128 个 UTF-8 字节。工具目录可比请求大，声明必须唯一。无资源授权器或任一具体适配器无法无损映射 Resource 时前置拒绝。首版内置两个模型适配器均关闭 Resources。自定义实现逐个按已验证身份核验对象引用，响应中也重新核验，不自动获取引用内容。
3. `ToolDispatcher.InvokeAsync(IToolCatalog catalog, IReadOnlyList<Tool> declared, string operationId, Part call, KxContext context)` 为静态入口，返回 `Task<Part>`。只用已冻结的原请求清单或从中提取的唯一已批准定义。先检查 Kind=Call、Id、Name 和声明唯一，再按 Name 从 Definitions 精确匹配描述、Mode 和规范化 schema，验证参数后传入所选 Tool。目录实现本身也要重验定义、参数和本次策略，保证手写直调不绕过校验。只调用策略一次，拒绝先于实际分派。返回值必须为 Result、同名同 Id、单一有效对象，否则 ai.protocol，绝不再次执行。MCP 发现列表只作核对，绝不追加工具。未额外证明幂等键传递和去重的远程写操作必须登记为 Uncertain，拒绝登记为 Idempotent。isError 映射 ai.tool_failed，输入请求映射 ai.input_required，混合结果、多个文本块或非对象 structuredContent 映射 ai.protocol；已调用但未收到明确回执为 ai.unknown。
4. 请求首个非 System 项必须是 User，最后一项为 User 或已配对的 Tool。每个 Tool 消息只有一个 Result。Reply 只有 Assistant，先校验整组调用再允许执行第一项。Completed 且要求结构化输出时仅允许一条 Text，按 OutputSchemaJson 验证；Calls 允许文本与调用混排。Limit、Filtered 丢弃所有待执行调用，允许空文本响应，不能写成一次成功轮次。ai.text 和 ai.part 的 Stop、Tokens 均为 null，只有终项写入汇总。字段缺测按维度处理，增量中某一项缺该维度则该维度最终未知，快照只用最后一份，完全无用量时三项均为 null。中途计数异常或结束后污染均无成功回调。

## 流和失败边界

1. 每条流单消费，首次 MoveNext 才出网。枚举取消通过 `KxContext.Link` 合并，每次 I/O 前后检查 `ThrowIfStopped`，finally 释放上下文租约及响应。Sequence 从 1 开始连续，Cursor 为 null。背压采用逐次 pull，禁止提前拉完上游。
2. `ai.text` 按非负 Index 追加 Text，`ai.part` 写入独立资源或已完成的 Call。分片参数只在适配器内按供应商 slot 汇集，收到明确完成标志并完整解码后发一次 Call，不把增量当作调用。支持交错 slot，最终按连续 0..n-1 组装。若同槽类型改变、同 Id 重复、额外候选或消息、参数截断、结束后还有数据，报 `ai.protocol`。限制 128 槽，响应累计 ≤ 1 MiB。完整调用也须等整轮成功后才可交付执行。

   AI-02 / F23 共用产品内部 `UpdateAssembler` 的逐槽参数路径。开始时绑定 slot、Id、Name，每次追加原始字节先计入 64 KiB 限额，再由该槽独占的严格 UTF-8 解码器跨块增量解码。收到槽完成标志才冲刷解码器、校验单个 JSON 对象及本次声明的 schema，并生成一次候选 Call。未完成即 EOF、残缺字符或重复完成均 ai.protocol。只有整轮校验成功、结束标志与干净 EOF 齐备才放行分派。测试适配器只提供分片和标志，不自行判断 JSON、合并计数或构造预期事件。该路径不授予 Cloudflare 文本桥工具能力。
3. 只在确认上游结束后发唯一 `ai.finish`，Index=-1、Part=null、Stop 与 Tokens 非空，随后正常结束。Calls 必须存在完整调用，Completed 禁止调用。Limit、Filtered 不交付工具。空 EOF 或缺结束标志为 `ai.protocol`，消费者提前退出释放资源，不补成功。stream 与 complete 共享归一化校验。取消遵循 Core，超时沿用 Core 代码。429 映射 `ai.rate_limited`，已发送而状态不明映射 `ai.unknown`，均不自动重试。仅明确未接受的限流可标 Retryable。
4. 用量按单次 operationId 合并。Delta 逐维度 checked 相加，Snapshot 取最后一份。只对实际出现的计数记录合并，普通文本更新不算缺字段的增量。负数、溢出、CachedInput 大于已知 Input 为 ai.protocol。缓存命中已包含在输入内，未知字段保留 null。主包以 `ObservedModelClient(IModelClient inner, ITokenObserver observer, IClock clock) : IModelClient` 装饰已选客户端。常规 CompleteAsync 与 StreamAsync 在第一次派发前取一次观测时间（流在首次 MoveNext），成功完成后用该值和最终 Tokens 调用一次 RecordAsync。流须见唯一 finish 且正常结束。失败、截断或提前退出不写最终观测。实时通知失败只记缺测，不重发模型。持久模式按下文专用入口执行，不并行通知。
5. Embedding 每批 1..32，维度用部署清单的 1..4096 正整数，输入输出位置一一对应，验证向量长度及有限值。检索按已验证租户隔离索引命名空间，未配置隔离拒绝，limit 1..50。只支持越大越相似的分数，降序后按 Id ordinal 打破平局，重复 Id 和越界结果为协议错误。不得先读全局候选再过滤租户。

## 独立适配包与发布隔离

| 包及直接依赖 | 入口和行为 |
|---|---|
| Kx.AI.Microsoft → AI、Core、Streaming、Microsoft.Extensions.AI.Abstractions 11.1.0 | `MicrosoftModelClient(Microsoft.Extensions.AI.IChatClient client, IReadOnlyList<ModelRoute> routes, KxContext verified, IClock clock)` 实现 IModelClient，借用客户端，映射 GetResponseAsync / GetStreamingResponseAsync、ChatMessage/ChatOptions、TextContent、FunctionCallContent、FunctionResultContent 与 UsageDetails。工具只发声明，不启用自动调用。只接单 Assistant 消息，拒绝未知内容和不支持的结构化选项。 |
| Kx.AI.Mcp → AI、Core、ModelContextProtocol.Core 2.5.0 | [独立 MCP 契约](mcp.md) 使用专属单发传输，禁止借用裸客户端。Definitions 返回已批准清单。调用前用 ListToolsRequestParams 逐页核对授权后的同名 schema，最多 16 页/256 项，游标环、重名和变更均拒绝，再经策略以 CallToolRequestParams 调用一次。仅接受 complete 且非 isError 的 structuredContent 对象或单个文本块包装为 `{"text":...}`。input_required 映射 `ai.input_required`，不自动同意。 |
| Kx.AI.Cloudflare → AI、Core、Streaming、Cloudflare.Runtime | `CloudflareClient(ICfAi binding, string? gateway, IReadOnlyList<ModelRoute> routes, KxContext verified, IClock clock)` 实现 IModelClient。按 [Runtime](cloudflare.md) 的 RunAsync 映射 messages/max_tokens/stream。Gateway 只传配置别名。ICfBody 以 8 KiB 分块读取至 0 并异步释放。首个文本模型锁定 `@cf/meta/llama-3.1-8b-instruct` 的文本子集，按 response 字段和 SSE data JSON + [DONE] 处理，能力未经实测保持关闭。 |
| Kx.AI.Usage → AI、Core、Usage | `TokenObserver(IUsageSink sink, string account, string region)` 实现 ITokenObserver，按 [Usage](usage.md) 发观测。Provider、Sku 分别来自 Model.Provider、Name，Account 和 Region 来自构造参数，Unit=token，EventId=operationId，AtUnixMs=atUnixMs，Source=Measured。先写 ai.output，再在命中和总输入均已知时写 ai.input、ai.cached，否则写 ai.input_total。正常完成时供应商未提供的维度仍用 null 保存，不能事后拿推算值改写。每个维度独立幂等，可靠写入按下文投影只补未确认项。已知命中时 input 只记未命中数，未知时保留总量并禁用差价估算。 |

ICfAi.RunAsync 与 QueryAsync 的异常先核对取消和截止。仅当 Runtime 有同次可信 429 证据时，`CfPortException("cloudflare.rate_limited", Submission.NotSubmitted)` 映射 ai.rate_limited、Retryable=true，SubmittedUnknown 映射同码、Retryable=false。不从正文、异常文本或其他请求推断受理状态。已发断线且无 429 证据的 cloudflare.transport / SubmittedUnknown 为 ai.unknown。unsupported、denied、malformed 分别对应 ai.unsupported、ai.denied、ai.protocol，其余未识别错误保守映射 ai.unknown。各分支均不重发、不换路，ICfService 检索仍按下文的状态与 Audience 规则处理。

MCP 使用 [2026-07-28 版本](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) 的 Streamable HTTP，客户端显式选版，先 server/discover 验证 tools 能力。请求逐条带 protocolVersion、clientInfo、clientCapabilities 元数据，核对 HTTP 版本头。禁止隐式降级、stdio 子进程和任意回调，协商版本不符拒绝。关闭响应只能表示客户端取消。适配包若在 当前 NetWasm 上不能通过运行测试，只关闭该组合，主包不得引入 SDK。离线测试用录制协议或假传输。[Workers AI 绑定](https://developers.cloudflare.com/workers-ai/configuration/bindings/) 在开发模式仍可能远程收费，默认不发起真实请求。

### Workers AI 与 Vectorize 的配置和字节

检索桥 `Kx.AI.Retrieval.Cloudflare` 只引用 AI.Retrieval、Core、Cloudflare.Runtime。`CloudflareEmbeddingClient(ICfAi binding, string? gateway, IReadOnlyList<EmbeddingRoute> models, KxContext verified, IClock clock) : IEmbedder` 使用 RunAsync，`CloudflareVectorRetriever(ICfAi binding, IReadOnlyList<VectorRoute> indexes, ITextSearchAccess access, KxContext verified, IClock clock) : IRetriever` 使用 QueryAsync。两者只借用当前请求绑定，按 verified 的租户与主体复验每次调用，读取与交付前检查截止。ICfBody 以 8 KiB 分块读取并异步释放。复用上文相同异常向量，两桥独立从 Runtime 的 CfPortException 映射，本域测试共享样本，禁止互引。

在检索桥定义 `public sealed record EmbeddingRoute(EmbeddingModel Model, int Dimensions)` 和 `public sealed record VectorRoute(string TenantId, string Source, string Binding, string Namespace, int Dimensions)`。两表只借用当前请求的宿主能力，构造时复制，前者按模型完整匹配，拒绝同 Provider/Name 重配，后者按 TenantId 与 Source 查找并独占 Binding 与 Namespace 的组合。Dimensions 固定 1..4096。只登记已证明可用且按相似度降序的索引，空表关闭相应能力。模型必须与当前凭证绑定的受信清单相符，禁止由请求改 gateway。检索入口用 ITextSearchAccess 对 Source 在读取前和交付前各检查一次，缺少主体、租户、匹配分区或权限即 ai.denied。

EmbedAsync 发 `{"text":["a","b"]}` 形状的紧凑 JSON，各输入非空白且≤4096 UTF-8 字节，按 data 二维数组顺序读 Single，溢出、非有限值、行数或维数错配整批 ai.protocol。SearchAsync 先复制向量，按 `{"vector":[1,0],"namespace":"n","topK":2}` 顺序发送到指定 Binding，数字用 invariant 最短往返 Single，负零写 0。调用方不能覆盖 namespace。只取 matches 的 id、score，Reference 固定为同一 Id 的不透明值，禁止用 metadata 构造外部地址。Id 长度 1..256 UTF-8 字节。两路径原始出入站各≤1 MiB，读到 EOF 后才交付，错误、撤权或取消也只释放一次。数据格式正确但真实能力未经证明的组合仍然关闭。

## Cloudflare AI Search · 只读文本检索

| 能力 | 调用与返回 | 可用边界 |
| --- | --- | --- |
| [Vectorize](https://developers.cloudflare.com/vectorize/) | `IRetriever.SearchAsync` 接收已生成向量，`ICfAi.QueryAsync` 按索引与 namespace 读 matches | 调用方选择已授权的索引别名，维度、距离语义按索引锁定。没有文本查询或原文保证 |
| [AI Search](https://developers.cloudflare.com/ai-search/) | `ITextRetriever` 接收自然语言，托管实例执行 hybrid 检索，返回带分数的文本块 | 只开放单实例 search。禁止 chatCompletions、跨实例组合、图片、文件、写入、建索引和自定义检索选项。索引更新可滞后，不用于权限判定 |
| [AI Gateway](https://developers.cloudflare.com/ai-gateway/) | 模型调用的治理入口，`ICfAi.RunAsync` 只接受已批准的 gateway 别名 | 无检索端口。宿主缺少 Gateway 参数或不能核对重试及回退策略时保持关闭，不能悄悄直连。AI Search 实例自身的上游配置单独核对 |

**可移植 API** 在 Kx.AI.Retrieval 增加以下类型。已有向量 Hit 不变，文本块不隐式触发 embedding、推理、调用工具或读源文件。

```csharp
public sealed record TextQuery(string Source, string Text, int Limit);
public sealed record TextChunk(string Id, double Score, string Text, string? SourceKey);
public interface ITextRetriever {
    Task<IReadOnlyList<TextChunk>> SearchAsync(TextQuery query, KxContext context);
}
public interface ITextSearchAccess {
    Task<bool> CanReadAsync(string source, KxContext context);
}
```

Kx.AI.Retrieval.Cloudflare 增加 `public sealed record SearchBinding(string TenantId, string Source, string Audience, ICfService Service)` 和 `public sealed class CloudflareTextRetriever : ITextRetriever`，构造签名为 `CloudflareTextRetriever(IReadOnlyList<SearchBinding> bindings, ITextSearchAccess access, IClock clock)`。按请求创建，只借用当前 [Runtime](cloudflare.md) 的服务句柄。能力清单 `ai.search.text.v1` 由宿主组合根在已验证的编译目标、Service 绑定、私有 Worker 版本、AI Search 实例和 compatibility date 全部匹配时才登记。默认传空表；不依赖任何 Cloudflare 管理 SDK、模型绑定或模型桥。测试用桩在测试组合根显式登记，不能赋予实际部署能力。

1. 装配时复制注册表，键为 `(TenantId,Source)`，Ordinal 区分。TenantId 非空，Source 与 Audience 均为 `[a-z][a-z0-9_-]{0,47}`。每个键独占一个 Audience、服务绑定与检索实例，部署清单验证资源唯一性，构造器拒绝重键、重复 Audience 和同一服务对象。不同租户允许同名 Source。禁止共享语料后依赖客户端过滤，同一语料内若有文档级权限差异必须拆为不同授权 Source。实例按[单实例绑定](https://developers.cloudflare.com/ai-search/api/search/workers-binding/)配置在 default namespace，compatibility date 至少 2026-03-27。V1 不接受多实例 namespace 绑定。
2. `ThrowIfStopped` 后检查已验证的 SubjectId 和 TenantId，再用当前上下文调用 CanReadAsync，按键选择唯一服务。空能力表报 `ai.unsupported`。缺身份、授权拒绝或不可判定、未知来源、跨租户均报 `ai.denied`，禁止出网。返回前再验同一权限，撤权丢弃整批。取消和截止按 Core 原语处理。查询非空且不能全为空白，严格 UTF-8 最长 4096 字节，不剪裁或归一化；Limit=1..50。形状非法报 `ai.invalid`，超限报 `ai.limit`。
3. 仅通过 `ICfService.FetchAsync` 向固定虚拟源提交 `POST /v1/search`。只发送 `content-type: application/json`、`accept: application/json` 和 `x-kx-search-audience`。不转发用户 HTTP 头、凭证或租户字段。服务端是只接受部署白名单 Service Binding 的私有 Worker，关闭公网入口、预览 URL 与公开路由，没有任意转发接口。身份授权由入口完成，Service Binding 隔离服务调用者，Audience 只用于检测配置错接，不能单独授权。私有 Worker 严格匹配固定路径、方法、Audience 与下方唯一请求结构，以保留重复键的流式词法扫描拒绝多余键和重名，在本地重建同形参数，仅调用固定 `env.MY_SEARCH.search(...)` 一次。无需接收 REST Bearer 或网关令牌。缺 Service 或实例绑定不得回退到公网 REST、Vectorize、Gateway 或第二个来源。
4. 内部 DTO 固定为 `SearchMessage(string Role,string Content)`、`Retrieval(string RetrievalType,int MaxNumResults,int ContextExpansion,bool ReturnOnFailure)`、`Switch(bool Enabled)`、`SearchOptions(Retrieval Retrieval,Switch QueryRewrite,Switch Reranking,Switch Cache)`、`SearchRequest(SearchMessage[] Messages,SearchOptions AiSearchOptions)`。响应投影为 `SearchResult(string QueryKind,Chunk[] Chunks)`、`Chunk(string Id,string Type,double Score,string Text,Item? Item)`、`Item(string Key)`。均为 internal sealed record，使用静态 UTF-8 读写器，字段映射与顺序见下方样本。仅替换请求中 content、max_num_results 两个值；字符串转义遵循下节规则。请求编码后上限 32 KiB。禁止同时提交 query 与 messages。
5. Worker 校验单实例返回并丢弃 search_query、metadata、评分细项与其他无关信息，不转发上游错误正文。出现非空 errors、多实例标识或非文本候选时整批拒绝。成功响应 `200 application/json` 回显唯一相同 Audience，直接输出投影，不带 REST 的 result 包装。读取时以 8192 字节为块、总计最多 1 MiB，拒绝未知投影字段。query_kind 和各 type 均为 text，块数不能超过 Limit，空数组成功。Id 非空、唯一、最多 256 字节，Score 有限且在 [0,1]，Text 非空且每块≤64 KiB。Item 缺省映射 SourceKey=null，存在时 key 非空且≤2048 字节。分数降序，平局按 Id ordinal 升序；只在全部检查通过后返回。Text 和 SourceKey 是不受信内容，禁止用作指令、工具参数、自动拉取的 URL 或鉴权依据。不得持久化原始查询和回复到日志、追踪或计量事件，不从块数推算模型 Token。
6. 私有桥仅将能证明的错误分类。桥在各状态码回显自己的固定 Audience，调用端优先核验该值。401/403、Audience 不符或缺失映射 `ai.denied`，413 为 `ai.limit`，429 为 `ai.rate_limited`，服务缺能力 501 为 `ai.unsupported`。无有效结构的成功响应、重定向和其他 4xx 为 `ai.protocol`；5xx 其余情况、断线或无明确结论的远端错误为 `ai.unknown`。本地 CfPortException 的 unsupported/denied/malformed 分别映射 unsupported/denied/protocol，其他为 unknown。全程零自动重试、不补发查询。每次 I/O 前后检查取消与截止，取得 CfReply 后立即用 finally 管理 ICfBody，错误状态或已取消也恰好释放一次。

以下两行是 TextQuery(docs,你,2) 的字节对照，首行为发给私有 Worker 的正文，次行为排序前的投影样本。Source 与 Audience 不进入正文。框架在应用侧按序返回 a、b。

```jsonl
{"messages":[{"role":"user","content":"你"}],"ai_search_options":{"retrieval":{"retrieval_type":"hybrid","max_num_results":2,"context_expansion":0,"return_on_failure":false},"query_rewrite":{"enabled":false},"reranking":{"enabled":false},"cache":{"enabled":false}}}
{"query_kind":"text","chunks":[{"id":"b","type":"text","score":0.5,"text":"乙","item":{"key":"docs/b"}},{"id":"a","type":"text","score":0.5,"text":"甲"}]}
```

2026-12-23 对照 [Workers search()](https://developers.cloudflare.com/ai-search/api/search/workers-binding/#search)、[REST Search](https://developers.cloudflare.com/ai-search/api/search/rest-api/#search) 和 cloudflare-typescript [v7.5.0 的 search 方法](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/aisearch/namespaces/instances/instances.ts#L276-L287)、[请求类型](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/aisearch/namespaces/instances/instances.ts#L4113-L4143)、[响应类型](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/src/resources/aisearch/namespaces/instances/instances.ts#L2663-L2681) 与[生成的 API 测试](https://github.com/cloudflare/cloudflare-typescript/blob/a676afa514671711518f0d45421f65f9091d26a2/tests/api-resources/aisearch/namespaces/instances/instances.test.ts#L370-L416)。SDK 的可选参数测试同时填写 messages 和 query，文档与类型说明规定二选一；该样本只验证 SDK 参数覆盖，Kx 以互斥约束为准。REST 客户端解包 result，Workers 绑定直接返回对象。两者的证据不能互代。离线环境禁开 remote，实际云端检索单独计费验证。

## 编码与适配器版本

* 模型协议与工具 DTO 分层。供应商字段按固定适配器版本解码，不对外发送内部 Request。Cloudflare 文本子集仅接受 System、User、Assistant 的单个 Text，出站 body 固定为 messages（逐项小写 role 与 content）、max_tokens、stream。禁止把其他内容拼入文本。非流式 response 对应一条 Assistant Text。流式仅接受 event-stream 的 data，允许 LF/CRLF、冒号注释、空行分隔，同行只去冒号后一个空格，多行 data 用 LF 连接。增量 UTF-8 解码器必须跨块保存未完成字符，EOF 时冲刷并校验。每个事件上限 65536 字节，终止标记后除注释和空行外只允许 EOF。每个有效 response 非空值按 Index=0 追加，唯一 [DONE] 后要求干净 EOF；此文本子集的 Tools、JsonOutput、Resources 固定为 false。
* 静态工具 schema 以 JSON Schema 2020-12 的 object 子集表达，顺序为 type、properties、required、additionalProperties。字段名和 required 用相同 ordinal 排序。int 明确 minimum=-2147483648、maximum=2147483647，拒绝小数、指数及带引号数字。数组为 type 和 items。nullable 的 type 写为原类型与 null 的数组，可缺省，缺省解码成 null，输出总写字段。仅对输入对象忽略字段顺序，属性名解转义后按 ordinal 查重。新 schema 需换定义版本且在重新授权前不能重用旧目录。远端 MCP schema 对象递归按键排序后比对，数组顺序保留，未支持的约束或引用直接拒绝，不执行降级校验。
* 对照与持久化用 AI 格式 1。唯一 envelope 为 `{"v":1,"kind":"reply","value":...}`，kind 枚举 request、reply、update、tokens。value 为上面对应 record，按构造参数顺序、首字母小写，空值写 null，枚举大小写如声明，Int64 十进制字符串，Int32 JSON 整数。Part 中 JSON 参数按递归 ordinal 顺序写紧凑对象，再转义为外层 Value 字符串。工具分派时依声明补齐可空字段，不回写原始模型回执。文本 UTF-8 无 BOM，无空白及尾 LF，仅转义双引号、反斜线和 U+0000..001F，控制字符用小写四位十六进制。嵌入 Harness 时由其版本 1 绑定此 value，无第二个 envelope。内部未知枚举、缺键、重复键、额外字段、超限或版本错配一律 ai.protocol。读取旧版仍使用旧版静态 schema，模型或工具版本不存在时明确暂停，禁止用新版重新解释待执行参数。外部协议允许其规范定义的无关元数据，不透传进内部模型。
### 已确认回复的可靠计量

1. 宿主为一次请求分配 operationId 与非负 atUnixMs，将原请求引用、身份、账户、区域、所选模型和该时间一次写入并等确认。用未叠加实时观察的已选客户端创建 ObservedModelClient，调用其公开 `Task<Reply> CompleteAtAsync(Request request, long atUnixMs, KxContext context)` 或 `IAsyncEnumerable<StreamEvent<Update>> StreamAtAsync(Request request, long atUnixMs, KxContext context)`。负时间在出网前报 ai.invalid。两入口复用普通校验和预算检查，固定该时间，绝不取新观测时间，也不调用实时 observer。宿主持有原记录直至完成，按同一 operationId 关联完整 Reply。未取得完整回复先核对外部结果，禁止用半流重构或补发模型。
2. Kx.AI.Usage 的 TokenObserver 公开实例方法 `IReadOnlyList<Observation> CreateObservations(string operationId, long atUnixMs, Model model, Tokens tokens)`。按构造时绑定的账户与区域纯投影，返回只读副本，不读时钟、不调 sink。先检查操作键和时间（ai.invalid）与最终计数（ai.protocol）。顺序为 output、input、cached 或 output、input_total，均带 ai. 前缀，input 为总量减命中。只知命中时 input_total=null。实时 RecordAsync 复用此方法，逐条等待写入，首错即停，不返回分项确认。
3. 持久消费者从已确认的不可变 Reply 与派发记录调用 CreateObservations。随回执持久化投影和全未确认位，或从已持久化的同一回执幂等建立该工作项，首笔写入前必须能恢复。只对未确认项依序调用 `IUsageSink.RecordAsync`。每次收到 Inserted 或 Duplicate 即持久化该位再前进，丢确认或崩溃重读未确认项，沿用同键、同时间与原字节。usage.conflict 暂停核对，禁止改键。全位完成再确认工作项。重启只重放计量，绝不调用模型。

## 2026-12-23 参考与测试映射

以下是拟实现测试，源码链接为当日开发分支快照，标签指向独立稳定提交。只复用协议和行为，不复制上游测试实现。

* Spring AI [v2.1.1](https://github.com/spring-projects/spring-ai/tree/1f43782107aecddd1cb164a3bafc8c5cab62c527) · [main `5108ce58ca02`](https://github.com/spring-projects/spring-ai/tree/5108ce58ca0295e3c0d6bf77ec6f5e5b26a850fc)（Apache-2.0）。[ChatClient](https://docs.spring.io/spring-ai/reference/chatclient/index.html) 的调用/流式入口与 [MessageAggregator.java](https://github.com/spring-projects/spring-ai/blob/5108ce58ca0295e3c0d6bf77ec6f5e5b26a850fc/spring-ai-model/src/main/java/org/springframework/ai/chat/model/MessageAggregator.java) 的槽位合并对应 AI-02，参考 [MessageAggregatorTests.java](https://github.com/spring-projects/spring-ai/blob/5108ce58ca0295e3c0d6bf77ec6f5e5b26a850fc/spring-ai-model/src/test/java/org/springframework/ai/chat/model/MessageAggregatorTests.java) 的 indexedDeltasMergeByIndexInIndexOrder 和 toolCallDeltasWithoutTheCompleteCallDoNotAggregateToAToolCall。AI-03 对照 [DefaultToolCallingManager.java](https://github.com/spring-projects/spring-ai/blob/5108ce58ca0295e3c0d6bf77ec6f5e5b26a850fc/spring-ai-model/src/main/java/org/springframework/ai/model/tool/DefaultToolCallingManager.java) 与 [DefaultToolCallingManagerTests.java](https://github.com/spring-projects/spring-ai/blob/5108ce58ca0295e3c0d6bf77ec6f5e5b26a850fc/spring-ai-model/src/test/java/org/springframework/ai/model/tool/DefaultToolCallingManagerTests.java) 的 whenToolCallbackFallbackIsDefaultThenUnlistedToolIsRejected，WASM 不采用阻塞调度器。
* dotnet/extensions [v11.1.0](https://github.com/dotnet/extensions/tree/ec513f282588f3913b27da41b51bca01c333b3a7) · [main `c6f509d560ac`](https://github.com/dotnet/extensions/tree/c6f509d560aca7c03cf60cd5105046e029a56594)（MIT）。[IChatClient.cs](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/src/Libraries/Microsoft.Extensions.AI.Abstractions/ChatCompletion/IChatClient.cs)、[RoutingChatClientTests.cs](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/test/Libraries/Microsoft.Extensions.AI.Abstractions.Tests/ChatRouting/RoutingChatClientTests.cs) 的 Create_DoesNotReselectAfterFailure → AI-01。对照 [ChatResponseUpdateExtensionsTests.cs](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/test/Libraries/Microsoft.Extensions.AI.Abstractions.Tests/ChatCompletion/ChatResponseUpdateExtensionsTests.cs) 的多消息边界 → AI-04，超出单候选明确拒绝。已核对 [NuGet 11.1.0](https://www.nuget.org/packages/Microsoft.Extensions.AI.Abstractions/11.1.0) 的 net10/net11 资产与仓库提交。
* MCP C# SDK [v2.5.0](https://github.com/modelcontextprotocol/csharp-sdk/tree/4e4544d127659e0966aeaa404c12932cc0e1572f) · [main `09dafc9c8723`](https://github.com/modelcontextprotocol/csharp-sdk/tree/09dafc9c8723554f30367daea8fb036b050dfcda)。[McpClient.cs](https://github.com/modelcontextprotocol/csharp-sdk/blob/09dafc9c8723554f30367daea8fb036b050dfcda/src/ModelContextProtocol.Core/Client/McpClient.cs)、[July2026ProtocolConnectionTests.cs](https://github.com/modelcontextprotocol/csharp-sdk/blob/09dafc9c8723554f30367daea8fb036b050dfcda/tests/ModelContextProtocol.Tests/Client/July2026ProtocolConnectionTests.cs) 与 [July2026ProtocolListMetaEmissionTests.cs](https://github.com/modelcontextprotocol/csharp-sdk/blob/09dafc9c8723554f30367daea8fb036b050dfcda/tests/ModelContextProtocol.Tests/Client/July2026ProtocolListMetaEmissionTests.cs) 的 Client_ListTools_NoOptions_EmitsRequiredMeta → AI-05 与独立 [MC05](mcp.md)。[NuGet 2.5.0](https://www.nuget.org/packages/ModelContextProtocol.Core/2.5.0) 对 net10/net11 引入 AI.Abstractions 11.1.0、Logging.Abstractions 11.0.1，包声明 Apache-2.0，仓库 [LICENSE](https://github.com/modelcontextprotocol/csharp-sdk/blob/09dafc9c8723554f30367daea8fb036b050dfcda/LICENSE) 另记历史 MIT 贡献。发布独立核对依赖和许可。
