# Kx.Boot · 从一个应用到可解释的静态装配

这是待实现的消费合同。应用作者选择模板，改业务接口、构造器和导出，编译时看到装配结果。已有应用可以只取 [Core](core.md) 或 [Generators](generators.md)。`Kx.Boot` 双目标 net10.0、net11.0，只引用 Core，带唯一 `[assembly: System.Reflection.AssemblyMetadata("Kx.Generation","1")]`。`Kx.Boot.Tool` 是 net11.0 的本地 .NET 工具，命令名 `dotnet-kx`，无 Kx 程序集引用，模板和版本清单是其自身资源。两者都不加载用户程序集进行发现。插件不随 Boot 传递。

## 新建 Shop

在已有工具清单的工作区用 `dotnet tool install --local Kx.Boot.Tool --version <锁定版本>` 安装。没有清单时先执行 `dotnet new tool-manifest`。新工程自带同版清单，换机器先运行 `dotnet tool restore`。以下是验收时要能执行的命令。

```sh
dotnet kx new Shop --starter minimal
cd Shop
dotnet tool restore
dotnet kx build
dotnet run --project src/Shop/Shop.csproj --no-build
dotnet kx test-slice app
dotnet kx explain --format json
```

标准树含 `.config/dotnet-tools.json`、`global.json`（SDK 11.0.101、rollForward=disable）、`Directory.Build.props`、`Directory.Packages.props`、`src/Shop/Shop.csproj`、`src/Shop/Program.cs`、`tests/app/Slice.csproj`、`tests/app/Program.cs` 和 `tests/app/overrides.json`。包版本由工具随包发布的精确版本表按 NuGet 闭区间单值（例如 Version="[2.0.0]"）写入中央管理，禁止浮动版本。首次还原建立托管项目锁，切片和 Worker 的独立锁见下文。标准应用项目如下。切片授权仅在对应测试构建注入。

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net11.0</TargetFramework>
    <OutputType>Exe</OutputType>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>
    <CompilerGeneratedFilesOutputPath Condition="'$(KxReportId)' != ''">$(MSBuildProjectDirectory)/obj/kx/$(KxReportId)</CompilerGeneratedFilesOutputPath>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Kx.Core" />
    <PackageReference Include="Kx.Boot" />
    <PackageReference Include="Kx.Generators" PrivateAssets="all" />
    <PackageReference Include="Kx.Analyzers" PrivateAssets="all" />
    <CompilerVisibleProperty Include="KxSlice" />
    <CompilerVisibleProperty Include="KxSliceKeep" />
    <InternalsVisibleTo Include="Shop.Tests.$(KxSlice).Runner" Condition="'$(KxSlice)' != ''" />
  </ItemGroup>
  <Import Project="../../tests/$(KxSlice)/Roots.props"
          Condition="'$(KxSlice)' != '' and Exists('../../tests/$(KxSlice)/Roots.props')" />
</Project>
```

下面是一整个 Program.cs。正常输出 `order 42` 一行。固定 trace 仅供本地单次调用。实际请求由入口生成或验证 trace，先完成身份与授权，再打开 scope。

```csharp
using Kx.Boot;
using Kx.Core;
using Kx.Generated;

var start = new KxContext("11111111111111111111111111111111");
await using var host = await App.StartAsync(start);
var request = new KxContext("22222222222222222222222222222222");
await using var scope = host.OpenScope(request);
Console.WriteLine(App.Lookup(scope).Find(42));

namespace Kx.Generated
{
    [KxApplication, KxComposition("default"), UseStarter(typeof(StandardStarter))]
    [KxBind("orders", typeof(IOrders), typeof(Orders), KxLife.Scoped)]
    [KxExport("Lookup", typeof(IOrders))]
    internal static partial class App { }

    internal interface IOrders { string Find(int id); }
    internal sealed class Orders(IClock clock, KxContext context) : IOrders
    {
        public string Find(int id)
        {
            context.ThrowIfStopped(clock);
            return $"order {id}";
        }
    }
}
```

## CLI 与模板契约

命令、参数与 slice 名区分大小写。新建名匹配 ASCII `[A-Z][A-Za-z0-9]{0,62}`，排除系统保留设备名。只向当前目录下不存在的同名目录原子创建，冲突时保留原目录。除 build、explain 和 test-slice 显式指定已有项目外，应用命令从模板根执行，要求唯一匹配根目录名的 `src/<Name>/<Name>.csproj`，其他库置于独立同级子目录，禁止猜第一个项目。使用参数数组调用 SDK，向 stderr 输出构建日志。退出 0 成功，2 参数、模板或切片错误，3 还原、编译、工具链、替换不符或运行器失败，4 测试断言失败，5 缺失、损坏或多份报告，130 取消。数据库命令单独按 BT12 分流，执行方的返回值和流由 [Migrations](migrations.md) 定义。

| 命令 | 行为 |
| --- | --- |
| `dotnet kx new <Name> [--starter <name>]` | 缺省 minimal，每次一个模板。只写静态文件，不访问服务、安装全局工具、申请凭证或部署 |
| `dotnet kx build [--project <file>]` | 还原应用再执行 `dotnet build src/Shop/Shop.csproj --no-restore -c Debug`，替换实际名称。应用引用的 Schema 项目先编译。保持声明根选定的 profile，不切换宿主 |
| `dotnet kx test-slice <slice> [--project <file>]` | 所有模板有 app，非 minimal 另有同名 slice。以对应 `tests/<slice>/Slice.csproj` 为入口执行 restore、build 及 `dotnet run --project tests/<slice>/Slice.csproj --no-build --no-restore -p:KxSlice=<slice>`，前两步也传同一属性。禁止选错时回落跑 app |
| `dotnet kx explain [--project <file>] [--format <format>]` | format 仅 text、json，默认 text。重新构建当前应用，以 SDK 输出取本次报告，禁止调用 Main。stdout 只含所选报告。构建失败时仅返回本次诊断，禁用旧文件 |

切片是使用 SDK 默认应用宿主的 net11.0 console，程序集名 `Shop.Tests.<slice>.Runner`，ProjectReference 指向应用，切片显式引用 Kx.Testing。Directory.Build.props 在 SDK 导入早期将空 KxSlice 对应到 KxOutput=production，否则 KxOutput 取通过白名单校验的 KxSlice。按项目设置 `BaseIntermediateOutputPath=obj/$(KxOutput)/`、`BaseOutputPath=bin/$(KxOutput)/`，测试分支另用 `NuGetLockFilePath=packages.$(KxSlice).lock.json`，禁止打包和发布。非空时追加大写 `KX_SLICE_APP` 等常量，始终排除项目的整个 obj、bin 默认文件通配。用户可在该条件下编译替身绑定，沿用生产 KxComposition 的字面 profile（新模板为 default），不得用切片名替换。生产构建不得含测试友元、替身或测试常量。app 在新 host 的两个 scope 调用同一导出，验证每个请求内同一实例、跨请求不同，失败返回非零。切片与 [Testing](testing.md) 使用同一隔离约定。

| starter | 在标准树上的增量与同名 slice 的可见结果 |
| --- | --- |
| minimal | 仅上述文件和 app，零业务外部依赖 |
| web | 引入 Http、Validation、Security、Serialization。将最小项目的 IOrders、Orders 和 Lookup 示例替换为 [HTTP](http.md) 的公开 IOrders 契约、Scoped 实现、OrdersController、App.OrdersSlot、路由绑定和本地输入输出。合法 42 返回 200，未授权不解析控制器 |
| data | 引入 Sqlite、Sqlite.Local、Data、Repositories 及 Local 的 SQLite 依赖。先编译独立 Shop.Schema，以 Scoped 工厂接 IOrderRepositoryImpl，改用 App.OrderRepository(scope) 与 App.OrderRepositorySlot。只在 Local 启动 data 切片，在临时 orders 库写入买家 u1 的 o1，读取、异常回滚后重读。移除最小模板的内存 Orders 和 Lookup |
| worker | 引入 Cloudflare.Runtime、Providers、Providers.Cloudflare，生成事件适配与本地绑定替身，另建 src/Shop.Worker。两事件共享根，取消首个不影响第二个。独立发布按 [W8](wasm.md) 验收 |
| jobs | 引入 Execution、Messaging、Reliability、Resilience 和所需持久化端口替身，注册一步作业。重复投递同键只完成一次 |
| ai | 引入 AI、Harness、Streaming，提供脚本 IModelClient，调用 ChatClient 和 Assistant，断言确定性应答及零外网访问 |

各模板以自身选定的可调用导出进行 app 验收，按下述清单固定直接包与项目边。业务扩展示例在各自领域验收。未绑定的真实存储、认证和供应商不得在生产中静默改成本地替身。

### BT12 模板依赖和数据库命令的所有者

希望手工装配的现有应用只引 Core。需要手动管理启动和停机时增加 Boot，直接调用下方公开的 KxApplicationHost.StartAsync。选择声明式装配时才给声明项目加私有 Generators。标准模板为及早报告误用同时直接选入私有 Analyzers，删除它不应改变正确声明的代码、默认值和生命周期。独立手写路径不能依赖任一插件。CLI 安装在工具清单，测试包留在切片项目。两者都不随应用或 Boot 运行库交付。

模板表每一行只在标准应用引用之上做所列增量，包名统一补 `Kx.`。SDK 和 BCL 自带资产除外，所有 Kx 依赖传递闭包按 [包表](packages.tsv) 逐项递归构造。应用、Schema、Worker 和切片分别核对。不得把全部候选包作为公共 PackageReference 写入 Directory.Build.props。领域的更大样例在独立副本加引用，禁止改大基础模板。以交接内同版 packages.tsv 为准，逐项展开 references 直到叶项。先比直接引用（含 PrivateAssets、项目边、链接源），再比运行时闭包，单列编译插件和外部 SDK 依赖。每种 Shop 都直接引用 Core、Boot、私有 Generators 和私有 Analyzers，再加本表所列同名增量。每个 Slice 只直接引用私有 Testing 和 Shop 项目，经 Shop 获得其公开运行库。除下列边外各项目互不引用。

- data 的 `Shop.Schema` 只引用 Sqlite 和私有 Sqlite.Generator。应用显式引用该项目并按上表加入运行库。迁移工具、分片、路由和投影均需独立选入。Schema 生成不使用应用的编译插件。
- worker 的 `Shop.Worker` 使用 SharpFlare.Sdk/0.2.1、net10.0-netwasm、NetWasm SDK 0.17.1，直接引用 Core、Boot、Providers、Providers.Cloudflare、Cloudflare.Runtime、Cloudflare.Runtime.SharpFlare 及私有 Generators。Shop 正常包含 Business 下的 App、WorkerEntry 和业务源码，Worker 通过 `<Compile Include="../Shop/Business/**/*.cs" Link="Business/%(RecursiveDir)%(Filename)%(Extension)" />` 显式链接同一集合，分别在两个项目生成装配。Worker.cs 直接调用该编译内入口。按 [W8](wasm.md) 发布，不引用 Shop 项目、Program.cs、生成树或切片，无需生产友元。普通事件不需要 Cloudflare.Abstractions、Cloudflare.SharpFlare、Sqlite 或驱动。D1 与 DO 数据库分别在领域副本显式加数据库桥和绑定。
- jobs 只注册单步作业。需要 EX27 的完整调度和分块示例时加 Scheduler、Scheduler.Execution、Batch、Batch.Execution，在应用加 `[assembly: Kx.Scheduler.Execution.DurableSchedules]`。无该标记时持久桥即使传递可见也不能接管本地调度。ai 的脚本模型不引入远程适配器、MCP、检索或持久执行桥。

`dotnet kx db <argv…>` 是可选本地工具的转发入口。命中 db 后先分流，不跑应用项目发现、模板解析、锁还原、报告或 Main。由 [Migrations](migrations.md) 独占 inspect、plan、apply、verify、restore-plan 的参数、协议和执行。Boot、Boot.Tool、所有模板项目和默认工具清单都不引用 Kx.Data.Migrations，Boot.Tool 不包含迁移实现。用户在适用的本地工具清单安装同版本 `dotnet tool install --local Kx.Data.Migrations --version <精确版本>`，即可单独执行 `dotnet tool run kx-db -- <argv…>`。

1. 先按第 2 项检查参数，再在调用者的工作目录执行 `dotnet tool list --local --format json`，捕获并消费其输出。要求成功、JSON version=1，data 中 commands 含完整 `kx-db` 的项目恰有一个，packageId 按 OrdinalIgnoreCase 匹配 Kx.Data.Migrations，version 等于随工具固定的精确 NuGet 版本。兼容根目录和 .config 的 SDK 清单。无匹配、歧义、同名异包或版本不符均退出 2，stderr 给出上述带实际版本的安装提示，禁止自动安装、联网回退或尝试 PATH 上的同名程序。SDK 列表调用失败或 JSON 格式坏按 project 3 verify-sdk。
2. SDK 11.0.101 会消费独立的 `--allow-roll-forward` 参数，即便它位于分隔符之后。Boot 在调用 SDK 前对任何与该字符串 OrdinalIgnoreCase 相等的单个参数返回 2，stderr 为 `kx db 2 reserved-sdk-option`。其余参数包含空串、重复键、空格、第二个分隔符和 --help 均原样顺序转送。不得给 db 添加 Boot 专用参数。
3. 用 ProcessStartInfo.ArgumentList 构造 `dotnet` 的参数数组 `["tool","run","kx-db","--",…argv]`，UseShellExecute=false，工作目录、标准输入输出和错误流均继承。只启动一次，等待并原样返回实际进程退出码，不能重试迁移、解释 SQL、反序列化业务输出或追加 Boot 终态行。无法启动 SDK 时按 project 3 verify-sdk。进程已启动但本地工具尚未还原的错误由 SDK 原样返回，用户在本地运行 dotnet tool restore 后重试。

### BT11 给已有工程增加装配而保留原入口

产品要求。现有单目标工程能在原目录增加 Kx 的编译期装配，并在不运行入口、不开数据库、不发起业务请求的前提下看到实际绑定。故障必须给出发生阶段和修复动作。参照 Spring Boot [依赖管理](https://docs.spring.io/spring-boot/reference/using/build-systems.html)、[FailureAnalyzers](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/main/java/org/springframework/boot/diagnostics/FailureAnalyzers.java#L73-L91) 和 [FailureAnalyzersTests](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/test/java/org/springframework/boot/diagnostics/FailureAnalyzersTests.java#L85-L92)。Kx 的工具从静态报告和子进程状态判断，不在用户进程内加载分析回调。

1. 在仓根安装同版本地工具。保留原入口、目录、程序集名和锁文件。把标准应用 XML 中四个 PackageReference 加入现有 SDK 项目，已使用中央版本管理的沿用中央 PackageVersion，未使用的给每个引用填写候选清单中对应的精确 Version，按单值闭区间写入。保留原目标与 OutputType。按上方示例加入 RestorePackagesWithLockFile 与 CompilerGeneratedFilesOutputPath。仅在应用侧增加 Kx.Generated.App 及其声明，把启动、请求和停机调用接入现有宿主。无切片的已有应用无需添加测试友元、移动源码或调用 new。
2. 显式项目入口只支持当前工作目录内、相对路径给出的一个实际 .csproj。按单个参数传路径，允许空格，不展开 glob，不猜解决方案或多目标。拒绝重复选项、目录、绝对路径、向上越界以及解析链接后越界的项目。用 `dotnet msbuild <file> -nologo -getProperty:TargetFramework,TargetFrameworks,MSBuildProjectFullPath,AssemblyName` 核对路径及 SDK 求值结果。仅接受空 TargetFrameworks 与 net10.0 或 net11.0。路径与参数先验失败或完整求值后目标不符时返回 2。所有 -getProperty 与 -getItem 均在还原前运行，先检查退出码再检查 stdout 的单个 JSON 对象。非零退出即使附有合法 JSON 也判求值失败，零退出但无输出、截断、重复键、类型不符、缺少 Properties 中任一指定字符串或 Items.ProjectReference 数组（含每个项目的 FullPath 字符串）亦同。求值失败返回 3，不执行还原、编译和运行。空的 ProjectReference 数组是有效结果，由目标匹配阶段拒绝。显式 --project 不支持 new 或 db。原有测试工程可照常运行。希望参加切片的已有应用按下文添加同一测试入口。
3. 模板每个变体的首次本地 restore 用 `--use-lock-file` 为本次构建的托管项目图创建锁。对每种切片使用独立的 `packages.<slice>.lock.json`，生产用 packages.lock.json。仅首次创建变体时允许已锁共享引用，须验证其锁未被改写。之后已锁图与发布验收均先检查全图预期锁存在，再以 `--use-lock-file --locked-mode` 还原，核对锁摘要不变。任何部分缺锁、既有锁漂移都不隐式重写。显式项目首次接入由工程维护者用下列首条命令建立并审阅锁，已有锁按原策略显式更新。工具对显式项目始终只做双开关锁定还原，不改写代码、项目文件或锁。Worker 发布项目另走 [W8](wasm.md) 的构建机 `packages.<rid>.lock.json`，restore 与 build 均传 `-p:SharpFlareNetWasmSdkVersion=0.17.1`，锁定还原仍用双开关。托管切片不能代签 Worker 发布。

```sh
dotnet restore "Legacy Shop/Consumer.csproj" --use-lock-file
dotnet kx build --project "Legacy Shop/Consumer.csproj"
dotnet kx explain --project "Legacy Shop/Consumer.csproj" --format json
```

4. 除 BT12 的数据库委托外，工具错误在 stderr 追加唯一终态行 `kx <phase> <exit> <action>`，action 仅为固定标识。参数选错用 `project 2 select-single-project`，清单损坏用 `slice 2 check-overrides`，还原错误用 `restore 3 verify-lock`，SDK 求值失败用 `project 3 verify-sdk`，构建错误用 `build 3 fix-build`，替换不符合用 `slice 3 compare-bindings`，运行器异常用 `runner 3 verify-host`，断言错误用 `runner 4 fix-assertion`，报告无效用 `report 5 verify-generated-output`，显式取消用 `cancel 130 rerun`。运行器日志保留实际进程退出码，能辨认时另记信号和宿主错误。不得把原始输出拼装到报告、终态行或 telemetry。禁止从上次成功文件推断本次结果。恢复时撤下该入口绑定，保留旧宿主和通过旧测试的依赖清单。

**已有应用的切片。** 在调用工具的根目录增加 `tests/app/Slice.csproj`、Program.cs 和 overrides.json。以本页切片 XML 为基准，按应用的程序集简单名替换 Shop，将 ProjectReference 指向原工程。未启用中央版本管理时，另给下方的 Kx.Testing 引用补上同版候选精确版本，如 `<PackageReference Include="Kx.Testing" Version="[2.0.0]" PrivateAssets="all" />`，实际值取候选清单。中央管理时对应 PackageVersion 同样须为精确版本。应用按同名规则引入切片友元、两个 CompilerVisibleProperty 和可选的 Roots.props 导入，路径相对应用项目调整。若旧工程位于根目录，须在应用项目无条件加入 `<ItemGroup><Compile Remove="tests/app/**/*.cs" /><None Remove="tests/app/**" /><Content Remove="tests/app/**" /><EmbeddedResource Remove="tests/app/**" /></ItemGroup>`，按实际新增切片目录逐一排除，已有其他测试项目保持原设置。检查生产和切片的应用 Compile 项后才可在指定切片显式加回 Ports 源，运行器 Program.cs 始终排除。现有 Directory.Build.props 加入本页输出、锁、常量和通配隔离设置，保留原有非测试逻辑。两工程均必须导入这些设置。先显式还原 `dotnet restore tests/app/Slice.csproj --use-lock-file -p:KxSlice=app` 并审阅独立锁，再执行 `dotnet kx test-slice app --project "Legacy Shop/Consumer.csproj"`。切片根相对当前目录固定为 `tests/<slice>`，只认六个已登记名称，缺失即返回 2。用 `dotnet msbuild tests/app/Slice.csproj -nologo -getItem:ProjectReference -p:KxSlice=app` 的 FullPath 确认直接引用恰好一次且规范路径等于目标应用。应用在所选切片的求值结果须与生产的 TargetFramework、AssemblyName 相同。目标不匹配返回 2，不执行运行器。对 Consumer，测试入口明确为 Consumer.Tests.app.Runner。

### BT08 只启动当前切片需要的服务

应用只在测试构建接收 `build_property.KxSlice` 与 `build_property.KxSliceKeep`。生产编译保留全部导出、启动全部无键 hook。测试编译也先完成全部注册的合法性、依赖、循环和寿命检查，按 BT11 保留完整选择报告，随后才从以下种子裁剪可达图。编译器只看原始声明和规范化的组合计划，不检查用户方法体，也不按字符串猜测类型。

| KxSlice | 默认保留的业务入口 |
| --- | --- |
| app | 全部导出与配置预热，用于启动和作用域检查 |
| web | HttpController、HubController 及非 ClientOnly 的 RpcGenerate 服务器所需的导出槽，含所选操作的验证链与准入依赖。静态端点保留对应表 |
| data | 导出服务为已声明 Repository 的接口或闭合 ICrudRepository 实现 |
| worker | CF16 标准 Receipts、Request 导出及已声明的事件分派和消息入口所需槽 |
| jobs | 导出的 IJobScheduler、IJobWorker、IJobStore、IRelay 及已声明的 JobTable、调度和分块入口所需槽 |
| ai | 导出的 ChatClient、Assistant、DurableAssistant 及声明的 AgentTable、ToolCatalog 所需槽 |

1. 以领域声明的绑定符号和对应入口的槽请求选种子，按各域程序集和完整元数据名比对。在测试宿主可选文件 `tests/web/Roots.props` 添加 `<Project><PropertyGroup><KxSliceKeep>warm,orders</KxSliceKeep></PropertyGroup></Project>`。这是既有绑定 id 的补充列表，逗号分隔、无空白、不得重复，仅可来自该根的 selected 项。未知、退让、未选项或空片段拒绝，定位 KxApplication 报 KXBOOT001。属性缺失或空串即不添加。无任何业务入口（只有内部时钟和 hook）也拒绝。每个模板在测试程序中静态调用其规定导出，移除必需声明不得静默改测另一入口。
2. 追加选中的无键时钟，沿已解析依赖边包含所有必需服务、包装层及可达的生命周期槽。选到某配置快照、Store 或 RS14 管道时加入对应预热 hook，再遍历它的依赖直至稳定。未连边的后台 hook 仅在显式保留时启动，不能因同用时钟而逆向激活。按完整拓扑序过滤启动列表，逆序排空。被裁掉的槽不发射，保持未选导出、Slot 属性和根内辅助方法的签名以便编译原有 Main，调用这些入口直接抛 InvalidOperationException，绝不解析。测试代码只调用所选入口，无需为裁剪改写业务源码。
3. 切片编译在同一 Application 源另发一行 `// kx-slice-v1 <base64>`，UTF-8 无 BOM，JSON 顺序为 schema（1）、slice、roots、selected、excluded、hooks。前三个数组分别是包含时钟、手动保留项及预热在内的种子 id、传递可达 id、完整报告中 selected 减去可达的 id，均按 Ordinal 去重排序。最后为实际启动序列。excluded 的原因固定为未从该切片入口可达。生产无此行。工具只对两份完整 kx-report-v1 做 BT11 的替换比对，再用切片完整图从 roots 重算可达集合和过滤后的 hooks。切片记录缺失、多份、错片、错误分区、遗漏显式项或次序不符退出 5。不允许用裁剪掩盖未声明替换。切片 runner 另核对业务与启动计数。

### 模板和切片运行器

每个 `tests/<slice>/` 下包含 Slice.csproj、Program.cs 和 overrides.json。下列片段适用于 Shop 的 app。模板生成时按应用名和切片生成字面量，保留逻辑名 app。切片项目不能靠改名后的旧二进制启动。升级旧模板先修改友元和程序集名，在隔离构建中清掉旧版派生的 obj、bin，再全量重建。

```xml
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net11.0</TargetFramework>
    <AssemblyName>Shop.Tests.app.Runner</AssemblyName>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Kx.Testing" PrivateAssets="all" />
    <ProjectReference Include="../../src/Shop/Shop.csproj" />
  </ItemGroup>
  <Target Name="CheckSliceHost" BeforeTargets="CoreCompile">
    <Error Condition="'$(UseAppHost)' != 'true'" Text="slice.apphost_required" />
    <Error Condition="!$([System.String]::Equals('$(AssemblyName)', 'Shop.Tests.app.Runner'))" Text="slice.invalid_name" />
    <Error Condition="!$([System.String]::Equals('$(KxSlice)', 'app'))" Text="slice.invalid_slice" />
  </Target>
</Project>
```

- `test-slice` 先读 UTF-8 无 BOM 的 `{"schema":1,"replacements":[]}`。所有模板初始为空。每个计划替换的对象只有 service、key、before、after 四项。service、key 使用解释报告的格式，before 和 after 是不同的绑定 id。缺文件、未知字段、重复成员、重复服务键或格式不合法退出 2。先分别用同一源码和生产根的同一 profile 编译生产应用与切片项目图，提取两次各自的新报告，报告损坏退出 5。仅切片图传选中的 KxSlice，生产先验始终不传。两次构建各使用下面 explain 的 --no-incremental、生成开关和独立 KxReportId。读取应用项目目录中与本次 id 对应的产物，不运行生产 Main。两次采集之间应用、声明和依赖输入必须保持一致，校验失败或根名、profile 不符视为报告过期，退出 5。构建 prod 根时两侧都用 prod，包括配置源的选择、检查与预热，禁止回调默认输入工厂作为预检。
- 对两份报告先验引用完整性。每个 selected 的 id 在所属报告中唯一，exports 名唯一，每个导出、hook 和有序 dependency 均指向一项 selected。未选中项不参与解析，同一依赖可在不同参数位置重复。坏报告退出 5。以下比较字符串均用 Ordinal，不等或声明落空一律退出 3，运行器零启动。
  1. 按 (service,key) 分组比较共同选中的 (id,lifetime) 多重集合。发生变化须有唯一声明且两侧各一个 selected，before、after、寿命均须相符。未声明的单侧专用组允许。建立生产到切片的一一映射，键为 (service,key,id)，已声明者换 id，其余保持原键。
  2. 对每个同名导出，经映射后必须指向同一选中项，禁止改指另一组。逐个比较映射内消费者的 dependencies，先按各自报告取目标键，分别滤去仅属该侧的组，再按映射比完整序列，保留次序与重复次数。hooks 同法比较保留项的启动顺序。即使 selected 集合未变也不能在切片偷偷更换 Primary。无键 IClock 同时有多项 selected 时，两侧必须保留同名无键 IClock 标量导出，供 v1 查证内部时钟选择，缺少时拒绝比对。普通生产启动无此附加限制。
  3. 相同 id 的实现体变化不能声称已验证替换。T10 另跑生产与测试各自的行为断言。给应用增加专用编译文件时，按切片名硬编码路径，例如应用在 KxSlice=ai 时 `Compile Include="../../tests/ai/Ports/**/*.cs"`，测试项目 `Compile Remove="Ports/**/*.cs"`，保证只在一个程序集中编译。
- 仅在通过先验后用表中 `dotnet run` 执行切片。Runner 在所有断言与清理结束后以 UTF-8 stdout 输出唯一的 `KX-SLICE-V1 <slice> passed` 或 `KX-SLICE-V1 <slice> failed` 末行，分别立即退出 0 或 1。只允许该保留前缀出现一行，结尾 LF 或 CRLF，前面可有普通日志。工具分别返回 0 和 4。包括未执行检查、用例失败和清理失败在内的既定测试失败均走 failed/1。未能启动、信号退出、无完成行、重复、错片、乱码、裸 CR、截断或退出码不配对均返回 3。显式取消优先返回 130。实际断言失败必须经过清理并写 failed 行。流程被中断而未能生成合格记录仍归运行器故障。详见 [Testing 的 T10、T11](testing.md)。

## 公开签名

除生成成员外，命名空间 Kx.Boot。特性均为 public sealed、目标 Class、Inherited=false，构造参数对应首字母大写只读属性。可选具名属性 get/set，默认 null。Type 仅作声明输入。没有运行时反射路径。

BT02 单列外部标记夹具。仅这一组额外编译程序集 Kx.Configuration，带唯一 Kx.Generation=1，命名空间 Kx.Configuration。两个 public sealed Attribute 都用于 Class 且 Inherited=false。`UseSettingsAttribute(Type root)` 可重复，属性 `Type Root { get; }`。`ConfigRootAttribute(string name)` 不可重复，属性 `string Name { get; }`。在 App 添加 `[Kx.Configuration.UseSettings(typeof(Plain))]`，Plain 是同项目无 ConfigRoot 的普通 sealed class。按原声明先拒绝非法类型，不访问 Binder、Store 或配置源。修复此夹具时撤去 UseSettings，真实有效标记与生成调用在 CFG10 联合复验。无配置声明的模板不引用此包。

| 标记构造 | 允许位置及参数 |
| --- | --- |
| `KxApplicationAttribute()` | 与 KxComposition 同标顶层 internal static partial class Kx.Generated.App，每程序集唯一。普通 KxComposition 根可共存 |
| `UseStarterAttribute(Type starter)` | 根，可重复。只读取指向的具体静态类及其直接特性，允许编译好的公开引用 |
| `KxStarterAttribute(string id)` | 静态类，仅一次，命名按 DI id |
| `StarterDefaultAttribute(string id, Type service, Type implementation, KxLifetime lifetime)` | Starter，可重复。具名 `string? Key`、`string? Profile`。服务和实现遵守 KxBind 约束 |
| `UseServiceAttribute(Type service, Type implementation)` | 根，可重复。闭合、无键、Scoped，仅本编译 [Aop](aop.md) 的 KxProxy 接口和可见具体目标。导出仍显式 KxExport |

```csharp
public static class StandardStarter { }
public sealed class SystemClock : IClock {
    public SystemClock();
    public long UtcNowUnixMs { get; }
}
public enum KxHostState { Starting = 0, Ready = 1, Draining = 2, Stopped = 3, Failed = 4 }
public interface IKxLifecycle {
    ValueTask StartAsync(KxContext context);
    ValueTask StopAsync(KxContext context);
}
public sealed class KxApplicationHost : IAsyncDisposable {
    public static ValueTask<KxApplicationHost> StartAsync(KxContext start,
        KxSlot<IClock> clock, IReadOnlyList<KxSlot<IKxLifecycle>> hooks);
    public KxHostState State { get; }
    public KxRoot Root { get; }
    public IClock Clock { get; }
    public KxScope OpenScope(KxContext context);
    public KxScope OpenScope<T>(KxContext context, KxSlot<T> input, T value) where T : class;
    public ValueTask StopAsync(KxContext stop);
    public ValueTask DisposeAsync();
}
```

以上为签名记法。StandardStarter 固定 `[KxStarter("standard")]` 和 `[StarterDefault("clock",typeof(IClock),typeof(SystemClock),KxLifetime.Singleton)]`。SystemClock 返回 UTC Unix 毫秒，受测目标必须证明时钟能力，宿主可提供同键 Singleton IClock 覆盖。最小应用生成的唯一新调用为 `internal static ValueTask<KxApplicationHost> App.StartAsync(KxContext start)`，静态传递槽给以上公开方法。手写根可直接调用公开方法。手装时 hooks 按传入次序启动，由调用方给出满足依赖的顺序。Root 与 Clock 均只读借用，入口不得释放。Clock 返回启动时从本根无键 Singleton 槽解析的同一实例。建路由、Hub 方法表、RPC 服务端及准入表时统一传 host.Clock，切片覆盖随该根生效，不额外构造时钟或开请求 scope。借用限 host 生存期内。空引用参数抛 ArgumentNullException。

## 从声明到一次装配

1. Boot 与 Core 共享规范化值模型。仅显式标记激活。先收齐本 profile 的用户 KxBind、KxProvide、UseService 与 [Configuration](configuration.md) 的 UseSettings，后处理所有 Starter。声明类型、键、ID 依 [Generators](generators.md) 比较。重复导入同一类型幂等，同 id 指向不同类型失败。Profile 不匹配的候选不进入图。取消导入即取消整组默认值。
2. 对每个精确闭合类型和 Key，出现任何显式绑定时，该组所有默认项退让。多个用户项按 [G15](generators.md) 解析单值和集合，若有唯一 Primary 只改变单值选择。无显式项则仅允许一个有效默认。选中后统一校验 id、图和寿命。用户工厂抛错、校验失败、服务不可用时均不回落。例中增加 `[KxBind("testClock",typeof(IClock),typeof(DemoClock),KxLife.Singleton)]` （应用自有无参 DemoClock 实现 IClock）即令 clock 退让，加 `Key="backup"` 则不影响无键时钟。属性或源文件次序不参与选择。
3. UseService 自动提供具体目标与接口代理，具体目标不导出。代理依赖目标、IClock、显式策略和各领域原始标记推导的策略。[CA11](cache.md) 的缓存策略按 Region 要求 ICache 绑定。仅应用显式安装 Kx.Cache.Memory 并标记 `[assembly: Kx.Cache.UseMemoryCache]` 才引入该 Region 的内存默认项，用户同键绑定优先。未选内存默认且没有用户绑定时报 KXDI001，普通 Boot 使用者不需要缓存包。已有同服务用户绑定视为冲突，不把直接目标静默冒充代理。自动绑定 id 按服务的完整元数据名 Ordinal 升序从 0 编号为 `service.N`、`target.N`，被用户占用按 KXDI006 拒绝。共享目标类型只生成首个目标槽。UseSettings 提供 Scoped 快照及单例预热。按配置前缀 Name 的 Ordinal 从 0 编号 N，按需合成 `settings.N.source`、`settings.N.store`、`settings.N.snapshot`、`settings.N.warm` 和 `settings.N.check`，显式来源和检查器保留用户 id，占名报 KXDI006。按 CFG10 先选同键唯一单例 IConfigSource，再选同键唯一单例 ConfigProfiles，后者仅调用 Select(生产编译根的 profile)。同级歧义不以 Primary 消解。无键显式 IConfigCheck<T> 同样唯一。预热按实际依赖排序，导出须 KxExport。CFG11 的 InspectSettings_NAsync 与正式启动在不同根取同一计划的来源和完整检查链，不启动预热。手写声明无需 Boot。
4. 完整计划追加无键 IClock、所有无键 IKxLifecycle 为内部可达根，切片按 BT08 裁剪，不产生公开导出，均须 Singleton。所有运行库调用按使用到的 v1 签名核对。Core 发槽和导出，Boot 的 Application 角色只发启动成员与报告注释，直接引用同一 partial 根的嵌套槽。编译失败即撤销联动输出。生成器不监听配置变化。新增业务模块通过应用侧 Starter、明确的包引用与用户源码声明完成。
5. 仓库见 [Repositories](repositories.md)。在 App 上导出 `[KxExport("Request",typeof(RequestResources))]`，以 `[KxProvide("request",KxLife.Scoped)] internal static RequestResources Missing() => throw new KxException(new KxError("core.input_missing","Request resources required."));` 声明缺省关闭的槽。事件入口创建只读、不可释放的 RequestResources，向调用级 HTTP、Hub 等入口传 `ctx => host.OpenScope(ctx, App.RequestSlot, resources)`。核验成功才以当前身份注入门面。仓库的 scoped 工厂经构造参数取该门面，物理连接或宿主句柄由事件持有人在流、scope 全部结束后释放。禁止在根上缓存请求门面、凭证或首个请求的委托。

选中相应领域才向 Core/Composition 追加下列接线，均在 App 内，不向 Boot 包增加领域引用。Boot 读取原始声明，提交同一根的 CompositionInput。Core 发根内方法与槽，Application 继续只发启动与报告。与现有成员冲突按 KXGEN003 拒绝辅助方法，保持原有导出占名 KXDI006。

- VAL09 按操作、业务参数序号和 DTO 的确定顺序连接对应的 Scoped 校验链，声明相同的 RPC 双桥共用同一链。按传输契约发 CreateHttpRoutes、CreateHubMethods 和每个接口的 Create&lt;接口名&gt;HttpServer、Create&lt;接口名&gt;SignalRServer，仅在对应角色选中时构造。由生成代码按签名传递静态 ValidateHttp_N、ValidateHub_N 或 ValidateRpc，调用者无需按位置传同型委托或手工转型。SEC10 的期望清单取契约声明方 AccessRules.Export()，按实际传输表投影后执行 AccessManifest.Check，未核对通过不得发布候选入口，不改旧表。按声明生成的当前编译单元列入 Requires，跨程序集只检查公开门面。控制器、仓库及请求验证链绝不在建表时解析。
- 同操作唯一 local 验证器、同 Region 的显式缓存及其所需 codec 都先检查独占性，再考虑默认实现，重复报 KXDI002。CA11 的失效策略使用唯一无键单例 ICacheEvictionSink，缺省在组合根合成空接收器。RS14 按方法声明的名称取得唯一同键单例 Options，缺省用 ReadOnly 三次或 Never 一次，显式整项替换。按 Name 的 Ordinal 从 0 编号合成 resilience.N.options（无显式项时）、resilience.N.pipeline 和 resilience.N.warm。以无键单例时钟、IResilienceTimer 和 IJitter 在启动期构造同键单例 ResiliencePipeline 并按 IResiliencePipeline 注入，Never 次数不为 1 拒绝就绪。排空后 StopAccepting。缺依赖 KXDI001、歧义 KXDI002、占名 KXDI006。不为未声明调用添加重试。显式策略只读应用声明，不扫描已生成代理。

### 给业务包提供一个可替换的默认值

业务作者可把下列类型置于独立类库。其内部只需要 Core、Boot。使用方引用该库后，在 App 加 `[UseStarter(typeof(ShopStarter))]`。随后构造参数 `ILabels labels` 就能解析。若同时加 `[KxBind("custom",typeof(ILabels),typeof(ShopLabels),KxLife.Scoped)]`，ShopLabels 会代替默认实现。没有消费方时即使已选 Starter 也不构造实例。

```csharp
public interface ILabels { string Order { get; } }
public sealed class EnglishLabels : ILabels { public string Order => "order"; }
[KxStarter("shop")]
[StarterDefault("labels", typeof(ILabels), typeof(EnglishLabels), KxLifetime.Singleton)]
public static class ShopStarter { }
```

引入异步预热时另用 `[KxBind("warm",typeof(IKxLifecycle),typeof(WarmCatalog),KxLife.Singleton)]`。WarmCatalog 只依赖无请求状态的服务，在 StartAsync 刷新目录，在 StopAsync 释放主动订阅，其依赖仍由根释放。切勿在静态字段中取得首个用户的目录、上下文或连接。

## 启停、失败和诊断

- 每次 StartAsync 建新 root，在匿名启动 scope 解析时钟及 hooks。入参先快照，拒绝非 Singleton、重复槽或解析到同一 hook 实例，手写路径报 `boot.invalid_start`。不允许带身份的启停上下文。带身份 start 报 boot.invalid_start，带身份 stop 报 boot.invalid_stop，均在创建或改变 host 前拒绝。以上 boot.* 为 Retryable=false 的 KxException。生成路径将 hook 按依赖优先、无依赖冲突时按 id 的 Ordinal 拓扑排序。构造不做 I/O。时钟解析后、每次回调前和发布前检查停止条件，顺序等待 StartAsync。启动 scope 成功释放后才进入 Ready。仅持有技术 trace、时钟和 root 拥有的 hooks。仅 Ready 可开新 scope。
- 若启动失败，不发布 host。关闭启动 scope，逆序 Stop 已成功 Start 的项，最后释放 root。部分启动未成功的 hook 自行补偿。回滚用同 trace、新匿名无取消上下文。启动原错在前。清理均逐项尝试，单错原样，多错按实际发生顺序 AggregateException，不展开原有聚合。
- StopAsync 在短同步区内先登记共享停止任务，再以 Root.DrainAsync 关闭入口，随后发布 Draining 并退出同步区。已发出的借用根也不能再开域。首个 await 前完成上述动作。等待所有旧 scope 关闭，随后逆序等待 StopAsync，再释放 root。调用者先汇合自身工作，不允许从活跃 scope 内等待停机。停机上下文传给每个回调，取消不得跳过资源清理或提前释放在用根。DisposeAsync 使用原启动 trace 的新匿名上下文。重叠停止共享同一 Task，完成后再调为空操作。成功进入 Stopped，失败进入 Failed，均不可重启。停止后的 host.OpenScope 抛 ObjectDisposedException。无定时器、信号注册、强制中断或全局退出钩子。强停恢复依靠持久记录。
- Boot 独占六条 Error。KXBOOT001 定位缺少组合根、非法 App、非法切片保留项、空业务入口或被占用的 StartAsync。002 定位非法或重名 Starter、非法默认项。003 定位同键多个有效默认并列出候选 id。004 定位非法时钟或生命周期寿命。005 定位 UseService、代理策略声明或阶段冲突。006 定位非法 UseSettings。跨程序集错误定位本地导入。缺失或歧义依赖仍报 KXDI001/002，领域自身已有诊断优先。未启用插件时模板缺启动成员会编译失败。
- 报告只记录静态装配结果。v1 以完整计划为准，测试编译另按 BT08 输出实际入口的可达子图。同一注册的包装层使用相同 id，报告将其合并为一行，依次列实现及各层从内向外的附加依赖，不列首参包装自身的边。构造计数、作用域身份和请求执行轨迹只在运行切片核验。Application 源含固定单行 `// kx-report-v1 <base64>`，负载为 UTF-8 无 BOM JSON。固定字段序 `schema`（1）、`root`、`profile`、`bindings`、`exports`、`hooks`。bindings 按 service、key（null 优先）、id、source 的 Ordinal 排序，项依次为 `id,service,key,lifetime,source,decision,dependencies`。类型为 `程序集简单名/完整元数据名`，闭合实参按顺序用方括号和逗号递归追加，lifetime 取枚举名。source 为 user、service、settings 或 Starter id，自动接线的策略及验证链归 service，decision 取 selected、overridden、profile-mismatch、unreachable。dependencies 为依赖 id 数组，按参数和集合解析顺序。未选择项为空数组。合成的生命周期 hook 依赖其预热的 Store 或管道，令切片可复算。exports 为按名字排序的 `name,id` 对象数组，hooks 为启动次序 id 数组。内建 Context 不对应注册，省略此依赖。Starter id 禁用 user、service、settings，以免混淆来源。排除路径、时间、输入值、凭证、SQL 和用户异常。报告不进入运行时常量。
- explain 通过 `dotnet build <file> --no-restore --no-incremental -p:EmitCompilerGeneratedFiles=true -p:KxReportId=<id>` 请求 SDK 落盘。每次生成一个 32 位小写十六进制 id，仅接受未存在的输出目录。应用工程按上方 XML 在本项目设置 CompilerGeneratedFilesOutputPath，末尾无斜杠。不得在命令行给所有引用项目传递同一个绝对输出目录。只读本次应用的 Boot.Application hint 注释，检查 schema、根、唯一性、排序和引用完整性。零份、多份、损坏均失败。文本模式按相同顺序列出决策及依赖，JSON 输出原规范字节加 LF。编译器插件不得自行写盘。

以下是 minimal 的 explain 预期。键顺序固定，JSON 不缩进，字符串中的控制字符、引号、反斜线分别以小写十六进制 Unicode 逃逸、反斜线引号、双反斜线编码。覆盖时保留退让行，orders 的依赖改成 testClock。

```json
{"schema":1,"root":"Kx.Generated.App","profile":"default","bindings":[{"id":"clock","service":"Kx.Core/Kx.Core.IClock","key":null,"lifetime":"Singleton","source":"standard","decision":"selected","dependencies":[]},{"id":"orders","service":"Shop/Kx.Generated.IOrders","key":null,"lifetime":"Scoped","source":"user","decision":"selected","dependencies":["clock"]}],"exports":[{"name":"Lookup","id":"orders"}],"hooks":[]}
```

## 研究与独立消费

固定 Spring Boot 4.2.1 的 [条件判断](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot-autoconfigure/src/main/java/org/springframework/boot/autoconfigure/condition/OnBeanCondition.java#L191) 和 [正反序测试](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot-autoconfigure/src/test/java/org/springframework/boot/autoconfigure/condition/ConditionalOnMissingBeanTests.java#L64-L81) 暴露按注册先后判断的差异，故 BT03 固定分组后统一退让。[SpringApplication.run](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/main/java/org/springframework/boot/SpringApplication.java#L293) 和 [就绪顺序测试](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/test/java/org/springframework/boot/SpringApplicationTests.java#L626) 约束 BT04。Framework 7.1.1 [生命周期实现](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/context/support/DefaultLifecycleProcessor.java#L384) 和 [失败清理测试](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/test/java/org/springframework/context/support/DefaultLifecycleProcessorTests.java#L109) 转 BT05。

2026-12-23 本地 SDK 11.0.101、Roslyn 程序集 5.12.0.0。两个独立增量生成器分别写入早期和普通类型、按名称读取两类。交换顺序后均只读到早期类型，用户方法体引用普通类型的最终编译均零错误。另用两个异步释放器在 Task.Yield 后抛错，业务先抛 body，嵌套 await using 依次释放 last、first，最终只见 first，InnerException 为空。故启动失败路径须显式保留原错。上述实验没有构建或执行 Kx。另从本文提取最小 Program.cs 交给 CSharpSyntaxTree.ParseText，语法诊断为 0，标准项目 XML 解析根为 Project，未做候选包语义绑定。BT10 分别验证无插件手装、实际插件模板和本地工具，F29 单列跨包消费。
