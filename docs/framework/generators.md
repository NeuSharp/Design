# Kx.Generators · 单一增量生成协议

产物为可选编译期 NuGet 包 `Kx.Generators`，只放 `analyzers/dotnet/cs/Kx.Generators.dll` 和包元数据。C# 消费者直接引用并设置 PrivateAssets=all。生成器本身不引用 Kx 运行时包、宿主 SDK 或 Analyzers。用户引用哪个运行库，生成代码只调用该库公开面。普通运行库不传递生成器，手写装配始终可用。SQLite 专用 `Kx.Sqlite.Generator` 保持 schema 和映射的唯一生成权。

## 输入、增量边界与输出

公开编译器入口为 `[Generator(LanguageNames.CSharp)] public sealed class KxGenerator : IIncrementalGenerator`，唯一方法 `public void Initialize(IncrementalGeneratorInitializationContext context)`。目标 netstandard2.0，使用 Microsoft.CodeAnalysis.CSharp 和 Microsoft.CodeAnalysis.Analyzers 5.12.0 编译，均为编译时私有依赖。禁带编译器 DLL。最低受测宿主为固定 SDK 的 csc，另在 5.13.0 驱动上复跑，二者输出按同一语言版本比较。

1. 每个特性由 `Features/<PascalModule>/` 中独立的 internal static 注册类提供 `void Register(IncrementalGeneratorInitializationContext context, KxOutputs outputs)`。KxGenerator 在 Initialize 用写死的调用序列连接各特性，禁反射查找。DI 独有标记由一次 RegisterPostInitializationOutput 添加，使用 AddEmbeddedAttributeDefinition 与标有 Microsoft.CodeAnalysis.EmbeddedAttribute 的 internal sealed 特性，不依赖外部类型。领域特性读取领域运行库提供的公开特性。没有命中声明的特性不注册运行时服务，不发领域源码或缺包诊断。
2. 以 ForAttributeWithMetadataName 选择用户直接声明的符号。校验特性所属程序集、metadata name、参数类型、可见性和版本。只读当前输入声明、显式引用类型的公开签名、显式 AdditionalFiles 与 AnalyzerConfig。禁止枚举任意程序集、文件夹、环境变量、网络和其他生成器的标准输出。跨程序集以已编译引用为准。对要求 JsonSerializerContext 的模块，用户预先声明 partial context 和所有 JsonSerializable 类型，或使用手写静态 codec。禁止先生成一组标记再等待另一轮生成器消费。不得从程序集原始文件反推运行时配置。
3. 在语义回调内将符号压缩为值模型。记录程序集简单名、类型完整 metadata name、嵌套与泛型实参、可空性、成员顺序、参数修饰符、常量、有效选项和实际引用签名。类型别名在此归一。构造时按有序内容逐项比较数组，不以 ImmutableArray 默认相等代替。离开语义阶段后不保留 ISymbol、Compilation、SemanticModel、SyntaxNode。位置和诊断走单独支路，诊断定位使用当前树，不在发射结果中存路径或行号。所有扫描、递归图和输出循环响应 Roslyn 提供的取消令牌。
4. 每个声明或显式聚合根单独构图。模块内需要全局唯一时才 Collect 最小键集，排序后检查重复，重新拆回单个声明和冲突布尔值，再以值比较截断无关变化。禁止把整个 Compilation 与每个生成结果 Combine。命名追踪点 `Kx.<Module>.Read`、`.Bind`、`.Emit`。不要求语义分析在任何编辑后都跳过，要求独立未变化结果不重发。
5. 输出 `Kx.<Module>.<Role>.<id>.g.cs`。Module 取目录名，Role 为领域定义的 PascalCase 角色。id 取下列四个字段按 LF 拼接后的 UTF-8 字节的 SHA-256 小写十六进制前 24 位：程序集简单名、模块、角色、所有者的完整 metadata name。顶层类用 namespace.Type，嵌套以 + 分隔，泛型保留 metadata arity。一个所有者每个角色只发一个文件，方法按完整签名归并。程序集级唯一汇总的所有者固定 `@assembly`。DI 标记在 PostInit 尚无程序集名，四段固定为 @postinit、Core、Markers、@assembly。Roslyn 帮助方法自行添加的 EmbeddedAttribute 基础定义沿用其内置 hint 名。重复 hint name 拒绝，绝不覆盖。源码使用全限定 global::、转义标识符和字符串、InvariantCulture、UTF-8 无 BOM、LF、末尾一个换行、auto-generated 标记和 nullable enable。禁绝对路径、时间、随机或未排序字典迭代。
6. 只有源码进入 AddSource。OpenAPI、TS、图报告和配套示例的磁盘写入由独立消费工具读取同一显式契约输入完成，编译器插件不能偷偷向项目目录写文件。未知输入 schema、缺失的必需运行时成员、输出名冲突、非法或重复 AdditionalFiles 逻辑 ID 分别报 KXGEN001/002/003/004。按声明阻止发射，互不相关的根仍可生成。用户错误不得以 CS8785 或空成功替代，编译被取消时不产生用户诊断。

### 从常量标记到跨特性的唯一输出

[固定驱动第 291–335 行](https://github.com/dotnet/roslyn/blob/1324e1d34a0490454837a22370e75bbaeecffb87/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs#L291-L335) 在建立常量树后才加入用户 compilation。标记的 hint 固定为 `Kx.Core.Markers.59c24d1ad668cb54d8634b4c.g.cs`，不可在 PostInit 获取 AssemblyName。普通发射从 CompilationProvider 只投影可比较的程序集简单名。四段间各一个 LF，末尾无 LF。程序集 Demo 下的 Shop.App 和 Shop.ILookup 分别得到 `Kx.Core.Composition.21ac700c61fc3c0f207ffbe7.g.cs` 和 `Kx.Aop.Proxy.82fa3b3292afbf00da633a81.g.cs`。

1. 每次 Initialize 只建一个内部 KxOutputs，负责注册增量节点，禁止存活到生成器实例或 static 字段。各特性通过 `Add(IncrementalValuesProvider<OutputClaim> claims)` 提交声明，通过 `OnBound(Action<IncrementalValueProvider<ConflictSet>> bind)` 登记自己的发射管线。全部 Register 完成后调用一次 `Seal()`，按模块固定顺序 Combine 各自 Collect 的最小声明键，冻结冲突集，再逐一挂接 bind。二次 Seal 或 Seal 后注册在驱动测试中直接失败。禁止在不同特性的 SourceProductionContext 回调之间传递可变字典。
2. OutputClaim 由生成单元 (Module,Owner)、Role、Hint 和预留的 C# 名称组成，多个输出按声明重复提交。名称比较使用命名空间和完整嵌套类型名、泛型元数、成员种类与 C# 重载签名。非方法与同名方法互斥，方法间忽略返回类型、可空性和参数名，ref/in/out 在重载键中归入同一组。partial 扩展只申报新增成员。用户已有符号在同一语义读取中解析，预留名冲突沿用领域专属码。Hint 按 OrdinalIgnoreCase 检查，C# 名称按 Ordinal 检查。ConflictSet 只含冲突单元及原因的有序去重值，位置由各自诊断支路补回。
3. 每个 bind 合入自己单元的冲突结果后再做值比较。冲突的单元整组不发射，同一个聚合表有一项失败即不发布该表。直接依赖无效生成单元的输出也要停发，保留独立根。只把冲突状态传给发射端，禁止从生成后的树补读声明。换行、移动或新增无关声明均不应更改现有业务源码。删除输入后 Roslyn 可重新对齐索引，按输出身份和字节判断变化，不把位置重排误判为领域产物变化。

## 特性登记与版本协定

下表每行固定目录、用户标记和输出角色。类型省略 Attribute 后缀，普通标记的完整名为 `Kx.<Module>.<标记>Attribute`。所有者默认是声明类型，程序集级以 @assembly 表示。同一轮每个候选只向发射阶段传递规范化后的值模型，不通过扫描生成文件互相驱动。编译器所有者维护 Register 入口和角色去重，领域所有者维护本行的实现与行为测试。

| Module | 声明选择器 | Role 和所有者 |
| --- | --- | --- |
| Core | Kx.Generated.KxComposition | Composition，根类。只处理该根的 KxBind、KxProvide、KxDecorate、KxExport、KxFrom |
| Aop | KxProxy | Proxy，接口 |
| Configuration | ConfigRoot | Binder，配置类型 |
| Validation | ValidateObject、ValidateCall | Validator，DTO。CallValidator，方法所属接口 |
| Security | AccessSurface | AccessRules，声明入口的类型 |
| Cache | CacheId | CacheId，键类型 |
| Serialization | KxJson | JsonCodec，partial DTO。详见 [Serialization](serialization.md) |
| Http | HttpEndpoint | Routes，@assembly |
| SignalR | HubEndpoint | HubMethods，@assembly |
| Rpc | 程序集上的 RpcGenerate | Contract、Codec 及选中的 HttpClient、HttpServer、SignalRClient、SignalRServer，所有者均取契约接口 |
| Messaging | MessageBinding、MessageOutput | MessageDispatch，@assembly |
| Integration | RouteGraph | RoutePlan，声明图的类型，RouteStage 只在所属根内查找 |
| Execution | JobStep、CompensationStep | JobTable，@assembly |
| AI | KxTool | ToolInvoker，静态声明类。ToolCatalog，@assembly |
| Harness | KxAgent | AgentTable，@assembly |

**格式版本与包版本分离。** 每个支持生成或专属分析规则的 Kx 运行时程序集（包括消费声明需要的 RPC 桥）以 BCL 的 `[assembly: AssemblyMetadata("Kx.Generation", "1")]` 表明生成协议。这个整数只描述标记和调用约定，不是程序集版本、NuGet 版本、消息 Version、持久化 Schema 或 JSON 类型版本。生成器不向消费者代码注入运行时版本探测。Roslyn 只核对当前特性实际触达的 Kx 引用，不检查无关包。开发版和发布版使用同一值。

1. 当声明命中后按程序集简单名与类型元数据名识别，再读取已引用程序集的 AssemblyMetadata。缺失、重复或不认识的值记 KXGEN001。版本 1 的较新包如果只增加非必需成员，旧生成器仍能工作。不能改动旧签名或静默赋予不同语义。破坏性修改先保留 v1 所需成员发布可读两版的工具，再按主版本推出 v2，最后经旧消费者回放后移除 v1。
2. 各特性对将发射的每个外部调用保留签名清单，比较方法所在类型、可访问性、静态性、元数、泛型约束、参数顺序与 ref-kind、返回类型和可空约定。只比较本次所需闭合签名。缺少基础签名或无法唯一解析报 KXGEN002。RPC 明确缺少指定桥和流能力优先报 KXRPC005，不再报 002。诊断附最短缺失签名，定位请求该特性的用户标记。
3. 不读取物理工程文件。v1 没有外部注册清单，所有用户声明均来自源和显式引用。保留扩展名 `.kxgen` 的 AdditionalFiles 在本版一律按不支持的输入报 KXGEN004，包含同名和内容为空的输入。忽略其他文件，包括 SQLite schema。不得让其他工具的同名配置无意改变代码。
4. 每个特性先预留输出的 hint 与具体 C# 名称，再写文件。与用户类型、用户已有成员或另一特性输出冲突时报告 KXGEN003 并抑制双方冲突输出。声明另有专属冲突诊断时只发专属码，例如 Aop 代理占名为 KXAOP006。对一个 partial DTO 的 JsonCodec 允许新增成员，禁止覆盖同名用户成员。传入无效声明不生成半成品绑定表，不吞异常，不留任意一个先到达的项。
5. 只在每个读取器边界捕获可预期的数据错误并转对应声明诊断。取消原样向 Roslyn 传播。内部异常直接使生成失败，保留编译器异常诊断供开发者复现。诊断不得携带输入数据值。用户构造器、策略、校验器、handler 和 codec 仅在运行时调用，内部异常按各模块的错误协议处理。

以上 15 个特性中 Core/Composition 由生成器独立交付，Core 无需安装生成器。其余 14 个特性的集成按各领域模块分别验收。SQLite、Reliability、Resilience 不在表内，分别属于独立生成器和静态误用规则。

## 同一 DTO 在多个模块使用

```csharp
[Kx.Serialization.KxJson("catalog.change", 1)]
[Kx.Validation.ValidateObject]
public sealed partial record class Change(
    [property: Kx.Validation.IntRange(1, long.MaxValue)] long Revision,
    [property: Kx.Validation.NotBlank] string Label);
```

- `Change.JsonCodec` 是公开静态 `IJsonCodec<Change>`，其 TypeId 和 Version 分别为 catalog.change、1。只由 Serialization 发射。Validator 归 Validation，RPC 生成的 IRpcJson 归接口拥有。三者可在一次编译内共享**原始声明中可见**的字段形状，但不读取或假设对方的生成结果。同个 partial 类型多个声明按符号合并，在直接标记所在声明发起一次处理。
- 同编译单元内的无环连接以显式用户代码完成。例如一个用户声明的 sealed ChangeCodec 实现 IMessageCodec&lt;Change&gt; 和 ICacheCodec&lt;Change&gt;，其公共 Encode 转发 `Change.JsonCodec.Encode(value)`，两个 Decode 重载分别接收 ReadOnlyMemory&lt;byte&gt; 和 byte[]，均转发给该静态 codec。TypeId 转发同名属性。MessageBinding 只检查声明可见的 ChangeCodec 类型和接口，方法体中的生成成员在最终编译中绑定。装配时校验声明的消息版本、缓存 Schema 与发布清单中已批准的 JSON 版本映射。更改 JSON 形状必须重新确认三者映射，禁止按整数相等隐式推导。
- 同一 DTO 通过 RPC 时，未标记类型直接由 Rpc 生成读写器。已标记的类型只发 IRpcJson 转接，组合根绑定 Change.JsonCodec。编码向外严格 UTF-8 解码为 string，输入用严格 UTF-8 转为字节交 Decode。保留 RPC 的消息大小、总嵌套和错误映射，不再生成第二套字段编码。AI 工具只允许该域的类型清单；含 long 的 Change 用作工具参数时即使 JSON 和 RPC 合法也必须报 KXAI003。不要让某个域的宽松策略扩散到其他域。
- 已单独编译的契约库可以通过公开的 Change.JsonCodec 供其他应用静态调用。它的 internal Validator 对其他程序集不可见，应用须调用契约库自行声明的公开验证门面，或传入手写 IValidator 实例。不能对引用程序集补 partial 成员，也不能偷用 InternalsVisibleTo。领域注册与 DTO 使用无需将 Kx.Serialization 放进 Core 或所有消费者依赖。

## DI 用户声明 · 只在编译期出现

以下标记位于 `Kx.Generated`。类型为 internal，特性构造器与列出的可命名属性为 public。各构造参数对应同名首字母大写只读属性，可命名属性为 get/set。每个特性对应同名加 Attribute 的 sealed class，Inherited=false，不扫描基类。Key、Profile 默认 null，只匹配同一个声明根。

| 作用对象 | 构造参数 | 可选具名属性 |
| --- | --- | --- |
| 顶层 internal static partial class | `KxComposition(string profile = "default")` | 无。一个程序集可有多个独立根，每个根只标一次 |
| 根，可重复 | `KxBind(string id, Type service, Type implementation, KxLife life)` | `string? Key`、`string? Profile` |
| 根内 static 普通方法，一次 | `KxProvide(string id, KxLife life)` | 同上。方法返回值即 service，参数是完整依赖清单 |
| 根，可重复 | `KxDecorate(Type service, Type decorator, int order)` | 同上。decorator 第一构造参数为被包装的同一 service，不参与普通解析 |
| 根，可重复 | `KxExport(string name, Type service)` | `string? Key`。生成 `internal static T Name(KxScope scope)` 和 `internal static KxSlot<T> NameSlot { get; }`，T 为请求的 service 类型 |
| 构造或工厂参数，一次 | `KxFrom(string key)` | 无 |

`KxLife` 为 internal enum，Singleton=0、Scoped=1、Transient=2，生成时按枚举**名称**对应 Kx.Core.KxLifetime。id、键和 profile 采用 ASCII `[A-Za-z][A-Za-z0-9_.-]{0,127}`，Ordinal 区分大小写。name 是无关键字冲突的 ASCII C# 标识符，导出名与追加 Slot 后缀的名称都不得和当前根已有成员或其他导出冲突。示例的 IClock、KxScope 均来自 Core。

```csharp
[KxComposition("edge")]
[KxBind("clock", typeof(IClock), typeof(SystemClock), KxLife.Singleton)]
[KxBind("reader", typeof(IReader), typeof(Reader), KxLife.Scoped, Key = "main")]
[KxDecorate(typeof(IReader), typeof(MeteredReader), 10, Key = "main")]
[KxExport("Read", typeof(IReader), Key = "main")]
internal static partial class App {
    [KxProvide("audit", KxLife.Transient, Profile = "edge")]
    internal static IAudit CreateAudit(IClock clock) => new Audit(clock);
}
```

若 Reader 构造参数为 IAudit 和 IClock，MeteredReader 的首参为 IReader，则生成 `App.Read(scope)` 直接解析包装后的 Reader。`App.ReadSlot` 返回完全相同的最外层槽，不创建另一份 Reader。RPC 服务端在尚未取得请求时只借用此槽，待授权、验证成功后再从其本人创建的 scope 中解析。部署时可用静态 switch 在多个预先编译根或导出之间选择，禁用反射寻找未知 provider。应用配置中的动态开关不能偷偷重写 Singleton 的依赖图。

### 从静态工厂交付同一个代理槽

以下例子中的 CatalogHandler 是 ICatalog 的具体实现，TraceRead 是普通策略类。ICatalog 和策略由用户声明，ICatalogProxy 的构造形状由 [Aop](aop.md) 确定。根所在程序集同时生成代理和装配。

```csharp
[KxComposition]
[KxBind("clock", typeof(IClock), typeof(SystemClock), KxLife.Singleton)]
[KxBind("handler", typeof(CatalogHandler), typeof(CatalogHandler), KxLife.Scoped)]
[KxBind("trace", typeof(TraceRead), typeof(TraceRead), KxLife.Scoped)]
[KxExport("Catalog", typeof(ICatalog))]
internal static partial class ServiceGraph {
    [KxProvide("proxy", KxLife.Scoped)]
    internal static ICatalog Build(CatalogHandler target, IClock clock, TraceRead trace)
        => new ICatalogProxy(target, clock, trace);
}
```

DI 只消费 Build 的**签名**，不能借助方法体解析尚未生成的代理类型。最终用户编译必须能找到其构造器。生成 `ServiceGraph.CatalogSlot` 和 `ServiceGraph.Catalog(scope)`。手写入口直接调用后者，RPC 服务器接收前者。若 Build 的参数改成 ICatalog 而非 CatalogHandler，生成器将看到 proxy→proxy 闭环，报 KXDI003。改成未声明的生成类型作工厂参数则报 KXDI005，不能等待下次构建碰巧成功。

## 解析、诊断、代码体积

1. 按声明根剔除 Profile 不匹配项，剩下的 id 唯一。注册所有 service、实现、工厂和装饰器须为已闭合可访问引用类型。实现具体、可赋值、恰有一个可访问实例构造器。工厂无泛型、无 Task/ValueTask、无 ref/out/params 或服务定位器参数。接口工厂通过显式参数构建代理，方法体不参与图推断。允许用户明确列出 `IRepo<Order>` 与 `IRepo<Item>` 两个不同闭合节点，不自动关闭未绑定泛型。
2. 按精确类型和 Key 解析。null Key 只取无键注册。标量必须唯一；可空引用且声明默认值为 null 的参数在缺失时传 null，存在时正常建边，多候选仍失败。`IReadOnlyList<T>` 取同 Key 的全部注册，按 id 的 Ordinal 升序，零项用空数组。列表是保留形状，不另行注册。KxContext 为唯一内建依赖，依赖当前 resolver.Context，不可注册、装饰或从根导出。
3. 逐个注册应用同 Key 装饰器，order 小的在外，反序建立包装节点。每层继承被包装者生命周期，首参指向上一个内层节点。其他参数正常建边，禁止装饰器通过其他参数或集合再次获得自己。服务先成功创建，包装对象再登记，释放顺序相反。集合、可选实际命中、工厂显式参数和装饰器均加入完整图。
4. 对全部有效注册做三色 DFS，按 id 和参数顺序稳定遍历，回边输出完整环路。随后按依赖优先拓扑序缓存每节点第一条到 Scoped/Context 的路径。任何 Singleton 能到达这种节点即失败，即使绕经瞬态或列表。工厂黑箱内部错误由 [Core](core.md) 保底。检查复杂度 O(V+E) 加稳定排序和错误路径输出，禁止枚举所有路径。
5. 只从导出方法反向可达的节点发射 private static readonly KxSlot<T>，每个注册与包装层唯一，用 static 工厂和 `resolver.Get(...)` 直连，无运行时 Type 查找、反射构造或全局容器。依赖优先初始化，工厂函数内才访问其他槽。未用根不应根化未用实现。槽放在生成的嵌套 private static class `__KxSlots`，与用户 partial 静态字段初始化顺序隔离。占名报 KXDI006。按依赖优先序编号 S0、S1…，同级以原 id 和装饰层从内向外排序。允许在导出方法内访问嵌套槽，禁止在用户静态初始化器中触发业务解析。手装、生成和组合装配对同一 Core 用例给出相同结果。

| 错误 | 位置和触发条件 |
| --- | --- |
| KXDI001 | 缺少必需绑定或装饰器找不到目标，定位请求参数或声明 |
| KXDI002 | 标量或导出歧义，附候选 id |
| KXDI003 | 回边所指参数，附完整闭环 |
| KXDI004 | Singleton 捕获 Scoped 或 KxContext，定位首条违规依赖，附全链 |
| KXDI005 | 无唯一构造、不可见、不可赋值、未闭合泛型或非法工厂 |
| KXDI006 | 根、导出名、Key、Profile、id、枚举或装饰器顺序非法或重复 |

按声明格式、解析、循环、寿命依次检查，根遇到错误停止下一阶段，根内同阶段错误按源文件逻辑名、源位置和诊断号排序。定位在用户源码，AdditionalFiles 错误定位在对应输入。结构错误只由 Generator 报告，行为误用归 [Analyzers](analyzers.md)。

## 研究记录 · 2026-12-23

- [Roslyn Cookbook](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/docs/features/incremental-generators.cookbook.md) 的值模型、直接特性筛选与 EmbeddedAttribute 决定输入策略。按 NuGet 的 [5.12.0 nuspec](https://api.nuget.org/v3-flatcontainer/microsoft.codeanalysis.csharp/5.12.0/microsoft.codeanalysis.csharp.nuspec) 和最新稳定 [5.13.0 nuspec](https://api.nuget.org/v3-flatcontainer/microsoft.codeanalysis.csharp/5.13.0/microsoft.codeanalysis.csharp.nuspec)，分别核读 [5.12](https://github.com/dotnet/roslyn/blob/1324e1d34a0490454837a22370e75bbaeecffb87/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs)、[5.13](https://github.com/dotnet/roslyn/blob/efce03834f5f09f0113627c85de5a2fab93c0950/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs) 和 [main](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs) 的 GeneratorDriver.cs，三份字节一致。实测固定 SDK 11.0.101 的 csc 报 5.12.0-1.26569.104，故宿主加载单独验证，不假定最新库可直接部署。
- [生成器测试](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Semantic/SourceGeneration/GeneratorDriverTests.cs) 中 IncrementalGenerator_Runs_Only_For_Changed_Inputs、Cancellation_During_Execution_Doesnt_Report_As_Generator_Error → G05/G06。[预编译测试](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Semantic/SourceGeneration/GeneratorDriverTests_PreCompilation.cs) 证明专用预编译阶段具有不同可见性且不能读取 Compilation/SyntaxProvider。Kx 禁止依赖跨生成器顺序，避免把该特例推及普通输出。
- [Spring Beans AOT 注册测试](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-beans/src/test/java/org/springframework/beans/factory/aot/BeanRegistrationsAotProcessorTests.java) 覆盖注册和别名；Kx 用显式 Key 和导出。Pure.DI [2.5.11](https://github.com/DevTeam/Pure.DI/blob/e40789200739a3714c9867f0b80eeead4b9b41f0/src/Pure.DI.Core/Core/LifetimesValidatorVisitor.cs) 与 [master](https://github.com/DevTeam/Pure.DI/blob/c97a46673b2db8168d4757627b24ce33e65c53bb/src/Pure.DI.Core/Core/LifetimesValidatorVisitor.cs) 的访问器差异仅为一处参数大小写。[CycleCodeGrowthTests](https://github.com/DevTeam/Pure.DI/blob/c97a46673b2db8168d4757627b24ce33e65c53bb/tests/Pure.DI.IntegrationTests/CycleCodeGrowthTests.cs) 的线性增长断言转为 G04。Kx 不接受延迟工厂环。
