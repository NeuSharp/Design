# Kx.Generators · 单一增量生成协议

产物为可选编译期 NuGet 包 `Kx.Generators`，只放 `analyzers/dotnet/cs/Kx.Generators.dll` 和包元数据。C# 消费者直接引用并设置 PrivateAssets=all。生成器本身不引用 Kx 运行时包、宿主 SDK 或 Analyzers。用户引用哪个运行库，生成代码只调用该库公开面。普通运行库不传递生成器，手写装配始终可用。SQLite 专用 `Kx.Sqlite.Generator` 保持 schema 和映射的唯一生成权。

## 输入、增量边界与输出

公开编译器入口为 `[Generator(LanguageNames.CSharp)] public sealed class KxGenerator : IIncrementalGenerator`，唯一方法 `public void Initialize(IncrementalGeneratorInitializationContext context)`。目标 netstandard2.0，使用 Microsoft.CodeAnalysis.CSharp 和 Microsoft.CodeAnalysis.Analyzers 5.12.0 编译，均为编译时私有依赖。禁带编译器 DLL。最低受测宿主为固定 SDK 的 csc，另在 5.13.0 驱动上复跑，二者输出按同一语言版本比较。

1. 每个特性由 `Features/<PascalModule>/` 中独立的 internal static 注册类提供 `void Register(IncrementalGeneratorInitializationContext context, KxOutputs outputs)`。KxGenerator 在 Initialize 用写死的调用序列连接各特性，禁反射查找。DI 独有标记由一次 RegisterPostInitializationOutput 添加，使用 AddEmbeddedAttributeDefinition 与标有 Microsoft.CodeAnalysis.EmbeddedAttribute 的 internal sealed 特性，不依赖外部类型。领域特性读取领域运行库提供的公开特性。没有命中声明的特性不注册运行时服务，不发领域源码或缺包诊断。
2. 以 ForAttributeWithMetadataName 选择用户直接声明的符号。校验特性所属程序集、metadata name、参数类型、可见性和版本。只读当前输入声明、显式引用类型的公开签名、显式 AdditionalFiles 与 AnalyzerConfig。禁止枚举任意程序集、文件夹、环境变量、网络和其他生成器的标准输出。跨程序集以已编译引用为准。对要求 JsonSerializerContext 的模块，用户预先声明 partial context 和所有 JsonSerializable 类型，或使用手写静态 codec。禁止先生成一组标记再等待另一轮生成器消费。不得从程序集原始文件反推运行时配置。
3. 在语义回调内将符号压缩为值模型。记录程序集简单名、类型完整 metadata name、嵌套与泛型实参、可空性、成员顺序、参数修饰符、常量、有效选项和实际引用签名。类型别名在此归一。构造时按有序内容逐项比较数组，不以 ImmutableArray 默认相等代替。离开语义阶段后不保留 ISymbol、Compilation、SemanticModel、SyntaxNode。位置和诊断走单独支路，诊断定位使用当前树，不在发射结果中存路径或行号。所有扫描、递归图和输出循环响应 Roslyn 提供的取消令牌。
4. 每个声明或显式聚合根单独构图。模块内需要全局唯一时才 Collect 最小键集，排序后检查重复，重新拆回单个声明和冲突布尔值，再以值比较截断无关变化。禁止把整个 Compilation 与每个生成结果 Combine。命名追踪点 `Kx.<Module>.Read`、`.Bind`、`.Emit`。不要求语义分析在任何编辑后都跳过，要求独立未变化结果不重发。
5. 输出 `Kx.<Module>.<Role>.<id>.g.cs`。Module 取目录名，Role 为领域定义的 PascalCase 角色。id 取下列四个字段按 LF 拼接后的 UTF-8 字节的 SHA-256 小写十六进制前 24 位：程序集简单名、模块、角色、所有者的完整 metadata name。顶层类用 namespace.Type，嵌套以 + 分隔，泛型保留 metadata arity。一个所有者每个角色只发一个文件，方法按完整签名归并。程序集级唯一汇总的所有者固定 `@assembly`。DI 标记在 PostInit 尚无程序集名，四段固定为 @postinit、Core、Markers、@assembly。Roslyn 帮助方法自行添加的 EmbeddedAttribute 基础定义沿用其内置 hint 名。重复 hint name 拒绝，绝不覆盖。源码使用全限定 global::、转义标识符和字符串、InvariantCulture、UTF-8 无 BOM、LF、末尾一个换行、auto-generated 标记和 nullable enable。禁绝对路径、时间、随机或未排序字典迭代。
6. 只有源码进入 AddSource。OpenAPI、TS、配套示例的磁盘写入由独立消费工具读取同一显式契约输入完成。Boot 报告由工具解析本次 SDK 导出的生成源码注释，编译器插件不能偷偷向项目目录写文件。未知输入 schema、缺失的必需运行时成员、输出名冲突、非法或重复 AdditionalFiles 逻辑 ID 分别报 KXGEN001/002/003/004。按声明阻止发射，互不相关的根仍可生成。用户错误不得以 CS8785 或空成功替代，编译被取消时不产生用户诊断。

### 从常量标记到跨特性的唯一输出

[固定驱动第 291–335 行](https://github.com/dotnet/roslyn/blob/1324e1d34a0490454837a22370e75bbaeecffb87/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs#L291-L335) 在建立常量树后才加入用户 compilation。标记的 hint 固定为 `Kx.Core.Markers.59c24d1ad668cb54d8634b4c.g.cs`，不可在 PostInit 获取 AssemblyName。普通发射从 CompilationProvider 只投影可比较的程序集简单名。四段间各一个 LF，末尾无 LF。程序集 Demo 下的 Shop.App 和 Shop.ILookup 分别得到 `Kx.Core.Composition.21ac700c61fc3c0f207ffbe7.g.cs` 和 `Kx.Aop.Proxy.82fa3b3292afbf00da633a81.g.cs`。

1. 每次 Initialize 只建一个内部 KxOutputs。保留 `Add(IncrementalValuesProvider<OutputClaim> claims)`，新增 `AddUnits(IncrementalValuesProvider<UnitState> units)`，发射注册为 `OnBound(Action<IncrementalValueProvider<BindingSet>> bind)`。全部 Register 后只调用一次 `Seal()`，按模块固定顺序 Combine 各自 Collect 的键集，建立 BindingSet，再挂接各 bind。二次 Seal 或 Seal 后注册在驱动测试中直接失败。不得把对象保留到生成器实例、static 字段或让 SourceProductionContext 回调共享可变字典。
2. `UnitKey(Module,Owner)` 在当前消费编译内唯一。模块先按所有者合并 partial 和角色，每单元提交恰一份 `UnitState(UnitKey Key, bool LocalValid, ImmutableArray<UnitKey> Requires)`，即使失败、无可声明名称也要提交。Requires 按 Module、Owner 的 Ordinal 排序去重，只列本轮将直接调用的生成单元。如同编译中 Rpc 适配器依赖被标记 DTO 的 (Serialization,完整类型名)，AI 聚合表依赖各 ToolInvoker。已编译引用改核对公开签名。用户工厂体、不同插件的预期输出一律不建边。多个角色不能提交互相掩盖的有效位。
3. 每个有效单元按角色提交 OutputClaim，含 UnitKey、Role、Hint 和预留的 C# 名称。名称键使用命名空间、完整嵌套类型名、泛型元数、成员种类与 C# 重载签名。非方法与同名方法互斥，方法间忽略返回类型、可空性和参数名，ref/in/out 在重载键中归入同一组。partial 扩展只申报新增成员。用户符号占名在本地检查，沿用领域专属码。Hint 用 OrdinalIgnoreCase，C# 名称用 Ordinal。提交状态和声明均按内容比较，不含位置。
4. Seal 先收齐本地无效键，再对本地有效声明同时求全部名称冲突，双方都失效。若 Requires 指向未提交的键，直接请求者报一次 KXGEN002，定位请求标记并列出缺失单元。已提交但失败的上游只由原单元报错。对这三类种子沿反向边入队，每键最多出队一次，直到没有新增失效项。聚合表整组停发。独立单元继续。闭包只传递无效性，不按到达次序执行生产回调。
5. BindingSet 是按键排序的不可变结果，含每键 CanEmit 和仅本键应报的原因。每个 bind 先投影本键再比较，诊断支路用当前树补回位置，发射支路只取内容和 CanEmit。false 撤销该键全部旧输出，恢复为 true 后重新发射。禁止从生成树补读声明。删除输入后按输出身份和字节判断变化，位置重排单列。

## 特性登记与版本协定

下表每行固定目录、用户标记和输出角色。类型省略 Attribute 后缀，普通标记的完整名为 `Kx.<Module>.<标记>Attribute`。所有者默认是声明类型，程序集级以 @assembly 表示。同一轮每个候选只向发射阶段传递规范化后的值模型，不通过扫描生成文件互相驱动。编译器所有者维护 Register 入口和角色去重，领域所有者维护本行的实现与行为测试。

| Module | 声明选择器 | Role 和所有者 |
| --- | --- | --- |
| Core | Kx.Generated.KxComposition | Composition，根类。只处理该根的 KxBind、KxProvide、KxDecorate、KxExport、KxFrom |
| Aop | KxProxy | Proxy，接口。KxUse 和 UseService 选中的策略只生成到该代理。读取 Kx.Cache.Cacheable、Kx.Cache.CacheEvict、Kx.Resilience.Resilient 及验证标记，不另立根 |
| Boot | KxApplication，根内 UseStarter、UseService 和 Kx.Configuration.UseSettings，按显式引用读取 KxStarter、StarterDefault，Kx.Cache.UseMemoryCache 只影响有缓存请求的根 | Application，Kx.Generated.App，须同标 KxComposition |
| Repositories | Repository，方法上的 RepositoryQuery 仅随接口读取 | Implementation，仓库接口。完整选择器 Kx.Repositories.RepositoryAttribute、Kx.Repositories.RepositoryQueryAttribute |
| Configuration | ConfigRoot | Binder，配置类型 |
| Validation | ValidateObject、ValidateCall | Validator，DTO。CallValidator，方法所属接口 |
| Security | AccessSurface | AccessRules，声明入口的类型 |
| Cache | CacheId | CacheId，键类型 |
| Serialization | KxJson | JsonCodec，partial DTO。详见 [Serialization](serialization.md) |
| Http | HttpEndpoint、HttpController | Routes，@assembly |
| SignalR | HubEndpoint、HubController | HubMethods，@assembly |
| Rpc | 程序集上的 RpcGenerate | Contract、Codec 及选中的 HttpClient、HttpServer、SignalRClient、SignalRServer，所有者均取契约接口 |
| Messaging | MessageBinding、MessageOutput、MessageContract、MessageListener、EventListener、Kx.Reliability.InboxListener、Kx.Reliability.AfterCommit、Kx.Reliability.AfterCommitTo、Kx.Reliability.Sqlite.SqliteInboxListener | MessageDispatch，@assembly |
| Integration | RouteGraph、IntegrationFlow | RoutePlan，声明图的类型，RouteStage 只在所属根内查找。IntegrationFlow 唯一例外是读取直接标记类 Build 的表达式体 IOperation 静态调用链，禁止执行或追入其他方法 |
| Execution | JobStep、CompensationStep、Job、Step、Kx.Scheduler.Scheduled、Kx.Batch.Execution.Chunk，程序集标记 Kx.Scheduler.Execution.DurableSchedules 只修改已有 Scheduled | JobTable，@assembly |
| AI | KxTool | ToolInvoker，静态声明类。ToolCatalog，@assembly |
| Harness | KxAgent | AgentTable，@assembly |

### G09 共享字段模型

`src/Kx.Generators/Pipeline/DtoShape.cs` 由生成器模块维护。按本页 Change DTO 的字段约定，将用户声明或已编译引用投影为含类型身份与有序字段的不可变值，每字段保留成员身份、字段名、类型、可空性、顺序和原始特性常量。位置另走诊断支路。Rpc、Http、SignalR、Serialization 分别调用这个公共读取器，独立校验各自协议，不跨领域目录调用，也不等待另一域发射。已声明 KxJson 的字节定义归 Serialization。共享读取器不生成 codec、不决定传输、不引用任何 Kx 运行库。

驱动 M2 固定 internal `static DtoShape DtoShapeReader.Read(INamedTypeSymbol type, CancellationToken cancellation)`，独立阶段可手写等签名桩。返回 `DtoShape(string TypeKey, ImmutableArray<DtoField> Fields)`，成员为 `DtoField(string MemberKey,string WireName,string TypeKey,NullableAnnotation Nullability,int Ordinal,ImmutableArray<DtoAttribute> Attributes)`。TypeKey 用 Boot 的程序集简单名/完整元数据名与递归闭合参数，数组追加秩后缀，保留各层可空性。MemberKey 取类型键、点和属性元数据名。记录主构造参数顺序（从 0 起），其余公开实例属性按元数据名 Ordinal 续排，线名取显式 JsonPropertyName 或属性名。额外非法成员仍由各域在语义阶段直接检查，禁按 Fields 静默忽略。`DtoAttribute(string Target,string TypeKey,ImmutableArray<string> Arguments)` 的 Target 区分 parameter、property。各参数用带类型键的常量文本，位置参数在前，具名参数按名字排序，字符串按 JSON 转义、整数用不变十进制、数组递归保序。属性按 Target、TypeKey、参数序列 Ordinal 规范化。每个领域再投影自己的相关常量和排序，序列化的线序不可由形参序号推断。G09 的 catalog.change 与 J01 的示例在不同消费者。

当一个有 AccessSurface 的公开入口和多份 DTO 消费声明同时引入同一 CredentialRef 时，按 F08 只在首次引入该禁止成员处报 KXSECURITY004。驱动在诊断支路按同一成员符号身份（位置记录的参数与对应属性合并到 MemberKey）汇总该入口实际命中的禁传违规，抑制同一违规引发的普通字段类型级联，保留各受影响单元 LocalValid=false 和其他独立错误。无命中的 Security 声明时按各领域自己的类型规则处理；不要求安装 Analyzers。

### G16 一个驱动，按用户声明选择输出

应用直接引用一个 `Kx.Generators` 即获得上述 17 个特性的编译能力。保留单个 DLL 是为了让跨域名称、依赖失效与组合根只仲裁一次。程序集包含各特性编译逻辑，不能据此声称没有装入这些逻辑。按需指应用挑选运行库、输入和输出，禁止运行时传递或额外插件发现。每个领域维护自己目录内的声明读取、签名核对、值模型、输出和最小夹具。跨目录只通过驱动的不可变输入和输出约定交换数据。构建驱动本身不还原领域包，登记和空输入的成本也要测。

1. 使用者在消费项目直接指定 `<PackageReference Include="Kx.Generators" PrivateAssets="all" />`。由中央版本表锁定版本。空工程只允许协议要求的 PostInit 标记和 Roslyn 的嵌入定义，不得为未命中的模块解析可选签名、登记输出或报缺包。对 `PriceBook` 只声明普通 KxComposition、一个 KxBind 和一个 KxExport 时，只增加一份 Core/Composition。间接引用程序集、额外 SDK 内置生成器和目录中碰巧存在的配置不能开启其他功能。
2. 运行库以声明的实际符号及其程序集识别。Roslyn 的元数据引用不能证明 NuGet 引用是直接的。包安装面由 SDK 消费测试核对，语义选择只看显式标记与所需的完整签名。不要预先对整张表做版本检查。普通 HTTP、Hub、RPC 调用没有流依赖。只有声明响应流的 HTTP 需要 Http.Sse 和 Streaming，Hub 需要 Streaming，缺失按 KXGEN002。RPC 为声明了 Stream 的目标绑定分别追加 Rpc.Http.Sse 或 Rpc.SignalR.Streaming，缺桥按 KXRPC005 撤销本接口的整个 UnitKey，包括同一接口的其他角色。其他独立接口照常生成。
3. [Scheduler](scheduler.md) 拥有 `Kx.Scheduler.ScheduledAttribute` 和 `Kx.Scheduler.Execution.DurableSchedulesAttribute` 的可选输入。[Batch](batch.md) 拥有 `Kx.Batch.Execution.ChunkAttribute` 的可选输入。对应目录为 `Features/Execution/Scheduler/`、`Features/Execution/Batch/`，由领域各自维护并返回本域规范值和已有 KXEXECUTION 诊断，不独自 Register 或提交 OutputClaim。Execution 持有唯一 JobTable、按需合并声明并处理跨输入冲突。本地 Scheduled 单独出现只发 CreateLocal，签名和实现不触碰 Kx.Execution。持久标记只改变当前程序集已声明的 Scheduled，不凭桥的存在启用。Chunk 仅随所在 Job 进入持久定义。无关领域不必为本地时钟或分页安装执行引擎。
4. CA11 的内存实现只在应用显式给出 `[assembly: Kx.Cache.UseMemoryCache]` 且缺少相应显式绑定时参与。命名空间 Kx.Cache，UseMemoryCacheAttribute 及内存实现的程序集是 Kx.Cache.Memory。仅引用该实现不会自动选它。无标记且无所需的 ICache 绑定时按 KXDI001 处理，已有用户绑定则优先。该选择进入组合输入，不增加新的生成角色。
5. 编译器包在 `analyzers/dotnet/cs/` 只放自己的 DLL。按 [NuGet 私有资产规则](https://learn.microsoft.com/en-us/nuget/consume-packages/package-references-in-project-files#controlling-dependency-assets) 同时查直接编译和打包后的下游消费。不得用目标工程的 bin 目录为空代替对包依赖和实际 Analyzer 项的检查。独立 SQLite 插件即使同时安装也只读取其自有输入。

### 领域注册接口

领域在同一插件的 `Features/<PascalModule>/` 提供 internal static 类，实现 `void Register(IncrementalGeneratorInitializationContext context, KxOutputs outputs)`。命名追踪点为 `Kx.<Module>.Read`、`.Bind`、`.Emit`。驱动提供以下 internal 接口，不向应用导出。领域只注册管线，由驱动最后 Seal。

- `outputs.AddUnits(IncrementalValuesProvider<UnitState> units)` 接收每个所有者唯一的 `UnitState(UnitKey Key, bool LocalValid, ImmutableArray<UnitKey> Requires)`。`UnitKey(string Module,string Owner)` 使用模块名和完整元数据名或 @assembly。无效单元也须提交。Requires 仅列直接调用的当前编译内生成单元，按键 Ordinal 排序去重，不读生成树，不能追踪用户方法体。
- `outputs.Add(IncrementalValuesProvider<OutputClaim> claims)` 接收本地有效单元的各角色声明，内部构造签名 `OutputClaim(UnitKey Key,string Role,string Hint,ImmutableArray<OutputName> Names)`，`OutputName(string Container,string Name,string Kind,string Signature)`。Container 用命名空间或完整包含类型元数据名，Name 为未转义元数据名，Kind 为 type、method 或 member，Signature 在 method 时是按上文重载等价规范化的泛型元数和参数类型键序列，其他为空。Names 去重前先检查本地冲突。`outputs.OnBound(Action<IncrementalValueProvider<BindingSet>> bind)` 登记消费管线。先按本键投影 `BindingSet.CanEmit(UnitKey key)` 和 `BindingSet.Reasons(UnitKey key)`（有序的本地冲突或缺失键），再比较内容。仅 CanEmit 为 true 的单元调用 AddSource。局部错误由读取方报告。已登记但失败的依赖不另报，未登记必需提供者按 G12 由直接请求者报 KXGEN002。签名核对、位置更新与发射分支分开。

### v1 诊断清单

以下是与 Analyzers 独立比对的生成器保留 ID。每项由 KX、所列前缀和从 001 到上限的连续三位十进制后缀拼成。驱动维护这份清单，领域新增先更新清单和金标，再登记实现。部分集成时仍保留完整号段，实际发出的描述符只对已登记项查全。

`GEN 004, DI 006, BOOT 006, REPOSITORIES 008, AOP 007, CONFIGURATION 003, VALIDATION 005, SECURITY 004, CACHE 002, SERIALIZATION 005, HTTP 006, SIGNALR 004, RPC 007, MESSAGING 002, INTEGRATION 003, EXECUTION 003, AI 003, HARNESS 002`。另保留独立 SQLite 前缀 SG 001–009，不并入上述驱动。

### 运行库版本

**格式版本与包版本分离。** 每个支持生成或专属分析规则的 Kx 运行时程序集（包括消费声明需要的 RPC 桥）以 BCL 的 `[assembly: AssemblyMetadata("Kx.Generation", "1")]` 表明生成协议。这个整数只描述标记和调用约定，不是程序集版本、NuGet 版本、消息 Version、持久化 Schema 或 JSON 类型版本。生成器不向消费者代码注入运行时版本探测。Roslyn 只核对当前特性实际触达的 Kx 引用，不检查无关包。开发版和发布版使用同一值。

1. 当声明命中后按程序集简单名与类型元数据名识别，再读取已引用程序集的 AssemblyMetadata。缺失、重复或不认识的值记 KXGEN001。版本 1 的较新包如果只增加非必需成员，旧生成器仍能工作。不能改动旧签名或静默赋予不同语义。破坏性修改先保留 v1 所需成员发布可读两版的工具，再按主版本推出 v2，最后经旧消费者回放后移除 v1。
2. 各特性对将发射的每个外部调用保留签名清单，比较方法所在类型、可访问性、静态性、元数、泛型约束、参数顺序与 ref-kind、返回类型和可空约定。只比较本次所需闭合签名。缺少基础签名或无法唯一解析报 KXGEN002。RPC 明确缺少指定桥和流能力优先报 KXRPC005，不再报 002。诊断附最短缺失签名，定位请求该特性的用户标记。
3. 不读取物理工程文件。v1 没有外部注册清单，所有用户声明均来自源和显式引用。保留扩展名 `.kxgen` 的 AdditionalFiles 在本版一律按不支持的输入报 KXGEN004，包含同名和内容为空的输入。忽略其他文件，包括 SQLite schema。不得让其他工具的同名配置无意改变代码。
4. 每个特性先预留输出的 hint 与具体 C# 名称，再写文件。与用户类型、用户已有成员或另一特性输出冲突时报告 KXGEN003 并抑制双方冲突输出。声明另有专属冲突诊断时只发专属码，例如 Aop 代理占名为 KXAOP006。对一个 partial DTO 的 JsonCodec 允许新增成员，禁止覆盖同名用户成员。传入无效声明不生成半成品绑定表，不吞异常，不留任意一个先到达的项。
5. 只在每个读取器边界捕获可预期的数据错误并转对应声明诊断。取消原样向 Roslyn 传播。内部异常直接使生成失败，保留编译器异常诊断供开发者复现。诊断不得携带输入数据值。用户构造器、策略、校验器、handler 和 codec 仅在运行时调用，内部异常按各模块的错误协议处理。

以上 17 个特性中 Core/Composition 由生成器独立交付，Core 无需安装生成器。其余 16 个特性的集成按各领域模块分别验收。SQLite 的 schema 仍由专用插件生成。Reliability 的消息标记归 Messaging，Resilience 的策略标记由 Aop 随接口读取。两者的调用误用仍归 Analyzers。

## 应用作者的构建路径

G14 首先用独立消费者的 Core 签名夹具，直接引用 `<PackageReference Include="Kx.Generators" PrivateAssets="all" />`，版本由中央文件固定。将下文 App 放在用户源文件，执行 `dotnet build -p:EmitCompilerGeneratedFiles=true`，查看 obj 的 Composition 及诊断。应用调用者只需 `App.Read(scope)`。加入 [Boot](boot.md) 时把应用根放到 Kx.Generated，增加 KxApplication 和 Starter，原 KxExport 不改。普通根的槽、方法和构造顺序不变。引用 [Repositories](repositories.md) 时先建 Schema 项目，在仓库声明程序集的 KxProvide 方法体中调用 IOrdersImpl，签名只用用户声明及已编译类型。

驱动提供一次性的内部管线连接，供新特性与 Core 交换值，不向消费者提供新插件 SPI。

1. 在 KxOutputs 增加 `void AddCompositionInputs(IncrementalValuesProvider<CompositionInput> inputs)` 和 `void OnCompositions(Action<IncrementalValuesProvider<CompositionPlan>> bind)`。Seal 先按根合并输入，一次构建 CompositionPlan，再接上已有 AddUnits、Add、OnBound 的注册，最后封存键集合。只有在 Initialize 期间、Seal 之前可调用两项新接口。OnCompositions 的委托在 Seal 内部合并计划后、封存键集合前执行一次，允许此时登记 AddUnits、Add 和 OnBound。不能在生成回调追加输入。未启用 Boot 时 Core 独立完成合并。
2. CompositionInput 含程序集、根元数据名、profile、显式绑定、默认候选、装饰器、导出、内部请求、所需单元键和局部合法位。每个绑定保留来源、服务和键、寿命、构造参数与已规范化的构造方式。组合根扫描只认源中 KxComposition。Boot 按同一根读取导入，复用原始声明计算策略形状，Kx.Configuration.UseSettings 与代理上的验证、缓存、弹性信息也只读显式标记。共享投影函数，不建立首轮生成类型的 ISymbol。合成目标和策略由已知构造形状表示。
3. CompositionPlan 在原有 DI 检查后输出选中项、退让记录、每个导出指向的注册 id、每个消费者按形参位置及集合展开顺序排列的依赖 id（保留重复）、稳定槽编号、可达声明、错误归属及额外 Requires。Core/Composition 独占槽和导出，Boot/Application 独占启动方法和注释。两个 UnitKey 同 owner、模块不同。Boot 依赖 Core，原始 Boot 输入无效时合并计划本地失败，双方无输出。Core 直接生成代理构造、验证器调用或配置读取时 Requires 增加对应 Aop、Validation、Configuration 等提供者。按 [VAL09](validation.md) 将需要请求 scope 的操作及 DTO 键投影给各传输单元，以定出 Create 或服务器构造器重载。仅投影签名不产生反向 Requires。只有绑定调用方建立依赖，用户方法体内 new IOrdersImpl 不建立虚假 Requires。声明错误只由原模块报告，最终用户方法体另由 C# 编译器检查。生成器不通过文件相互驱动。
4. 选中 Boot 后，将 BT08 的测试属性、领域入口槽请求、应保留的 hook、CFG11 预检和 VAL09 的 (Operation,业务参数序号,DTO) 接线作为该根值输入。先建完整计划，再按切片投影启动与发射集合。Boot/Application 只读计划写两类注释，普通 Core 根不产生报告。Core/Composition 独占 App 内 InspectSettings_NAsync、验证委托和传输建表工厂。需调用本轮 Routes、HubMethods、RPC 服务或 AccessRules 时，只由该根 Requires 对应 (Http,@assembly)、(SignalR,@assembly)、(Rpc,接口元数据名)、(Security,入口元数据名)。已编译契约按公开 Export 等签名核对。传输只接受显式参数，不依赖 App，角色数仍为 17 个特性表所列。不得用反向依赖或新插件绕过缺失声明。
4. 引用库中同名 Starter 仅凭直接 typeof 的已绑定符号读取。构造无效项时不得切换候选求可编译。已发布引用缺公开工厂时用 KXGEN002 处理生成调用，用户自己引用 internal 类型仍由 C# 诊断。单元失效不得保留上次报告。

2026-12-23 在 SDK 11.0.101 的 Roslyn 5.12.0.0 上，两个自建增量生成器分别发 Early（PostInit）、Later（普通输出）及记录语义读取结果。交换注册顺序，两次读取均为 Early=true、Later=false，用户方法体 new Later() 最终编译错误数均为 0。此探针只验证驱动可见性。[BeanRegistrationsAotProcessor.processAheadOfTime](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-beans/src/main/java/org/springframework/beans/factory/aot/BeanRegistrationsAotProcessor.java#L30) 与 [注册与别名测试](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-beans/src/test/java/org/springframework/beans/factory/aot/BeanRegistrationsAotProcessorTests.java#L34-L58) 说明注册和别名可共享一次构图。G14 用同一导出对应同一槽验证。

## 同一 DTO 在多个模块使用

```csharp
[Kx.Serialization.KxJson("catalog.change", 1)]
[Kx.Validation.ValidateObject]
public sealed partial record class Change(
    [property: Kx.Validation.IntRange(1, long.MaxValue)] long Revision,
    [property: Kx.Validation.NotBlank] string Label);
```

- `Change.JsonCodec` 是公开静态 `IJsonCodec<Change>`，其 TypeId 和 Version 分别为 catalog.change、1。只由 Serialization 发射。Validator 归 Validation，RPC 生成的 IRpcJson 归接口拥有。三者可在一次编译内共享**原始声明中可见**的字段形状，但不读取或假设对方的生成结果。同个 partial 类型多个声明按符号合并，在直接标记所在声明发起一次处理。
- 同编译单元内的无环连接以显式用户代码完成。例如一个用户声明的 sealed ChangeCodec 实现 IMessageCodec&lt;Change&gt; 和 ICacheCodec&lt;Change&gt;，其公共 Encode 转发 `Change.JsonCodec.Encode(value)`，两个 Decode 重载分别接收 ReadOnlyMemory&lt;byte&gt; 和 byte[]，均转发给该静态 codec。消息 Decode 在适配边界把坏正文的 CodecException 转为无原文的 FormatException，交由消息层隔离。TypeId 转发同名属性。MessageBinding 只检查声明可见的 ChangeCodec 类型和接口，方法体中的生成成员在最终编译中绑定。装配时校验声明的消息版本、缓存 Schema 与发布清单中已批准的 JSON 版本映射。更改 JSON 形状必须重新确认三者映射，禁止按整数相等隐式推导。
- 同一 DTO 通过 RPC 时，未标记类型直接由 Rpc 生成读写器。已标记的类型只发 IRpcJson 转接，组合根绑定 Change.JsonCodec。编码向外严格 UTF-8 解码为 string，输入用严格 UTF-8 转为字节交 Decode。保留 RPC 的消息大小、总嵌套和错误映射，不再生成第二套字段编码。AI 工具只允许该域的类型清单；含 long 的 Change 用作工具参数时即使 JSON 和 RPC 合法也必须报 KXAI003。不要让某个域的宽松策略扩散到其他域。
- 已单独编译的契约库可以通过公开的 Change.JsonCodec 供其他应用静态调用。它的 internal Validator 对其他程序集不可见，应用须调用契约库自行声明的公开验证门面，或传入手写 IValidator 实例。不能对引用程序集补 partial 成员，也不能偷用 InternalsVisibleTo。领域注册与 DTO 使用无需将 Kx.Serialization 放进 Core 或所有消费者依赖。

## Core v1 编译夹具

独立输入为 [Core 公开签名](core.md) 及可观察的缓存、释放约定。只编译为测试引用 `Kx.Core`，命名空间同名，带唯一 `[assembly: System.Reflection.AssemblyMetadata("Kx.Generation","1")]`。以该契约建夹具，另用下列调用清单核对元数据，不从被测发射器导出期望。公开引用默认非空。

- 槽构造依赖 `KxLifetime`（Singleton=0、Scoped=1、Transient=2）、`delegate T KxFactory<T>(KxResolver resolver) where T : class`、`sealed class KxSlot<T> where T : class` 的 `KxSlot(string id, KxLifetime lifetime, KxFactory<T> factory)`。每层使用原绑定 id，靠槽引用区分层级。工厂入参为 `readonly ref struct KxResolver`，按需调用 `KxContext Context { get; }` 及 `T Get<T>(KxSlot<T> slot) where T : class`。导出体为 `scope.Get(NameSlot)`，Get 同签名，NameSlot 仅返回静态槽。
- 夹具消费者用 `new KxContext(string traceId, CancellationToken cancellation = default, long? deadlineUnixMs = null)`、`new KxRoot()`、`KxScope OpenScope(KxContext context)`、`KxScope.Context`、`IClock.UtcNowUnixMs`（只读 long）和 root、scope 的 `ValueTask DisposeAsync()`。两者都实现 IAsyncDisposable。工厂执行时按槽引用计数，Singleton 跨同根 scope 复用，Scoped 仅本次 scope 复用，Transient 每次新建。先关闭 scope 再关闭 root，各自成功构造的可释放对象按登记逆序各释放一次。消费者专用成员不能加入未使用这些调用的生成根的必需签名。

## DI 用户声明 · 只在编译期出现

以下标记位于 `Kx.Generated`。类型为 internal，特性构造器与列出的可命名属性为 public。各构造参数对应同名首字母大写只读属性，可命名属性为 get/set。每个特性对应同名加 Attribute 的 sealed class，Inherited=false，不扫描基类。Key、Profile 默认 null，只匹配同一个声明根。

| 作用对象 | 构造参数 | 可选具名属性 |
| --- | --- | --- |
| 顶层 internal static partial class | `KxComposition(string profile = "default")` | 无。一个程序集可有多个独立根，每个根只标一次 |
| 根，可重复 | `KxBind(string id, Type service, Type implementation, KxLife life)` | `string? Key`、`string? Profile`、`bool Primary` |
| 根内 static 普通方法，一次 | `KxProvide(string id, KxLife life)` | 同上。方法返回值即 service，参数是完整依赖清单 |
| 根，可重复 | `KxDecorate(Type service, Type decorator, int order)` | 字段 Key、Profile 同上，不能指定 Primary。decorator 第一构造参数为被包装的同一 service，不参与普通解析 |
| 根，可重复 | `KxExport(string name, Type service)` | `string? Key`。生成 `internal static T Name(KxScope scope)` 和 `internal static KxSlot<T> NameSlot { get; }`，T 为请求的 service 类型 |
| 构造或工厂参数，一次 | `KxFrom(string key)` | 无 |

`KxLife` 为 internal enum，Singleton=0、Scoped=1、Transient=2，生成时按枚举**名称**对应 Kx.Core.KxLifetime。id、键和 profile 采用 ASCII `[A-Za-z][A-Za-z0-9_.-]{0,127}`，Ordinal 区分大小写。name 是无关键字冲突的 ASCII C# 标识符。在声明格式阶段用 Ordinal 预留根标识符值（去除 @）、`__KxSlots` 和已有成员名，再逐个检查每个导出名和追加 Slot 后缀的派生名，二者同时入表。与包含类型、辅助类型、既有成员或另一个导出重名时仅报 KXDI006，定位后一个冲突的 KxExport。根自身占辅助名定位根，已有成员占辅助名定位成员。示例的 IClock、KxScope 均来自 Core。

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

### G15 追加一个实现，同时保留原调用方

产品要求。原应用依赖单一 IRate，第二个承运商加入后，原报价仍选现用承运商，比较页可同时获得所有实现。对齐 Spring [@Primary](https://docs.spring.io/spring-framework/reference/core/beans/annotation-config/autowired-primary.html) 的单值选择。固定对照 [DefaultListableBeanFactory](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-beans/src/main/java/org/springframework/beans/factory/support/DefaultListableBeanFactory.java#L2090-L2113) 和 [DefaultListableBeanFactoryTests](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-beans/src/test/java/org/springframework/beans/factory/DefaultListableBeanFactoryTests.java#L1835-L1845)。只接受显式标记，不按参数名、声明顺序、优先级或父容器关系猜测。

```csharp
[KxComposition]
[KxBind("air", typeof(IRate), typeof(AirRate), KxLife.Scoped)]
[KxBind("road", typeof(IRate), typeof(RoadRate), KxLife.Scoped, Primary = true)]
[KxBind("compare", typeof(Comparison), typeof(Comparison), KxLife.Scoped)]
[KxExport("Rate", typeof(IRate))]
[KxExport("Compare", typeof(Comparison))]
internal static partial class Delivery { }
```

1. KxBind 和 KxProvide 的 Primary 默认 false。把值纳入规范模型、相等性和增量输入。仅在本根过滤 Profile、执行 Starter 退让及显式声明冲突检查之后，按精确服务类型和 Key 分组。自动提供项和 Starter 无此标记。Primary 不使两个有效的默认项或两个 UseService 合法。
2. 一组至多一个首选。若有多个，在按 id 排序的第二个首选的 Primary 名参上仅报一次 KXDI002，列出该组所有首选 id，该组不再报告派生的标量歧义。即使只有集合消费者也拒绝矛盾声明。无歧义时，单候选直接取用，多候选只有一项为首选时取它，否则每个请求单值的位置各报 KXDI002。此规则适用于构造参数、工厂参数、装饰器的普通参数、导出以及 Boot 的单一时钟，不跨 Key 兜底。缺项和可空规则不变。
3. Comparison 的公开构造参数为 `IRate preferred, IReadOnlyList<IRate> all`。列表仍为 air、road，标量为 road。同一作用域内 Exports 和列表引用各自的同一最外层装饰槽，首选不会复制注册。列表仍执行全部生命周期与可达性检查。保留首选且只删 Compare 导出时，compare 仍参与检查，但它和 air 都不发槽。此时撤回首选，Rate 导出与 preferred 形参各报一条 KXDI002。若连 compare 注册一并删去，则仅 Rate 报一条。Delivery 只产生 Composition。把相同绑定与导出放到标有 KxApplication 的 App 才有 Boot v1 报告，exports 和 dependencies 必须记录实际选择，不能把仍在列表中的 air 当作退让项。

## 解析、诊断、代码体积

1. 按声明根剔除 Profile 不匹配项，剩下的 id 唯一。注册所有 service、实现、工厂和装饰器须为已闭合可访问引用类型。实现具体、可赋值、恰有一个可访问实例构造器。工厂无泛型、无 Task/ValueTask、无 ref/out/params 或服务定位器参数。接口工厂通过显式参数构建代理，方法体不参与图推断。允许用户明确列出 `IRepo<Order>` 与 `IRepo<Item>` 两个不同闭合节点，不自动关闭未绑定泛型。
2. 按精确类型和 Key 解析。null Key 只取无键注册。标量按 G15 选择唯一项。可空引用且声明默认值为 null 的参数在缺失时传 null，存在时正常建边，仍有歧义时失败。`IReadOnlyList<T>` 取同 Key 的全部注册，按 id 的 Ordinal 升序，零项用空数组。列表是保留的依赖参数形状，不能直接注册、装饰或导出。即使指定 Key 或成员数为零，直接导出列表也在声明格式阶段定位 KxExport 报 KXDI006。需要集合出口时注册并导出显式的 ReaderGroup，由其构造参数接收列表，不合成集合槽。构造器、装饰器和 KxProvide 的按值 Kx.Core.KxContext 形参是唯一内建依赖。先按符号识别，工厂体直接传 `resolver.Context`，即本次 scope.Context 的同一引用。不得按服务键查找、生成槽或回落到可选默认值。KxFrom 修饰该参数、注册、装饰或导出 KxContext 均报 KXDI006。寿命分析保留指向 Context 的终点，报告中不生成虚构的绑定 id。
3. 逐个注册应用同 Key 装饰器，order 小的在外，反序建立包装节点。每层继承被包装者生命周期，首参指向上一个内层节点。其他参数正常建边，禁止装饰器通过其他参数或集合再次获得自己。服务先成功创建，包装对象再登记，释放顺序相反。集合、可选实际命中、工厂显式参数和装饰器均加入完整图。
4. 对全部有效注册做三色 DFS，按 id 和参数顺序稳定遍历，回边输出完整环路。随后按依赖优先拓扑序缓存每节点第一条到 Scoped/Context 的路径。任何 Singleton 能到达这种节点即失败，即使绕经瞬态或列表。工厂黑箱内部错误由 [Core](core.md) 保底。检查复杂度 O(V+E) 加稳定排序和错误路径输出，禁止枚举所有路径。
5. 只从导出方法及显式 Boot 内部入口反向可达的节点发射 internal static readonly KxSlot<T>，每个注册与包装层唯一，用 static 工厂和 `resolver.Get(...)` 直连，无运行时 Type 查找、反射构造或全局容器。依赖优先初始化，工厂函数内才访问其他槽。未用根不应根化未用实现。槽放在生成的嵌套 private static class `__KxSlots`，与用户 partial 静态字段初始化顺序隔离。嵌套容器为 private，字段为 internal，确保外层根可访问字段且其他类不可直接命名容器。占名报 KXDI006。按依赖优先序编号 S0、S1…，同级以原 id 和装饰层从内向外排序。允许在导出方法内访问嵌套槽，禁止在用户静态初始化器中触发业务解析。手装、生成和组合装配对同一 Core 用例给出相同结果。

| 错误 | 位置和触发条件 |
| --- | --- |
| KXDI001 | 缺少必需绑定或装饰器找不到目标，定位请求参数或声明 |
| KXDI002 | 标量或导出歧义、同组首选声明重复，附按 Ordinal 排序的候选 id |
| KXDI003 | 回边所指参数，附完整闭环 |
| KXDI004 | Singleton 捕获 Scoped 或 KxContext，定位首条违规依赖，附全链 |
| KXDI005 | 无唯一构造、不可见、不可赋值、未闭合泛型或非法工厂 |
| KXDI006 | 根、导出名、列表出口、Key、Profile、id、枚举或装饰器顺序非法或重复 |

参数定位优先用当前用户源树内声明。引用程序集构造参数无源时，按当前根的绑定实例回到引入实现的 KxBind 第三个实参或 KxDecorate 的装饰类型实参，定位 typeof 内的完整类型语法。来自外部 Starter 时回到本地 UseStarter 的类型，UseService 同理取目标类型。附完整构造签名及从 0 开始的参数序号，位置不得为 Location.None 或元数据位置。不同入口分别定位，移动或删除标记时按当前语法重取。

按声明格式、解析、循环、寿命依次检查，根遇到错误停止下一阶段，根内同阶段错误按源文件逻辑名、源位置和诊断号排序。定位在用户源码，AdditionalFiles 错误定位在对应输入。结构错误只由 Generator 报告，行为误用归 [Analyzers](analyzers.md)。

## 研究记录 · 2026-12-23

- [Roslyn Cookbook](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/docs/features/incremental-generators.cookbook.md) 的值模型、直接特性筛选与 EmbeddedAttribute 决定输入策略。按 NuGet 的 [5.12.0 nuspec](https://api.nuget.org/v3-flatcontainer/microsoft.codeanalysis.csharp/5.12.0/microsoft.codeanalysis.csharp.nuspec) 和最新稳定 [5.13.0 nuspec](https://api.nuget.org/v3-flatcontainer/microsoft.codeanalysis.csharp/5.13.0/microsoft.codeanalysis.csharp.nuspec)，分别核读 [5.12](https://github.com/dotnet/roslyn/blob/1324e1d34a0490454837a22370e75bbaeecffb87/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs)、[5.13](https://github.com/dotnet/roslyn/blob/efce03834f5f09f0113627c85de5a2fab93c0950/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs) 和 [main](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/Core/Portable/SourceGeneration/GeneratorDriver.cs) 的 GeneratorDriver.cs，三份字节一致。实测固定 SDK 11.0.101 的 csc 报 5.12.0-1.26569.104，故宿主加载单独验证，不假定最新库可直接部署。
- [生成器测试](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Semantic/SourceGeneration/GeneratorDriverTests.cs) 中 IncrementalGenerator_Runs_Only_For_Changed_Inputs、Cancellation_During_Execution_Doesnt_Report_As_Generator_Error → G05/G06。[预编译测试](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Semantic/SourceGeneration/GeneratorDriverTests_PreCompilation.cs) 证明专用预编译阶段具有不同可见性且不能读取 Compilation/SyntaxProvider。Kx 禁止依赖跨生成器顺序，避免把该特例推及普通输出。
- [Spring Beans AOT 注册测试](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-beans/src/test/java/org/springframework/beans/factory/aot/BeanRegistrationsAotProcessorTests.java) 覆盖注册和别名；Kx 用显式 Key 和导出。Pure.DI [2.5.11](https://github.com/DevTeam/Pure.DI/blob/e40789200739a3714c9867f0b80eeead4b9b41f0/src/Pure.DI.Core/Core/LifetimesValidatorVisitor.cs) 与 [master](https://github.com/DevTeam/Pure.DI/blob/c97a46673b2db8168d4757627b24ce33e65c53bb/src/Pure.DI.Core/Core/LifetimesValidatorVisitor.cs) 的访问器差异仅为一处参数大小写。[CycleCodeGrowthTests](https://github.com/DevTeam/Pure.DI/blob/c97a46673b2db8168d4757627b24ce33e65c53bb/tests/Pure.DI.IntegrationTests/CycleCodeGrowthTests.cs) 的线性增长断言转为 G04。Kx 不接受延迟工厂环。
