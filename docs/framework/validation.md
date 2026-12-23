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
- 路径遵循 [RFC 6901 §3–5](https://datatracker.ietf.org/doc/html/rfc6901#section-3) 的 JSON 字符串形式。根为 `""`，成员名中先将 `~` 转 `~0` 再将 `/` 转 `~1`，数组使用十进制索引，路径总长上限 2048 UTF-16 单元。禁止把未受信任的字典键、输入值、参数内容拼成路径。错误码限定 `[a-z][a-z0-9_]{0,47}`，如 `required`。本地化由展示层通过 IViolationText 查 `(locale,code)`，缺失原样显示 Code。持久化与跨传输比较仅用 Path、Code、顺序和 Truncated。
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

1. 根 null 即 `("",required)`。普通可空字段无 Required 或 NotBlank 时 null 跳过其余规则。其余情况按表顺序执行，每个标量保留第一个失败。字段按未转义线名 ordinal 升序，数组按索引升序，深度优先，失败字段不继续深入，其他字段继续。相同对象出现在不同分支按路径分别验证。属性 getter 抛错转 `validation.fault`，不暴露输入。禁止异步流、延迟枚举、动态 getter 与静态属性参与。
2. 固定预算为从根到叶最多 16 段，任一列表至多 1024 项，任一 string 至多 65536 个 UTF-16 单元，最多访问 4096 个节点（根、属性值、元素各一次）。深度超限、列表或字符串超限在该位置返回 `limit` 且不展开。访问第 4097 个节点前记录当前位置的 `limit` 并停止。遇到第 33 项错误时保留前 32 项设 Truncated 并停止。每个节点检查停止条件，长字符串每处理最多 256 个 UTF-16 单元复查。循环类型图编译期拒绝。自定义手写验证器仍适用预算。
3. Kx.Generators 的 Validation 特性在声明命名空间生成 `internal sealed <Type>Validator(IClock clock) : IValidator<Type>`。方法验证为同命名空间 `internal sealed <Interface>CallValidator(IClock clock)`，生成 `ValidationResult Validate<MethodName>(...原参数..., KxContext context)`，例如 `ValidateSubmit(Order order, KxContext context)` 的首段是 `/order`。重载按参数签名区分，禁用 ref/out、开放泛型和静态方法。角色为 Validator 与 CallValidator。只读声明和编译引用，不读取其他生成器的产物。诊断 `KXVALIDATION001` 规则与类型冲突或不可见，`002` 非法区间与线名，`003` 递归图，`004` 本地重复线名（与 RPC 的跨描述符冲突归 KXRPC006），`005` 方法形状不支持，均为 error。
4. 编译时预排序并发射直接属性访问和循环，不复制整个对象图。成功路径共享空结果，路径以有界段栈延迟物化，避免每个成功字段分配字符串。预算内时间上界与节点及实际字符串长度之和成正比，存储与深度及错误数成正比。原生 AOT、NetWasm、.NET 12 WASI 分别运行同一 UTF-16、长整型和终止测试。构建期元数据不能进入运行时闭包。
5. 外层收到无效结果时使用 `validation.invalid`，保留只读结果供调用端提取。HTTP 返回 400。SignalR 与 RPC 遵循其协议允许的 Completion/错误封装，不能把原始异常、DTO 或本地化字符串塞入消息。跨入口等价性比较编码前的结构化结果。流式输入逐项校验，在首个无效项时终止，已提交的前项仍算已提交。

## 线名、错误投影和例子

只把经验证器产生的公开错误映射到线路。`ValidationResult`、异常、对象原值、DisplayName、语言环境和内部属性名均不直接序列化。应用作用域在验证失败时保存该次调用的只读结果，再抛 `KxException(new KxError("validation.invalid","Validation failed"))`。HTTP 输出适配器仅为匹配本调用的 validation.invalid 追加 `errors`，按原顺序投影为 `{"code":Code,"path":Path}` 数组，不额外传播 Truncated。SignalR 仅暴露允许的 Completion 错误码。清理在当前尝试的 finally 中完成，不能按 TraceId 在进程表中查找，共用追踪 ID 的并发调用也必须独立。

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

```json
{"code":"validation.invalid","errors":[{"code":"range","path":"/a~1b~0c/2"},{"code":"blank","path":"/z"}],"status":400,"title":"Bad Request","traceId":"11111111111111111111111111111111","type":"about:blank"}
```

以上 HTTP 样本按字段值和错误数组顺序比对，不约束对象成员顺序。对应调用 ID 为 7 的 Hub 错误为 `{"type":3,"invocationId":"7","error":"validation.invalid"}` 后随一个 0x1e。无 invocationId 的通知不回帧。内部观测仅记录错误数量和 Truncated。若独立应用需要编码可重放的测试结果，另建 `ValidationSample(ViolationSample[] errors, bool truncated)` 和 `ViolationSample(string code,string path)` 两个 sealed record DTO，通过应用注册的 IJsonCodec 编解码。反序列化后重新执行 ValidationResult 构造检查，不信任外部提供的有效性结论。

## 研究依据 · 2026-12-23

- Spring Framework v7.1.1 的 [Validator](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/main/java/org/springframework/validation/Validator.java) 使用类型适用性与独立错误收集。[ValidationUtilsTests](https://github.com/spring-projects/spring-framework/blob/e800fef560027f0508e7c82af2115d7efa446e13/spring-context/src/test/java/org/springframework/validation/ValidationUtilsTests.java) 的 `validationUtilsNull`、`validationUtilsSunnyDay`、`validationUtilsEmptyOrWhitespace` 映射 VAL01，空白集合按 Kx 规则特化。主线 [6774ccd](https://github.com/spring-projects/spring-framework/commit/6774ccd8e29d35898ef2fa47073e86ade0fc0501) 所查文件一致。动态 DataBinder 的字段注入不适用，绑定由传输层生成。
- dotnet/runtime v11.0.1 [Options Parser](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/Microsoft.Extensions.Options/gen/Parser.cs) 分开解析同步、异步规则和重复实现。[EmitterTests.TestEmitter](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/Microsoft.Extensions.Options/tests/SourceGenerationTests/EmitterTests.cs) 的生成文件基线映射 VAL02。主线 [9ab2f02 Emitter](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/Microsoft.Extensions.Options/gen/Emitter.cs) 对自定义范围错误文本有不同处理，故 VAL03 比较语言无关的代码和路径。以上为参考和待验证义务。
