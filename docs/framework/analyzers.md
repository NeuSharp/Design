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

## 声明、生成和用户调用的交界

- 只在该编译第一次解析到对应 Kx 运行库时读取其 Kx.Generation 元数据和必要签名。协议值 1 采用本页规则，引用缺失则不启用对应规则。已引用但版本不支持时，不依赖猜测的签名匹配。生成特性由 KXGEN001/002 报错，独立分析器消费者必须以 N08 的规则命中测试约束版本兼容。
- 对 `[KxJson]` 的 partial 形状、线名、类型图、成员或版本错误，只由 Serialization 的 KXSERIALIZATION 系列处理。暴露 CredentialRef 或 VerifiedIdentity 的跨边界错误由 Security 负责 KXSECURITY004，避免另报同一节点的普通类型错误。多个生成入口共用同一个禁止成员时只报告该成员一次，跨程序集错误定位在本地引用该 DTO 的标记。未引入任何 Security 符号时不报该码。
- 下游分析应检查**用户调用**，不因目标方法由生成器提供就跳过调用者。用户在源文件里把 KxPipeline.InvokeAsync 的结果丢弃仍是 KXANA005。生成的代理、JSON reader 或 RPC 包装代码的行为由实际消费测试覆盖。禁止让生成器根据 Analyzer 是否发现诊断来决定产出。
- 运行时强制约束先于可选插件。若静态声明不能证明匿名工厂体无副作用、委托未逃逸或实例生命周期安全，仍须执行运行时检查，不能以插件安装状态授予能力。

## 上游依据 · 2026-12-23

- 已归档的独立 Roslyn Analyzers 仓库不作活动基线。读取 [Roslyn main AnalyzerDriver](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/Core/Portable/DiagnosticAnalyzer/AnalyzerDriver.cs) 和同仓 [ConfigureGeneratedCodeAnalysis](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/RoslynAnalyzers/Microsoft.CodeAnalysis.Analyzers/UnitTests/MetaAnalyzers/ConfigureGeneratedCodeAnalysisAnalyzerTests.cs)、[EnableConcurrentExecution](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/RoslynAnalyzers/Microsoft.CodeAnalysis.Analyzers/UnitTests/MetaAnalyzers/EnableConcurrentExecutionAnalyzerTests.cs) 的 TestSimpleCase_CSharpAsync。采用显式并发声明和生成代码策略，Kx 对用户误用选择不分析生成源码。
- [5.12.0](https://github.com/dotnet/roslyn/blob/1324e1d34a0490454837a22370e75bbaeecffb87/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs)、[最新稳定 5.13.0](https://github.com/dotnet/roslyn/blob/efce03834f5f09f0113627c85de5a2fab93c0950/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs) 和 [main 诊断测试](https://github.com/dotnet/roslyn/blob/41e834187be12e62d01cfc2255765abbf8ab36b7/src/Compilers/CSharp/Test/Emit3/Diagnostics/DiagnosticAnalyzerTests.cs) 已逐份读取。TestReportingNotConfigurableDiagnostic、TestGeneratedCodeAnalyzerPartialType、TestConcurrentAnalyzer、TestReportingDiagnosticWithInvalidLocation 分别映射 N01、N05、N06、N07。比对发现 5.12 的单核并发分支直接返回，主线显式跳过，故 Kx 要求单核不计并发覆盖。主线新增的 partial 构造器回调场景纳入前瞻夹具，不把主线差异误写为固定 SDK 的行为。
