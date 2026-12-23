# WASM · 编译器与宿主可替换契约

2026-12-23。WASM 是每个模块的兼容性维度，无 `Kx.Wasm` 运行时包。默认研究基线为 SharpFlare 0.2.1 配 NetWasm 0.16.1。NetWasm 0.17.1 和 .NET 12 NativeAOT WASI 分列考察。桌面 NativeAOT、浏览器 WASM、WASI 核心模块和 Cloudflare Worker 的成功不能互相代替。

## 上游、可复现边界与本地反例

| 输入 | 事实和采用规则 |
|---|---|
| [SharpFlare 0.2.1 工程](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/SharpFlare.csproj) 和 [SDK.props](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Sdk/Sdk.props) | 工程仅在构建 SDK 主版本至少为 12 时添加 net12.0-wasi。包是否带 WASI 资产取决于打包环境。SDK 在目标选择前导入 NetWasm.Sdk，选 WASI 不能据此声称构建不涉及 NetWasm。 |
| SharpFlare 主线 [props](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare.Sdk/Sdk/Sdk.props)、[targets](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare.Sdk/Sdk/Sdk.targets) 和 [GenerateSharpFlareWorkerTaskTests](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/tests/SharpFlare.Tests/GenerateSharpFlareWorkerTaskTests.cs#L195-L376) | 主线已指定 NetWasm 0.17.1。W2 采用 Execute_FetchOnly、IdenticalInputs、WasiRuntimeFlavor 测试的裁剪、稳定输出和旧文件清除要求。WASI reactor 以发布输出和导出表为准，不能把 NetWasm 的 interop.json 复制过来。 |
| [NetWasm v0.17.1](https://github.com/zion-sati/NetWasm/releases/tag/v0.17.1)，主线 [HostInteropCompilationTests](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/tests/NetWasm.Compiler.Tests/HostInteropCompilationTests.cs) 和 [许可证清单](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/LICENSE.md) | W1/W3 参考 CompilerBuildsIdiomaticTaskAndValueTaskImports、日期与 nullable 边界。编译器、运行库、生成资产和 GC 分别按实际版本登记许可证。Kx 的 MIT 不能替代工具许可审查。 |
| [.NET 官方 daily 列表](https://github.com/dotnet/dotnet/blob/main/docs/builds-table.md)、[本次 12.0.100-alpha.1.26618.118 源码](https://github.com/dotnet/dotnet/tree/3a82b491c58a94aa5d40387b47f3256d24f0f79d)、runtime 主线 [WasiHttpHandlerTest](https://github.com/dotnet/runtime/blob/9ab2f025191d4acbd4be4b390ee2054933a535a0/src/libraries/System.Net.Http/tests/WasiHttpHandlerTests/WasiHttpHandlerTest.cs) | W3 采用 Asynchrony 和 Cancellation 两组语义。条件化的重定向、解压缩和代理能力不作为 Worker 默认值。仓库稳定 SDK 11.0.101 与 12 预览隔离，两者的 BCL 和 NuGet 解析须实测。 |

**2026-12-23 本地记录**。macOS arm64、Node 24.23.0、Wrangler 4.176.0、workerd 1.20261216.1、兼容日期 2026-12-01。三列使用同一研究样例，源文件 SHA-256 为 `b04b05c416a1ffdcf2295914ce20cf589748b9594658311673541154a661a6f1`。手写 Worker 的 fetch 在 4 字节数组偏移 1、长度 2 的 Memory 切片中将相对位置 1 写成 9，ValueTask 返回长度。将两个 CancellationTokenSource 链接，IAsyncEnumerable 先给出 9007199254740993，随后取消第二个父令牌，下次移动前抛取消。返回首个整数、子令牌是否取消、绝对位置 2 的值、切片长度。内部 await 为已完成的 Task，真实 Promise 挂起另测。

| 研究路径 | 观察结果 |
|---|---|
| N，.NET SDK 11.0.101，net10.0-netwasm，SharpFlare.Sdk 与 SharpFlare 均为 0.2.1，NetWasm 0.16.1 | Release 的独立 wasm 126,349 字节。workerd HTTP 返回 `9007199254740993\|True\|9\|2`。 |
| W，SDK 12 预览、wasi-sdk 34.0，net12.0-wasi / wasi-wasm，相同公开 NuGet | 还原选中 `lib/net10.0/SharpFlare.dll`。生成的 SharpFlareExports.g.cs 第 17 行找不到 SharpFlareWasiBridge，CS0103。**此组合禁止标为兼容。** |
| W 对照，仅替换为上述 0.2.1 同提交源码经 .NET 12 构建的隔离研究包 | 实际选中 `lib/net12.0-wasi1.0/SharpFlare.dll`，NativeAOT 发布的独立 wasm 816,823 字节。workerd 返回同样四项。该包不作为发行依赖。 |

两个 12 预览过程还出现 macOS 的 NwFramerSessionQueue 重复类警告。以上为一次局部机制验证，无 Kx 产品、真实云端或大规模压力结论。体积未计 JS 和压缩，不能据此设定发布预算。保留公开包失败列，直到上游正式资产自身通过。缺少 WASI 资产时不改用桌面 DLL、不引入私有反射或手改生成代码。

## 运行模型和升级决策

* 可移植层使用已登记的 BCL。`Kx.Cloudflare.Runtime` 与 `Kx.Cloudflare.Abstractions` 各只发行一份 net10.0 契约资产，net11.0 消费者必须复验选中的同一 DLL。其余非 SQL 可移植类库统一面向 net10.0 和 net11.0 双目标，SQL 子图按[项目表](../sqlite/contracts/projects.tsv)逐包确定。预览编译器和宿主 import 仅进入独立测试消费者及平台适配实现。编译期工具只从 analyzer 路径进入编译。无运行时 Roslyn 或 ASP.NET 依赖，禁止从反射回退到动态代理。支持某方法须同时证明编译、链接、裁剪后执行和异常分支。
* manifest 以 `(module,operation,tfm,rid,sdk,compiler,adapter,compatibility_date,flags,environment)` 为精确键。保存 package/version、compile/runtime DLL 路径与 SHA-256、MVID、生成文件摘要、导入和导出名称及签名、桥协议版本、JS 资源、工具校验和、限制值、警告、观测来源。资格按下节完整候选身份查询，配置键本身不能放行。更换键的任一项创建新记录。
* 每次宿主调用独立建立 context、作用域和句柄集合。取消发生在派发前则零次 I/O，派发后必须结算，提交结果不被取消覆盖。Promise 返回时匹配原 invocation 和未释放的 token，重复完成忽略且记录异常，过期回调不得操作新请求。实例被回收时丢弃内存作用域，恢复只读取经过验证的持久化状态。禁止假设线程、文件、定时器、网络套接字或 AsyncLocal 可用。
* 主线先保持 N 的语义，变更按同编译器换 SDK、同宿主换编译器、同编译器换宿主三个独立对照执行。N+ 只替换 NetWasm 为 0.17.1。W 由具备正式 WASI 资产的上游包重新资格验证。先比较同 TFM 的可移植 API，再比较实际被选中的 net10 与 net11 行为。差异追溯到相关模块和 [U01–U10](../sqlite/contracts/upgrades.tsv)。失败回退至上个通过的完整提交和工具清单。没有通过记录时保持未支持，禁止同一请求运行时切换后端。

## 证据归属与不可测场景

能力键标识同一配置。每次执行再按产品提交、Design 锁、实际资产清单摘要、探针输入摘要与运行编号独立归档。flags 先去重再按 Ordinal 排序，缺省为空序列。环境固定为 managed、native、workerd、remote 或 wasi-runner，纯编译阶段记录目标环境。Local 与 Remote 绑定不同环境键。Remote 引用除 environment 外同配置、同资产的 Local 原件，部署环境的绑定槽和权限单独比对。真实云端未运行时，不能将 Local 行升级为 Remote。

**资格查询。** 发布工具的输入为 `Resolve(Candidate identity, string positiveRunId, IReadOnlyList<string> controlRunIds)`，返回 Unknown、Blocked、Built、Local 或 Remote。Candidate 按十字段配置键、产品提交、Design 锁摘要、完整资产清单摘要、固定探针输入摘要逐项精确匹配。清单按规范化相对路径和 Ordinal 顺序冻结所有 DLL、wasm、JS、锁、工具、导入导出签名、绑定清单及生成资产的原字节摘要。实际资产重算与声明不符即 Blocked。新身份未登记为 Unknown。禁止只凭配置取最新或最高结果。

每次运行冻结角色 original 或 control。control 另存父原件身份、父运行号、唯一变更及独立预期。它只能向匹配原件贡献对应的预期拒绝证明，自身永不开放。评估先匹配原件及指定运行，再按本列预登记集合逐一核对必需正例、负例的父子关系、实际差异、拒绝阶段与零写入。缺行、重复或错关联不能提升，行为错判阻断本次候选。旧记录不得拼接，原件与故障副本的归档顺序不影响结论。回退仅能选上一套完整通过的身份，并另取新实例只读复验。

**宿主列。** N、N+、W 是独立构建列，Worker 本地资格分别在 workerd 运行。C 是指定某一已通过本地验证的公开发行列在隔离 Cloudflare 上的追加验证。每个 C 记录必须指向唯一原列、Local 运行和原件摘要，沿用其工具、入口和已发布字节，环境为 remote，不能独立选新编译器或研究包。多个原列分别出 C 记录，不得合并。缺少目标映射或参与者输入阻断该项预检，其他已解析项可独立验证。

| 证据 | 裁定 |
|---|---|
| 无 SDK、无隔离凭据、宿主不可达且尚未启动该探针 | 本次为环境阻塞，资格 Unknown，保留原因及最后成功步骤。以前的合格记录只供原部署使用 |
| 已发现必需资产缺失、恢复出错误 DLL、链接失败、ABI 不匹配或实际行为不符 | 对应身份 Blocked。失败样例命中单独算负例通过，仍不开放能力 |
| 还原、Release、裁剪与 ABI 核对通过，实际运行尚未完成 | 最多 Built。wasi-runner 通过仅证明该 runner，不授予 Worker 能力 |
| 本地实测通过、远程不可观测，或只取得远端样本没有可靠计数 | 本地保留 Local。缺少必要的远端正确性证据不得宣称 Remote。可选性能项写 unavailable、具体原因及替代观测，按[共同预算](testing.md)单独判定 |

纯工具、分析器及设计期生成器在构建机运行，设备侧验收的是最终消费程序集。没有适用 ABI 的工具不得通过伪造空 Worker 取得资格。若编译器完全消去了某个待测调用，则该正向路径无有效覆盖，须换成宿主提供运行期输入，校验可见输出与实际调度次数。删除导入的反例必须修改已证明可达的调用，不能只删除未用符号。


W6 对实测可达的每个必需导入先核对模块、名称、种类和函数类型索引，再比对有序参数与有序结果的数量及每个类型，最后验证实际配套脚本摘要。负例每次只变更宿主一项，guest 仍为原始合法模块，独立记录变更后清单与父清单的差异。仅报摘要不同或 guest 无效不能证明签名拒绝正确。校验在实例化并执行测试写入之前完成。
