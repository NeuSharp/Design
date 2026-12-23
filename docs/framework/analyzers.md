# Kx.Analyzers · 静态误用诊断

可选 NuGet 编译器包 `Kx.Analyzers`，仅含 `analyzers/dotnet/cs/Kx.Analyzers.dll` 和包元数据。消费者直接引用 PrivateAssets=all，编译目标 netstandard2.0，Microsoft.CodeAnalysis.CSharp 与 Microsoft.CodeAnalysis.Analyzers 固定 5.12.0 且不传递。无 Core、Generators、宿主或应用项目引用。无代码修复器、IDE 工作区依赖或运行时检查器。插件未安装也不能绕过运行时身份核验、缓存所有权、事务和生命周期检查。

## 驱动契约与规则归属

C# 入口为 `[DiagnosticAnalyzer(LanguageNames.CSharp)] public sealed class KxAnalyzer : DiagnosticAnalyzer`，实现 `public override ImmutableArray<DiagnosticDescriptor> SupportedDiagnostics { get; }` 与 `public override void Initialize(AnalysisContext context)`。每条规则只有一个报告者。

| 归属 | 检查范围 |
| --- | --- |
| [Generators](generators.md) | DI 图、生成的接口代理、路由、字段、Schema 和声明结构。KXDI、KXAOP、KXGEN 及各领域声明码。即使未安装 Analyzers，结构错误也必须阻止生成 |
| Analyzers 基础规则 | 用户代码中的错误存储、直接绕过、任务或 continuation 逃逸，使用 KXANA 编号 |
| Analyzers 领域特性 | 在领域同名目录下注册 `IOperation` 检查，如 Reliability 的异步事务写者和逃逸、Resilience 的嵌套重试。保留各领域自有错误码，注册表跨插件查重。未加载领域符号时不触发该规则 |
| 运行时与测试 | 跨方法别名、实际副作用、策略真假、租户权限、真实宿主或 trim 行为。静态无诊断不能证明安全 |

## 分析边界

1. Initialize 调用 EnableConcurrentExecution 和 ConfigureGeneratedCodeAnalysis(GeneratedCodeAnalysisFlags.None)。使用 RegisterCompilationStartAction 获取元数据类型，再通过 SymbolEqualityComparer.Default 和 OriginalDefinition 比较符号。只匹配预定全名与对应程序集简单名。歧义或缺失只禁用有关规则，保留无关规则；类型本身未绑定或编译错误时不做猜测诊断。禁止扫描所有引用程序集。
2. 实例和 static 字段都不保存 Compilation、树、符号和用户状态。每次编译独立创建不可变规则表，方法内分析状态仅活到 OperationBlockEnd。遍历响应 CancellationToken。处理 partial 时按实际操作所属文件定位，生成文件上的片段不导致手写片段被屏蔽。签名来自源或引用元数据，检查对象必须是原始用户操作。即使生成代码调用了受检查的库，也不从 .g.cs 发出重复诊断。
3. 普通调用通过 IInvocationOperation，字段、属性和返回值用对应 OperationAction；解开普通引用、装箱和括号转换，拒绝通过字符串比较方法名猜测等价服务。直接来源检查含参数/当前表达式/显式类型的局部变量，除下表特别列明，不做跨方法、反射、容器元素、用户转换或 object 别名追踪。记录这些盲区，运行时负例必须另测。
4. 在一次访问同时匹配同一个 ID 时仅报一次，接口菱形按 Operation、SourceTree 和源 span 合并。同一调用同时触发 KXANA002 和 003 时只报 003。只有能给出准确用户位置时才能报告。诊断包含稳定 ID、`Kx.Usage` 类别、英文消息、成员或类型名与一条确定修改方向。禁止输出数据值、令牌、租户、原始源码或绝对路径。自动化比较按相对路径、UTF-16 起点、长度、ID、参数排序，不比较到达顺序。
5. Error 项始终启用并使用 WellKnownDiagnosticTags.NotConfigurable。Warning 默认启用，可针对确有意图的直接调用做最小范围抑制并保留测试。规则新增或严重度升级是编译契约变更，必须对现有公开示例和上版消费者重放。删除规则保留编号，不复用历史 ID。分析器内部异常、无法加载、无回调造成的空诊断不是成功证据。

## 首批规则

| 编号与级别 | 触发边界、位置和修正 |
| --- | --- |
| KXANA001 Error | static 字段或自动属性的直接声明类型为 KxContext、KxScope、KxContextLease，或给任一静态字段/属性直接赋上述类型含装箱。在声明标识符报告，若目标已为上述直接类型则不再报赋值；其余报赋值左侧。只允许显式参数或调用级所有权，readonly 也违规。KxRoot 和不可变 KxSlot<T> 不在该规则内 |
| KXANA002 Warning | 在已知具体实现上直接调用映射到 `[KxProxy]` 接口 `[KxUse]` 方法的成员。用 FindImplementationForInterfaceMember 匹配，包含直接 new 后调用。位置是调用成员名。改为注入由组合根提供的代理接口。对接口类型变量不推断实际目标是否代理 |
| KXANA003 Warning | 在同一实现内部通过隐式 this、显式 this 或 base 调用上述受拦截成员。定位被调成员名。拆为另一个代理依赖或显式调用所需规则，禁止给出重新注入自身形成环的修复建议 |
| KXANA004 Error | KxNext<R>、KxNextAsync<R> 类型值直接存入字段、属性、作为返回值或被 lambda/局部函数捕获后逃逸。首三项定位值表达式；捕获仅判定返回或字段/属性赋值中的匿名函数，以及直接将捕获的局部函数转为返回或存储 delegate 的情况，位置为最早捕获的 next 引用。改为当前调用内直接调用并等待 |
| KXANA005 Error | 直接调用 KxNextAsync<R>、KxPipeline.InvokeAsync 后以表达式语句或 `_ =` 丢弃结果。定位调用成员或委托名。改为 await 或原样返回 Task。保存到局部变量后忘记等待由 aop.unjoined 运行时用例补足 |
| KXANA006 Error | KxScope、KxRoot 的 DisposeAsync 返回值被直接丢弃，边界同 005。改为 await using 或 await 清理。类型相同名称的其他类、委托或普通 IDisposable 不命中 |

代码中一个错误可能触发两个独立安全条件，只有同一条规则才合并。领域特性按同一分析规范分离声明和用法。缺少 Generator 时，与已引用 Aop 属性、Core 实际使用行为有关的规则仍独立执行。生成器与分析器同时加载时，签名错误仍只由生成器报告。

### 调用者写法与精确定位

- KXANA001 由字段和属性的 SymbolAction 检查直接类型，跳过自动属性的隐式后备字段。另用 IFieldInitializerOperation、IPropertyInitializerOperation 与 ISimpleAssignmentOperation 检查扩大到 object 等类型的直接赋值。初始化器定位声明名，普通赋值定位完整左侧。同一字段既声明又初始化为直接受限类型时只报告声明。普通实例字段不在 001 范围。
- KXANA002/003 对具体接收者的 AllInterfaces 中标注代理的接口求实现，去除构造泛型差异后沿 OverriddenMethod 核对继承链，不凭名称合并隐藏方法。base 调用从当前实现类型开始匹配。this 调同一方法与 this.other 调另一实例分开，只有前者报 003。调用接收者为代理接口显式转换时属于接口调用，不推断实参来源。多接口映射同一成员按源码位置只报一次。
- KXANA004 对匿名函数及局部函数按外层参数或局部变量的符号比对，先找真正的捕获，再定位返回或赋给成员的委托。返回委托调用后的正常结果不算逃逸。KXANA005/006 要求最外层为表达式语句或赋值目标为 IDiscardOperation，名为下划线的真实局部变量按保存处理。直接 `next()` 定位 next，显式 `next.Invoke()` 定位 Invoke。对 `await next()` 和 `return next()` 不报告。Task 是否已完成不改变此静态判断。
- 六条基础规则的英文标题依次为 `Static request state`、`Concrete proxy bypass`、`Self invocation`、`Escaped continuation`、`Discarded invocation`、`Discarded disposal`。消息模板统一为 `{0}. {1}`。参数 0 是最内层目标成员名或被捕获的变量名，不含实参。参数 1 依次固定为 `Pass request state explicitly.`、`Call through the proxy interface.`、`Move this call to a separate proxied service.`、`Keep next within the invocation.`、`Await or return the invocation.`、`Await disposal.`。作用域错误不能将租户值作为参数。

### 领域规则的可判定输入

同样按版本 1、Error、不可配置登记。将方法组还原为已绑定的方法符号，参数按 IArgumentOperation.Parameter 匹配，允许具名实参重排。只检查当前用户方法及其直接可见的委托体。局部别名仅接受当前操作块中唯一初始化、此后无赋值、ref/out 或地址逃逸的变量。间接传入的未知策略用运行时证据核验。

| 规则 | 操作和定位 |
| --- | --- |
| KXRELIABILITY001 | IAtomicStore.CommitAsync 或 ISqliteAtomicStore.CommitSqliteAsync 的 stage 为 async lambda、async 匿名方法或已解析 async void 方法组。标出 async 关键字，方法组标出引用名 |
| KXRELIABILITY002 | stage 的 writer 参数直接赋给字段、属性，赋给回调外部变量，或在被保存到字段、属性或外部变量的委托中被捕获。定位首次逃逸的 writer 引用。对合法的 Put、Enqueue、ExpectOne 调用无诊断 |
| KXRELIABILITY003 | 在上述同步 stage 中对同一个 store 参数、局部或 this 上同一字段直接再次调用提交方法。定位内部调用成员，另一个 store 不按相同身份推断 |
| KXRESILIENCE001 | IResiliencePipeline.RunAsync 的直接回调内再次调用 RunAsync。两层均能从直接构造或单赋值局部的 Options 证明 MaxAttempts 大于 1（含默认 3）时定位内层方法名。任一层为 1 不报告 |
| KXRESILIENCE002 | 直接构造 CallSpec(Never, null) 的回调中，局部结果来自一次直接调用或 await。若明确判断该结果 Observation 等于 Unknown 后，以同一接收者、方法符号和相同参数符号或常量直接再次调用，定位第二个调用。不同接收者、查询核对方法或未知别名不推断重发 |

## 声明、生成和用户调用的交界

- 只在该编译第一次解析到对应 Kx 运行库时读取其 Kx.Generation 元数据和必要签名。协议值 1 采用本页规则，引用缺失则不启用对应规则。已引用但版本不支持时，不依赖猜测的签名匹配。生成特性由 KXGEN001/002 报错，独立分析器消费者必须以 N08 的规则命中测试约束版本兼容。
- 对 `[KxJson]` 的 partial 形状、线名、类型图、成员或版本错误，只由 Serialization 的 KXSERIALIZATION 系列处理。暴露 CredentialRef 或 VerifiedIdentity 的跨边界错误由 Security 负责 KXSECURITY004，避免另报同一节点的普通类型错误。多个生成入口共用同一个禁止成员时只报告该成员一次，跨程序集错误定位在本地引用该 DTO 的标记。未引入任何 Security 符号时不报该码。
- 下游分析应检查**用户调用**，不因目标方法由生成器提供就跳过调用者。用户在源文件里把 KxPipeline.InvokeAsync 的结果丢弃仍是 KXANA005。生成的代理、JSON reader 或 RPC 包装代码的行为由实际消费测试覆盖。禁止让生成器根据 Analyzer 是否发现诊断来决定产出。
- 运行时强制约束先于可选插件。若静态声明不能证明匿名工厂体无副作用、委托未逃逸或实例生命周期安全，仍须执行运行时检查，不能以插件安装状态授予能力。

## 上游依据 · 2026-12-23

- 已归档的独立 Roslyn Analyzers 仓库不作活动基线。读取 [Roslyn main AnalyzerDriver](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/Core/Portable/DiagnosticAnalyzer/AnalyzerDriver.cs) 和同仓 [ConfigureGeneratedCodeAnalysis](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/RoslynAnalyzers/Microsoft.CodeAnalysis.Analyzers/UnitTests/MetaAnalyzers/ConfigureGeneratedCodeAnalysisAnalyzerTests.cs)、[EnableConcurrentExecution](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/RoslynAnalyzers/Microsoft.CodeAnalysis.Analyzers/UnitTests/MetaAnalyzers/EnableConcurrentExecutionAnalyzerTests.cs) 的 TestSimpleCase_CSharpAsync。采用显式并发声明和生成代码策略，Kx 对用户误用选择不分析生成源码。
- [5.12.0](https://github.com/dotnet/roslyn/blob/1324e1d34a0490454837a22370e75bbaeecffb87/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs)、[最新稳定 5.13.0](https://github.com/dotnet/roslyn/blob/efce03834f5f09f0113627c85de5a2fab93c0950/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs) 和 [main 诊断测试](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs) 已逐份读取。TestReportingNotConfigurableDiagnostic、TestGeneratedCodeAnalyzerPartialType、TestConcurrentAnalyzer、TestReportingDiagnosticWithInvalidLocation 分别映射 N01、N05、N06、N07。比对发现 5.12 的单核并发分支直接返回，主线显式跳过，故 Kx 要求单核不计并发覆盖。主线新增的 partial 构造器回调场景纳入前瞻夹具，不把主线差异误写为固定 SDK 的行为。
