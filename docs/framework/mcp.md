# Kx.AI.Mcp · 有边界的远程工具目录

服务端更换工具定义、要求补充输入或在执行后断线时，应用需要知道本次调用是否发生，以及还能否安全地继续。F38 从 AI-05 移交远端发现、单次调用和协议兼容测试。模型生成、静态声明、本地工具和参数验证仍归 [AI](ai.md)，多轮编排、人工批准和未知结果核对归 [Harness](harness.md) 及宿主。模型调用和普通助手都不依赖 MCP。

## 公开契约

### MC01 · 在已有目录边界装入远端工具

消费者仅加 `Kx.AI.Mcp` 及签名所需的 `Kx.AI`、`Kx.Core`。桥的生产项目直接引用 AI、Core、[ModelContextProtocol.Core 2.5.0](https://www.nuget.org/packages/ModelContextProtocol.Core/2.5.0)，无 Harness、Execution、HTTP 框架、Cloudflare、生成器或计费包依赖。可独立调用，无需模型或 ChatClient。保留命名空间和 `IToolCatalog`，取消接受任意 `McpClient` 的旧草案构造方式，以免绕过单发限制。

```csharp
namespace Kx.AI.Mcp;
public sealed class McpToolCatalog : IToolCatalog {
    public McpToolCatalog(Uri endpoint, System.Net.Http.HttpMessageInvoker transport,
        IReadOnlyList<Kx.AI.Tool> allowed, IToolPolicy policy, KxContext verified, IClock clock);
    public IReadOnlyList<Kx.AI.Tool> Definitions { get; }
    public Task<Part> InvokeAsync(string operationId, Kx.AI.Tool declared, Part call, KxContext context);
}
```

```csharp
var tools = new McpToolCatalog(approvedUri, transport, [sum], policy, verified, clock);
var call = new Part(PartKind.Call, "{\"X\":2,\"Y\":3}", "c7", "sum");
var result = await ToolDispatcher.InvokeAsync(tools, [sum], "o1", call, verified);
```

调用方使用已核验的原请求声明和宿主生成的操作键。sum 是 Pure，Description 为“整数求和”，SchemaJson 固定为 `{"type":"object","properties":{"X":{"type":"integer","minimum":-2147483648,"maximum":2147483647},"Y":{"type":"integer","minimum":-2147483648,"maximum":2147483647}},"required":["X","Y"],"additionalProperties":false}`。期望 `Part(Result,"{\"Total\":5}","c7","sum")`。换成远端 Y 为 string 的定义时，仍只返回原本的 Definitions，拒绝本次执行。Boot 使用 Scoped 工厂提供上述目录，ai 模板不自动装它。一个目录只代表一个已批准的端点。宿主按身份绑定固定 HTTPS URI 和无重试、无重定向、无缓存、无自动身份切换的单发传输。验证 URI 是绝对路径，无用户信息、查询串、片段。不得从用户或模型选择地址。凭证只在宿主持有的传输层注入。不能证明单发时禁用组合。借用 invoker，绝不释放它。每次独立调用拥有并释放自己的 SDK 客户端、内部传输、消息与响应。不得跨请求缓存发现结果或续用会话。

**跨请求单发由调用宿主保证。** 上例的 o1 已通过 AI-03 的槽登记。宿主在进入 Dispatcher 或直调目录之前，按账户和工具键持久保存原身份、端点部署版本、冻结声明和规范调用，原子地从未领取改为在途，仅成功提交的唯一领取者可进入目录。已在途、未知或终态的原键，即使新建目录也不得再次发现。重入先重验权和全量绑定，异载荷拒绝，同值只读终态或留待核对。领取后崩溃等同未知，不能因超时自动清除。核对只用独立权威凭据，核清后新操作须另行批准并分配新键。单次目录既无持久表也不跨请求保存许可。审批组合由宿主用原工具键登记，对应唯一 approved 子意图，不能把 approved 前缀键交给工具。

**故障交付。** 直调与经 Dispatcher 的目录协议错误同抛 AI 的 ToolDispatchException，Error.Code 保留下列分类，Retryable=false。处理器在交出唯一 tools/call 前原子置 CallStarted=true，之后即使 SDK 包装异常也从本次状态恢复该位和静态错误。发现、列页和策略阶段一律 false。发出前的 Core 取消和截止照原样传播。在调用交出后因断线、取消或截止没有完整结果时用 true 和 ai.unknown。混合响应等无效回执为 true 和 ai.protocol，续问为 true 和 ai.input_required。Uncertain 工具的已发错误均须按原键核对，含 isError，禁止凭错误码认定无副作用。未发拒绝只结清本次失败。

### 分派及错误

1. 构造复制并冻结最多 16 项声明，重名、空名、无效 schema 或 Idempotent 抛 ArgumentException。远端写操作必须为 Uncertain，工具注解不得提升为 Pure。调用时先校验完整身份和截止，身份变化报 ai.denied。与直调本地目录共用 AI 的 `ToolContract.Bind` 和 `ToolContract.Result`。工具名、描述、Mode、自有 schema、参数和操作键匹配后才允许发现。远端的描述、注解、指示和可选输出提示不得替换宿主配置。
2. 每次以 [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) 创建独立 SDK 客户端。`HttpClientTransportOptions` 固定 StreamableHttp、EnableStandaloneGetStream=false、MaxReconnectionAttempts=0、OwnsSession=false，`McpClientOptions.ProtocolVersion` 显式指定，Capabilities 为空，不装回调。只接受一次 server/discover，要求 NegotiatedProtocolVersion 精确匹配且 ServerCapabilities.Tools 非空。旧协议、缺能力为 ai.unsupported，禁止 initialize、stdio 和独立 GET。每次请求都检查 MCP-Protocol-Version 与 `params._meta` 的 `io.modelcontextprotocol/` 前缀下 protocolVersion、clientInfo、clientCapabilities。版本头与正文一致，禁止携带 inputResponses 或 requestState。
3. 逐页 `ListToolsAsync(new ListToolsRequestParams { Cursor = cursor }, context.Cancellation)`。起始 null，NextCursor 为 null 才终止。游标限制 1..1024 UTF-8 字节，按 ordinal 检环。最多 16 页、256 项，计入未授权工具。全表按名称查重。页数或计数超界报 ai.limit，重复名或循环游标报 ai.protocol。目标缺失、语义改变、包含不可识别约束或引用报 ai.denied。调用 `ToolContract.CanonicalSchema` 分别规范冻结声明和远端 InputSchema 的原始 JSON，递归按对象键 ordinal 排序，数组顺序保留。远端不支持的 schema 转为 ai.denied。所有页通过后才调用本次策略一次。拒绝时零 tools/call。发现不能证明调用瞬间远端定义不变，生产只绑定部署已固定、受控发布的服务版本，变更版本必须重新授权。
4. 只将经 Bind 规范化的参数复制为 `Dictionary<string,JsonElement>`（逐值 Clone），调用一次 `CallToolAsync(new CallToolRequestParams { Name = declared.Name, Arguments = args }, context.Cancellation)`。operationId 用于宿主核对，不改写业务参数，JSON-RPC id 与 call.Id 不混用。每次 I/O 前后都 `context.ThrowIfStopped(clock)`。发出前取消或截止沿用 Core。传输一旦接收调用就按可能已执行处理。未取得明确回执的断线、取消或超时记录 ai.unknown、Retryable=false，保留原操作键并停在人工核对，禁止恢复时自动重发。调用后无效协议回执也不得推断未执行。
5. 只接收 complete 结果，isError=true 为 ai.tool_failed，单一 structuredContent 对象且 content 为空时使用该对象，或仅有一个非空 text 内容块时包装为 `{"text":...}`。两种同时出现、非对象、其他块或无有效结果均为 ai.protocol。最终结果由 AI 限制至 64 KiB，原 Id 和 Name 不变。拒绝时不回显正文、远端异常、服务指示、授权信息或游标。输入请求一律 ai.input_required，禁止自动同意、重发或触发新的模型调用。审批只可授权一次冻结的原调用，不能自动变成对远端追加输入的同意。

## 传输必须在 SDK 处理续问之前截断

[SDK 的发送循环](https://github.com/modelcontextprotocol/csharp-sdk/blob/4e4544d127659e0966aeaa404c12932cc0e1572f/src/ModelContextProtocol.Core/Client/McpClientImpl.cs#L704-L771) 可用 requestState 继续同一工具调用，关闭回调和重连仍会进入该循环。每次调用创建一个内部 HttpMessageHandler，位于 SDK HttpClient 与宿主 invoker 之间。只放行相同 URI 的 POST，顺序固定为 discover → list（逐页授予一次）→ call（仅策略通过后授予一次）。逐次用一次性原子标记消费许可，越序请求禁止下发。每页或调用发出前重新核对 Method、参数、版本与已授予的请求。JSON-RPC id 由 SDK 生成，发送前要求同一客户端内唯一并记录其原始类型与值供应答比较。头中出现其他工具名、额外参数映射或重定向均拒绝。调用开始的事实在交给 invoker 前锁定。每笔响应在交给 SDK 前完成以下步骤。

- 读到 EOF，最多 1 MiB/请求或响应，累计本次发现和分页响应最多 4 MiB。仅 HTTP 200 的 application/json 或 text/event-stream。SSE 按 LF 或 CRLF 分行，忽略冒号注释，仅收一个以空行终结的 data 事件，多行用 LF 拼接，不允许 retry、其他字段或第二事件。拒绝额外帧、尾部数据、非 UTF-8、BOM、重复键、JSON 嵌套超过 32 层、消息批次或响应 id 不匹配。仅允许 jsonrpc=2.0 的单一 result 或 error。响应带版本头时必须匹配。解析后重建 application/json 响应交付 SDK，原始响应在 finally 释放一次。
- 先查原始 `result.resultType`。若为 input_required，在本次处理器固定拒绝原因、撤销余下许可并终止本次发送，SDK 无法取得可续问响应。上层按本次状态回报 ai.input_required，不从异常文字推断。只有 tools/call 强制 resultType=complete。协议级 error 记 ai.protocol，旧版本拒绝或不能提供能力记 ai.unsupported。任何非成功形式都不得把 tools/call 许可退回。MC02 以去掉拦截且去掉单发许可的裸 SDK 作对照，MC04 分别验证每条防线。
- MC03 验证页界、重名、对照身份和撤权。MC05 检查借用与释放、安装图、两种正文和版本元数据。M、A 执行真实 SDK 配受控传输。当前 NetWasm 另需相同 SDK 与宿主组合运行证据，缺失时只关闭此组合。SDK 的 AI.Abstractions、Logging.Abstractions 与许可清单随桥独立核验。
