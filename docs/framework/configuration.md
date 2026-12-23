# Kx.Configuration · 按调用固定版本的强类型配置

`Kx.Configuration → Kx.Core`。Worker 部署配置、环境覆盖与功能开关共用一次不可变快照。密钥只有名称进入配置对象，值由实际调用方按需读取。可选 `Kx.Cloudflare.Configuration → Kx.Configuration + Kx.Cloudflare.Runtime + Kx.Core`。不引入文件监听、环境变量全表扫描、反射绑定、全局当前租户或强制 Validation 依赖。

## 公开签名与构造

以下为 `Kx.Configuration` 的公开 API 摘要。可空引用开启，集合在输入处防御性复制并向外只读。

```csharp
public sealed record Setting(string Key, string Value);
public sealed record ConfigInput(long Revision, IReadOnlyList<Setting> Defaults,
    IReadOnlyList<Setting> Profile, IReadOnlyList<Setting> Environment);
public sealed record ConfigSnapshot<T>(long Revision, T Value);
public sealed record SecretRef(string Name);
public interface IConfigSource {
    Task<ConfigInput> ReadAsync(KxContext context);
}
public interface IConfigBinder<T> {
    T Bind(IReadOnlyDictionary<string,string> values, KxContext context);
}
public interface IConfigCheck<T> {
    bool Accept(T value, KxContext context);
}
public interface IConfigStore<T> {
    ConfigSnapshot<T> Capture(KxContext context);
    Task<ConfigSnapshot<T>> RefreshAsync(KxContext context);
}
public interface ISecretSource {
    Task<TResult> UseAsync<TResult>(SecretRef reference,
        Func<string,KxContext,Task<TResult>> use, KxContext context);
}
public interface IFeatureFlags {
    bool Enabled(string name, KxContext context);
}
```

- 公开密封类 `FixedConfigSource(ConfigInput input) : IConfigSource` 与 `ConfigStore<T>(IConfigSource source, IConfigBinder<T> binder, IClock clock, IConfigCheck<T>? check = null) : IConfigStore<T>`。静态源和 Store 只接收部署级匿名上下文刷新，带身份刷新报 `configuration.scope`。请求作用域捕获一次快照，后续只传该快照。配置校验接入 Validation 时由应用实现 `Accept`，将 `Validate(...).IsValid` 转为布尔。
- `SnapshotFlags(IReadOnlyDictionary<string,bool> flags, IClock clock) : IFeatureFlags` 使用捕获快照中显式标为功能开关的 bool 值，键为完整配置路径。未命中返回 false。动态按租户规则在调用方独立实现接口，禁止以开关代替授权。
- 宿主桥命名空间同包，下述两个类均为 internal sealed，只由 WorkerSources.Create 构造。`WorkerConfigSource(ICfEnvironment environment, ConfigInput baseline, IReadOnlyList<string> variableNames, IClock clock) : IConfigSource` 要求 baseline.Environment 为空，按 ordinal 顺序逐一 await `ReadVariableAsync(name, context.Cancellation)`，缺失返回 null 便忽略该键。部署时提供递增 Revision，绑定集只能在新部署改变。Worker 的 source 与 store 均限一次入口调用，在同一 I/O 作用域内读取；只可复用不含宿主对象的 baseline。不得把绑定句柄放入实例级缓存。
- `WorkerSecretSource(ICfEnvironment environment, IReadOnlyList<string> allowedNames, IClock clock) : ISecretSource` 仅使用 `ReadSecretAsync(name, context.Cancellation)`。名称须在部署清单中，匹配 `[A-Z][A-Z0-9_]{0,63}`，区分大小写，值为 null 或空串报 `configuration.secret_missing`，不调用委托。回调至多一次，返回前释放本地引用。禁止把值放进快照、错误、日志、缓存或回调返回值。托管 string 无清零保证，此接口限定使用范围，无法隔离恶意同进程代码。[Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/) 与普通变量都可经 env 读取，因此分流取决于**部署清单**，不能在运行时靠值推断。变量清单与秘密清单相交直接拒绝装配。

## 输入、转换与发布

1. 三层由低到高覆盖，先 Defaults，再 Profile，再 Environment。前两层使用 `[a-z][a-z0-9]*` 点分路径，列表位置是独立十进制段，从 0 连续到 255，无前导零。环境键以 `KX__` 开头，余下仅允许大写 ASCII 字母数字段或索引段，以 `__` 分隔，转 ASCII 小写并换成点分。规范化后的键最长 128 ASCII 字符。每层内部重复、空段、非法字符报 `configuration.key`。按 ordinal 排序检查，每层至多 1024 键，单值至多 4096 UTF-16 单元，三层值合计上限 65536 单元，超限报 `configuration.limit`。
2. 覆盖单位是标量或完整列表。较高层提供某列表的任一元素时丢弃较低层该列表的所有元素，较高层从零重新校验连续性，缺口报 `configuration.index`。覆盖实现先按首个数字段截取列表前缀，整层一次移除旧成员，再写本层。标量与成员混用、未知键或绑定后仍有未消费键报 `configuration.unknown`。只转换胜出的值。空字符串是显式值，字符串保留原样，不插值、不做隐式 trim。其他标量空串报 `configuration.format`。
3. 声明 `[ConfigRoot("app")]` 的单一公共构造器不可变 sealed record 使用参数标注 `[SettingKey("limit")]`，键逐层拼接。支持 string、bool（仅 `true`/`false`）、int、long（`-?(0|[1-9][0-9]*)`，checked，溢出也报 format）、非 flags 枚举（成员名 ordinal）、递归嵌套不可变 record 和 `IReadOnlyList<TScalar>`。列表缺失时使用空只读集合。缺失标量先用声明默认值，再对 nullable 参数传 null，否则报 `configuration.missing`。嵌套对象始终递归构造。枚举走静态 switch。`[SecretName("API_KEY")]` 参数必须是 SecretRef，仅生成名字，不消费输入键。`[Feature]` 参数同时要求 SettingKey、bool 与默认 false。属性均为对应 `Attribute` 后缀的 public sealed 类型，构造参数 string 保存为只读 `Name`，Feature 无参。
4. Kx.Generators 的 Configuration 特性为每个顶层非泛型根生成同命名空间 `internal sealed <Type>Binder : IConfigBinder<Type>`，附 `IFeatureFlags Flags(ConfigSnapshot<Type> snapshot, IClock clock)`。角色 Binder，构造调用按声明顺序，诊断按位置序。非法或重复键和密钥/变量冲突为 `KXCONFIGURATION001`，循环、开放类型、嵌套列表或非唯一构造器为 `002`，非法 secret/feature 类型或默认值为 `003`，后两项沿用同前缀。名称和键的编译期语法与运行时一致。生成器只读用户符号，手写实现必须遵循同样的转换和只读约束。
5. Store 初态 Empty，Capture 报 `configuration.unavailable`。RefreshAsync 在临时局部完成读取、合并、绑定、check，再进入短同步区复核正数 Revision 大于当前值并交换单个快照引用。重复、过期或小于 1 报 `configuration.stale`，并发时较晚完成的旧值不能覆盖新值。验证拒绝报 `configuration.invalid`。失败和取消保持旧引用。Capture 在同一同步区读引用，区内无 await 或用户回调。单线程宿主用不可重入同步段，普通 .NET 用私有锁。对外错误只含常量消息，源 I/O 异常归 `configuration.source`（仅明确瞬态可重试），check 或 bind 抛出的未分类异常归 invalid。密钥使用回调的错误一律剥离原消息，归 `configuration.secret_use`，不得自动重放回调。停止检查按下文的时钟归属执行。成功提交不回滚。
6. 刷新成本 O(n log n + 输入字符数)，按层预建前缀集合，扫描旧键一次。热读 Capture 与旗标字典查询不访问宿主。使用固定 ASCII 转换与静态构造，避免 Culture、运行时类型激活及正则引擎。当前 NetWasm 验证只读集合、字典、取消和静态构造，任何缺项阻断对应适配资格。

## 从装配到版本交接

**所有权。** 普通进程按部署作用域持有 Store，FixedConfigSource 在构造时复制三层，Store 在每次 ReadAsync 完成时复制一次。源必须保证列表从返回到复制完毕都不可变，不能用运行中的可变字典作为替身。null 层、空引用条目、null 键值或非法 UTF-16 直接归 `configuration.input`。Binding 成功仅发布不可变对象图，手写 binder 返回 null 归 invalid。快照引用本身就是调用持有的版本，无订阅器、回收回调或 IDisposable。请求先 Capture 再由同一对象派生 Flags，直到最后一个流项和清理完成才放弃引用。Flags 复制 Ordinal 键值表，拒绝无效路径与重复项，Enabled 先检查停止条件。显式传入非空但未登记的键返回 false。

**Worker 装配。** 两个独立构造器无法看到彼此清单，故在桥包增加唯一公开装配入口，两个具体实现及其构造器改为 internal。生成器只能诊断静态声明中可见的冲突，部署清单必须再次验证。

```csharp
public static class WorkerSources {
    public static (IConfigSource Config, ISecretSource Secrets) Create(
        ICfEnvironment environment, ConfigInput baseline,
        IReadOnlyList<string> variableNames, IReadOnlyList<string> secretNames, IClock clock);
}
```

Create 先复制清单与基线，检查环境层为空、两表各≤1024、按各自语法检查名字并拒绝表内重复和表间交集。装配失败抛 ArgumentException，消息无原值，宿主调用为零。入口以匿名上下文加载一次，校验通过再开放服务，凭据仅在已获准的业务路径按当前入口的 Secrets 解析。环境端口由入口借出，最后一次回调及其异步清理返回后归还，两个 source 均不拥有环境。变量和秘密读取遇到 CfPortException 均在复查原停止条件后重建 `new KxException(new KxError("configuration.source","configuration.source",false))`。即便是 cloudflare.transport，Observation 也只描述提交情况，不能从 NotSubmitted 推断瞬态。未分类宿主读取异常按同一静态 source/false 处理。回调成功后即使外层刚取消也交还既得结果，不把已完成副作用报告成未调用。回调抛错时以原调用上下文重新检查停止条件，真实取消或截止优先，否则丢弃异常和内部信息并抛 secret_use。切换部署以新入口的绑定和版本成对切换，旧调用不跨环境重取密钥。

**时钟归属。** Store、两个 Worker 源与 SnapshotFlags 在各自操作入口用注入的 IClock 执行 `context.ThrowIfStopped(clock)`。Store 在 ReadAsync、合并、Bind、Accept 每一步之前与正常或异常退出时复查。Worker 在每次宿主读取前后（含异常）和启动秘密回调前复查，回调结算遵守上段。无时钟的 FixedConfigSource、无参生成 Binder 及无时钟的手写 Bind、Accept 在入口先执行 `context.Cancellation.ThrowIfCancellationRequested()`，固定源再检查匿名身份。直接使用它们时由调用者在操作前后复查截止，禁止隐式改读系统时钟。

**发布顺序。** 只有原调用实际停止才传播取消或截止。受信 IConfigSource 抛出的 KxException 若为 configuration.input、limit、key、scope 或 source（均带 configuration 前缀），保留代码，用完整代码重建静态消息，仅 source 可沿用 Retryable 位。其余源异常一律为 source/false，禁止附带原始异常或自动重读。候选完整验证后，在进入同步段前最后复查截止，段内先检查取消、再比版本、交换引用。以最后一次通过停止检查为提交许可，之后不撤回。相同 Revision 的并发候选仅首个成功，重读失败与验证失败按发生顺序先于 stale。

**跨部署切流。** Worker 的请求级 Store 初始为空。发布器先在候选环境完成装配、绑定和校验，再按部署目标串行放行。所有发布者在同一控制面临界区重读活动部署，仅允许更大的正 Revision，否则报 configuration.stale 且不切流。以一次条件替换切换指向已准备就绪的不可变记录（Revision、模式、基线、绑定版本及入口）的活动指针。并发替换失败须重读再判，明确失败保留旧记录，结果不明先核对活动指针再放行后续发布。请求在入场时固定一个部署，不跨版本借环境。DTO 的 Version、配置模式版本和数据 Revision 独立，旧模式升级在部署端用逐版显式键映射重新生成基线，再跑完整绑定与校验。缺映射、未知模式或 Revision 已用尽则停止发布，禁止回绕到 1。

## 配置载体与绑定示例

配置输入由受信任的部署源提供，禁止 HTTP 调用者直接提交 ConfigInput。默认入口传递 `IConfigSource`，无需 JSON 引擎。需要导入文件、对比旧部署或运行可复现测试时，应用组合根以独立静态 `Kx.Serialization.IJsonCodec<ConfigFile>` 接入。固定该输入契约的 TypeId 为 `kx.configuration.input`，Version 为 1，由部署清单选择，禁止从正文查类型。Kx.Configuration 不引用 Kx.Serialization。DTO 放在应用或验收消费者中，不加入配置运行时包。

```csharp
public sealed record ConfigPair(string key, string value);
[Kx.Serialization.KxJson("kx.configuration.input", 1)]
public sealed partial record class ConfigFile(ConfigPair[] defaults, ConfigPair[] environment,
    ConfigPair[] profile, long revision);

[ConfigRoot("app")]
public sealed record AppSettings(
    [SettingKey("limit")] int Limit,
    [SettingKey("nested")] Options Nested,
    [SecretName("API_KEY")] SecretRef ApiKey,
    [SettingKey("live"), Feature] bool Live = false);
public sealed record Options([SettingKey("values")] IReadOnlyList<string> Values);
```

1. 导入允许最大 1048576 字节、深度 3（根对象、数组、键值对象）的严格 UTF-8，禁止 BOM、重复属性、尾随内容、注释、非标量 Unicode。四个顶层字段、每对的 key/value 均为必填、区分大小写、不可为 null。未知 JSON 成员在部署源适配器预检拒绝，不能依赖通用 DTO 读取器跳过它们。revision 的 JSON 类型为字符串，最短十进制正整数且 ≤ 9223372036854775807。三个列表必须是数组，即使为空也必须出现，禁止先读入字典静默消去重复项。键和值都保留字符串形状，因此 `"5"` 可绑定为 int，JSON 数字 5 直接拒绝。不把字符串 `"null"` 或 `"${OTHER}"` 当作指令。拒绝载体语法、结构和 revision 表示错误时报 `configuration.input`，超过字节或集合预算报 `configuration.limit`。在适配器中先检查字节数，随后验证单个 JSON 值、对象成员和类型，最后检查集合与字符串预算。Revision 的并发和过期判定仍归 Store。
2. 文件读取后映射为 `ConfigInput(file.revision, Copy(file.defaults), Copy(file.profile), Copy(file.environment))`，其中 Copy 保序逐项复制成只读 Setting 列表。安装前检查环境变量白名单和密钥名互斥，未登记的环境名报 `configuration.key`。仅离线消费者可使用文件中的 environment。部署 Worker 文件要求 environment=[]（非空报 configuration.input），实际覆盖值从 ICfEnvironment 读取，永远不把生产绑定值写回文件。只允许导出人工构造、已脱敏的测试输入，禁导出快照、已解析密钥、回调和绑定对象。
3. 可复现夹具写入时先按原始 key 的 ordinal 顺序排序各层，属性按线名 ordinal，紧凑 UTF-8、无 BOM、无末尾换行，使用 Utf8JsonWriter 默认字符串转义。测试输入如下（代码块结尾换行不计入文件），恰好 338 字节。运行时只校验映射后的值，不因合法空白或 JSON 属性顺序而改变配置。

```json
{"defaults":[{"key":"app.limit","value":"2"},{"key":"app.nested.values.0","value":"a"},{"key":"app.nested.values.1","value":"b"}],"environment":[{"key":"KX__APP__LIMIT","value":"5"},{"key":"KX__APP__LIVE","value":"true"}],"profile":[{"key":"app.limit","value":"3"},{"key":"app.nested.values.0","value":"c"}],"revision":"9007199254740993"}
```

| 步骤 | ordinal 视图或结果 |
| --- | --- |
| Defaults | app.limit=2，app.nested.values.0=a，app.nested.values.1=b |
| Profile | app.limit=3，app.nested.values.0=c。旧索引 1 已移除 |
| Environment | app.limit=5，app.live=true，app.nested.values.0=c |
| 构造与快照 | Revision=9007199254740993L，Limit=5，Nested.Values 仅含 c，ApiKey.Name=API_KEY，Live=true，秘密读取次数 0 |

```csharp
var binder = new AppSettingsBinder();
var store = new ConfigStore<AppSettings>(new FixedConfigSource(input), binder, clock);
var current = await store.RefreshAsync(anonymous);
var flags = binder.Flags(current, clock);
bool enabled = flags.Enabled("app.live", requestContext);
```

示例中的 input 是上表映射结果。clock 和两个上下文由调用方显式传入。服务热读直接使用 current 的字段。需要凭据时将 `current.Value.ApiKey` 传给当前入口 `WorkerSources.Create(...).Secrets` 的 UseAsync。未登记名称在访问环境前报 `configuration.secret_denied`。名字合法但绑定缺失与回调失败分别归 secret_missing 与 secret_use。

### F03 独立校验根

在单独的联合消费者中定义下列根，引用 Configuration、Validation、Security。

```csharp
[ConfigRoot("app"), ValidateObject]
public sealed record PortSettings(
    [SettingKey("port")][property: IntRange(1, 65535)] int Port,
    [SettingKey("probe")] string Probe,
    [SecretName("API_KEY")] SecretRef ApiKey);

internal sealed class PortCheck(IValidator<PortSettings> validator) : IConfigCheck<PortSettings> {
    public bool Accept(PortSettings value, KxContext context) =>
        validator.Validate(value, context).IsValid;
}
```

向 Store 注入 `new PortSettingsBinder()` 和包装 `new PortSettingsValidator(clock)` 的 PortCheck。仅测试用的普通字符串 Probe 接受一次性合成标记，计数装饰器在 Validate 内做相等判断，只保留命中次数。真实秘密仍经 SecretRef 延迟访问。端口 70000 是合法 Int32，绑定成功后返回 `("/Port","range")`，Accept 返回 false，Store 对外仅报 configuration.invalid。

### 多错误的确定顺序

先查层数与资源限制，再依 Defaults、Profile、Environment 层序检查键语法、重复及索引连续性。每层先完成自己的连续性验证，即使会被高层替换。数字索引仅可出现于末段，按数值排序，禁止把 10 排在 2 前面。连续性错误为 index，越过 255 也归 index，前导零为 key。合并后先拒绝未知键、标量与列表混用，再按根构造参数声明顺序深度优先转换。参数仅允许一个 SettingKey 或一个 SecretName，路径段不可带点，SecretRef 不消费 JSON 成员，禁止通过同名设置覆盖。缺失列表与仅有空串元素分别构造 [] 与 [""]。配置文件初版没有删除低层整张列表的特殊字符串。需要清空时发布不包含该列表的新基线。布尔及数值不隐式接受空白，整数文本允许 -0 并转换为零，枚举仅接受声明名称。

## CFG10 从一个配置类型启动应用

以下是可选的 [Boot](boot.md) 与[静态装配](generators.md) 增量契约。业务项目引用 Core、Boot、Configuration，以分析器引用 Generators。标准 Starter 提供 IClock。仅注入时可删去 KxExport。业务构造器收 `ConfigSnapshot<Shop>` 即可。

```csharp
namespace Kx.Generated;

[ConfigRoot("shop")]
public sealed record Shop([SettingKey("limit")] int Limit = 2);
internal sealed class ShopCheck : IConfigCheck<Shop> {
    public bool Accept(Shop value, KxContext context) => value.Limit is >= 1 and <= 65535;
}

[Kx.Boot.KxApplication, KxComposition("default")]
[Kx.Boot.UseStarter(typeof(Kx.Boot.StandardStarter))]
[UseSettings(typeof(Shop))]
[KxBind("shop.check", typeof(IConfigCheck<Shop>), typeof(ShopCheck), KxLife.Singleton)]
[KxExport("Settings", typeof(ConfigSnapshot<Shop>))]
internal static partial class App {
    [KxProvide("inputs", KxLife.Singleton, Key = "shop")]
    internal static ConfigProfiles Inputs() => new(7, [new("shop.limit", "2")],
        [new("prod", [new("shop.limit", "3")])], []);
}
```

```csharp
await using var host = await App.StartAsync(start);
await using var scope = host.OpenScope(request);
int limit = App.Settings(scope).Value.Limit;
```

- Configuration 提供根类上可重复的 `public sealed UseSettingsAttribute(Type root)`，只读 Root。另有 `public sealed record ConfigProfile(string Name, IReadOnlyList<Setting> Values)` 与 `public sealed class ConfigProfiles`，公开构造器 `ConfigProfiles(long revision, IReadOnlyList<Setting> defaults, IReadOnlyList<ConfigProfile> profiles, IReadOnlyList<Setting> environment)` 和 `IConfigSource Select(string profile)`。复制、校验所有清单，名称采用 KxComposition 的语法和比较方式，重复、非法名抛 ArgumentException。Select 只取精确的一组，未列出的 default 代表空覆盖，其他未列名为 configuration.input。以 Defaults、选中组、Environment 构造 FixedConfigSource。显式 prod 不叠加 default 组。只在选中组检查键和转换，所有可部署组分别做预发布试绑。
- 根只选同编译中的 ConfigRoot。按前缀 Name 作为 Key，用户显式的单例 IConfigSource 优先，其次是同键单例 ConfigProfiles.Select(编译根 profile)。两者皆无时，仅 default 可合成 Revision=1 的空三层输入，必需参数照常报 missing。非 default 缺输入报 KXDI001，同级候选超过一个即报 KXDI002（来源与检查器各自独占，在普通 Primary 选择前查重），被覆盖的低级来源不解析。不同配置类型各用自己的输入，禁止过滤共享文件来吞掉 unknown。环境层是部署提供的白名单键值。要复现 CFG11 的 5，把 Inputs 最后一个空数组改为 `[new("KX__SHOP__LIMIT","5")]`。不得在请求中改变 profile、猜测本机环境或把值写进生成物。换环境在独立构建中更改 KxComposition 的 profile 并重新发布，每程序集仍只有一个 App，跨部署版本仍须前进。
- 启用后由组合根根据原始符号直连 Binder、IClock 和 ConfigStore，要求其 Configuration 生成单元有效。若根同时标有 ValidateObject，再要求 Validation 单元，按 F03 生成同步检查。若另有显式无键单例 `IConfigCheck<Shop>`，随后调用它，前一项失败就停止。Shop 未标 ValidateObject，仅用所示 ShopCheck。拒绝重复前缀、跨程序集类型、占用自动快照槽及缺少 ConfigRoot，定位 UseSettings 报 KXBOOT006。生成单例 `IConfigStore<Shop>` 和无键 Scoped `ConfigSnapshot<Shop>`，按精确类型注入。首次解析由同一个 scope 的 Context 调 Capture 一次，入口在按配置分支前先解析，后续请求内共享引用。若需要手工 Binder，撤下对应 UseSettings，按上文注册整条链。
- 生成的单例 IKxLifecycle 在匿名启动期 await RefreshAsync，通过后才开放业务；同步 DI 工厂不等待 I/O。启动失败清理候选 host，刷新失败保留已发布引用。控制面可显式导出 Store，使用新的匿名上下文刷新，不能从业务入口接受刷新指令。Worker 的借用绑定只走上文 WorkerSources.Create，在每次入口匿名预备并捕获，将快照放入 Boot 的 RequestResources，授权后通过 `host.OpenScope(verified, App.RequestSlot, resources)` 注入，禁止把该 source 交给单例预热。沿用同一配置类型时从 Worker 根撤下对应 UseSettings，由 Scoped 工厂从本次 RequestResources 提供已捕获的快照，按 [Cloudflare 的 CF16](cloudflare.md) 隔离请求。配置包只依赖 Core，Boot 接线代码编进消费者。

## CFG11 在发布前回答配置来自哪里

应用维护者需要解释生产的上限为何是 5、哪一层提供了坏值，以及删除覆盖项会恢复哪个默认值。[Spring Boot 配置诊断](https://docs.spring.io/spring-boot/reference/features/external-config.html)和 [Origin 查找](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/main/java/org/springframework/boot/context/properties/source/ConfigurationPropertySourcesPropertySource.java#L43)提供参照。Kx 将检查限定在受信部署侧，只对调用方显式提供的候选输入运行，不新增 HTTP 路由。

沿用 CFG10 的 Shop，在独立生产构建把 KxComposition 字面量改为 "prod"。发布器用单独的匿名上下文读取一次候选，再对同一份不可变输入检查。对照编译期 `dotnet kx explain` 时，后者只回答绑定了哪个工厂，禁止用它读取真实环境变量。

```csharp
ConfigInspection report = await App.InspectSettings_0Async(start);
```

* 对每个选中 UseSettings 的根，由 Core/Composition 在 App 内生成 `internal static Task<ConfigInspection> InspectSettings_0Async(KxContext start)`，数字按配置前缀 Ordinal 从 0 递增，占名报 KXDI006。与预热共用同一编译期选择和生成槽，禁止另传 profile 或直调候选工厂。拒绝带身份的 start。用独立 `await using var root = new KxRoot()` 和 `await using var scope = root.OpenScope(start)`，只从该 scope 取实际选中的时钟、来源和完整单例检查链。按 Store 规则查停止和源错误，ReadAsync 一次，调用 `new ShopBinder().Inspect(candidate, clock, start, check)`。无候选输入的来源失败按 Store 抛静态异常，禁止伪造 Revision。先释放 scope 再释放 root，不调 StartAsync、hook、RefreshAsync 或业务工厂。预检与正式部署使用不同 root 实例，在各自根内来源、检查链各构造一次，正式刷新重读。切片沿用生产 profile，只应用获准的显式替换。Worker 借用绑定仍限本次调用，用相同 Binder.Inspect 显式传本次候选与检查器。
* 主包公开 `enum SettingLayer { Declared, Defaults, Profile, Environment, Absent }`、`sealed record SettingLeaf(SettingLayer Fallback, bool IsList)`、`sealed record SettingOrigin(string Path, SettingLayer Layer)` 和 `sealed record ConfigInspection(long Revision, IReadOnlyList<SettingOrigin> Origins, string? ErrorCode, string? ErrorPath, SettingLayer? ErrorLayer)`。返回时复制成只读集合，结果只作解释。原 Binder 生成单元增加 `public ConfigInspection Inspect(ConfigInput input, IClock clock, KxContext context, IConfigCheck<Shop>? check = null)`，根类型随声明替换。不变更 IConfigBinder 或 IConfigStore。手写绑定仍可用原 Store 试绑，不能从未知代码推测键来源。
* 跨程序集调用固定为主包公开静态 `ConfigInspector.Run<T>(ConfigInput input, IClock clock, KxContext context, IReadOnlyDictionary<string,SettingLeaf> leaves, Func<IReadOnlyDictionary<string,string>,Action<string?>,T> bind, IConfigCheck<T>? check)`，返回 ConfigInspection。生成 Inspect 按普通叶路径构造静态只读 Ordinal 表 leaves，带默认值的标量为 (Declared,false)，列表恒为 (Declared,true)，其他标量为 (Absent,false)，不登记 SecretName。拒绝其他组合。合并阶段 index 仅在首错索引前缀精确命中 IsList=true 时给出规范路径及该层，标量和未知路径一律不定位，三者均不调用 bind。Runner 复用包内 ConfigInputMerger 并只在检查模式保留层，列表按前缀登记。成功表按合并后的层和 Fallback 补齐每个普通叶路径，空表合法。生成的 bind 与普通 Bind 共用转换代码，仅在进入一次叶转换前通知路径、成功后清空，转换失败时在 Runner 捕获前保留路径。通知 null 清空，未登记路径一律忽略，其他错误按下文隐藏位置。禁止通过检查端口截留字典，部署方只能执行本次构建生成的静态回调。
* 成功时每个声明的普通标量和完整列表各一项，按规范路径 Ordinal 排序。缺省参数、隐式空列表记 Declared，缺失可空参数记 Absent。输入覆盖用最高层，整表替换只记列表路径一次。SecretName 参数始终不入表。三错误字段均空。不输出任何值、秘密名称、未识别键、环境原名、原始异常或输入摘要。仅在检查时建立来源表，Capture 和实际绑定热路径不增加追踪。
* Run 先检查与 Store 相同的匿名身份和时钟。复用 Store 的输入复制、完整合并、生成绑定、可选 check 和停止检查顺序，检查只接收绑定完成的同一强类型对象，其中 SecretRef 仅含声明名，不读秘密。校验组合与部署时一致，由发布器传入同一个同步校验链，不能用省略校验的记录放行要求校验的根。失败仅返回第一个固定码，Origins 为空。已知路径的 format 标最高胜出层，missing 标 Absent，已知列表的 index 标首次出错层，错误路径仅取声明中的规范字段或列表名。其他错误路径和层均空。传入非匿名上下文抛 configuration.scope，真实取消与截止原样传播，这三类均无报告。其他失败报告保留候选 Revision。完成正式校验次序后 Revision 非正报 configuration.stale，已发布版本的比较留给正式发布。
* 预检不能改变线上版本、启动应用或代替正式刷新。失败先按 ErrorPath 和 ErrorLayer 修正对应声明或候选，重新检查所有可部署 profile。正式刷新仍按版本和输入规则重新核验。

## CFG12 · 配置与宿主解耦

配置根声明、顺序覆盖、绑定、不可变快照、秘密名称和开关由 Configuration 持有。宿主适配的所有 ICfEnvironment 签名及 WorkerSources 类型只在 Cloudflare.Configuration。应用以 IConfigSource、IConfigBinder 和可空检查器构造实例，手写转换无需生成器。检查器把 Validation 结果收敛成布尔，不把规则、语言或传输协议反向引到配置层。部署选择一个来源，缺必需变量时按原绑定规则拒绝，禁止自动切换到进程环境。

## 上游与测试映射 · 2026-12-23

- [Spring Boot v4.2.1 Binder.findProperty](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/main/java/org/springframework/boot/context/properties/bind/Binder.java) 按既有优先顺序首次命中。[BinderTests](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/test/java/org/springframework/boot/context/properties/bind/BinderTests.java) 的 `bindToValueWhenMultipleCandidatesShouldReturnFirst` 对应 CFG01。Kx 低到高合并，测试最终值一致。[ValidationBindHandlerTests](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/test/java/org/springframework/boot/context/properties/bind/validation/ValidationBindHandlerTests.java) 的 `bindShouldValidateNestedProperties` 对应 CFG04。主线 [4f153f0](https://github.com/spring-projects/spring-boot/commit/4f153f065644f55e201867b43911c63b482cc8ea) 所查文件相同。刻意排除宽松别名和错误中的原值。
- [.NET 11.0.1 增量生成器](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/Microsoft.Extensions.Configuration.Binder/gen/ConfigurationBindingGenerator.cs) 分离模型与诊断。[增量测试](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/Microsoft.Extensions.Configuration.Binder/tests/SourceGenerationTests/GeneratorTests.Incremental.cs) 的 `RunWithNoDiags_Then_ChangeInputOrder` 对应 CFG02。主线 [9ab2f02 新增嵌套集合回归](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/Microsoft.Extensions.Configuration.Binder/tests/SourceGenerationTests/GeneratorTests.cs) 的 `NestedSoleReadOnlyCollectionConstructorParameterIsBindable` 对应 CFG03，必须执行生成代码断言值。Kx 不依赖 .NET 调用点拦截器。以上都是待实现的规格。

- [Spring Boot 环境选择](https://docs.spring.io/spring-boot/reference/features/profiles.html) 的业务入口参照 [Profiles.getAccepted](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/main/java/org/springframework/boot/context/config/Profiles.java#L191-L193) 与 [ProfilesTests.iteratorIteratesAllDefaultProfilesWhenNoActive](https://github.com/spring-projects/spring-boot/blob/7d86639408f0a37eeb3fddb484b2dc393626a5c9/core/spring-boot/src/test/java/org/springframework/boot/context/config/ProfilesTests.java#L258-L265)。ConfigProfiles.Select 按根选择一组覆盖，默认与显式组不叠加。CFG10 验收时，default、prod、环境覆盖分别得 2、3、5，未知组不启动。
