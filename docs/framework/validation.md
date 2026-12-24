# Kx.Validation · 强类型参数和对象图校验

`Kx.Validation → Kx.Core`。受保护的入口先在授权步骤校验可信资源和访问权限，再做 DTO 的业务无关校验。路由识别、请求大小、编码和 JSON 语法属于传输层。数据库唯一性、余额与并发条件在业务提交边界重新判定。配置可通过应用层实现的 IConfigCheck 接入，不互引。可独立使用手写验证器。

## 公开契约

```csharp
public sealed record Violation(string Path, string Code);
public sealed class ValidationResult {
    public ValidationResult(IReadOnlyList<Violation> errors, bool truncated);
    public IReadOnlyList<Violation> Errors { get; }
    public bool Truncated { get; }
    public bool IsValid { get; }
}
public interface IValidator<T> {
    ValidationResult Validate(T value, KxContext context);
}
public interface IAsyncValidator<T> {
    Task<ValidationResult> ValidateAsync(T value, KxContext context);
}
public interface IViolationText {
    string Format(Violation violation, string locale);
}
```

- `ValidationResult` 复制输入为只读视图，Errors 不允许 null、空项、非法路径或代码、长度超过 32，truncated=true 要求长度等于 32。违约抛 ArgumentException。`IsValid` 当且仅当 Errors 为空。所有有效结果可共享同一不可变实例，外部不能修改已有错误。
- 路径遵循 [RFC 6901 §3–5](https://datatracker.ietf.org/doc/html/rfc6901#section-3) 的 JSON 字符串形式。根为 `""`，成员名中先将 `~` 转 `~0` 再将 `/` 转 `~1`，数组使用十进制索引，路径总长上限 2048 UTF-16 单元。禁止把未受信任的字典键、输入值、参数内容拼成路径。结果构造时，非空 Path 必须以 / 开始，仅允许 ~0 与 ~1 转义，禁止孤立代理项和控制字符。构造器不猜测某个数值段对应数组还是对象属性，规范数组索引由生成器保证。错误码限定 `[a-z][a-z0-9_]{0,47}`，如 `required`。本地化由展示层通过 IViolationText 查 `(locale,code)`，缺失原样显示 Code。持久化与跨传输比较仅用 Path、Code、顺序和 Truncated。
- `ValidationChain<T>(IValidator<T> local, IReadOnlyList<IAsyncValidator<T>> checks, IClock clock) : IAsyncValidator<T>` 是公开 sealed 类。依次执行 local 和外部 checks，首个无效结果即返回，不同时占用多个宿主 I/O。外部检查不得产生副作用，不跨请求缓存成功。每次调用前后检查 `context.ThrowIfStopped(clock)`。取消、截止时间原样传播。外部检查异常转 `KxException(KxError("validation.unavailable", "Validation unavailable", true))`，不作为错误输入。业务入口不得在数据读取、授权或校验不可用时放行。

## 生成与手写一致性

声明均在 `Kx.Validation`，均为 public sealed、不可继承使用、同一位置不可重复。下列名称追加 `Attribute`，有参构造参数有同名 PascalCase 只读属性。

| 声明 | 位置和语义 |
| --- | --- |
| `[ValidateObject]` | 顶层非泛型、非抽象 sealed class 或 sealed record。特性只处理显式标记的根及其静态子图。验证对象必须有无副作用的只读或 init 属性 |
| `[FieldName(string name)]` | 显式线名，缺省时使用属性或参数原名。与 RPC 共享且需要改名的属性同时声明同值 System.Text.Json.Serialization.JsonPropertyNameAttribute。只允许有效 Unicode、非空、不含控制字符，最多 48 个 UTF-16 单元。生成的 RPC/HTTP 编解码器必须使用同一名称，组合时比对描述符，不一致拒绝构建 |
| `[Required]` / `[NotBlank]` | Required 拒绝 null 与空字符串，返回 required。NotBlank 限 string，拒绝 null、空或仅含 U+0009..000D 和 U+0020 的值，返回 blank。不依赖宿主 Unicode 数据。两者并存仅返回首次失败 |
| `[Length(int min,int max)]` | string 的 Unicode 标量数或一维数组、IReadOnlyList 的元素数，闭区间，失败为 length。孤立代理项为 encoding |
| `[IntRange(long min,long max)]` | int、long 及可空版本，闭区间直比，失败为 range。禁止转浮点 |
| `[Nested]` / `[Each]` | Nested 递归访问带 ValidateObject 的子对象。Each 访问数组或 IReadOnlyList 的元素，元素为对象则自动按 Nested 处理。Each 与 Required 同用时 Required 约束容器，Length 约束容器，NotBlank 与 IntRange 逐元素应用。null 元素一律 required |
| `[ValidateCall]` | 标记显式接口方法。除末尾 KxContext 外的值参数应用相同属性规则。生成仅用于调用前的静态验证入口 |

1. 根 null 即 `("",required)`。普通可空字段无 Required 或 NotBlank 时 null 跳过其余规则。其余情况按表顺序执行，每个标量保留第一个失败。字段按未转义线名 ordinal 升序，数组按索引升序，深度优先，失败字段不继续深入，其他字段继续。相同对象出现在不同分支按路径分别验证。属性访问异常先按下文复查停止条件，不暴露输入。禁止异步流、延迟枚举、动态 getter 与静态属性参与。对象成员仅取无参属性，带任一验证标记（含 FieldName）的索引器在声明处报 KXVALIDATION001，撤销涉及该图的根。无标记索引器不读取。Each 访问列表索引仍按元素位置进行。
2. 固定预算为从根到叶最多 16 段，任一列表至多 1024 项，任一 string 至多 65536 个 UTF-16 单元，最多访问 4096 个节点（根、属性值、元素各一次）。深度超限、列表或字符串超限在该位置返回 `limit` 且不展开。访问第 4097 个节点前记录当前位置的 `limit` 并停止。遇到第 33 项错误时保留前 32 项设 Truncated 并停止。每个节点检查停止条件，长字符串每处理最多 256 个 UTF-16 单元复查。循环类型图编译期拒绝。自定义手写验证器仍适用预算。
3. Kx.Generators 的 Validation 特性在声明命名空间生成 `internal sealed <Type>Validator(IClock clock) : IValidator<Type>`。方法验证为同命名空间 `internal sealed <Interface>CallValidator(IClock clock)`，生成 `ValidationResult Validate<MethodName>(...业务参数..., KxContext context)`，例如 `ValidateSubmit(Order order, KxContext context)` 的首段是 `/order`。已有末位按值 KxContext 时复用且只传一次，其他位置或多个上下文报 KXVALIDATION005。缺少时补入末参，按 context、context1、context2 依次取未占用名，以源符号名按 ordinal 比较，忽略 C# 的 @ 转义。路径始终取源参数线名。按补齐后的 C# 签名检查重载，两项冲突报 KXGEN003，抑制整个冲突 CallValidator。禁用 ref/in/out、开放泛型和静态方法。角色为 Validator 与 CallValidator。只读声明和编译引用，不读取其他生成器的产物。诊断 `KXVALIDATION001` 规则与类型冲突或不可见，`002` 非法区间与线名，`003` 递归图，`004` 本地重复线名（与 RPC 的跨描述符冲突归 KXRPC006），`005` 方法形状不支持，均为 error。
4. 编译时预排序并发射直接属性访问和循环，不复制整个对象图。成功路径共享空结果，路径以有界段栈延迟物化，避免每个成功字段分配字符串。预算内时间上界与节点及实际字符串长度之和成正比，存储与深度及错误数成正比。原生 AOT、当前 NetWasm 分别运行同一 UTF-16、长整型和终止测试。构建期元数据不能进入运行时闭包。
5. 外层收到无效结果时使用 `validation.invalid`，保留只读结果供调用端提取。HTTP 返回 400。SignalR 与 RPC 遵循其协议允许的 Completion/错误封装，不能把原始异常、DTO 或本地化字符串塞入消息。跨入口等价性比较编码前的结构化结果。流式输入逐项校验，在首个无效项时终止，已提交的前项仍算已提交。

## 消费者装配和确定性顺序

1. 组合根为每个 (Operation, DTO) 恰好注册一条 ValidationChain，未要求验证的入口在清单中显式登记跳过。构造时复制 checks，拒绝 null、重复实例或超过 16 项。链不拥有注入的检查器，含 I/O 的检查器只在当前调用的 scope 内使用，最后一个检查及其异步清理都结束后才释放 scope。独立同步场景直接使用生成的 IValidator。按清单整体替换新规则，单次调用及其流固定一份规则和同一字段表，无后台更新。回放只对照错误，不能从先前成功推导本次有效。
2. 图中访问声明了任一校验规则的公共实例属性，单独的 FieldName 不触发验证。对象根计一个节点，ValidateCall 的全部参数共用一个合成根。成员与参数同样按最终线名排序。先检查停止、深度和剩余节点，若已超预算则直接报告该路径，**不取值**。随后只取一次 getter，列表的 Count 只读一次，索引只访问一次。深度上限的节点仍可检查自身，超深的子节点只报 limit；总量耗尽立即终止整图。同步直调与链调用均在每次 getter、Count、索引器正常返回或抛错时先对原上下文执行 ThrowIfStopped(clock)，先取消后截止。未停止才把访问异常、负 Count 或其他本地故障转为 `new KxException(new KxError("validation.fault","Validation failed",false))`，不保留原异常和输入，不追加 Violation。校验期间禁止原地改变输入，运行时有不受信任可变容器时先由传输入口构造私有 DTO。
3. null 的判断优先于 Length。标记 Required 的 null 字段或 Each 的 null 元素报 required，只有 NotBlank 的普通 null 字段报 blank，其他 null 一律跳过，包含缺 Required 的非空注解字段。非空先判断容器/字符串硬上限，字符串单次扫描同时检查代理对、标量数与空白集合；非法编码优先于其他字符串规则。再按 Required、NotBlank、Length、IntRange、Nested 或 Each 顺序应用，容器失败不读元素。Required 不要求数组非空，非空集合须另用 Length(1,...)。Length 下限须非负，范围均要求 min≤max；Each 与 Nested 互斥。Each 自身遍历元素，Required 只作用于容器，null 元素独立判 required。Each 的 NotBlank 不会使 null 容器失败。只有 Each 才枚举列表。错误上限 32 时继续判定是否确有第 33 个错误，恰好 32 不能提前设 Truncated。
4. 外部检查按构造参数顺序运行，每次异常或返回 null 时先复查原上下文停止条件。真正的取消/截止照原样传播，其余本地故障为 `validation.fault`，外部故障为 `validation.unavailable`。两类都不产生 Violation，不转成客户端参数错误。外层本地故障只暴露 HTTP 500 http.internal，外部不可用为 503。`IViolationText` 由消费界面注入，按显式 locale 与 Code 的 Ordinal 键查询，禁止回退到线程区域或用请求文本当格式模板。找不到本地化时显示 Code。

## 线名、错误投影和例子

只把经验证器产生的公开错误映射到线路。`ValidationResult`、异常、对象原值、DisplayName、语言环境和内部属性名均不直接序列化。独立业务入口可使用 `KxException(new KxError("validation.invalid","Validation failed"))` 返回固定码。需要错误明细时由本次调用的同步投影复制 Path、Code 和 Truncated。RPC 的 validate 委托抛 `Kx.Rpc.RpcValidationException(IReadOnlyList<RpcValidationIssue> errors, bool truncated)`，RPC 的 HTTP 分支转成 `Kx.Http.HttpValidationException(IReadOnlyList<HttpValidationIssue> errors, bool truncated)`，普通 HTTP 入口直接抛后者。两种 Issue 构造参数均为 `(string Path, string Code)`，异常中的问题数须为 1..32，按 ValidationResult 同样检查路径、码与截断标志。转换代码归组合根或传输层，不给 Validation 新增传输包引用。HTTP 输出适配器仅为本次结构化异常追加 `errors`，按原顺序投影为 `{"code":Code,"path":Path}` 数组，不额外传播 Truncated。遵照 [HTTP](http.md) 的 16384 字节 problem 总上限，超限从末尾去除整项，保留最长可容纳的前缀，仅记录输出截断，不能改写原始验证结果。SignalR 仅暴露允许的 Completion 错误码。清理在当前尝试的 finally 中完成，不能按 TraceId 在进程表中查找，共用追踪 ID 的并发调用也必须独立。

示例使用共享 RPC DTO 属性声明，属性特性放在显式的 property 目标上。验证器名称和方法从用户源码生成。

```csharp
[ValidateObject]
public sealed record Payload(
    [property: FieldName("a/b~c"), JsonPropertyName("a/b~c"), Each, IntRange(0,9)]
    int[] Items,
    [property: FieldName("z"), JsonPropertyName("z"), NotBlank]
    string? Note);
```

对 `{"z":" ","a/b~c":[0,9,10]}`，入口先获得授权、完成 DTO 绑定，再调用 `new PayloadValidator(clock).Validate(value, context)`。首项是 `("/a~1b~0c/2","range")`，第二项是 `("/z","blank")`，IsValid=false、Truncated=false。DTO 根不额外加 `/request`。同一对象在独立的 ValidateCall 参数级入口才使用参数名前缀。不得对同一 DTO 连续执行两次并重复收集错误。

调用级只遍历带规则的参数。即使类型有 ValidateObject，也仅在参数声明 Nested 时递归进入该对象。以下适配器由组合根提供，调用入口仅注册它作为 `ValidationChain<Payload>` 的 local。多参用单个强类型参数记录解包后转发，不添加节点、路径或第二个根。独立 DTO 入口直接注册 PayloadValidator。

```csharp
public interface IOrders {
    [ValidateCall] void Submit([Nested] Payload payload, KxContext context);
}
internal sealed class SubmitValidator(IOrdersCallValidator calls) : IValidator<Payload> {
    public ValidationResult Validate(Payload value, KxContext context) =>
        calls.ValidateSubmit(value, context);
}
```

```json
{"code":"validation.invalid","errors":[{"code":"range","path":"/a~1b~0c/2"},{"code":"blank","path":"/z"}],"status":400,"title":"Bad Request","traceId":"11111111111111111111111111111111","type":"about:blank"}
```

以上 HTTP 样本按字段值和错误数组顺序比对，不约束对象成员顺序。对应调用 ID 为 7 的 Hub 错误为 `{"type":3,"invocationId":"7","error":"validation.invalid"}` 后随一个 0x1e。无 invocationId 的通知不回帧。内部观测仅记录错误数量和 Truncated。若独立应用需要编码可重放的测试结果，将根声明为 `[KxJson("kx.validation.sample", 1)] public sealed partial record class ValidationSample(ViolationSample[] errors, bool truncated);`，子记录为 `public sealed record ViolationSample(string code,string path);`，使用应用注册的 IJsonCodec。版本由测试清单指定，改动线名、码或截断语义需提升版本并分开回放，未知版本不读取。反序列化后重新执行 ValidationResult 构造检查，不信任外部提供的有效性结论。

## VAL09 业务方法只声明一次校验

在 [Boot](boot.md) 的业务项目引用 Core、Boot、Aop、Validation 和编译期 Generators。以下接口与实现位于同一程序集，根在 Kx.Generated，标准 Starter 提供 IClock。示例中的 Submitter 实现 ISubmit。业务方无需编写 SubmitValidator、ValidationChain 工厂或异常投影。

```csharp
[ValidateObject]
public sealed record SubmitInput([property: IntRange(1, 99)] int Id);

[KxProxy("shop")]
public interface ISubmit {
    [ValidateCall]
    Task<int> Send([Required, Nested] SubmitInput q, KxContext context);
}

[Kx.Boot.KxApplication, KxComposition("default")]
[Kx.Boot.UseStarter(typeof(Kx.Boot.StandardStarter))]
[Kx.Boot.UseService(typeof(ISubmit), typeof(Submitter))]
[KxExport("Submit", typeof(ISubmit))]
internal static partial class App { }
```

`await App.Submit(scope).Send(new SubmitInput(0), scope.Context)` 报 validation.invalid，调用级错误为 `("/q/Id","range")`。同一接口去掉 ValidateCall 和参数规则，仅保留 DTO 标记，错误为 `("/Id","range")`。二者不会同时报告。以下约定只在选中 Boot 入口或 UseService 后生效，独立 ValidateCall 仍只生成静态调用验证器。

1. 从方法原始符号确定唯一模式。ValidateCall 优先，严格按参数标记执行；否则唯一业务 DTO 带 ValidateObject 时自动使用对象模式；两者皆无时在清单登记跳过。禁止未声明 ValidateCall 却给参数加规则、显式调用模式遗漏已标记 DTO 的 Nested，或声明后没有任何有效规则却声称已校验，报 KXBOOT005。独立手写入口的多参验证能力不变。代理快捷方式首版为单 DTO 的 Task 或 Task<R>，其他需校验的形状用原有手工步骤，不静默跳过。
2. 代理操作沿用 KxProxy 规则，RPC 两桥统一取 RpcService 及 RpcOperation 的规范名字（如 shop.v1.send），控制器取传输声明的 Operation。组合根按 Operation 形成一条 Scoped `ValidationChain<SubmitInput>`。默认 local 分别直连 `ISubmitCallValidator.ValidateSend` 的强类型包装或 `SubmitInputValidator.Validate`，通过 Requires 核对当前声明的 Validation 单元。可用 Key 为 `shop.Send` 的唯一 `IValidator<SubmitInput>` 显式替换 local，替换方承担相同路径和预算。外部规则通过同 Key 的 `IReadOnlyList<IAsyncValidator<SubmitInput>>` 注入，按注册 id 的 Ordinal 升序，缺省为空。例如在根追加 `[KxBind("check.10.stock", typeof(IAsyncValidator<SubmitInput>), typeof(StockCheck), KxLife.Scoped, Key="shop.Send")]`。按 profile 过滤后在普通标量 Primary 判定前检查该 (Operation,T) 的显式 local 数量，零用默认，一份替换，多份即报 KXDI002，即使仅一份 Primary。检查实例的重复和数量按链构造规则。
3. 无传输所有者时由 Aop 的 Proxy 单元生成内部嵌套 `Validate_Send(ValidationChain<SubmitInput> chain)`，实现 `IKxAsyncAdvice<SubmitInput,int>`，阶段 Validate、Order=0。验证成功才调用 next；失败按 VAL10 抛出 InputValidationException，仅从本次结果取调试字段，不存全局状态。授权先于此步骤，缓存与重试在其后。合成类按生成后的完整元数据名与其他策略一起排序，App.SubmitSlot 指向代理。直接 new 或 this 调用不经过代理。
4. HTTP、Hub 或 RPC 已有入口时由该入口在授权后且解析目标前独占校验。控制器请求体走对象模式，RPC 传入现有 validate 回调，按已知 Operation 转型、调用链并按上文投影。HTTP 的已标记请求体、Hub 的已标记记录和上传元素采用对象模式，路由、查询与其他形参遵从传输自身的绑定校验。RPC 优先检查 ValidateCall，否则用对象模式或显式跳过。HTTP 和 Hub 的验证重载使用 `Func<T,KxScope,KxContext,Task>`，RPC 两种 server 使用 `Func<string,object,KxScope,KxContext,Task>`。scope 由生成入口打开并持有至清理完成，回调借用同一引用并显式接收 scope.Context。禁止自行关域、另开 scope、按 trace 查找 scope 或从启动闭包捕获请求状态。入口独占时不合成 Validate 步骤，也不把同一代理当作另一个未校验的公开入口。与同操作显式 KxUse(Validate,…) 冲突报 KXBOOT005。手工路径保留原验证器、链和协议出口，不依赖 Boot 或 Aop。

5. Boot 只为已选且需验证的入口建链。每个 (Operation, DTO) 只有一个可按 Operation 键导出的 Scoped `ValidationChain<T>`，包括同一 RPC 方法的两种绑定。按 Operation、DTO 完整元数据名 Ordinal 排序，绑定 id 为 `validation.N`，N 从 0 开始，占名报 KXDI006。当 RPC 选择 ValidateCall，或存在显式 local、外部检查、链导出、跨程序集不可见的验证器时，整份 Create 或 server 只保留带 scope 的验证重载。RPC 移除外部检查、导出和覆盖也不能解除调用模式的限制。只有默认、同编译可见的对象验证可直接调用生成的 Validator。无规则操作显式跳过。签名条件由声明和组合计划投影给传输单元，不反向引用 App。
6. 选中 Boot 时由 Core/Composition 在根内生成回调和工厂接线，应用调用 [HTTP](http.md)、[Hub](signalr.md)、[RPC](rpc.md) 对应的 App 工厂，无需手传同型委托或导出链。以 Operation 的 Ordinal 顺序、业务形参原序号（从 0，排除基础设施参数）、DTO 具名类型的程序集和完整元数据名 Ordinal 排列需校验的位置，N 从 0 编号。每个传输按同一键取对应位置的委托填入自己的参数序列。同一操作多个同 T 形参共用链槽，逐个位置各验一次。上传每项验一次。
   - HTTP 与 Hub 分别按需发 `internal static Task ValidateHttp_0(T value,KxScope scope,KxContext context)`、`ValidateHub_0`（替换编号与闭合 T）。各自以当前 scope 直接取链，await 一次 ValidateAsync，失败仅在此处投影 HttpValidationException 或固定码 validation.invalid 的 KxException。普通实参无效不解析处理目标。上传在实际消费元素前校验，先前已交付的元素不回滚。
   - RPC 两桥传同一 `internal static Task ValidateRpc(string operation,object value,KxScope scope,KxContext context)`。按规范 Operation 做静态 switch，逐支检查 DTO、显式跳过或取同一链槽验证，失败仅投影 RpcValidationException。未知操作或类型错配抛 InvalidOperationException，禁止落到跳过。手装时自行提供同形回调，调用模式显式转接调用验证器。不可见的 internal 验证器由声明库公开实现 IValidator<T> 的门面转发，并在消费根同 Operation 绑定，缺失报 KXDI001，禁止静默回落为对象模式。
   - 回调成员按组合根保留名检查，占名报 KXDI006。仅生成实际用到的协议分支，入口工厂依赖相应传输生成单元，根直接调用的同编译验证器声明 Requires。入口只借本次 scope，按原结果顺序投影；fault、unavailable、取消与截止原样传给协议边界。

## VAL10 一次校验即可定位业务字段

在 VAL09 的本地代理上提交有效格式但库存不足的订单。应用需要从第一次失败取出可展示的问题，重新运行链会再次访问库存，甚至得到不同结果。对齐 [Spring 方法校验的结构化异常](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/validation/beanvalidation/MethodValidationInterceptor.java#L152)，Kx 只保留当前调用产生的有界问题集。

```csharp
try {
    await App.Submit(scope).Send(new SubmitInput(42), scope.Context);
} catch (Kx.Validation.InputValidationException failure) {
    foreach (var issue in failure.Result.Errors)
        Show(issue.Path, messages.Format(issue, "zh-CN"));
}
```

* Kx.Validation 提供 `public sealed class InputValidationException : KxException`，公开构造器 `InputValidationException(ValidationResult result)`，只读 `ValidationResult Result` 持有同一不可变失败结果。null 抛 ArgumentNullException，IsValid 为 true 抛 ArgumentException。基类固定 `new KxError("validation.invalid", "Validation failed", false)`，不覆盖 Error 或 Message，不附加内部异常、上下文、DTO、检查器、被拒值或本地化文本。旧有 catch KxException 保持可用。
* 仅代理拥有校验时对链的无效结果抛此异常。手工调用 ValidateAsync 仍直接得到 ValidationResult。业务侧通过显式 IViolationText 显示文字，找不到翻译回退 Code。异常或超时走原有 fault、unavailable、取消与截止路径，不生成虚构的问题。不得在捕获错误后再调验证器取字段。
* HTTP、RPC 和 Hub 的入口所有权和既有投影不变。禁止序列化该派生异常或依据任意下游异常自动填充响应。仅验证步骤可将当前无效结果直接映射到协议允许的错误形状。并发请求即使 trace 相同也不能共享错误集。

## VAL11 · 规则结果与展示分开

Validation 持有规则、路径、错误预算和有序链。代码和路径属于可移植结果。应用在边界才查询 IViolationText，HTTP、RPC 和 Hub 各自构建传输错误。UI、文化包和配置来源均由消费者提供。每个 (Operation,封闭 T) 只能选一个本地验证器，不同操作的同类型输入可独立选择模式与覆盖，默认生成与显式替代遵循同键覆盖规则。静态绑定按声明类型，禁止根据值的运行时子类重新扫描验证器。

## 研究依据 · 2026-12-23

- Spring Framework v7.1.1 的 [Validator](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/validation/Validator.java) 使用类型适用性与独立错误收集。[ValidationUtilsTests](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/test/java/org/springframework/validation/ValidationUtilsTests.java) 的 `validationUtilsNull`、`validationUtilsSunnyDay`、`validationUtilsEmptyOrWhitespace` 映射 VAL01，空白集合按 Kx 规则特化。主线 [6774ccd](https://github.com/spring-projects/spring-framework/commit/6774ccd8e29d35898ef2fa47073e86ade0fc0501) 所查文件一致。动态 DataBinder 的字段注入不适用，绑定由传输层生成。
- dotnet/runtime v11.0.1 [Options Parser](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/Microsoft.Extensions.Options/gen/Parser.cs) 分开解析同步、异步规则和重复实现。[EmitterTests.TestEmitter](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/Microsoft.Extensions.Options/tests/SourceGenerationTests/EmitterTests.cs) 的生成文件基线映射 VAL02。主线 [9ab2f02 Emitter](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/Microsoft.Extensions.Options/gen/Emitter.cs) 对自定义范围错误文本有不同处理，故 VAL03 比较语言无关的代码和路径。以上为参考和待验证义务。

- [Spring 方法校验](https://docs.spring.io/spring-framework/reference/core/validation/beanvalidation.html) 的业务入口参照 [MethodValidationAdapter.validateArguments](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/validation/beanvalidation/MethodValidationAdapter.java#L214-L227) 与 [MethodValidationAdapterTests.validateArguments](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/test/java/org/springframework/validation/beanvalidation/MethodValidationAdapterTests.java#L75-L109)。Boot 只选一个验证器，保留参数路径并剔除拒绝值。VAL09 验收时，调用模式只报 /q/Id，DTO 模式只报 /Id，失败不进目标。
