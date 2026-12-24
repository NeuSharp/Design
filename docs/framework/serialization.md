# Kx.Serialization · 可选的静态 DTO 编解码

同一个应用 DTO 经 RPC、消息正文和缓存来回使用时，需要一致的线名、空值和数值规则。独立 `Kx.Serialization` 的主包仅用 BCL，目标 net10.0 和 net11.0，支持显式手写 codec。类型标记和 codec 与使用者协同编译，Roslyn 不入运行时。Core、Rpc、Cache、Messaging、AI 均不增加对本包的传递引用。应用选择接入哪个领域。协议外层和历史持久格式继续由各自模块维护。

## 业务只维护一份订单声明 · J-Orders

Shop 的 Web 项目可先用没有特性的 `public sealed record OrderDraft(decimal Amount,long Id,string Note);`。HTTP、Hub、RPC 只需本身的生成器分支，按同一份编译期字段规则产生私有读写代码。领域外也需要直接读写时，给项目显式引用本包、保留 Kx.Generators 的 PrivateAssets=all，加 partial 和一个 KxJson 标记即可。下例还选装了 [Validation](validation.md)。不做业务校验的消费项目可以去掉 ValidateObject 与 NotBlank。

```csharp
[KxJson("orders.draft", 1), ValidateObject]
public sealed partial record OrderDraft(decimal Amount, long Id,
    [property: NotBlank] string Note);
```

```csharp
var draft = new OrderDraft(1.2300m, 9007199254740993L, "月+");
byte[] body = OrderDraft.JsonCodec.Encode(draft);
OrderDraft copy = OrderDraft.JsonCodec.Decode(body);
```

输出为 `{"Amount":"1.23","Id":"9007199254740993","Note":"\u6708\u002B"}`。客户端可以发送相同值的未转义文本。传入 `"Note":" "` 能解码，入口验证才产生 /Note、blank。数字型 Id 在验证之前失败。业务方法直接收、返 OrderDraft。原始字节协议另行保留，不得重新编码后拿来验证原请求。

1. 从显式参数、返回值、流元素及上传元素取闭合 T。编译期共享同一字段列表与数字策略，不依赖运行时全局 mapper。遇 KxJson 且本轮源声明时为实际调用它的 Http、SignalR、Rpc 单元添加直接 Requires，引用程序集则验证公开静态 JsonCodec 的类型与生成协议。当前编译的 Requires 若指向完全未登记的单元，由驱动仅在直接请求者报 KXGEN002。若上游已登记且无效，保留源头诊断，按依赖闭包静默抑制所有受影响单元。引用库缺所需公开成员另按 KXGEN002。声明非法绝不降级。入口预检对每个显式版本读取一次静态实例，核实引用和二元组。并发请求只共享无状态 codec，验证结果逐次产生。
2. Body 是本例的完整 JSON。Hub 选择 arguments 数组的一个范围或 StreamItem.value，SSE 选择 data.value，RPC GET 走规范查询转换，四者均不把外层对象交给 DTO 解码。外层负责媒体、帧上限、未授权时的受限字段提取和停止检查。DTO 构造只能发生在获准后的业务读取。过滤未知键仍需检查内部重复名，拒绝 Jackson 视图、按媒体改变同一 T 的命名策略和运行时 converter。需公开不同字段时声明不同响应记录并显式投影，避免意外返回只供写入的字段。
3. 消费端用同一字段模型构造 schema。属性按最终线名排序且全部进入 required，nullable 使用 JSON Schema 允许 null 的联合类型。long 与 decimal 均为 string，附 `x-kx-number` 值 int64 或 decimal，int 为 integer/int32，double 为 number/double，数组保留元素可空性和 maxItems=1024。DTO 允许受限未知字段，协议外壳另定。标记根附 `x-kx-type` 和 `x-kx-version`，不向正文写这两个键。JsonPropertyName 覆盖原名，入口启用验证且改名时须有相同 FieldName。AOT 发布核查实际静态调用，不向 BCL 反射串行器兜底。
4. 应用显式接第三方 JSON 时可在原始 handler 中注入独立手写 IJsonCodec，选定版本后冻结绑定。不可用它替换已标记根的静态成员。破坏兼容的变更另建 OrderDraftV2，先双读再切写。测试切片须从用户声明经真实生成到外部字节，单测 JsonCodec 不能证明协议接线正确。

## 公共 API 与所有权

**J-Isolation · 共享编译规则和运行代码的归属。** Serialization 包只依赖 BCL，手写消费者不要求生成器。字段模型由 [Generators 的 G09](generators.md) 在 `Kx.Generators/Pipeline/DtoShape.cs` 维护，只有编译期值。Serialization 的 JsonModel 校验标记、线名、版本和闭合类型，生成声明方独有的 JsonCodec。Rpc 的 DtoGraph、Http 的 Routes、SignalR 的 HubMethods 分别消费字段模型和所选 codec，不相互引用 Features 目录，不引入其他传输。生成器未安装时不得通过程序集扫描补全标记根。第三方协议使用手写 IJsonCodec 只能在显式绑定的边界调用。

对未标记 DTO，消费端独立发射同规则的私有读写逻辑，公开运行包和应用均可没有 Serialization。标记 DTO 的声明程序集直接引用 Serialization，生成器保持私有。应用引用此 DTO 包后应还原 Serialization 以满足公开 JsonCodec 签名，仍不还原声明方的生成器或其他领域依赖。包间调用按真实引用元数据校验，缺失 codec 不生成第二份。信封、签名、授权、重试、压缩和分页均由各协议处理，禁止对协议外壳再套 DTO 生成。

DTO 成员检查按符号逐级遍历基类，拒绝 `System.Exception` 及其派生类型，包含自定义的 KxException 子类。仅通过本模块的静态失败投影返回允许的字段，禁止序列化异常对象。由当前声明的编译单元报 KXSERIALIZATION004。同一声明节点命中 Security 入口禁传检查且已由该单元报告 KXSECURITY004 时，按驱动的同节点诊断仲裁保留安全诊断，其余命中单元仍提交无效状态并停发。未启用 Security 时独立执行本域检查。

```csharp
namespace Kx.Serialization;

[AttributeUsage(AttributeTargets.Class, AllowMultiple = false, Inherited = false)]
public sealed class KxJsonAttribute : Attribute {
    public KxJsonAttribute(string typeId, int version);
    public string TypeId { get; }
    public int Version { get; }
}
public interface IJsonCodec<T> {
    string TypeId { get; }
    int Version { get; }
    byte[] Encode(T value);
    T Decode(ReadOnlyMemory<byte> utf8);
}
public sealed class CodecException : Exception {
    public CodecException(string code, string path, int? byteOffset);
    public string Code { get; }
    public string Path { get; }
    public int? ByteOffset { get; }
}
```

`TypeId` 匹配 ASCII `[a-z][a-z0-9_.-]{0,31}`，Version 1..65535。类型身份是二元组，区分大小写，不依赖 CLR 名称。构造参数非法抛 ArgumentException，生成阶段先报错。无全局注册表、默认动态类型、反射或未知版本猜测。组合根对每个二元组只允许一个闭合 DTO 和一个实例，声明冲突或找不到配置指定版本在接收数据前阻止装配。未在配置声明的历史版本由接收边界处理。编码只返回 JSON 值，不嵌入类型/版本信封。请求级取消、I/O 和所属租户由外层管理。

```csharp
[KxJson("change", 1)]
public sealed partial record class Change(decimal Amount, long Id, string?[] Tags);
```

根必须为顶层 public sealed partial record class，不继承其他记录，不开放泛型。生成一个只读 `public static IJsonCodec<Change> JsonCodec { get; }`，初始化为该类型内部 private sealed 无状态嵌套类 `__KxJsonCodec` 的唯一实例。运行库 Kx.Serialization 的程序集声明 `[assembly: AssemblyMetadata("Kx.Generation", "1")]` 的版本要求见 [生成协议](generators.md)。消费者只经公开接口使用。手写实现显式注入，不标 KxJson。DTO 构造器与 getter 必须无 I/O、无副作用。读者借用输入至返回，不修改或保存输入内存；返回对象独占所有数组。编码器对属性取值一次，调用期间调用方不得并发修改数组，返回独立 byte[]。同一实例可重入，不存本次操作状态。

### J-Product 公开订单与内部明细

同一订单可用于客户回执和内部核对。借鉴 Spring 的 JsonView 选择输出字段，首版固定为**两个闭合返回类型**。选择点在已授权的业务方法，客户端不传视图名，运行时不维护按请求切换的全局选项。

```csharp
[KxJson("orders.receipt", 1)]
public sealed partial record Receipt(long Id, decimal Amount);

[KxJson("orders.audit", 1)]
public sealed partial record AuditReceipt(long Id, decimal Amount, string Note);
```

* 客户入口只返回 `new Receipt(order.Id,order.Amount)`。内部入口另行授权后返回 `new AuditReceipt(order.Id,order.Amount,order.Note)`。与 OrderDraft 同用一套数值和排序约定。内部成员不通过“先序列化后删字段”隐藏。未选择的 getter 应为零读。示例沿用 J-Orders 的订单，客户字节必须恰为 `{"Amount":"1.23","Id":"9007199254740993"}`。
* 每个用途独占 TypeId，旧版 AuditReceipt 或 OrderDraft 不能充当 Receipt 的可替换 codec。声明返回值、生成的 HTTP 响应 schema、Hub 或 RPC 绑定和缓存的类型及版本都使用当前闭合类型，缓存键另纳入用途与授权维度。若用途被错误地接入另一类型的绑定，装配前拒绝。裸 JSON 自身没有 TypeId，宽容读取未知字段仍按原规则执行，不能用一次成功反序列化证明来源或权限。
* 现有用途增加必需字段须升版。发布检查以独立的公开字段清单、固定字节与导出 schema 为准。向 Receipt 直接增加 Note 即使本地编解码自洽也须阻断该发布。新增内部字段只重建受影响的绑定，不改变客户字节。

## 语法、数值和目标类型

| 输入类型 | 编码 | 读取和拒绝条件 |
| --- | --- | --- |
| DTO | 单公开构造器，参数与 public get/init 实例属性同名同类型；按最终线名 Ordinal 排列 | 不看声明顺序。按原构造器顺序一次构造。所有属性都必须出现，包括 nullable 和有默认值的参数。null 仅给许可的引用或 Nullable |
| 字符串和属性名 | 有效 Unicode，默认属性名保持原样，重命名只认 JsonPropertyName，输出紧凑 UTF-8，无 BOM、末尾无换行 | 线名 1..48 UTF-16 单元，无控制字符，不规范化。先解转义后按 Ordinal 比较，等价转义算重复。输入不得用替换符掩盖非法 UTF-8 或孤立代理项 |
| bool、int | 小写布尔，Int32 用 JSON 数字十进制整数 | 布尔不收 0/1。整数只接受 `-?(0\|[1-9][0-9]*)`，负零按零读，禁止指数和小数；溢出失败 |
| long、decimal | JSON 字符串，InvariantCulture，零一律 `"0"`，无正号、指数、前导零和小数末尾零 | long 覆盖完整 signed 64 位。decimal 先验词法、0..28 位小数、去点后系数不超过 79228162514264337593543950335，按 decimal 构造并重写比较解转义后的原文。拒绝隐式舍入、指数、负零和非最短字符串 |
| double | 有限 JSON number，按 Utf8JsonWriter 往返数值格式，正负零统一写 0 | 禁 NaN、Infinity、字符串数字与解析后非有限值。非零字面量下溢到零拒绝。只用于近似测量，不用于金额与 ID |
| 一维数组、嵌套记录 | 数组保持次序，元素按自己的可空性。嵌套 DTO 使用同一组读写规则 | 不收直接数组套数组、object、字典、开放泛型、反射多态、循环、枚举、时间或任意 converter。二进制和时间用应用明确声明的字符串或精确整数 DTO，禁止按宿主区域猜测 |

单值上限 1,048,576 UTF-8 字节；根容器深度 1，最大 16；每数组 1024 项，每对象 256 个键，每字符串 65536 UTF-16 单元。按值递归计数，未知字段也受限。宿主、缓存帧、消息帧、HTTP 和 Hub 更小的限额在各自边界再次生效。标准 JSON 空白可在输入根前后出现，只许一个根，禁止注释、尾逗号和额外内容。未知属性通过全量词法、结构、重名、大小和 Unicode 校验后跳过；不将其扩展保存或解释成权限。协议要求拒绝未知字段时使用协议自身的读者。

## 读写算法、错误与生成诊断

1. 生成器在 Features/Serialization 读取直接标记和引用元数据，读取 Generators 的 G09 字段模型，角色 JsonCodec。先验证根、成员绑定、名称、类型图、可空注解和版本。Ordinal 排序，按闭合类型生成私有静态读写方法，复用重复形状。用静态调用共享已知声明，不读取本轮其他生成器输出、不把 DTO 注册进全局字典。更改一个字段只失效其可达根。
2. 读取先检查总长和 BOM。Utf8JsonReader 按顺序处理 Token。属性名解码成有效文本，当前对象独立记录全部名称，已知字段用出现位图，未知子树逐 token 扫描，不得直接 Skip 从而漏掉重名键。已知值在暂存区按类型转换；遇 EndObject 检查缺失字段，多个缺失按线名顺序只报第一项。先确认单一根和无尾项再向上层交付。禁止先绑定到 Dictionary 再检查重名。跨分片交由有界帧读取器合并，切片不完整不得试图交付半个 DTO。
3. 依次处理每个属性。先写属性名并核对预算，再调用一次 getter，就地验证形状、可空性和字符串后写值。使用 Utf8JsonWriter，Indented=false、SkipValidation=false、默认转义器。由受限私有缓冲分段承接，写入值达到字节上限仍合法，超出则丢弃全部，不暴露半个结果。允许 writer 为下一个 token 请求超过剩余空间的暂存区，不能把所请求的容量当成实际长度。每个属性名、标量、开始或结束定界符写完即以 long 检查 `BytesCommitted + BytesPending`，包括尚未 Advance 的字节。恰等上限合法，超过即在切换 Path、访问下一元素或 getter 之前报 serialization.limit。属性名与值归该属性，数组元素归该索引，定界符归对应容器，根结束符归空路径，分隔符计入本次写入的 token，ByteOffset=null。缓冲的 Advance 也按实际累计字节做硬检查，超限归当前 token。失败时丢弃整个私有结果，清理期间重复 Flush 不能掩盖首错。单字符串最坏临时区按每 UTF-16 单元 6 字节加标点保留，禁为每个字段都分配 1 MiB。复杂度随输入字节和已验证键数线性增长，成员排序在编译期完成。无每次调用 JSON DOM。
4. 失败统一 CodecException。Message 固定为 Code，Path 为已知声明的 JSON Pointer，根为空，数字索引从 0 起，`~` 与 `/` 依次转义为 `~0` 与 `~1`。未知字段内部只留最近已知父路径。ByteOffset 为输入 token 起点的零基 UTF-8 字节偏移；词法异常使用 JsonException 的行号和行内字节位置换算，写出或不可定位为 null。异常不包含值、未受信键或原始底层消息。RPC 请求解码失败映射 rpc.payload，结果编码失败按内部错误处理。缓存读失败 cache.corrupt、写失败 cache.codec。消息适配器只在 Decode 边界将坏正文的 CodecException 换成无原始内容的 FormatException，由消息层按 messaging.malformed 隔离。用户构造失败属于处理故障，保留外层重试规则。授权、业务校验和重试不在本包。
5. 先总长，再按读取次序报告首个失败。`serialization.limit` 对应全部上界，`serialization.syntax` 对应 UTF-8、BOM、未配对代理项、畸形或多根，`serialization.duplicate`、`serialization.missing` 对应键，`serialization.type` 对应 null/形状，`serialization.number` 对应范围、非有限或非规范数值，`serialization.construction` 对应用户构造或 getter 异常。数值 token 代替 long 字符串为 type。深度在进入容器前用自有计数检测，底层 Reader 限制设 17，避免先被默认语法异常覆盖。

| 生成诊断 | 位置和排除条件 |
| --- | --- |
| KXSERIALIZATION001 | 非法 TypeId 或版本、同程序集不同根抢占同一二元组。报在特性参数 |
| KXSERIALIZATION002 | 根非 partial、不可访问、非密封或构造器不唯一，定位声明 |
| KXSERIALIZATION003 | 名称非法、属性和参数不匹配、required 缺构造器承诺、线名碰撞或冲突特性，定位属性 |
| KXSERIALIZATION004 | 无法静态表示的类型、未知可空性、嵌套数组或循环，报告完整成员路径 |
| KXSERIALIZATION005 | 保留的 JsonCodec 或 __KxJsonCodec 已存在，定位已有成员 |

错误不发该根代码。其他可用根继续发射。全局生成版本缺失按 KXGEN 诊断。Rpc 引用同一已标记 DTO 时复用该 codec；跨程序集检查静态属性和版本，原有 RPC-only DTO 仍支持自身生成。双方以 [F28](gates.tsv) 的字节对照约束行为。

## 从声明到运行的补充裁决

* 生成与 RPC 共用编译期字段模型，独立于任一运行时包。根和嵌套声明都必须有可见、非泛型、非抽象的密封 record class 形状；只有直接标记的根必须为顶层 partial。只检查公开实例属性，排除合成的非公开 EqualityContract。禁止索引器、公开实例字段、ref/out 参数、普通 set、单侧不可见的 get/init、额外计算属性、形参与属性可空性不一致。位置记录的线名取生成属性上的 `[property: JsonPropertyName(...)]`。除这一特性外，改变字段读写行为的 System.Text.Json.Serialization 特性均报 003。线名为空、控制字符、孤立代理项或长度超限同报 003。未知可空性报 004。不可访问或形状不合法的子类型给根报 004 并给出从根开始的最短成员路径，按线名 Ordinal 打破并列。生成层按符号身份遍历并记忆每个类型，访问栈检测环，已完成节点可重复使用。类型图最长容器路径超过 16（数组也占一层）或静态字段数超过 256 报 004。引用的其他已标记子类型仍按嵌套值展开，不重启深度计数、不写版本信封。
* Bind 对公开形状检查通过的类型再核对 [C# required 构造规则](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/keywords/required)。有 IsRequired 属性时，所选公开构造器须带 BCL 的 `System.Diagnostics.CodeAnalysis.SetsRequiredMembersAttribute`。只检查该构造器的实际特性，不推断赋值语句，也不使用复制构造器上的特性。缺失时根按线名 Ordinal 定位首个 required 属性报 KXSERIALIZATION003，作为子记录时在根报 KXSERIALIZATION004 并附到该属性的成员路径。仅抑制受影响单元及依赖输出。通过后只发一次构造调用，不补对象初始化器。该标记不免除读取时每个属性必须出现的检查。
* 属性名与已知及未知字符串的读取都要完成合法性校验。确认 TokenType 后才调用 [GetString](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/System.Text.Json/src/System/Text/Json/Reader/Utf8JsonReader.TryGet.cs#L17-L42)。该调用因非法字节或转义代理项抛出的 InvalidOperationException 在此小范围转 syntax。构造器和 getter 的同类异常单独转 construction，异常对象不保留原始 InnerException。未知键同样执行 1..48 名长限制，超长报 limit，空键和控制字符报 syntax。键先查有效性，再查重名，再计新键容量。未知值中的数字按 JSON 数字语法扫描，不投影为 double，不为将来可能的新字段推断数值范围。声明为 double 的字段由 [TryGetDouble](https://github.com/dotnet/runtime/blob/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/System.Text.Json/src/System/Text/Json/Reader/Utf8JsonReader.TryGet.cs#L1169) 转换后显式查有限性。判断非零下溢只看指数前的有效数字，`0e-400` 和 `-0.00e99` 均为合法零。
* 已识别重复字段定位第二次属性起始双引号，缺失字段定位对应对象结束大括号，类型/数值/无效字符串定位对应值的 token 起点。未知名字的错误只暴露已知父路径。BOM 定位 0，总长超限定位首个越界字节 1048576。底层 [BytePositionInLine](https://learn.microsoft.com/en-us/dotnet/api/system.text.json.jsonexception.bytepositioninline) 配合 LineNumber，在原始字节中找到第 N 个 LF 后的起点再相加，N=0 取 0，CRLF 只算一个换行。禁止按字符数换算。构造或 getter 失败 ByteOffset=null，Path 为该对象或该属性的已知路径。编码根 null 和读取 null 根均为 type、空路径，前者无偏移，后者为首个非空白 token。
* 读取按完整文档验证再构造，避免合法前缀触发用户逻辑。第一遍以固定类型分支验证并丢弃临时标量，不调用用户代码。确认根结束且无第二根后，用同样的输入第二遍从内至外各构造一次，未声明值只消费不构造。借用期间调用方冻结输入。数组按实际元素数增长，单个数组容量不得超过 1024，禁止按声明上限为每个节点预留。写入按 Ordinal 逐属性取值一次并立即验证写入，私有缓冲最终 Flush 成功后才公开结果。无预扫 getter。传递路径包含同一实例两次时按两处 JSON 值分别编码，解码不重建引用身份。
* 绑定只存在于消费组合根。以 `(TypeId,Version)` 查找时键完全相同且 DTO 和 codec 引用均相同的重复声明折叠，其他重复绑定启动即拒绝。缓存把 Schema 显式对齐请求版本，消息把 Kind 和 Version 显式对齐，RPC 按声明绑定方法和 DTO。先逐项核对配置声明的外层键、DTO 类型、目标版本及 codec 实例。任一项缺失或不匹配，组合根拒绝启动，零接收、零 handler 调用。静态 codec 不跨版本补缺字段。
* 运行中保留处理历史帧的外层入口。消息按可信来源与原始头的 Kind、Version 精确查表，已知 Kind 的未登记版本按 messaging.unsupported_version 隔离，零解码、零派发。由消息层按租户内 (source,receiptId) 去重保留完整原帧，隔离确认后才 Ack。恢复双绑定不会自动投递。授权重放同一隔离条目时按原帧和原生产者 ID 进入原版本读者，升级只产生内存对象。组合夹具用持久条目状态阻止完成后再次投递，业务去重由消费方按原键和原字节负责。不得由 codec 自行认领消息或承诺恰好一次。

### F28 联合消费入口

`tests/framework/F28/` 的同编译分支直接引用 Kx.Core、Kx.Serialization、Kx.Cache、Kx.Messaging、Kx.Rpc、Kx.Rpc.Http、Kx.Rpc.SignalR、Kx.Http、Kx.SignalR 与私有 Kx.Generators，启用隐式 using 和 nullable。下例与已标记的 Fixtures.V1.Change 分文件编译。仅用无流 Submit，服务使用显式授权清单。桥代码只在测试消费者，主包无协议依赖。

```csharp
using Kx.Cache;
using Kx.Core;
using Kx.Messaging;
using Kx.Rpc;
using Kx.Serialization;

[assembly: RpcGenerate(typeof(Fixtures.V1.IChanges), RpcBinding.Http)]
[assembly: RpcGenerate(typeof(Fixtures.V1.IChanges), RpcBinding.SignalR)]
namespace Fixtures.V1;

[RpcService("catalog", 1)]
public interface IChanges {
    [RpcOperation("submit", "POST")]
    Task SubmitAsync(Change request, KxContext context);
}

internal sealed class Body<T> : ICacheCodec<T>, IMessageCodec<T>
    where T : notnull {
    private readonly IJsonCodec<T> json;
    internal Body(IJsonCodec<T> codec, int version) {
        if (codec.TypeId != "change" || codec.Version != version) throw new ArgumentException();
        json = codec;
    }
    public string TypeId => json.TypeId;
    public byte[] Encode(T value) => json.Encode(value);
    public T Decode(byte[] bytes) => json.Decode(bytes);
    public T Decode(ReadOnlyMemory<byte> bytes) {
        try { return json.Decode(bytes); }
        catch (CodecException ex) when (ex.Code != "serialization.construction") {
            throw new FormatException();
        }
    }
}

internal static class Consumer {
    internal static MessageTable Bind(Body<Change> codec,
        Func<KxScope,IMessageHandler<Change>> resolve) =>
        MessageTable.Create(b => {
            b.Output("outbox", "change", 1, codec);
            b.Input("inbox", "change", 1, codec, resolve);
        });

    internal static (Kx.Http.HttpRoute[], Kx.SignalR.HubMethod[]) Routes(
        KxRoot root, KxSlot<IChanges> slot, IClock clock,
        Func<string,object,KxScope,KxContext,Task> validate) =>
        (new KxGenerated.IChangesHttpServer(root, slot, clock, validate).Routes(),
         new KxGenerated.IChangesSignalRServer(root, slot, clock, validate).Methods());

    internal static Task<Receipt> SendAsync(MessageTable table, IMessageTransport transport,
        IClock clock, Change value, KxContext context) =>
        new MessageBus(table, transport, clock).SendAsync("outbox",
            new Envelope<Change>("A","change",1,null,null,0,value), context);

    internal static byte[] CacheFrame(Body<Change> codec, Change value, IClock clock) {
        var payload = CacheWire.Encode(value, codec);
        return CacheWire.Frame(payload, clock.UtcNowUnixMs, 60, CacheConsistency.Instance);
    }

    internal static async Task<Settlement?> ReplayAsync(IMessageDispatch dispatch, string id,
        int attempt, ReadOnlyMemory<byte> frame, KxContext ctx,
        Func<string,string,ReadOnlyMemory<byte>,KxContext,Task<bool>> isDone) {
        if (await isDone("inbox", id, frame, ctx)) return null;
        return await dispatch.DispatchAsync("inbox", id, attempt, frame, ctx);
    }
}
```

1. 组合根先校验各绑定版本、唯一实例和完整读者集合。v1 固定 `var codec = new Body<Change>(Change.JsonCodec, 1);`。Consumer.Routes 传入已注册的 Scoped 服务槽和只允许 catalog.v1.submit 且值为 Change 的显式空验证分支。两种生成客户端用 IRpcHttpChannel 和 IRpcHubUnaryChannel 捕获正文与 arguments，再交真实 [HttpRouter](http.md) / [HubSession](signalr.md)。手写 [IRpcJson](rpc.md) 对照只负责 Read(string) 和 Write(Change)，以严格 UTF-8 接入同一 codec，不代替上述服务端。
2. 固定时钟 1000，CacheFrame 返回 79 字节。以 `CacheWire.Decode(frame, codec, 1000, CacheConsistency.Instance)` 读回，另用 `CacheWire.Key(new CacheKey<Change>("changes",1,"A"), codec.TypeId, verified)` 比较 Schema=2 的独立键。双读时按旧键的 Schema 选择 codec。
3. 用 Consumer.Bind 构表，Consumer.SendAsync 经真实 MessageBus 交给计数 IMessageTransport。GetLimits 返回 `new MessageLimits(120000,100,240000)`。SubmitAsync 复制唯一原帧，返回一项 `new Receipt("A",SubmissionState.Accepted)`。以 `new Kx.Messaging.MessageDispatch(table, root, quarantine, clock)` 调用 `DispatchAsync("inbox","r1",1,original,verified)`。验证 MessageTable.Inputs()/Outputs()、Receipt、Delivery.Original、Handler 次数和 Settlement，禁止另拼消息头替代发送。制造坏正文时单独修正帧长，须命中正文错误分支。
4. J07 把另一 CLR 类型 Fixtures.V2.Change 和 v2 的 Body 同法注册，Input/Output 版本显式为 2，RPC 新建 major=2 的独立接口。撤掉 v1 读者但保留 v1 绑定必须在建表前拒绝。撤掉绑定模拟误部署仅在隔离演练强制执行，正常发布的 MessageRollout.MissingReaders 仍须阻止缺历史读者的候选。IQuarantine.StoreAsync 按已验证租户、来源、receiptId 持久保存原帧与原因，同键同字节返回 Accepted，不同内容拒绝覆盖。恢复后，受信控制器重验授权、重取原帧并按键串行调用 Consumer.ReplayAsync，attempt 递增。isDone 对照同租户、来源、receiptId、原帧，冲突拒绝。只有 handler 把效果与原键、原字节的完成记录一起提交才算完成，单有 Ack 不算。已完成返回 null，重启后再次查持久记录。该夹具不使 Messaging 或 Serialization 依赖具体存储。

## 版本、领域接入和成熟参照

调用方将 `(change,1)` 绑定到消息 Kind/Version、缓存 TypeId/Schema、明确的 RPC DTO。RPC major 在服务定义另行声明。它们在用例中同为 1，不允许推导业务协议版本。写入 v2 前先部署 v1/v2 读者，按原始版本选择 DTO，显式纯转换升级，可保留原文用于幂等比较。新增必需属性同样升版，旧数据重读不能自动补默认值。停旧写、排空队列及历史恢复窗口，再退役旧读者。不能用重编码后的字节替换已经确认的原始请求。Harness 快照、AI 工具 Schema、Hub 帧、外部 API 和签名原文遵从各自协议。

2026-12-23 核读 dotnet/runtime [v11.0.1](https://github.com/dotnet/runtime/tree/ee358105ac01d75539f3b08a5afd8230664af4ff/src/libraries/System.Text.Json) 和 [开发线 Reader](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/System.Text.Json/src/System/Text/Json/Reader/Utf8JsonReader.cs)、[Writer](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/System.Text.Json/src/System/Text/Json/Writer/Utf8JsonWriter.cs)。开发线涉及转义位置和跨段 UTF-16 暂存实现变化，故锁定分片、错误位置和代理项复验。按 [官方生成模式](https://learn.microsoft.com/en-us/dotnet/standard/serialization/system-text-json/source-generation-modes) 分清只写优化与读写元数据。采用官方读写原语和静态构造。官方 JsonSerializerContext 只作独立对照或已有协议的显式选择。默认[转义策略](https://learn.microsoft.com/en-us/dotnet/standard/serialization/system-text-json/character-encoding)可能跨版本变更，升级要按字节复验，禁止把这种输出当作通用规范化或签名格式。

* [ReaderTests](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/System.Text.Json/tests/System.Text.Json.Tests/Utf8JsonReaderTests.cs) 的 TestDepthBeyondLimit、InvalidJsonSplitRemainsInvalid 与 CommentsAreInvalidByDefault → J03、J04。
* [RequiredKeywordTests](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/System.Text.Json/tests/Common/RequiredKeywordTests.cs) 的 RequiredPropertyOccuringTwiceInThePayloadWorksAsExpected → J02，Kx 更严格地拒绝重复键。[WriterTests](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/System.Text.Json/tests/System.Text.Json.Tests/Utf8JsonWriterTests.cs) 的 EscapingTestWhileWritingSurrogate、InvalidBufferWriter → J04、J05。
