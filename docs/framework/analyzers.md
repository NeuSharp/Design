# Kx.Analyzers · 静态误用诊断

可选 NuGet 编译器包 `Kx.Analyzers`，仅含 `analyzers/dotnet/cs/Kx.Analyzers.dll` 和包元数据。消费者直接引用 PrivateAssets=all，编译目标 netstandard2.0，Microsoft.CodeAnalysis.CSharp 与 Microsoft.CodeAnalysis.Analyzers 固定 5.12.0 且不传递。无 Core、Generators、宿主或应用项目引用。无代码修复器、IDE 工作区依赖或运行时检查器。插件未安装也不能绕过运行时身份核验、缓存所有权、事务和生命周期检查。

## 驱动契约与规则归属

C# 入口为 `[DiagnosticAnalyzer(LanguageNames.CSharp)] public sealed class KxAnalyzer : DiagnosticAnalyzer`，实现 `public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics { get; }` 与 `public override void Initialize(AnalysisContext context)`。每条规则只有一个报告者。

| 归属 | 检查范围 |
| --- | --- |
| [Generators](generators.md) | DI 图、生成的接口代理、路由、字段、Schema 和声明结构。KXDI、KXAOP、KXGEN 及各领域声明码。即使未安装 Analyzers，结构错误也必须阻止生成 |
| Analyzers 基础规则 | 用户代码中的错误存储、直接绕过、任务或 continuation 逃逸，使用 KXANA 编号 |
| Analyzers 领域特性 | 在领域同名目录下注册 `IOperation` 检查，如 Data、Reliability 的异步事务写者和逃逸、Resilience 的嵌套重试。保留各领域自有错误码，注册表跨插件查重。未加载领域符号时不触发该规则 |
| 运行时与测试 | 跨方法别名、实际副作用、策略真假、租户权限、真实宿主或 trim 行为。静态无诊断不能证明安全 |

## 应用安装、定位和修复

N13 在业务 csproj 的 ItemGroup 直接加 `<PackageReference Include="Kx.Analyzers" PrivateAssets="all" />`，用中央版本表固定版本。默认的 `dotnet build` 即应执行。需要将绕过警告作为合并门槛时在 PropertyGroup 加 `<WarningsAsErrors>$(WarningsAsErrors);KXANA002;KXANA003</WarningsAsErrors>`。应用与契约项目分别申请，测试消费方不能依赖插件传递。仅安装本包不会生成 App 或代理。

```csharp
static void Wrong(KxScope scope) { _ = scope.DisposeAsync(); }
static ValueTask CloseAsync(KxScope scope) => scope.DisposeAsync();
```

第一行定位 DisposeAsync，KXANA006，消息 `DisposeAsync. Await disposal.`。修复为第二行后由调用者 `await CloseAsync(scope)`，或由入口统一 await using。不得在关闭前把同一请求的工作留在后台。另将具体类型直调改成通过组合根注入的代理接口，修复 KXANA002；若是 this 调用则拆分依赖，修复 KXANA003。KXBOOT001–006、KXREPOSITORIES001–008 归生成器。宿主 StopAsync 和其他自定义同名成员不在 006 的签名表中。空诊断不代表资源已经释放。

SDK 11.0.101、Roslyn 5.12.0.0 本地语义探针在两个方法分别写 `_ = Get();` 和 `object _; _ = Get();`，ISimpleAssignmentOperation.Target.Kind 实测为 Discard 和 LocalReference，必须按绑定目标区分。[AnalyzerDriver](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/Core/Portable/DiagnosticAnalyzer/AnalyzerDriver.cs#L960) 与 [TestReportingNotConfigurableDiagnostic](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs#L1130) 固定不可配置 Error 的有效严重度。

## 分析边界

1. Initialize 调用 EnableConcurrentExecution 和 ConfigureGeneratedCodeAnalysis(GeneratedCodeAnalysisFlags.None)。使用 RegisterCompilationStartAction 获取元数据类型，再通过 SymbolEqualityComparer.Default 和 OriginalDefinition 比较符号。只匹配预定全名与对应程序集简单名。歧义或缺失只禁用有关规则，保留无关规则；类型本身未绑定或编译错误时不做猜测诊断。禁止扫描所有引用程序集。
2. 实例和 static 字段都不保存 Compilation、树、符号和用户状态。每次编译独立创建不可变规则表，方法内分析状态仅活到 OperationBlockEnd。遍历响应 CancellationToken。处理 partial 时按实际操作所属文件定位，生成文件上的片段不导致手写片段被屏蔽。签名来自源或引用元数据，检查对象必须是原始用户操作。即使生成代码调用了受检查的库，也不从 .g.cs 发出重复诊断。
3. 普通调用通过 IInvocationOperation，字段、属性和返回值用对应 OperationAction；解开普通引用、装箱和括号转换，拒绝通过字符串比较方法名猜测等价服务。直接来源检查含参数/当前表达式/显式类型的局部变量，除下表特别列明，不做跨方法、反射、容器元素、用户转换或 object 别名追踪。记录这些盲区，运行时负例必须另测。
4. 在一次访问同时匹配同一个 ID 时仅报一次，接口菱形按 Operation、SourceTree 和源 span 合并。同一调用同时触发 KXANA002 和 003 时只报 003。只有能给出准确用户位置时才能报告。诊断包含稳定 ID、`Kx.Usage` 类别、英文消息、成员或类型名与一条确定修改方向。禁止输出数据值、令牌、租户、原始源码或绝对路径。自动化比较按相对路径、UTF-16 起点、长度、ID、参数排序，不比较到达顺序。
5. Error 项始终启用并使用 WellKnownDiagnosticTags.NotConfigurable。Warning 默认启用，可针对确有意图的直接调用做最小范围抑制并保留测试。规则新增或严重度升级是编译契约变更，必须对现有公开示例和上版消费者重放。删除规则保留编号，不复用历史 ID。分析器内部异常、无法加载、无回调造成的空诊断不是成功证据。

### v1 符号表与独立输入

独立材料须含 [Core](core.md) 的公开签名、[Aop](aop.md) 的稳定签名及编译期声明、[Reliability](reliability.md) 的公开 API（含 Sqlite 叶包）、[Resilience](resilience.md) 的公开 API 及带 evidence 构造器、[Data](data.md) 的提交和事务声明、[Projection](projection.md) 的可选写入声明、[Repositories](repositories.md) 的 CRUD 和 Stage 声明、[Generators](generators.md) 的 v1 诊断清单。每个运行库用自有程序集简单名，唯一的 `[assembly: System.Reflection.AssemblyMetadata("Kx.Generation","1")]` 指定协议。缺失、重复、值非 1 时停用该程序集对应项。某个类型或成员缺失、歧义、签名不符只停用依赖它的分支，不能按短名兜底。插件不引用这些程序集。

下表首列同时是程序集简单名和类型命名空间。将其与第二列的类型用点连接即完整元数据名。泛型后缀是反引号和元数，如 ``Kx.Aop.KxNextAsync`1``。成员须为 public，未注明 static 即实例，参数按值、按所列顺序和类型，方法类型参数按位置匹配。BCL 类型按标准命名空间解析。接口方法含具体实现映射。只在对应分支用到跨库类型时要求其绑定成功。

| 程序集 | 类型及检查签名 | 启用项 |
| --- | --- | --- |
| Kx.Core | KxContext、KxScope、KxContextLease，逐类型绑定 | KXANA001 |
| Kx.Core | KxRoot、KxScope 各自的 `ValueTask DisposeAsync()` | KXANA006 各自调用 |
| Kx.Aop | `KxProxyAttribute(string operationPrefix)`、`KxUseAttribute(KxPhase phase, Type advice, int order = 0)` | KXANA002、003 |
| Kx.Aop | ``KxNext`1``、``KxNextAsync`1`` 的 `Invoke(CancellationToken additional = default, long? deadlineUnixMs = null)`，返回 R、Task<R> | 两者各自的 KXANA004，后者的 005 |
| Kx.Aop | KxPipeline 的 `static Task<R> InvokeAsync<T,R>(string operation,T input,IClock clock,IReadOnlyList<KxStep<IKxAsyncAdvice<T,R>>> steps,Func<T,KxContext,Task<R>> target,bool replaySafe,KxContext context)`。KxStep、IKxAsyncAdvice 元数分别为 1、2，IClock、KxContext 来自 Kx.Core | KXANA005 管道调用 |
| Kx.Data | IDataWork 的 `Task<DataCommit> CommitAsync(DataOperation operation,Action<IWriteSet> stage,ReadOnlyMemory<byte> response)`、`T Transaction<T>(Func<IDataSession,T> body)` 及首参追加 DataPropagation 的重载 | KXDATA001–003 按使用的入口 |
| Kx.Data.Projection | ProjectionStore 的实例方法 `ProjectionStamp Stage(Kx.Data.IWriteSet writes,ProjectionImage image)`，仅形参 0 取自 Kx.Data | N10 的同步投影写入。缺该成员时不影响其他分析分支 |
| Kx.Repositories | `ICrudRepository<T,K>` 的 StageInsert、StageUpdate、StageDelete，首参是 Kx.Data.IWriteSet，其余参数按仓库声明 | N10 合法写者用法。缺该包仍独立分析 IDataWork |
| Kx.Reliability | IAtomicStore 的 `Task<CommitResult> CommitAsync(Operation operation,Action<IAtomicWriter> stage,byte[] response,KxContext context)` | KXRELIABILITY001–003 基础入口 |
| Kx.Reliability.Sqlite | ISqliteAtomicStore 的 `Task<CommitResult> CommitSqliteAsync(Operation operation,Action<ISqliteAtomicWriter> stage,byte[] response,KxContext context)`。Operation、CommitResult 属主包，两个入口的 KxContext 属 Core | KXRELIABILITY001–003 叶入口 |
| Kx.Resilience | IResiliencePipeline 的 `Task<Attempt<T>> RunAsync<T>(CallSpec spec,Func<int,KxContext,Task<Attempt<T>>> invoke,KxContext context)`，Attempt 元数 1，KxContext 属 Core | 两条 KXRESILIENCE 共同入口 |
| Kx.Resilience | `ResiliencePipeline(Options options,IClock clock,IResilienceTimer timer,IJitter jitter)` 及追加 `IReplayEvidence evidence` 的重载。IClock 属 Core。Options 以公开 API 中 13 个 int 参数构造，首参 MaxAttempts 默认 3 | KXRESILIENCE001 按所用重载 |
| Kx.Resilience | `CallSpec(ReplaySafety Safety,string? StableKey)`、ReplaySafety.Never、`Attempt<T>.Observation` 的 Observation getter、Observation.Unknown | KXRESILIENCE002 |

### N15 按可用签名安装规则

M2 的驱动向同一程序集内 `Features/<PascalModule>/<PascalModule>Rules.cs` 提供固定接入点。DataRules、ReliabilityRules、ResilienceRules 均为 internal static 类，各自给出 `internal static ImmutableArray<DiagnosticDescriptor> Descriptors { get; }` 和 `internal static void Register(CompilationStartAnalysisContext context, ImmutableDictionary<string,ISymbol> symbols)`。KxAnalyzer 固定顺序合并基础表与当前已交付类的 Descriptors，按 ID Ordinal 校验唯一，不能以依赖缺失删减描述符。CompilationStart 内 KnownTypes 解析上表所需符号，将只属于本次编译、当前领域的不可变字典交给 Register。字典键统一为 `symbol.ContainingAssembly.Name + "/" + DocumentationCommentId.CreateDeclarationId(symbol.OriginalDefinition)`，值为所绑定类型或成员的原定义，无文档 ID 不入表。驱动提供 `internal static string KnownTypes.Key(ISymbol symbol)` 和 `internal static bool KnownTypes.TryGetMethod(ImmutableDictionary<string,ISymbol> symbols,string assembly,string declarationId,out IMethodSymbol? method)`，后者接收完整文档 ID。未成功绑定的项不入表，桥缺失不删除基础项。只有至少一个入口完整的领域才调用一次 Register，该类按已绑定分支登记 OperationAction 或 OperationBlockStartAction，不能持有跨编译状态。独立夹具使用相同接口，不额外导出插件或运行库。

PriceBook 不使用生成器，只给本项目安装分析器和 Core。对 `_ = scope.DisposeAsync()` 仍在 DisposeAsync 上报告 KXANA006。插件只携带规则，不提供任何领域实现。SupportedDiagnostics 是发布时已登记描述符的并集，不能因当前引用集改变。每次 CompilationStart 按上表独立绑定，只有满足当前分支条件才注册该分支的操作回调。共用回调只分派至已绑定规则。无 Kx 类型时允许有编译开始检查，不注册领域操作检查。未加载某个桥时禁止让同领域的基础规则一起失效。

[Projection](projection.md) 是 Data 分支可选的同步消费者。`Kx.Data.Projection.ProjectionStore` 必须是该程序集的 public sealed class，返回与第二形参分别为同一程序集的 `Kx.Data.Projection.ProjectionStamp`、`Kx.Data.Projection.ProjectionImage`，第一形参精确等于当前 Data 的 IWriteSet。两程序集分别核对协议。认定对象仅为该实例方法的形参序号 0，具名实参换序仍按参数绑定。旧命名空间、同名异包、静态扩展、错返回值或 ref 参数都不能进入这个集合。没有绑定成功不等于已证明逃逸，KXDATA002 仍只在已规定的逃逸位置报告。测试必须同时观察绑定集合与实际诊断。

分析器只作为 C# 编译资产直接安装。使用者打包后，下一层使用者要自行选择是否安装。局部移除一个领域包或分析器不能撤销协议在运行时的检查。发布方以同一份真实违规程序在启用和未启用插件时各编译一次，核对 SDK 载入、诊断和修复后输出。

## 首批规则

| 编号与级别 | 触发边界、位置和修正 |
| --- | --- |
| KXANA001 Error | static 字段或自动属性的直接声明类型为 KxContext、KxScope、KxContextLease，或给任一静态字段/属性直接赋上述类型（含到 object 的内建引用转换）。仅有可报告的用户字段或自动属性声明时，在其标识符报告并合并对应写入。其余写入报完整左侧。只允许显式参数或调用级所有权，readonly 也违规。KxRoot 和不可变 KxSlot<T> 不在该规则内 |
| KXANA002 Warning | 在已知具体实现上直接调用映射到 `[KxProxy]` 接口 `[KxUse]` 方法的成员。用 FindImplementationForInterfaceMember 匹配，包含直接 new 后调用。位置是调用成员名。改为注入由组合根提供的代理接口。接口变量不推断来源，直接强转 new 出来的已知实现见 N14 |
| KXANA003 Warning | 在同一实现内部通过隐式 this、显式 this、base 或 N14 规定的单次 this 强转调用上述受拦截成员。定位被调成员名。拆为另一个代理依赖或显式调用所需规则，禁止给出重新注入自身形成环的修复建议 |
| KXANA004 Error | KxNext<R>、KxNextAsync<R> 类型值直接存入字段、属性、作为返回值或被 lambda/局部函数捕获后逃逸。首三项定位值表达式；捕获仅判定返回或字段/属性赋值中的匿名函数，以及直接将捕获的局部函数转为返回或存储 delegate 的情况，位置为最早捕获的 next 引用。改为当前调用内直接调用并等待 |
| KXANA005 Error | 直接调用 KxNextAsync<R>、KxPipeline.InvokeAsync 后以表达式语句或 `_ =` 丢弃结果。定位调用成员或委托名。改为 await 或原样返回 Task。保存到局部变量后忘记等待由 aop.unjoined 运行时用例补足 |
| KXANA006 Error | KxScope、KxRoot 的 DisposeAsync 返回值被直接丢弃，边界同 005。改为 await using 或 await 清理。类型相同名称的其他类、委托或普通 IDisposable 不命中 |

代码中一个错误可能触发两个独立安全条件，只有同一条规则才合并。领域特性按同一分析规范分离声明和用法。缺少 Generator 时，与已引用 Aop 属性、Core 实际使用行为有关的规则仍独立执行。生成器与分析器同时加载时，签名错误仍只由生成器报告。

### 调用者写法与精确定位

- KXANA001 由字段和属性的 SymbolAction 检查直接类型，跳过自动属性的隐式后备字段。另用 IFieldInitializerOperation、IPropertyInitializerOperation 与 ISimpleAssignmentOperation 检查扩大到 object 等类型的直接赋值。初始化器定位声明名，普通赋值定位完整左侧。按目标符号、DeclaringSyntaxReferences 和当前树的生成代码判定预先计算声明能否报告，不能用“声明回调是否已经运行”去重。只有直接受限类型的用户字段或自动属性具备可报告声明，初始化与后续写入均合并到该声明。手写 setter、生成 partial 中的声明、引用程序集成员不具备本地声明位置，每次直接用户写入均报完整左侧。普通实例字段不在 001 范围。
- KXANA002 在普通具体接收者与 N14 单层强转两条路径均先排除该接口自己的生成代理。要求同一程序集、同命名空间、名为接口名加 Proxy 的 internal sealed 非泛型类，唯一直接接口精确等于当前 KxProxy 接口，且其类型上存在 BCL `System.CodeDom.Compiler.GeneratedCodeAttribute("Kx.Generators.Aop.Proxy","1")`，按实际符号及两个构造常量识别。仅凭文件名、后缀、其他工具标记或另一个接口的代理不能豁免。此约定用于减少误报，用户仿写标记不能作为安全证据。
- KXANA002/003 对具体接收者的 AllInterfaces 中标注代理的接口求实现，去除构造泛型差异后沿 OverriddenMethod 核对继承链，不凭名称合并隐藏方法。base 调用从当前实现类型开始匹配。this 调同一方法与 this.other 调另一实例分开，只有前者报 003。单次直接接口转换按 N14，普通接口变量不推断实参来源。多接口映射同一成员按源码位置只报一次。
- KXANA004 对匿名函数及局部函数按外层参数或局部变量的符号比对，先找真正的捕获，再定位返回或赋给成员的委托。返回委托调用后的正常结果不算逃逸。KXANA005/006 要求最外层为表达式语句或赋值目标为 IDiscardOperation，名为下划线的真实局部变量按保存处理。直接 `next()` 定位 next，显式 `next.Invoke()` 定位 Invoke。对 `await next()` 和 `return next()` 不报告。Task 是否已完成不改变此静态判断。
- 六条基础规则的英文标题依次为 `Static request state`、`Concrete proxy bypass`、`Self invocation`、`Escaped continuation`、`Discarded invocation`、`Discarded disposal`。消息模板统一为 `{0}. {1}`。参数 0 是最内层目标成员名或被捕获的变量名，不含实参。参数 1 依次固定为 `Pass request state explicitly.`、`Call through the proxy interface.`、`Move this call to a separate proxied service.`、`Keep next within the invocation.`、`Await or return the invocation.`、`Await disposal.`。作用域错误不能将租户值作为参数。

### N14 在已有应用中定位强制转换后的代理绕过

用户把 `this.Read(...)` 改成 `((IFind)this).Read(...)`，仍然绕过了代理。接入时应从一次构建定位到具体调用，提供拆分或注入代理的修复路径。沿用 KXANA002、003 的消息、级别和抑制策略，发版记录注明扩大了 Warning 范围。对齐 [AbstractAopProxyTests](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/test/java/org/springframework/aop/framework/AbstractAopProxyTests.java#L316-L324) 给出的原目标与代理调用差异，并以 [A16](aop.md) 的运行计数复验。

- 先用正常绑定的 IInvocationOperation，要求成员属于实际 KxProxy 接口且自身有 KxUse。实例经括号剥离后必须恰为一个显式 IConversionOperation，语法为强制类型转换，目标是该接口，转换为内建引用转换、非用户定义。只取直接 Operand。接收者为当前实例的 IInstanceReferenceOperation 时，对源类型按接口映射核验实现，报 KXANA003。为明确的 IObjectCreationOperation 且有已绑定具体实现时同样核验，排除上文的对应代理后报 KXANA002。位置只取成员名 Read。每个调用只归一个分支。
- `((IFind)(object)this)`、as、条件接收、dynamic、跨方法、多层转换和接口变量不进入这一新增分支。原有具体接收者规则仍适用。接口参数、正常注入的代理或生成的转发代码均不得被本分支误报。将查询移至独立的受代理服务再注入接口，禁止以中间变量掩盖仍直接调用自己的代码。运行负例必须能揭露别名绕过。
- 使用新项目或现有项目先在独立负例文件中验证已加载的分析器确实命中已知错误。用 build 的实际诊断和对应源码位置核对，移除负例再构建。未加载、禁用、协议不兼容或未回调造成的两次零诊断不具备接入资格。

### 领域规则的可判定输入

同样按版本 1、Error、不可配置登记。将方法组还原为已绑定的方法符号，参数按 IArgumentOperation.Parameter 匹配，允许具名实参重排。只检查当前用户方法及其直接可见的委托体。KXDATA001 对回调来源使用下文的直接传入规则。其他检查的局部别名仅接受当前操作块中唯一初始化、此后无赋值、ref/out 或地址逃逸的变量。间接传入的未知策略用运行时证据核验。

| 规则 | 操作和定位 |
| --- | --- |
| KXDATA001 | IDataWork.CommitAsync 的 stage 及两种 Transaction 的 body 只接受直接同步 lambda 或本次编译可核验的同步方法组。异步、不透明、动态绑定及延迟结果按下列规则拒绝，每个调用至多一条 001 |
| KXDATA002 | CommitAsync 的 IWriteSet 参数按 KXRELIABILITY002 同样边界检测直接或捕获逃逸，定位首次逃逸引用。同步读取 AuditUnixMs、调用 RequireSession、ExpectOne、Publish、StageInsert、StageUpdate、StageDelete 以及 ProjectionStore.Stage 的 writes 直接实参均合法。按绑定形参匹配，写者预存至外部槽或被保存的闭包捕获仍拒绝 |
| KXDATA003 | CommitAsync 的同步 stage 中直接再次调用 IDataWork.CommitAsync 或 Transaction，定位内层成员名。Transaction 的 body 内允许同步传播调用 |
| KXRELIABILITY001 | IAtomicStore.CommitAsync 或 ISqliteAtomicStore.CommitSqliteAsync 的 stage 为 async lambda、async 匿名方法或已解析 async void 方法组。标出 async 关键字，方法组标出引用名 |
| KXRELIABILITY002 | stage 的 writer 参数直接赋给字段、属性，赋给回调外部变量，或在被保存到字段、属性或外部变量的委托中被捕获。定位首次逃逸的 writer 引用。对合法的 Put、Enqueue、ExpectOne 调用无诊断 |
| KXRELIABILITY003 | 在上述同步 stage 中对同一个 store 参数、局部或 this 上同一字段直接再次调用提交方法。定位内部调用成员，另一个 store 不按相同身份推断 |
| KXRESILIENCE001 | IResiliencePipeline.RunAsync 的直接回调内再次调用 RunAsync。两层均能从直接构造或单赋值局部的 Options 证明 MaxAttempts 大于 1（含默认 3）时定位内层方法名。任一层为 1 不报告 |
| KXRESILIENCE002 | 直接构造 CallSpec(Never, null) 的回调中，局部结果来自一次直接调用或 await。仅当下述路径分析证明结果仍为 Unknown 时，以同一接收者、方法符号和相同参数符号或常量直接再次调用，定位第二个调用。不同接收者、查询核对方法或未知别名不推断重发 |

**KXDATA001 的静态边界。** 仅对上表 IDataWork 三个入口按以下次序判定。该规则使用实参原始操作，先判来源，再查回调体。首个失败结束本次 001 判定，002、003 仍各自独立。

1. 普通调用按目标方法和接口映射匹配，以参数符号取出回调。对参数重命名的实现按接口序号定位。只剥括号并接受编译器隐式创建的 IDelegateCreationOperation。Target 是 IAnonymousFunctionOperation 时，语法须为简单或带括号参数的 lambda，允许 static，Symbol.IsAsync 必须为 false。异步匿名函数定位 async。其余匿名方法、显式强转、new 委托、变量（包括单赋值局部）、转发参数、字段、属性、工厂返回、条件选择、组合委托、用户转换、object 或 dynamic 转回委托均定位完整实参表达式，不含具名参数前缀。不追溯初值。
2. Target 是 IMethodReferenceOperation 时只接受 Ordinary 或 LocalFunction。以已绑定的具体方法找到当前 Compilation 内唯一的用户源码方法体或表达式体，partial 取实现端。要求非 async、非迭代器、非抽象、非 extern，且无可改派的虚调用。拒绝接口分派、DelegateInvoke、仅元数据可见的外来方法组及无法取得用户实现体的符号。直接方法组不合格定位引用处的方法名。仅检查方法名或元数据中的 IsAsync=false 不能建立同步前提。
3. 检查当前回调体的直接操作，不进入嵌套函数体。拒绝直接调用已解析的 async 方法、动态调用和以回调参数为实参直接转发到委托 Invoke（含 `w => saved(w)`）。检查 Transaction 绑定后的结果类型和每个直接返回表达式，包括引用转换或装箱前的操作。Task、ValueTask（含泛型）、`IAsyncEnumerable<T>` 及实现这些异步流接口的类型、dynamic 均拒绝。匿名函数定位按源序第一个命中的调用或返回表达式，只有结果类型命中时定位整个 lambda。方法组始终定位调用处的方法名。同步 `next()` 没有转交回调参数，不因是委托调用而拒绝。
4. 实参 dynamic 可能将调用整体变为 IDynamicInvocationOperation。对动态成员调用的目标表达式使用 SemanticModel.GetMemberGroup，组非空且所有候选均按上述签名归属同一 IDataWork 入口名时，直接定位调用成员名并拒绝，包括条件访问。不通过字符串或位置猜测重载。接收者本身是 dynamic、成员组为空或混入无关重载时不归因。显式转回委托后静态绑定的调用仍按第 1 步拒绝。
5. 仅保证实际启用该版本分析器且命中签名的 C# 用户调用点。分析器未安装或未执行、协议不符、生成代码、预编译的调用方、反射、先把入口自身存成委托再间接调用等不在此保证内。NotConfigurable 阻止通过 pragma、NoWarn 或规则级别设置压低该 Error，不能强制构建执行插件。以 N08、N10 真实违规命中作证。回调内部辅助函数的传递行为、外部副作用、任意别名、定制 awaitable 和运行时对象真实类型不作全程序证明。调用方仍须遵守同步契约。

KXRESILIENCE002 在当前回调的控制流图上跟踪“该局部的该次定义且 Observation 为 Unknown”。初始无事实。对与绑定枚举成员 Unknown 的直接 ==、!= 比较，分别只在相等的真边、不等的假边建立事实，另一边清除。合流取全部可达前驱的交集，return/throw 不流入后继，循环迭代至稳定后再报告。仅接受同一初次调用支配的唯一定义，结果、接收者或实参被覆盖、按引用逸出或无法证明身份即放弃。按绑定后的参数位置比对，常量比较类型和值。只在第二次调用入口仍有事实时报告，不能只看源码先后。

### 领域描述符金标

类别均为 `Kx.Usage`，模板 `{0}. {1}`，默认启用 Error，带 NotConfigurable。参数 0 只取符号名或下列固定词，参数 1 按末列逐字传入。每个领域交付独立期望常量，禁止从 SupportedDiagnostics 或实测消息生成金标。

| ID | 英文标题 | 参数 0 | 参数 1 |
| --- | --- | --- | --- |
| KXDATA001 | Unverified data callback | 直接方法组用绑定方法名，异步匿名函数用 `async`，其余用入口名 `CommitAsync` 或 `Transaction` | `Pass a synchronous lambda or a verifiable source method group directly.` |
| KXDATA002 | Escaped write set | 首次逃逸的写者参数名 | `Keep the write set within the stage.` |
| KXDATA003 | Nested data operation | 内层成员名 | `Move the operation outside the stage.` |
| KXRELIABILITY001 | Async transaction stage | 方法组的绑定方法名，匿名函数固定 `async` | `Use a synchronous stage.` |
| KXRELIABILITY002 | Escaped transaction writer | 首次逃逸的 writer 参数名 | `Keep the writer within the stage.` |
| KXRELIABILITY003 | Nested store commit | 内层绑定提交方法名 | `Commit after the current operation completes.` |
| KXRESILIENCE001 | Nested retries | 内层 RunAsync | `Set one retry policy to a single attempt.` |
| KXRESILIENCE002 | Repeated uncertain write | 第二次写的方法名 | `Verify the original outcome before sending again.` |

## 声明、生成和用户调用的交界

- 只在该编译第一次解析到对应 Kx 运行库时读取其 Kx.Generation 元数据和必要签名。协议值 1 采用本页规则，引用缺失则不启用对应规则。已引用但版本不支持时，不依赖猜测的签名匹配。生成特性由 KXGEN001/002 报错，独立分析器消费者必须以 N08 的规则命中测试约束版本兼容。
- 对 `[KxJson]` 的 partial 形状、线名、类型图、成员或版本错误，只由 Serialization 的 KXSERIALIZATION 系列处理。暴露 CredentialRef 或 VerifiedIdentity 的跨边界错误由 Security 负责 KXSECURITY004，避免另报同一节点的普通类型错误。多个生成入口共用同一个禁止成员时只报告该成员一次，跨程序集错误定位在本地引用该 DTO 的标记。未引入任何 Security 符号时不报该码。
- 下游分析应检查**用户调用**，不因目标方法由生成器提供就跳过调用者。用户在源文件里把 KxPipeline.InvokeAsync 的结果丢弃仍是 KXANA005。生成的代理、JSON reader 或 RPC 包装代码的行为由实际消费测试覆盖。禁止让生成器根据 Analyzer 是否发现诊断来决定产出。
- 运行时强制约束先于可选插件。若静态声明不能证明匿名工厂体无副作用、委托未逃逸或实例生命周期安全，仍须执行运行时检查，不能以插件安装状态授予能力。

## 上游依据 · 2026-12-23

- 已归档的独立 Roslyn Analyzers 仓库不作活动基线。读取 [Roslyn main AnalyzerDriver](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/Core/Portable/DiagnosticAnalyzer/AnalyzerDriver.cs) 和同仓 [ConfigureGeneratedCodeAnalysis](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/RoslynAnalyzers/Microsoft.CodeAnalysis.Analyzers/UnitTests/MetaAnalyzers/ConfigureGeneratedCodeAnalysisAnalyzerTests.cs)、[EnableConcurrentExecution](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/RoslynAnalyzers/Microsoft.CodeAnalysis.Analyzers/UnitTests/MetaAnalyzers/EnableConcurrentExecutionAnalyzerTests.cs) 的 TestSimpleCase_CSharpAsync。采用显式并发声明和生成代码策略，Kx 对用户误用选择不分析生成源码。
- [5.12.0](https://github.com/dotnet/roslyn/blob/1324e1d34a0490454837a22370e75bbaeecffb87/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs)、[最新稳定 5.13.0](https://github.com/dotnet/roslyn/blob/efce03834f5f09f0113627c85de5a2fab93c0950/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs) 和 [main 诊断测试](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs) 已逐份读取。TestReportingNotConfigurableDiagnostic、TestGeneratedCodeAnalyzerPartialType、TestConcurrentAnalyzer、TestReportingDiagnosticWithInvalidLocation 分别映射 N01、N05、N06、N07。比对发现 5.12 的单核并发分支直接返回，主线显式跳过，故 Kx 要求单核不计并发覆盖。主线新增的 partial 构造器回调场景纳入前瞻夹具，不把主线差异误写为固定 SDK 的行为。
