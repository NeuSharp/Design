# Kx.Security · 每次调用核验身份与授权

`Kx.Security → Kx.Core`。包内保留身份适配契约、入口策略和拒绝语义。通用技术授权与调用方的用户表、商业角色、租户成员关系和审计保留策略分开。HTTP、Hub、队列、任务和工具均由应用组合根创建 AccessRequest，各模块不引用具体身份库。身份来源只允许受信宿主或经独立资格验证的标准库。

## 公开契约

```csharp
public sealed class CredentialRef {
    public CredentialRef();
    public override string ToString();
}
public sealed record AccessRequest(string Operation, string? Resource,
    string? RequestedTenant, CredentialRef? Credential);
public sealed record VerifiedIdentity(string SubjectId, string? TenantId, long ExpiresUnixMs);
public enum Decision { Deny = 0, Permit = 1, Abstain = 2 }
public enum Match { All = 0, Any = 1 }
public sealed record AccessRule(string Operation, bool Public, bool TenantRequired,
    bool ResourceRequired, Match Match, IReadOnlyList<string> Permissions);
public enum ResourceKind { String, Int32, Int64 }
public sealed record AccessResource(string Member, ResourceKind Kind);
public sealed record AccessDeclaration(string Method, AccessRule Rule, AccessResource? Resource);
public sealed record AccessBinding(AccessDeclaration Declaration, string Transport, Delegate? Reader);
public static class AccessManifest {
    public static void Check(IReadOnlyList<AccessBinding> expected, IReadOnlyList<AccessBinding> actual);
}
public interface IIdentityVerifier {
    Task<VerifiedIdentity?> VerifyAsync(CredentialRef credential, KxContext context);
}
public interface IPermissionEvaluator {
    Task<Decision> EvaluateAsync(string permission, string operation, string? resource,
        KxContext context);
}
public interface ISecurityGate {
    Task<KxContext> EnterAsync(AccessRequest request, KxContext context);
}
```

- 声明库 A 的 Security/AccessRules 单元在声明命名空间一次生成 `public static class <Type>AccessRules`（非公开根用 internal），保留 `public static IReadOnlyList<AccessRule> Create()`，同单元发 `public static IReadOnlyList<AccessDeclaration> Export()`。按 Operation 的 Ordinal 顺序各保留一份只读表，Create 是 Export 的规则投影。Method 取声明程序集简单名、斜线和 Roslyn 原方法 GetDocumentationCommentId()，例如 `Shop.Contracts/M:Shop.IDocuments.Read(Shop.DocumentQuery,Kx.Core.KxContext)`，使用编译期常量，无法唯一识别报 KXSECURITY001。每个有资源的操作持有唯一不可变 AccessResource，Member 为最终线名，字符串保持原文，整数按对应位宽严格转换并输出 invariant 十进制。RPC 即使仅在 RpcOperation 给出 ResourceMember，也据此生成。无资源为 null。若保留无 ResourceMember 的手选资源声明，改发 `Export(IReadOnlyDictionary<string,AccessResource> resources)`，仅为手选 Operation 一一补全，缺失、多余或无效项报 ArgumentException，调用方一次冻结并在整个候选清单复用。Create 保持无参。
- 宿主 B 按编译时选中的每个方法、绑定及协议指定的静态读端，从 A.Export 取唯一条目生成 expected，一端一项。实际建路由或 target 时将原方法常量、实际 Operation 对应的规则、实际资源对象和实际读端随分发项一并登记，冻结后按真实表遍历得到 actual。禁止从其中一张表复制另一张。绑定键为 (Method,Transport)，Transport 取固定标识 `http`、`hub`，其他手装绑定按入口显式登记唯一技术 ID，均 Ordinal。Reader 是绑定的**实际单播静态委托**，有资源时不可空，要求相同委托类型且 Delegate.Equals，不能另包 lambda 或试调。无资源时 Resource 和 Reader 均为 null。
- Check 对两表独立拒绝空项、重复键、同一方法多条不一致规则、跨方法复用 Operation、非法规则与资源形状。再比键集合、逐字段规则（权限逐项有序）、同一操作所有读端的 Resource 引用相等及各端 Reader 相等。即使两个 AccessResource 的记录值相等也须用 ReferenceEquals。失败抛 ArgumentException，不调用候选工厂或读端。核对后只发布被核对的不可变表。RPC 在此之前先执行本页的规则配对检查。Security 只处理这些公开记录和委托，不引用传输包。

- 公开密封 `SecurityGate(IReadOnlyList<AccessRule> rules, IIdentityVerifier verifier, IPermissionEvaluator evaluator, IClock clock) : ISecurityGate`。按 ordinal 复制静态清单成只读索引。无隐式兜底、角色前缀、动态脚本或字符串通配。查找复杂度均摊 O(1)，每次最多调用一次 verifier 和 16 次 evaluator，串行短路，不缓存调用结果。
- `CredentialRef` 使用对象引用相等，ToString 恒为 `[redacted]`，不携带原文或身份字段。每次入口由调用方的请求级 verifier 生成新对象，**仅在该 verifier 持有的当前调用映射中**与宿主提供的凭据或受控会话关联。用完在 finally 删除关联并释放宿主资源。新建空引用、跨请求引用及反序列化对象均无法命中。禁止序列化引用、完整 AccessRequest 或 VerifiedIdentity。不得把映射、身份、I/O 句柄、令牌装入 singleton、缓存键、DO 附件或任务状态。
- 身份生成必须满足 Core 的 SubjectId/TenantId 约束。主体在部署的信任域内唯一，多个发行方的同名主体由 verifier 按受信发行方分区后映射到不同内部 ID。验证结果必须来自当前时刻有效的主体、租户绑定和会话。外部租户、资源或角色字符串都是请求参数，不能作为授权证据。

## 凭据归属与标准入口

提供一个无令牌字段的通用宿主适配器，省去每个调用方维护全局凭据映射的需要。构造参数由应用组合根从本次可信入口创建，委托只闭包当前入口的受控会话。verify 通过已验证的宿主或库核验该会话，release 释放本次租约。二者禁止写入业务数据。

```csharp
public sealed class CredentialBinding : IIdentityVerifier, IAsyncDisposable {
    public CredentialBinding(Func<KxContext, Task<VerifiedIdentity?>> verify,
        Func<ValueTask> release);
    public CredentialRef Reference { get; }
    public Task<VerifiedIdentity?> VerifyAsync(CredentialRef credential, KxContext context);
    public ValueTask DisposeAsync();
}
```

- 每次独立入场新建一个 Binding 和一个 Reference。SecurityGate 借用 Binding，AccessRequest 传同一个 Reference。只在 Open 且引用相同时可转为 Verifying，引用不符、已使用或已关闭均返回 null，宿主调用数为 0。即使验证抛异常也转为 Spent，权限撤销后的下一次入场必须重取当前宿主会话。用私有短同步段登记状态，调用用户代码和等待均在段外。
- 组合根在 EnterAsync 的 finally 中等待 DisposeAsync **完成后**才建立业务作用域。Dispose 先关闭新验证入口，在途 verify 结算后清除引用，仅调用 release 一次。并发 Dispose 等待同一释放结果。若在验证完成前关闭，丢弃在途身份，返回 null。释放失败且尚无错误时终止入场并归 security.unavailable，已有主错误时保留主错误并单独记录脱敏清理失败。无凭据时直接传 Credential=null 和返回 null 的无状态 verifier，公开路径不解析身份。长连接保留的受控会话由连接宿主管理，与每次短租约分开。
- HTTP 单一 Bearer 入口依据 [RFC 6750 §2.1](https://datatracker.ietf.org/doc/html/rfc6750#section-2.1) 在保留原有重复字段的头集合中读取。TLS 是部署条件。字段名及 scheme 用 ASCII 忽略大小写，去 HTTP 字段两端 OWS 后，Bearer 与凭据间要求至少一个 ASCII 空格。凭据只接收一个以上 ASCII 字母、数字或 `-._~+/`，随后可有零个以上等号，原文字节不做 URL 解码。多份 Authorization、合并逗号、空值、非法词法或提供额外 access_token 渠道报 400 http.bad_request，Verifier 调用 0 次。无 Authorization 或仅有其他合法方案按缺凭据处理。浏览器 Hub 的查询凭据仅限 [SignalR 升级路径](signalr.md)，同样禁止双渠道。Access、服务凭据和 Bearer 各按部署显式选其一，不能验证失败再换方案。验证库认定失效时返回 null，不能判定时抛异常，只有受信任组件成功返回的完整身份才参与策略评估。

## 入口声明与静态检查

在可远程访问的接口方法或静态 HTTP 入口方法上标注二选一的 public sealed 特性。`PublicAccessAttribute(string operation)` 仅有只读 Operation。`RequireAccessAttribute(string operation, params string[] permissions)` 有只读 Operation 和 Permissions，另有可命名赋值的 `bool TenantRequired`、`bool ResourceRequired`（均默认 false）与 `Match Match`（默认 All）。操作由静态分发表确定，资源由该分发表指定的已解码参数提取，租户来自可信路由期望值或显式请求。ResourceRequired 的绑定来自声明方同名的静态资源选择表，逐 Operation 登记一份不可变资源描述符。它指定唯一资源字段及规范化规则，由各入口的静态读取器从规范路由、Hub 参数或任务引用中取得同一 ID。在启动时拒绝缺失的手写绑定。RPC 若从 DTO 取资源，必须用 [RpcOperation.ResourceMember](rpc.md) 明确同一成员，授权与执行使用同一字段描述符，字段名不符按 KXRPC006 拒绝。ResourceRequired 场景的 evaluator 必须按**最终实际资源**与已验证租户的关联判定，授权和后续操作共用同一规范资源 ID，不能再用请求体替换。

组合根需要静态策略清单时，以无参的 `Kx.Security.AccessSurfaceAttribute` 标记顶层非泛型接口或静态入口类，标记为 public sealed，不继承、不重复。该类型的所有公开普通方法均为入口。Kx.Generators 的 Security 特性在声明方命名空间按公开契约生成 `<DeclaringType>AccessRules` 的 Create 和 Export，角色 AccessRules。组合根合并并校验所有已公开入口。没有采用特性时手写索引和入口清单执行相同检查。Operation 是区分大小写的稳定技术 ID，匹配 `[A-Za-z][A-Za-z0-9_.-]{0,127}`，permission 按同一规则，列表内不重复。公开入口要求 Permissions 为空、Match=All 且两个 Required 均为 false。受保护入口要求 1..16 个 permission，Match 指定为 All 或 Any。

| 编译期错误 | 触发 | 手工装配 |
| --- | --- | --- |
| KXSECURITY001 | 显式入口缺声明、双标或当前编译内可静态确定的入口绑定冲突 | 启动前清单比对失败 |
| KXSECURITY002 | 重复、非法 Operation 或 permission，列表越界 | 构造时 ArgumentException |
| KXSECURITY003 | 无效 Match、公开入口带保护参数、声明类型形状错误 | 启动前拒绝 |
| KXSECURITY004 | 线契约出现内置禁传类型或 SecuritySensitive 标记 | 静态契约测试失败，禁止打包 |

生成器只检查本次编译的显式声明，独立库没有宿主分发表也能生成。跨程序集从已编译 A 读取公开 Export 签名，缺失报 KXGEN002；手写声明提供同形静态表。组合根在首次启动与每次发布前将手写或导出的声明与实际分发表按闭合入口方法（含所属程序集、类型和参数签名）、Operation、资源选择器逐项双向比对。同一业务方法暴露多个传输时只登记一条规则。按声明的每种绑定分别核对入口及读取器归属，资源描述符须与声明方导出的是同一引用，无资源时双方均须为空。不同绑定的读取器签名可以不同。RPC 先按 [RPC 装配规则](rpc.md#组合根接线与真实客户端) 核对规则与资源成员的形状，该步失败抛 InvalidOperationException，停止装配。其后 Security 对实际分发表的比对发现缺项、重复、错绑均抛 ArgumentException，不调用候选工厂，首次启动不开放入口，更新失败保留原版。不得执行宿主工厂来推测编译期输入。

## 执行状态与失败语义

1. 入口新建匿名上下文，带身份的 context 进入 Gate 直接拒绝 `security.forbidden`。不能只看上次 WithIdentity。先检查停止条件，按 Operation 精确命中，未知即 forbidden。Public 只运行匿名逻辑，忽略未使用的凭据、不调用 verifier，拒绝传入资源或租户。需要身份个性化的路径必须独立声明为受保护入口。
2. Protected 要求有 Credential，调用 verifier。缺失、返回 null、无效身份、已撤销或 `now >= ExpiresUnixMs` 报 `security.unauthenticated`。RequestedTenant 一旦提供必须与 verified.TenantId 按 ordinal 相等；TenantRequired 时**两者均须提供**。ResourceRequired 时 Resource 必须非空、无首尾空白、无控制字符、长度 ≤ 512 UTF-16 单元。非资源策略要求 Resource 为 null。错误均为 forbidden。
3. 在匿名上下文上调用一次 `WithIdentity(subjectId,tenantId)`，再 `Child(default, expiresUnixMs)` 将预算收紧。按声明顺序执行 evaluator，逐个传相同身份和资源。All 要求每项明确 Permit，Deny 或 Abstain 立即拒绝。Any 遇首个 Permit 立即通过，全部非 Permit 拒绝。未知枚举、provider 异常或不可用转 `security.unavailable`，不切换备用身份。保留父取消和截止时间，取消优先，每次 await 前后对父上下文检查，身份到期再判 unauthenticated。通过时返回已收紧的上下文。执行中超过已收紧预算由 Core 终止，不能借刷新凭据扩展原预算。
4. 仅通过后打开处理器的 KxScope，再验证输入、读缓存和启动业务。入口清单与 AOP 的 Security 槽由同一个组合根调用一次，禁止在已绑定上下文上重复 EnterAsync。对可独立授权的嵌套工具，组合根从原 Context 的 traceId、取消和剩余截止时间重建匿名上下文，再核验当前凭据并比较主体与租户，任何变化均拒绝。不得在旧 Context 上赋第二次身份。
5. WebSocket 握手时校验受支持来源，浏览器受保护入口只允许静态白名单 Origin。每个 Hub 调用、入组、恢复、向受保护流发送下一项及每个持久步骤恢复均重新查受控会话和权限。休眠仅保留非凭据型关联 ID，宿主重建须同时验证连接归属、主体和租户，无法重验则终止并要求重新建立连接。队列和任务只能凭服务身份或当前仍有效的委托恢复，不能信任载荷中的身份。权限撤销后拒绝新的副作用，已提交操作不回滚。资源所属关系可变时在业务写边界再次比对授权条件。
6. 错误经 KxException 暴露固定码与固定消息，仅 unavailable 标记 Retryable，不自动重试写入。安全事件只保留 TraceId、已登记 Operation、结果类别、公开错误码与耗时。HTTP 受保护 Bearer 入口的无凭据响应为 401 并附 `WWW-Authenticate: Bearer`，无效凭据为 401 和 `error="invalid_token"`，不足权限为 403，身份服务不可用为 503；多重凭据等格式错误在 Gate 前返回 400。Hub 使用已有错误帧，任务由执行器判断暂停或终止。无论哪条路径都不透出内部异常或策略细节。

## 策略更新与决策生效点

1. 组合根以单调正 long 版本发布一份只读入口清单，包含路由到 Operation、资源描述符和各绑定的读取器、深复制的规则及各权限名数组、身份适配器工厂、权限服务工厂。无匹配项或同一 Operation 对应不同资源描述符即在发布前失败。版本只存在于部署和进程控制面，不进入 KxContext、请求载荷或五字段日志。每次入场读取整份清单引用，先用该版本提取一次资源，再用同一版本求值。禁止在同一链混用两代策略。发布新版本只原子替换整个引用，旧版本不可原地修改。回滚同样递增版本。
2. 最后一次 evaluator 返回时复查父停止条件、身份到期和清单引用。Gate 已退出且有主错时锁定原异常，等待释放期间的新取消、到期、切版或释放故障均不能替换它。仅 Gate 成功才在释放后依次复查父取消、父截止、身份到期、清单引用，再处理单独的释放失败；任一失败均不开 scope。清单检查由组合根包裹末次权限回调及入场结果完成，Gate 本身只见该次借用的规则副本。授权后若只掌握已收紧的截止，先检查父停止，再检查子截止，子截止单独到达即身份已过期。版本变化即以 security.unavailable 终止本次调用，不自动重放。跨进程即时撤权必须由当前权限服务及提交端共同保证。写入以同一规范 Resource、已验证主体和租户复查当前授权及资源版本，使用同一次条件写入，条件失败不写。无法满足此语义的敏感写入口不注册。长流项、排队任务、工具及嵌套业务按新的清单重新入场；同时保持既有身份一致性及较早截止，不复用历史 Gate 结果。
3. 请求结构错误与授权失败分开。缺 Operation、未注册项或有孤立代理项的资源归 forbidden。provider 抛错也先检查原父取消、父截止和已知身份到期，再判 unavailable，不能通过伪造的取消异常取消其他上下文。错误 Message 固定为对应完整 Code。已过验证的操作到期仍按 Core 的执行中截止处理。已提交的结果不因清单更换改判失败，后续操作重新入场。

**受保护续接。** 组合根先查父停止条件和当前清单，按可信目录中该流或任务的既有受保护关联判断续接，不能只按连接是否已认证判断。续接若在入场前已经改为 Public，直接以 security.forbidden 终止，Gate 与 verifier 均不调用，旧流关闭，恢复步骤由控制面条件更新为 Paused。禁止以匿名身份续跑。仍受保护时须按新规则重查当前关联、主体、租户和权限。全新公开调用照常匿名。入场过程中才发生的版本变化仍归 security.unavailable。

## 序列化白名单与入口实例

禁传表按程序集和完整元数据名解析成符号，泛型比较原始定义。包括 Kx.Security 同名命名空间下的 CredentialRef、CredentialBinding、VerifiedIdentity、AccessRequest、Decision，Kx.Core 下的 KxContext、KxContextLease、KxRoot、KxScope、KxSlot<T>、KxResolver、KxException 及其派生类型（沿基类链核对），以及目标框架解析的 System.Threading.CancellationToken 和 CancellationTokenSource。编译引用可见时也拒绝 Kx.Configuration 的 SecretRef。用下列特性显式声明宿主自定义会话、句柄和承载令牌或密钥的普通参数与属性。禁止按成员名猜测内容。未标记的普通字符串仍须通过 SEC06 载荷检查。

```csharp
namespace Kx.Security;
[AttributeUsage(AttributeTargets.Class | AttributeTargets.Struct | AttributeTargets.Interface |
    AttributeTargets.Enum | AttributeTargets.Delegate | AttributeTargets.Property |
    AttributeTargets.Parameter, AllowMultiple = false, Inherited = false)]
public sealed class SecuritySensitiveAttribute : Attribute { }
```

请求、响应与恢复载体命中禁传表或显式标记都拒绝生成。同一驱动内，同一声明节点已由 Security 报 KXSECURITY004 时，Serialization 和 RPC 在该节点的重复类型错误由驱动抑制，受影响单元仍无效。其他节点和独立错误照报。KXSECURITY004 检查显式安全入口能到达的线 DTO 图，检查构造器参数和公共实例属性，递归进入数组、可空底层类型及已闭合的泛型实参。以类型符号和所属程序集判等，访问集合防循环，定位到首次引入受禁类型的声明。入口末尾按值传入、未标记的基础设施 KxContext 不参与线 DTO 检查。仅对 [HTTP](http.md) 和 [Hub](signalr.md) 控制器，再豁免由传输从已准入上下文注入的唯一、按值、无标记末参 System.Threading.CancellationToken。两种末参互斥。DTO 成员、普通契约参数、返回值、上传元素和恢复载体中的令牌仍禁传。RPC 保持末参 KxContext。手写 codec 必须逐项列出输出字段并执行相同的负样本，禁用将整个上下文转成 object 的兜底序列化。安全事件投影只允许固定五个字段 `code`、`operation`、`outcome`、`traceId` 和 `elapsedMs`，其中 outcome 固定为 `permit`、`deny`、`unavailable`、`cancelled` 之一，code 为已登记的错误码或成功时的空串。未知 operation 记录固定值 `unknown`，不回显请求值。耗时使用非负 int 毫秒，超过上限饱和。日志记录与授权来源严格隔离。

组合根在短租约结算并确定入场结果后仅投影一次事件。成功为 permit 与空串，拒绝为 deny 与实际拒绝码。父取消（包括与截止同时命中）保留携带原令牌的 OperationCanceledException，投影 cancelled 与 `security.cancelled`，此码仅供事件登记，不对外抛出。仅父截止则保留 Core 异常，投影 cancelled 与 core.deadline_exceeded。身份服务或清理不可用、入场中切版，以及预算和身份仍有效时提供方自行抛取消异常，均在主错为 security.unavailable 时投影 unavailable 与同码。

示例规则为 `new AccessRule("document.read",false,true,true,Match.All,new[]{"read","owner"})`。路由 `/tenants/A/docs/r` 已在入口解码一次，组合根构造 `new AccessRequest("document.read","r","A",credential)`。credential 的可信映射为 u/A、到期 120。now=100、父截止 105，请求从匿名上下文进入。若 read=Permit、owner=Abstain，抛 security.forbidden，委托计数 2，业务处理器计数 0。固定示例耗时为 2ms，仅允许输出以下事件，字段顺序按 JSON 对象语义比较。

```json
{"code":"security.forbidden","elapsedMs":2,"operation":"document.read","outcome":"deny","traceId":"11111111111111111111111111111111"}
```

恢复端只有 SignalR 持久目录的连接关联或任务存储中已登记的委托关联可用于查询当前凭据，引用不得作为授权证明。仅允许上层协议列出的版本、关联、计数和时限等字段。日志或检查点里的 operation、主体别名和历史决定不构成授权输入。旧版本若持久化凭据或可直接恢复权限，拒绝读取，清除旧会话并请求重新认证，任务暂停等待有效的委托关联。

## SEC10 从方法声明到一次受控调用

声明项目只需 Core、Security 和编译期 Generators。应用根另加 Boot。声明受保护接口，手工目标实现 IDocuments。示例的 `DocumentQuery` 为具有只读 string Id 的 sealed record，`Document` 为响应类型。

```csharp
[AccessSurface]
public interface IDocuments {
    [RequireAccess("document.read", "read", "owner", TenantRequired=true,
        ResourceRequired=true, ResourceMember="Id")]
    Task<Document> Read(DocumentQuery input, KxContext context);
}
```

1. RequireAccess 新增可命名的 `string? ResourceMember { get; set; }`，缺省 null 保留既有显式选择表。非空要求 ResourceRequired=true。接口或 Hub 读取唯一 DTO 的顶层线字段，HTTP 控制器读取唯一路由参数线名，只接非空 string、int、long，数字转 invariant 十进制。RPC 原有 ResourceMember 必填场景不变，两处都指定必须相同。冲突报 KXRPC006，其他无法静态绑定的声明报 KXSECURITY001。AccessSurface 也可标在同编译的显式 HttpController、HubController 实例类，仅其入口方法纳入；仍按操作逐个声明 PublicAccess 或 RequireAccess，无类级许可继承。控制器在授权后解析，不实例化来取资源。
2. Boot 读取已导出的 AccessSurface 与选中入口的原始声明，Core/Composition 对直接调用的同编译 Security 单元登记 Requires，复用 `IDocumentsAccessRules.Export()` 和 Create，引用库核对公开签名，按上文双向比对。生成的入口在同一次调用借用宿主身份适配器与权限服务，发布器在装配可远程访问的端点前校验每个受保护入口都具有这两种能力。缺失拒绝启动，不默认使用固定主体。公开方法不要求身份提供者。没有传输的本地调用也须显式通过下述入口；`App.Documents(scope)` 或 `App.DocumentsSlot` 只用于受信分发器已完成入场后的目标解析。禁止将其导出给未受信调用者，直接构造对象及 this 不产生授权。
3. 为避免每个入口重复编写凭据清理代码，Security 提供 `public sealed class AccessEntry(IReadOnlyList<AccessRule> rules, IPermissionEvaluator evaluator, IClock clock, Func<bool> isCurrent)`，公开 `Task<KxContext> EnterAsync(string operation, string? resource, string? tenant, CredentialBinding? binding, KxContext parent)`。规则复制校验同 Gate，isCurrent 由发布器捕获清单引用，固定不可替换的切片可传 `static () => true`。方法接管本次短租约，构造 AccessRequest，以 binding 或无凭据 verifier 执行一次 SecurityGate，按上文在末次评估、释放后复核版本与到期，所有退出路径等待释放，主错优先。之后立即由分发器检查仍在同版再开 scope。已执行此入口的 HTTP、Hub、RPC 不再叠加 Security advice。同一服务的嵌套受保护操作重新入场。
4. Security 为声明方 AccessSurface 的上述单 DTO 方法随 Create、Export 一次生成 `internal static Task<KxContext> EnterReadAsync(AccessEntry entry, DocumentQuery input, string? tenant, CredentialBinding? binding, KxContext parent)`。方法名取 Enter + 源方法名 + Async，重名按 KXGEN003 处理。静态提取失败也要释放传入租约。只为已有规范输入且声明 ResourceMember 的接口提供此便捷入口，手写路径可直接调用 AccessEntry。该方法为库内快捷入口，独立库无需 Boot。Boot 只消费该单元，不能给它补成员。跨程序集调用本地快捷入口用声明方公开门面，传输直接取 Export 描述符。传输仍须在构造 DTO 前用本协议的资源读取器。调用者只传同一个不可变输入，禁止在两次调用间修改资源。

```csharp
var verified = await IDocumentsAccessRules.EnterReadAsync(
    entry, input, "A", binding, parent);
parent.ThrowIfStopped(host.Clock);
if (!isCurrent()) throw new KxException(
    new KxError("security.unavailable", "security.unavailable", true));
if (verified.DeadlineUnixMs is long d && host.Clock.UtcNowUnixMs >= d) {
    parent.ThrowIfStopped(host.Clock);
    throw new KxException(new KxError(
        "security.unauthenticated", "security.unauthenticated"));
}
await using var scope = host.OpenScope(verified);
return await App.Documents(scope).Read(input, verified);
```

这里 `entry` 仅由受信任的分发器用已核对的当前清单创建，例如 `new AccessEntry(IDocumentsAccessRules.Create(), permissions, host.Clock, isCurrent)`。应用根在 [Boot](boot.md) 的标准模板中声明 `[KxBind("docs", typeof(IDocuments), typeof(Documents), KxLife.Scoped)]` 与 `[KxExport("Documents", typeof(IDocuments))]`。手工、生成两路均由应用选择可信宿主，凭据和权限服务不从已授权的业务 scope 反取。测试替身仅用于隔离消费项目。

## SEC11 从入口获知拒绝结果

运维需要把身份无效、策略拒绝、依赖不可用分开计数，避免在每个控制器自行捕获异常。对照 [Spring Security 授权事件](https://docs.spring.io/spring-security/reference/servlet/authorization/events.html)和 [方法拦截器的事件投递](https://github.com/spring-projects/spring-security/blob/b21fb6d69a1392ed3b0d83ebd8e931bf2670faee/core/src/main/java/org/springframework/security/authorization/method/AuthorizationManagerBeforeMethodInterceptor.java#L258)，Kx 在凭据清理之后只给受信进程内观察者一份脱敏失败事件。此事件可被丢弃，不作审计凭证或新授权依据。

* 主包增加 `public enum RejectionKind { Unauthenticated, Forbidden, Unavailable }`、`public sealed record AccessRejection(string TraceId, string? Operation, RejectionKind Kind, string Code, long ElapsedMs)` 和 `public interface IRejectionSink { bool TryRecord(AccessRejection rejection); }`。AccessEntry 保留四参构造器，另加末参 `IRejectionSink sink` 的重载。应用在受信组合根用 `new AccessEntry(rules, permissions, clock, current, counter)` 接入。默认关闭，关闭时没有事件分配、观察计时或回调。显式传 null 拒绝构造。
* AccessEntry 进入后的最终错误分别为 security.unauthenticated、security.forbidden、security.unavailable 时投递一次，顺序对应三个枚举值。只读原匿名父上下文的 TraceId。Operation 取已登记清单中的规范名字，未命中为 null。ElapsedMs 从入场前读钟到清理、停止与版本判断结束，逆行、溢出或观察专用读钟失败记 0。任何情况下不得记录使用的凭据、租户、主体、资源、权限名、决定顺序、异常文本或用户提供的未知操作名。AccessRejection 在声明处标 `[SecuritySensitive]`，不属于线 DTO。
* 只在绑定已释放且终态已确定后通知，调用一次后按原错退出。短时、同步、无 I/O，sink 只允许进程内计数或有界入队。返回 false 或抛错均丢弃一次，无重试、无次级事件、无重入授权。不得把观察回调放在准入成功与新建 scope 之间。成功、真实取消、截止、语法拒绝、尚未进入 AccessEntry 的资源提取失败、入场后分发器的再次检查均无此事件。原始 Gate 和其他入口不隐式订阅，统计口径只包含受监测的 AccessEntry。

## SEC12 · 身份来源与执行入口独立替换

身份核验服务实现 IIdentityVerifier，权限来源实现 IPermissionEvaluator，宿主适配只做凭据引用与资源选择，应用根显式传入这两个端口。规则与拒绝决策只依赖 Core。Web 认证挑战、连接关闭、作业暂停、审计存储分别归调用者。切换宿主只替换适配器，不能跳过新请求或恢复时的授权。缺少受保护入口的任一必需端口在创建该入口前失败，禁止变成匿名或改用公共规则。

## 宿主适配与上游证据 · 2026-12-23

- 主包不解析 JWT。[Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/) 入口由宿主经受信配置和成熟验证组件核验签名、明确允许的方法、发行者、受众、类型、有效期与当前会话状态。只接受配置的密钥来源，验证失败拒绝，轮换期间须通过真实绑定测试。[RFC 8725](https://datatracker.ietf.org/doc/html/rfc8725#section-3) 与 [RFC 6750](https://datatracker.ietf.org/doc/html/rfc6750#section-3.1) 对应 SEC04。未具备验证能力时整个受保护入口禁止上线，不能改为信任转发字段。普通 .NET、当前 NetWasm 的宿主资格分别验收。
- Spring Security 7.2.1 [AuthorizationManagers](https://github.com/spring-projects/spring-security/blob/b21fb6d69a1392ed3b0d83ebd8e931bf2670faee/core/src/main/java/org/springframework/security/authorization/AuthorizationManagers.java) 支持组合与弃权。[组合测试](https://github.com/spring-projects/spring-security/blob/b21fb6d69a1392ed3b0d83ebd8e931bf2670faee/core/src/test/java/org/springframework/security/authorization/AuthorizationManagersTests.java) 中 `checkAllOfWhenEmptyThenGrantedDecision`、`checkAnyOfWhenEmptyThenDeniedDecision` 对应 SEC01、SEC02。Kx 明确拒绝空规则，All 中弃权即未满足。[消息测试](https://github.com/spring-projects/spring-security/blob/b21fb6d69a1392ed3b0d83ebd8e931bf2670faee/messaging/src/test/java/org/springframework/security/messaging/access/intercept/AuthorizationChannelInterceptorTests.java) 的 `preSendWhenDenyThenException` 对应 SEC05，按 [OWASP 消息级授权](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html#message-level-authorization) 复核长连接。研究时主线 [c09e55a](https://github.com/spring-projects/spring-security/commit/c09e55a6924e876aafd0c8802a9503da303f0fcb) 的 AuthorizationManagers 相比该标签仅文件头不同。测试映射均为待验收目标。

- [Spring Security 方法授权](https://docs.spring.io/spring-security/reference/servlet/authorization/method-security.html) 的业务入口参照 [AuthorizationManagerBeforeMethodInterceptor.attemptAuthorization](https://github.com/spring-projects/spring-security/blob/b21fb6d69a1392ed3b0d83ebd8e931bf2670faee/core/src/main/java/org/springframework/security/authorization/method/AuthorizationManagerBeforeMethodInterceptor.java#L248-L266) 与 [AuthorizationManagerBeforeMethodInterceptorTests.invokeWhenCustomAuthorizationDeniedExceptionThenThrows](https://github.com/spring-projects/spring-security/blob/b21fb6d69a1392ed3b0d83ebd8e931bf2670faee/core/src/test/java/org/springframework/security/authorization/method/AuthorizationManagerBeforeMethodInterceptorTests.java#L142-L149)。AccessEntry 在分发前检查，受保护操作须明确许可，拒绝或释放失败均不建业务作用域。SEC10 验收时，两项许可才进入目标，版本切换时释放一次且不开 scope。
