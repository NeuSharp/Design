# Kx.Testing · 可复现实验与兼容性证据

框架测试分成两个边界。`Kx.Testing` 是仅供测试消费者引用的小包，只依赖 [Core](core.md)。每个领域的 Fake、编译失败输入、协议驱动和宿主资源工厂与该模块的测试一起维护。产品代码不能反向引用 Testing，测试辅助 API 也不能把 Cloudflare、数据库、MSTest、Roslyn 或上层 DTO 传入 Core。文档 CI 的职责见 [ci.md](ci.md)。

**使用者与交付条件**　应用开发者用一个命令验证指定入口，维护者能判断失败发生在装配、进程启动、断言还是清理。CI 必须证明命中了指定替身、未选入口没有被调用、生产构建没有测试授权。用例成功需要进程回执、实际断言、清理与隔离证据同时满足。测试工具只在开发机运行，发布目标的业务行为另取实际产物复验。

## 公开契约与时序规则

### T12 已有测试工程只验证时钟

PriceBook.Tests 是已有的测试工程，只需可控时钟和可重复 ID。测试项目直接安装 `<PackageReference Include="Kx.Testing" PrivateAssets="all" />`，由中央版本表锁版本，应用依赖保持原样。包位于 `src/Kx.Testing/`，双目标 net10.0、net11.0，仅依赖 Kx.Core。可在普通控制台里调用下列断言，不需要 Boot、框架测试适配器、编译插件、友元或模板。

```csharp
var clock = new Kx.Testing.ManualClock(1000);
var ids = new Kx.Testing.ScriptedIds(new[] { "p1", "p2" });
clock.Advance(5);
if (ids.NewId() != "p1" || ids.Remaining != 1 ||
    clock.UtcNowUnixMs != 1005 || clock.ElapsedMs != 5)
    throw new InvalidOperationException("price.fixture");
```

只在需要测试应用装配时才将这些对象接入 T09。切片入口、替身和进程脚本归具体应用测试项目。Boot.Tool 只负责选择、启动和验收，不把 CLI、数据库驱动、Worker 绑定或领域工厂封入 Testing。即使加入 PrivateAssets，生产项目仍不允许直接或间接引用 Testing，该属性只控制下游传播。从生产入口逐项目遍历 ProjectReference 及每个项目的直接包、锁和运行时图，另查生产编译引用、发布目录和包内容。不能仅看最终包的传递依赖，测试项目单独可达的包不算生产污染。撤掉整个测试项目后原应用仍能独立还原、编译和运行。

### T09 · 从空目录只运行一个业务切片

按 [Boot](boot.md) 的工具约定，`dotnet kx new Shop --starter ai` 后进入 Shop，运行 `dotnet tool restore`、`dotnet kx build`，再运行 `dotnet kx test-slice app` 和 `dotnet kx test-slice ai`。每个模板提供 app 和下表相应切片，minimal 只有 app。下表所列跨模块链路按实际启用项验证，空白模板以 Boot 表中的最小功能为准。未生成的名称在访问项目文件前拒绝，禁止回退到全量测试。模板提供 tests/ai/Program.cs 的入口，用户只需增加用例与明确断言。

```csharp
// tests/ai/Program.cs 摘录。此例已按 T10 选入测试时钟。
var expected = new[] { "cart" };
var cases = new (string Name, Func<SliceCase, Task> Run)[] { ("cart", CartAsync) };
var errors = new List<Exception>();
if (cases.Length == 0 || expected.Distinct(StringComparer.Ordinal).Count() != expected.Length ||
    !expected.SequenceEqual(cases.Select(c => c.Name), StringComparer.Ordinal))
    errors.Add(new InvalidOperationException("cases.invalid"));
else foreach (var item in cases) {
    SliceCase? current = null;
    try {
        current = SliceCase.Create("ai", item.Name, 1);
        await item.Run(current);
    }
    catch (Exception e) { errors.Add(e); }
    finally {
        if (current != null) {
            try { await current.DisposeAsync(); }
            catch (Exception e) { errors.Add(e); }
        }
    }
}
Console.WriteLine(errors.Count == 0 ? "KX-SLICE-V1 ai passed" : "KX-SLICE-V1 ai failed");
return errors.Count == 0 ? 0 : 1;

static async Task CartAsync(SliceCase test)
{
    var binding = SlicePorts.Bind(test.Clock);
    var failures = new List<Exception>();
    KxApplicationHost? host = null;
    KxScope? scope = null;
    try {
        var start = new KxContext("00000000000000000000000000000001");
        host = await App.StartAsync(start);
        var request = start.WithIdentity("demo", "shop"); // 只用于隔离夹具
        scope = host.OpenScope(request);
        var result = await App.CartAssistant(scope).AskAsync("s7", 0, "两件各三分",
            new Budget(2, 1, 0, 2048, 2000), request);
        test.Check(result.Phase == Phase.Completed && result.Text == "6", "cart.answer");
        test.Check(result.Revision == 1, "cart.commit");
    }
    catch (Exception e) { failures.Add(e); }
    finally {
        try { if (scope != null) await scope.DisposeAsync(); } catch (Exception e) { failures.Add(e); }
        try { if (host != null) await host.DisposeAsync(); } catch (Exception e) { failures.Add(e); }
        try { binding.Dispose(); } catch (Exception e) { failures.Add(e); }
    }
    if (failures.Count != 0) throw new AggregateException(failures);
    test.Complete();
}
```

`Kx.Testing.SliceCase : IAsyncDisposable` 提供 `static SliceCase Create(string slice, string name, int attempt)`、只读 `string Name`、`string Namespace`、`ManualClock Clock`、`void Check(bool condition, string key)` 和 `void Complete()`。Name 和 key 用 Point 文法，attempt 从 1 起。Namespace 按本次运行独立 ID、切片、用例和尝试号分区。Clock 从 1000 开始，测试用 IClock 通过夹具显式绑定同一时钟。Check 失败即抛 InvalidOperationException 并标记失败，键不能重复。Complete 要求至少一次检查且全部通过，只能成功一次。重复键、非法键、重复 Complete、空检查完成或完成后追加检查均锁存失败并抛 InvalidOperationException。处于失败态不能补做成功。入口持有登记表和实例，按 T11 判断通过。首次 DisposeAsync 封存结果，只有已成功完成且无失败记录才正常返回，未完成或失败均以 InvalidOperationException 失败。重复释放返回同一结果，不重复清理。释放后 Check、Complete 抛 ObjectDisposedException。辅助包不依赖 Boot，宿主和存储由调用者逆序释放。

| 切片 | 保留的生产路径 | 替换端口和最低断言 |
|---|---|---|
| app | 配置、启动、开关 scope、停止 | 外部绑定关闭，同一 scope 解析同一 Scoped 槽得同对象，第二个 scope 得新对象，释放后拒绝 |
| web | 选中路由、编解码、认证与校验、处理器，按需 RPC 或 Hub | 内存传输和测试凭据，合法一次，非法请求零业务调用 |
| data | 映射、迁移、仓储和事务 | 每例独立本地库，重开连接核对提交与回滚 |
| worker | Worker 入口、单条事件、消息分派与集成路由 | 假绑定，逐项核对确认和拒绝，不启动远程 Worker |
| jobs | 调度、检查点、Outbox、Relay | 独立存储和效果桩，提交丢确认恢复后业务效果一次 |
| ai | 模型路由、工具目录、助手、会话 | ScriptedModel 和独立会话，核对 2 次模型、1 次工具、1 次提交，无真实调用 |

模板先独立跑 app 和自带切片。基线以 [Boot 的六组引用](boot.md) 为准。上表中数据迁移、RPC 或 Hub、消息集成、作业调度、Relay 和持久助手均为扩展验收，不能成为切片运行器的强制安装项。再从各自的新副本加入领域样例，重复 build、app 与同名切片，不把选配依赖加到所有模板。worker 的普通 Stock 和持久 Inventory 分两份副本，避免同一 stock 三元组被登记两次。可靠路由用独立 incoming 源。jobs 的 Health、Load 与提交后事件分别跑独立用例，持久调度需显式选择 Scheduler.Execution 和 DurableSchedules，持久分块另加 Batch.Execution，后者显式接 Local、Reliability.Sqlite 和相应数据桥。ai 将单问 ChatClient 和购物会话分例计数，表中的 2、1、1 仅限一轮 HA-15，另跑 HA-16 的持久宿主。所有扩展从真实应用声明进入，只替换外层端口。测试夹具按本次 Namespace 隔离，生产默认缺失的远程能力由显式拒绝的产品端口占位，绝不能运行脚本或读取测试常量。

### T10 · 构建隔离和替换规则

与 [WebMvcTypeExcludeFilter](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/module/spring-boot-webmvc-test/src/main/java/org/springframework/boot/webmvc/test/autoconfigure/WebMvcTypeExcludeFilter.java#L82-L98) 和[指定控制器的测试](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/module/spring-boot-webmvc-test/src/test/java/org/springframework/boot/webmvc/test/autoconfigure/WebMvcTypeExcludeFilterTests.java#L41-L74) 对照，只激活切片指定入口，保留其生产依赖。每个切片是 `tests/<slice>/Slice.csproj` 的 net11.0 自检控制台，保留 SDK 默认 `UseAppHost=true`，直接引用 Testing（PrivateAssets=all）和 `src/Shop/Shop.csproj`。应用只在该次构建向 `Shop.Tests.<slice>.Runner` 授予 InternalsVisibleTo。测试项目可调用内部 App。根级已有工程按 BT11 排除测试目录的默认项，应用变体仅条件加入端口源。切片根选择按 BT08，测试宿主可通过 Roots.props 明确保留 id，不需要修改业务声明。应用的显式端口替换可通过条件包含的 partial App 添加 KxBind 或 KxProvide 令默认项退让。需要编进应用的专用端口放在 tests/ai/Ports 下，由应用条件包含，Slice 项目排除这部分源码。端口只引用产品接口，禁止应用引用 Testing。ai 切片专用的 `SlicePorts.Bind(IClock clock)` 返回 IDisposable，单用例进程内只允许一个活动绑定，二次绑定拒绝。应用在该构建通过 `[KxProvide("testClock", KxLife.Singleton)] internal static IClock TestClock() => SlicePorts.Clock;` 使默认时钟退让。未绑定即取值失败。先释放 host 再释放 binding 并清空引用。禁止跨用例、跨租户共享状态。

工具只接受上表枚举，向切片还原、构建和运行传递 `-p:KxSlice=ai` 等全局属性。保留生产编译根选择的 profile（新模板为 default，已选 prod 时两侧均为 prod），隔离生产目录与 obj、bin 下的 app、ai 等切片目录，排除全部 obj/** 和 bin/** 源码通配。未参与切片的入口不得预热，未替换的远程端口拒绝调用。切片构建禁止 pack/publish。T10 交替构建后检查产物和真实负例，不能靠改测试结果标记隔离。

**生产替换的准入**　参考 Spring TestContext 的 [严格替换](https://docs.spring.io/spring-framework/reference/testing/annotations/integration-spring/annotation-testbean.html) 和 [处理器的缺失与歧义拒绝](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-test/src/main/java/org/springframework/test/context/bean/override/BeanOverrideBeanFactoryPostProcessor.java#L300-L315)。由应用声明希望替换的已注册对象。Boot.Tool 在启动前静态核对，无运行期重绑定或反射。

每个生成的 `tests/<slice>/overrides.json` 初值为 `{"schema":1,"replacements":[]}`。给上述 AI 例加入测试时钟时，在 ai 文件写入如下内容，并用条件编译添加 testClock 绑定。其他切片不改。

```json
{"schema":1,"replacements":[{"service":"Kx.Core/Kx.Core.IClock","key":null,"before":"clock","after":"testClock"}]}
```

1. 工具按逻辑切片读取本次清单。UTF-8 无 BOM，根和各项只接受上例字段，顺序任意，schema 是整数 1，service 按 Boot 报告的闭合类型文法，key 为 null 或 DI 键，两 id 合法且不同。缺文件、坏格式、未知字段、重名字段或重复的服务与键组合都返回 2。
2. 即使清单为空，也先以同一源码及生产 profile 编译生产应用，再独立编译切片，分别读该应用根的 v1 报告。生产构建不传 KxSlice，不运行入口。核对本次输入摘要、根名和 profile，拒绝过期、缺失、损坏、多份或错根报告，返回 5。只取 decision 为 selected 的项目，以 (service,key) 分组，null 与字符串不同，所有字符串按 Ordinal 比较。
3. 每条声明在两侧必须各命中一项。id 依次等于 before 和 after，lifetime 不得改变。多项集合即使指定了 Primary 也不能整体替换。对两侧共有的未声明组，(id,lifetime) 多重集合必须相等。再按 BT11 明确的绑定映射逐一比对同名导出、共同消费者有序依赖（含重复项）和保留 hook 次序。无键多选时钟需同名标量导出。失去引用完整性属坏报告 5。只出现在一侧且没有声明的组允许用于测试专用服务或未激活入口。替换不符返回 3，指出切片、组和差异，应用启动次数为零。静态比对无法判断同一 id 工厂体内的行为，真实切片仍须用绑定实例和调用次数证明选择正确。

### T11 · 启动、完成与故障归属

切片名仍为 app、web、data、worker、jobs、ai。每个模板测试项目明确输出 `<Name>.Tests.<slice>.Runner`，例如 `Shop.Tests.app.Runner`。主项目只向该变体的精确名称授予内部访问。SDK [生成文件名](https://github.com/dotnet/sdk/blob/2b2b3b81a48ded73d2583c6eb1682ab6a5eb8790/src/Tasks/Microsoft.NET.Build.Tasks/targets/Microsoft.NET.Sdk.targets#L1043)与[启动路径](https://github.com/dotnet/sdk/blob/2b2b3b81a48ded73d2583c6eb1682ab6a5eb8790/src/Tasks/Microsoft.NET.Build.Tasks/targets/Microsoft.NET.Sdk.targets#L1444)都使用 AssemblyName。在 macOS，`.app` 是[应用包扩展名](https://developer.apple.com/library/archive/documentation/CoreFoundation/Conceptual/CFBundles/AboutBundles/AboutBundles.html)。这里生成普通命令行宿主，固定以 Runner 结尾。切片项目于 CoreCompile 前验证 UseAppHost 为 true、程序集名与 KxSlice 分别与模板常量精确相同。三处失败依次对应 `slice.apphost_required`、`slice.invalid_name`、`slice.invalid_slice`。不得以其他入口代跑失败的测试。

模板入口固定本切片的预期用例名表，与实际登记表一一核对，拒绝空集、重名、遗漏和额外项。按登记顺序串行，每项由入口调用 `SliceCase.Create(slice,name,1)` 一次，传给 `Func<SliceCase,Task>` 并 await。用例只借用实例，负责实际 Check、Complete 及自身资源清理。入口分别捕获创建/用例异常，在 finally 中对每个成功创建的实例单独 await DisposeAsync 并捕获失败，按发生次序保留错误。即使用例自己创建了另一个成功实例、吞掉失败或提前释放，入口仍按传入实例的封存结果核验。全部登记项各运行一次、均正常返回并通过释放才成功。待所有 DisposeAsync 结束后，向 stdout 只写一条保留完成记录并立即退出。允许此前有普通日志。stdout 为 UTF-8，接受 LF 或 CRLF，禁止裸 CR。以 `KX-SLICE-V1` 开头的行仅一条，必须处于最后，词间单个 ASCII 空格，保留结尾换行。其余诊断写 stderr。测试内容不得输出该保留前缀。

| 观察值 | Boot.Tool 返回 | 归属 |
| --- | --- | --- |
| `KX-SLICE-V1 app passed` 且子进程退出 0 | 0 | 每项非空检查都成功并完成清理 |
| `KX-SLICE-V1 app failed` 且子进程退出 1 | 4 | 断言、用例、遗漏或清理失败 |
| 无法启动、收到终止信号、非法 UTF-8、缺失或重复记录、切片不符、输出截断、尾随内容、退出码矛盾 | 3 | 启动或执行协议失败，保留原码及可取得的信号 |
| 调用方已明确取消 | 130 | 优先于上面各项，收尾并等待子进程结束 |

上述 app 按原样换为本次请求切片。工具从不凭 137 猜测原因。记录失败阶段、SDK/OS/架构、切片、相对文件名、构建指纹、原始退出码或信号及完成记录状态。不能因重试成功覆盖原始失败。开发机验证不计为目标宿主的运行证明。

### 基础类型与规则

以下是拟定的 C# 公共面，命名空间 Kx.Testing，普通多目标库，方法体省略。

```csharp
public sealed class ManualClock : IClock {
    public ManualClock(long startUnixMs);
    public long UtcNowUnixMs { get; }
    public void Advance(long milliseconds);
    public void SetWallTime(long unixMs);
    public long ElapsedMs { get; }
}
public sealed class ScriptedIds : IIdSource {
    public ScriptedIds(IReadOnlyList<string> values);
    public string NewId();
    public int Remaining { get; }
}
public enum Fault { Fail, Pause, LoseReply }
public sealed record Cut(string Point, int Occurrence, Fault Fault);
public sealed record Visit(long Order, string Point, int Occurrence);
public sealed class Scenario : IAsyncDisposable {
    public Scenario(IReadOnlyList<Cut> cuts, int maxVisits = 4096);
    public IReadOnlyList<Visit> Snapshot();
    public Task ReachAsync(string point, KxContext context);
    public Task WaitForPauseAsync(string point, int occurrence, CancellationToken cancellation);
    public void Resume(string point, int occurrence);
    public void AssertComplete();
    public ValueTask DisposeAsync();
}
```

* 时钟起点接受 signed Int64，ElapsedMs 从零开始。Advance 只接受非负值，在同一同步区内读取两列、checked 计算两个临时值、最后一起写回。任一列溢出或参数非法两列均不变。T01 分别令 UTC、ElapsedMs 单独溢出，后一例从 long.MinValue 推进 long.MaxValue 再推进 1，失败后仍为 (-1,long.MaxValue)。SetWallTime 可倒退，只改变 UTC。读取不推进时钟。Deadline 观察 UTC，重试计时用 ElapsedMs。测试驱动显式调用 Advance 再放行 Pause，不模拟操作系统计时器。普通宿主可用 FakeTimeProvider 做第二个独立对照。
* ScriptedIds 构造时按索引复制，允许有意重复，拒绝 null 和空白项。每次成功只消费一项，耗尽抛 InvalidOperationException。TraceId 使用符合 Core 格式的独立列表，不从业务字段拼接。
* Scenario 不保留 context、payload 或租户身份。Point 只允许 ASCII 小写字母开头的 1..64 位字母、数字、点、下划线。Occurrence 为该点从 1 起的访问次序。maxVisits 为 1..1000000，重复计划键、未定义 Fault、非法名、越界序号、过多计划项在构造时拒绝。LoseReply 只准 `*.after_commit`。Point 的精确文法为 `[a-z][a-z0-9._]{0,63}`，全串匹配。LoseReply 必须有非空前缀和字面后缀 `.after_commit`。先将同一点的最大 Occurrence 取出，以 Int64 求和，超过 maxVisits 就拒绝，禁止仅比较 cuts.Count。引用参数为 null 抛 ArgumentNullException，非法点、空白 ID、重复或不可达计划抛 ArgumentException，maxVisits 越界、Occurrence 超出 1..maxVisits 或未知枚举抛 ArgumentOutOfRangeException。每个同步区只登记、迁移状态或取快照，任何回调和等待都在区外。Snapshot 是有序不可变副本。
* ReachAsync 先查释放和调用取消，预取消不消耗序号。每次合法访问按进入临界区的顺序递增全局 Order 和本点次序，再按精确二元键匹配一次。超额拒绝且保留既有记录。无匹配直接完成。Fail 与 LoseReply 分别抛 KxException `testing.failure` 和 `testing.reply_lost`，均不可自动重试。前者在操作前调用，后者只能由测试提供者在真实提交返回后替换回执。真实终止进程后从磁盘恢复必须另测。
* Pause 先登记等待者，再注册取消并检查竞态。Pending → Resumed / Cancelled / Disposed 由第一个在临界区取走等待者的人决定。取消以 OperationCanceledException 结束，释放导致 ObjectDisposedException。晚到的回调空操作，提前、重复或找不到目标的 Resume 抛 InvalidOperationException。每次路径至多完成一次，注销 token，异步完成不得在锁内触发 continuation。AssertComplete 要求所有计划已消费且零等待者，遗漏列出键。DisposeAsync 幂等，清掉等待者后拒绝新操作，保留 Snapshot 供失败报告。通过条件必须在释放前验证，释放不代表完成。
* 不复用可变 fixture。可复用编译产物，缓存键为源摘要、工具链、目标、编译标志、静态输入和锁摘要。实际运行用独立的 run/case/attempt 命名空间，先等流终态（内部已有的枚举租约随流清理），再依次等待 scope、创建该 scope 的外层 lease、host 或自有 root、端口绑定和存储释放。每项失败仍继续，按发生顺序保留用例与清理错误，不用多层 await using 隐去主错。只有显式恢复测试复用同一持久命名空间且必须创建新实例。测试 API 本身在目标不支持时移到进程外驱动，不向发布包注入替身。

## 暂停屏障和终止次序

1. 驱动先注册 `WaitForPauseAsync` 再启动被测调用。此方法只接受已经配置的 Pause，不消耗访问序号。未到达时等待，已登记且未结束时立即成功。非暂停点或结束后才开始等待抛 InvalidOperationException。每个等待调用独占取消注册，取消观察只取消这个等待。生产调用因已取消而未入场时，驱动先取消等待并在 AssertComplete 中报告原键未访问。驱动每个等待设置 10 秒测试超时，仅作为死锁判错，不参与被测时钟。
2. ReachAsync 先检查点名和释放状态，再检查取消，最后在同一同步区复查释放、取消和访问容量。达到容量时下次访问抛 InvalidOperationException，Order 不增加。到达 Pause 的线性化点同时写 Visit、登记等待者并取走当时所有观察者，锁外完成这些观察任务。到达的观察成功只证明到过该点，另一个释放者可能已经取走业务等待者。Cancel 和 Resume 竞争时由首次移除决定，失败的 Resume 必须抛错。预取消、未到达与已到达后取消的消费次数依次为 0、0、1。
3. [.NET 的 Register](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/System.Private.CoreLib/src/System/Threading/CancellationToken.cs#L121-L133) 可同步回调。注册只在锁外进行。先登记每项的完成源和注册发布标记，回调仅竞争终态并通知完成源，禁止同步等待自身。若终态先于注册句柄返回，发布方立即接管清理。否则由取走者负责清理。完成源启用 RunContinuationsAsynchronously。等待操作返回前须等注册发布完成，再在锁外等待 [DisposeAsync](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/System.Private.CoreLib/src/System/Threading/CancellationTokenRegistration.cs#L69) 清理。完成状态不再保留 context 或取消源。DisposeAsync 同步标记关闭，未到达的观察与仍挂起的业务均以 ObjectDisposedException 结束，重复调用共享同一清理结果，完成时零注册、零等待者。不支持此取消能力的目标仅使用外部驱动并保持包内暂停能力未验证。
4. Resume 只决定终态，不能阻塞等待注册发布。即使等待项已移出表，也须把未完成的注册清理按键保留至清理结束。驱动保存所有 ReachAsync 和观察任务，恢复后先打开注册屏障，再逐个 await 并核对终态。AssertComplete 不等待，先拒绝已释放对象，再检查所有计划命中、所有暂停和观察已结束、注册已清理。失败抛 InvalidOperationException，按点名 Ordinal、序号升序列出未消费或未清理的键，每键一次。通过后才 DisposeAsync。若释放先胜，等所有任务和各次 DisposeAsync 完成，仅查 Snapshot 与测试内部清理计数。释放后除重复释放仅允许 Snapshot。
5. 时钟 Advance 负数为 ArgumentOutOfRangeException，整数溢出为 OverflowException。ScriptedIds 允许空清单，首次读取即耗尽，多个并发领取者按锁内索引分配，不承诺线程顺序。

## 从成熟实现提取验收机制 · 2026-12-23

| 上游发布基线和核读的开发快照 | 采纳与差异 |
| --- | --- |
| [Spring Framework 7.1.1](https://docs.spring.io/spring-framework/reference/testing/testcontext-framework/ctx-management/caching.html)，[DefaultContextCache](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-test/src/main/java/org/springframework/test/context/cache/DefaultContextCache.java) 与 [LruContextCacheTests](https://github.com/spring-projects/spring-framework/blob/6774ccd8e29d35898ef2fa47073e86ade0fc0501/spring-test/src/test/java/org/springframework/test/context/cache/LruContextCacheTests.java) | clearClosesContextHierarchyBottomUp、ensureEvictedContextsAreClosed → T04。复用编译输出，拒绝进程级共享身份和未关闭资源 |
| [dotnet/extensions 11.1.0](https://github.com/dotnet/extensions/releases/tag/v11.1.0)，[FakeTimeProvider](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/src/Libraries/Microsoft.Extensions.TimeProvider.Testing/FakeTimeProvider.cs) 和 [测试](https://github.com/dotnet/extensions/blob/c6f509d560aca7c03cf60cd5105046e029a56594/test/Libraries/Microsoft.Extensions.TimeProvider.Testing.Tests/FakeTimeProviderTests.cs) | Advance_Backwards_ThrowsArgumentOutOfRangeException、TimerCallback_AdjustTimeBackwards_Works → T01。拆开 UTC 和单调经过时间，显式调度替代真实睡眠 |
| [Workers Vitest 1.13.2](https://www.npmjs.com/package/@cloudflare/vitest-plugin/v/1.13.2)，[isolation.test.ts](https://github.com/cloudflare/workers-sdk/blob/ba7384c8d0f4706e5e7ef8543994bd258884ee2f/packages/vitest-plugin/test/isolation.test.ts) 与 [官方隔离范围](https://developers.cloudflare.com/workers/testing/vitest-integration/isolation-and-concurrency/) | 单 Worker 与多 Worker 的独立存储测试 → T04/T05。同文件的测试可能共享存储，按用例隔离键并在下一例开始前证明确实清理 |

## 证据分层与性能裁定

按 [WASM 能力键](wasm.md) 分开记录普通托管、NativeAOT、当前 NetWasm N、workerd、真实供应商。每行包含仓库提交、Design 锁、用例 ID、输入指纹、前置状态、期望、观察值、事件顺序、目标和工具链、清理结果、产物指纹。未运行、环境阻塞、预期拒绝命中、通过、失败、语义不适用分开；负例通过不把目标改为可用。任何版本或输入漂移都产生新行。云端实验只在专用隔离资源和明确预算下执行，未配置时保持未验证。默认所有文档检查零外部服务消费。

T09–T11 的开发机启动、替换与隔离证明在 F25 中单独归档，F29 再接真实模板与工具。F25 每个目标同时要求 T03、T04、T05、T07、T08。T04 在同一宿主复用同一份编译产物，A/B 两条独立轨迹绑定相同产物指纹，核对相同局部键的交错读写和清理后读值。仅按局部键共享字典的变体必须暴露串租户，缺少该证据或用新进程空读替代均不通过。另由 T08 检出同进程复用连接的伪重启。

性能比较只在正确性全部匹配后进行。固定同硬件、宿主、区域、版本、输入、并发数和 I/O，手写直调与模块实现交替 AB/BA，另与最近获准的同配置模块版本比较。独立消费者包括空入口、仅主包、主包与单桥、完整使用。每组 5 对，冷启动每对 30 个新实例，热路径每对预热 100 次再记录 1000 次，模块更大的固定批次以模块值为准。吞吐按有效完成数，延迟用升序 nearest-rank 的 p50/p95/p99，CPU 与等待分列。报告每对原始样本及中位相对变化，不能把不可观测的 GC 或内存填成 0。

初始工程门槛为设计值。功能偏差、超宿主限额、未释放句柄、私有数据串租户、声明可裁剪路径新增未处置的 [AOT 警告](https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/fixing-warnings) 一律阻断。相同配置有已接受基线时，压缩产物增加同时超过 5% 和 8 KiB，或 CPU/热 p95/峰值内存中位增长超过 10%、吞吐下降超过 10%，在独立重跑仍超限则阻止该配置发布。基线为零时要求新值也为零，压缩体积只用绝对门槛。首版记录直调增量和工程基线，不虚报回归率。不可观测项保留原因及替代计数，缺失目标必须的证据时禁止给出该项性能承诺。
