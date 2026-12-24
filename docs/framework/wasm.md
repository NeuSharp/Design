# WASM · 编译器与宿主可替换契约

2026-12-24。当前产品只有一个 Worker 编译目标 N，使用 [NetWasm.Sdk 0.17.1](https://www.nuget.org/packages/NetWasm.Sdk/0.17.1)、SharpFlare 0.2.1、SDK 11.0.101 和 net10.0-netwasm。C 是同一份 N 产物的真实部署验证。W1–W10 是测试编号。未来的运行时只在宿主适配边界考虑可替换性，不创建新目标、依赖或验收前置。没有 Kx.Wasm 运行时包。

## 一份 Worker 业务源码和可替换的宿主 · W7

从 [Boot](boot.md) 的 `worker` 模板开始，先在 net11.0 运行 app 与 worker 切片。业务入口为 [CF16](cloudflare.md) 的 WorkerEntry.SizeAsync，输入是已验证的订单号、上下文和本次事件的资源，输出是可空的字节长度。用户更换编译器不改入口、服务、权限声明、对象键或测试预期。桌面测试不加载 SharpFlare。不同目标按以下边界消费。

| 模板内容 | 编译与替换边界 |
| --- | --- |
| `src/Shop/Business/` | 只放业务、RequestResources、WorkerEntry 和 Kx.Generated.App 的用户声明。静态组装、启动与作用域规则和线上一致。按显式相对路径把相同源文件链接进两个消费项目，在各自编译中生成装配，不引用桌面 exe 或复制其生成树 |
| `src/Shop/Shop.csproj` | Boot 主工程，Program.cs 是托管入口。无绑定的生产构建只能做本地装配检查，不伪造工作成功。tests/worker/Slice.csproj 按 KxSlice=worker 使用同一工程，只有测试分支能注入替身 |
| `src/Shop.Worker/Shop.Worker.csproj` | N 的独立入口，SharpFlare.Sdk/0.2.1、net10.0-netwasm，与 Shop 同样直接引用 Core、Boot、Providers、Providers.Cloudflare、Cloudflare.Runtime，另引 Cloudflare.Runtime.SharpFlare。生成器为 PrivateAssets=all。按 CF16 的显式 Compile 链接 Business 下同一集合。不引用 Shop，不需要生产友元。Worker.cs 为普通用户源，直接声明 SharpFlare 识别的 FetchAsync，调用 CF16 的启动、句柄登记、准入、开域及释放。不让另一个生成器去发现刚生成的入口 |
| `src/Shop.Worker/wrangler.jsonc` | main 指向 `build/worker/shim.mjs`，固定 compatibility_date=2026-12-01，本例仅一个名为 OBJECTS 的 R2 槽。工具版本写入宿主独立锁文件。示例本地桶名 orders-local。生产资源映射由部署系统提供，禁止从开发环境自动继承 |

**本地路径。** 进入模板根，先做 `dotnet kx test-slice worker`。再在宿主目录用锁定的 SDK 和本地 CLI。首次独立还原生成并审核锁文件，复验用以下命令。无云凭据时只允许本地模拟。

```sh
cd src/Shop.Worker
dotnet restore Shop.Worker.csproj --use-lock-file --locked-mode -p:SharpFlareNetWasmSdkVersion=0.17.1
dotnet build Shop.Worker.csproj -c Release --no-restore -p:SharpFlareNetWasmSdkVersion=0.17.1
npm ci
./node_modules/.bin/wrangler dev --local --no-latest --persist-to ./local-state
```

固定 [SDK.props](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Sdk/Sdk.props#L7-L25) 和 [构建目标](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Sdk/Sdk.targets#L143-L155) 决定 N 的默认输出位置。启动 dev 前执行下文资产和 ABI 预检，输入必须是本次构建，检查失败不启动。只允许宿主测试夹具在隔离目录预置 A/orders/o1 三字节数据。受保护的查询入口由测试适配器提供真实可验证的本地凭据，A 查 o1 得 3，B 查同键缺失，取消不会导致下一次调用取旧句柄。

**W8 · 从干净检出复建同一个 Worker。** 用 `global.json` 锁定 11.0.101 并设 rollForward=disable。SharpFlare.Sdk 会在项目正文前导入编译 SDK，版本须由调用方传为全局属性。初次生成锁时只去掉 `--locked-mode`。按构建机 RID 审核并保存 `packages.<rid>.lock.json`，托管工程的 packages.lock.json 不可替用。检查预期文件存在、摘要和实际解析版本后才运行上述命令。只传 locked-mode 在没有锁文件的空目录仍可能还原成功，本轮已用独立副本复现。必须同时要求写锁与锁定模式，并检查锁未被改写。发布工作流不生成新锁。

**部署。** 在发布系统先固化不含凭据的槽、权限、入口、兼容日期、flags 和完整候选标识，验证没有本地替身、测试常量或隐式重建命令。锁定相同 CLI 在专用隔离部署核对实际上传文件与本地测试文件的字节和导入签名，打包改写后须用最终包重验。仅允许有本地合格证据的候选进入对应远端资格试验，远端通过后才放行业务流量。更换 bucket、权限、入口或 ABI 重新判定。在途写入结算后才回退已验证的整套资产与绑定版本，不能把未决写投给旧实例。

## 上游、可复现边界与本地反例

| 输入 | 事实和采用规则 |
|---|---|
| [SharpFlare 0.2.1 工程](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/SharpFlare.csproj) 和 [SDK.props](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Sdk/Sdk.props) | W2 使用全局属性选择已锁定 SDK，读取还原图、实际导入与运行包，拒绝悄悄使用上游默认版本。 |
| SharpFlare 主线 [props](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare.Sdk/Sdk/Sdk.props)、[targets](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/src/SharpFlare.Sdk/Sdk/Sdk.targets) 和 [GenerateSharpFlareWorkerTaskTests](https://github.com/sebastienros/SharpFlare/blob/1563d5dfddf7e2db95367013ff80c7eaae3db9f2/tests/SharpFlare.Tests/GenerateSharpFlareWorkerTaskTests.cs#L195-L376) | 提取仅 fetch 的裁剪、相同输入稳定输出及丢失模块报错，发行按上面固定的版本验证。 |
| [NetWasm v0.17.1](https://github.com/zion-sati/NetWasm/releases/tag/v0.17.1)，主线 [HostInteropCompilationTests](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/tests/NetWasm.Compiler.Tests/HostInteropCompilationTests.cs) 和 [许可证清单](https://github.com/zion-sati/NetWasm/blob/b968bfbc4e9f754caaa5bdada0c243ce506cbdd2/LICENSE.md) | W1/W3 参考 CompilerBuildsIdiomaticTaskAndValueTaskImports、日期与 nullable 边界。编译器、运行库、生成资产和 GC 分别按实际版本登记许可证。Kx 的 MIT 不能替代工具许可审查。 |
| [NetWasm 锁校验](https://github.com/zion-sati/NetWasm/blob/6bb456bed8b27139718147b1a163290faddedbbb/src/NetWasm.Sdk/Sdk/NetWasm.Toolchain.targets#L155-L163) 与 [RID 对照](https://github.com/zion-sati/NetWasm/blob/6bb456bed8b27139718147b1a163290faddedbbb/tests/NetWasm.Sdk.Pack.Tests/SdkToolchainContractTests.cs#L313-L336) | 只认可本构建主机锁。缺锁的空目录必须在生成 Worker 前报 NWSDK043，修复方式是恢复相应受审锁并清洁重建。 |

**2026-12-24 本地复建**。macOS arm64、Node 24.23.0、Wrangler 4.176.0、workerd 1.20261216.1、兼容日期 2026-12-01。独立 C# Worker 只有 fetch，业务输入 SHA-256 为 `b04b05c416a1ffdcf2295914ce20cf589748b9594658311673541154a661a6f1`。在 4 字节数组取偏移 1、长度 2 的 Memory，经异步 ValueTask 改切片第 2 字节。异步枚举两个长整型，在首项取消第二个父令牌，检查关联令牌取消、捕获异常及原数组。

首次还原生成 `packages.osx-arm64.lock.json`，摘要 `eef79f41e9241f49ced58f12069ff00972c877ea146828736351aefc4c88d9e4`。在干净目录复制同一输入和锁，使用上述两项开关重建。Release 产物整树按相对路径逐字节相同，独立 Test.wasm 135660 字节，SHA-256 为 `e52b61dca28baec697ccf66c978502ddddcba2d4dc3da5a46332eada32086609`。两个目录各三次隔离本地请求都返回 `9007199254740993|True|9|2`。删除锁后干净还原得到 NWSDK043。此为工具链原语对照，不代表产品体积预算、云端或全部模块通过。
**历史 SQL 证据的使用。** [SQL 兼容约定](../sqlite/runtime/upgrades.md) 的端口、向量和数据不变量继续执行。其历史主机版本、工具安装步骤和其他目标只用于复核既有记录。当前重放统一使用本页 N，在 U01–U10 逐条给出变更前后输入、导入、精度、事务、资源和实际结果，旧实测不能给新工具链签收。

## 运行模型和升级决策

* 可移植层使用已登记的 BCL。`Kx.Cloudflare.Runtime` 与 `Kx.Cloudflare.Abstractions` 各只发行一份 net10.0 契约资产，net11.0 消费者必须复验选中的同一 DLL。其余非 SQL 可移植类库统一面向 net10.0 和 net11.0 双目标，SQL 子图按[项目表](../sqlite/contracts/projects.tsv)逐包确定。预览编译器和宿主 import 仅进入独立测试消费者及平台适配实现。编译期工具只从 analyzer 路径进入编译。无运行时 Roslyn 或 ASP.NET 依赖，禁止从反射回退到动态代理。支持某方法须同时证明编译、链接、裁剪后执行和异常分支。
* manifest 以 `(module,operation,tfm,rid,sdk,compiler,adapter,compatibility_date,flags,environment)` 为精确键。保存 package/version、compile/runtime DLL 路径与 SHA-256、MVID、生成文件摘要、导入和导出名称及签名、桥协议版本、JS 资源、工具校验和、限制值、警告、观测来源。资格按下节完整候选身份查询，配置键本身不能放行。更换键的任一项创建新记录。
* 每次宿主调用独立建立 context、作用域和句柄集合。取消发生在派发前则零次 I/O，派发后必须结算，提交结果不被取消覆盖。Promise 返回时匹配原 invocation 和未释放的 token，重复完成忽略且记录异常，过期回调不得操作新请求。实例被回收时丢弃内存作用域，恢复只读取经过验证的持久化状态。禁止假设线程、文件、定时器、网络套接字或 AsyncLocal 可用。
* 主线先保持 N 的语义，变更按同编译器换 SDK、同宿主换编译器、同编译器换宿主三个独立对照执行。升级只在变更提案中以候选替换一个变量，成功后原子更新锁和唯一 N 定义。先比较同 TFM 的可移植 API，再比较实际被选中的 net10 与 net11 行为。差异追溯到相关模块和 [U01–U10](../sqlite/contracts/upgrades.tsv)。失败回退至上个通过的完整提交和工具清单。没有通过记录时保持未支持，禁止同一请求运行时切换后端。

## W9 · 按入口比较实际构建资产

`Cloudflare.Runtime` 和 `Cloudflare.Runtime.SharpFlare` 独立支持 CF16。前者无 Kx 项目依赖，后者只依赖前者及指定的上游实现。回执 Worker 不加载数据库 ABI。只有执行 D1 或 DO SQL 的消费者才显式安装 SQL 端口和 SQL 桥。一个入口同时需要两种能力时分别适配同一次调用的绑定，关闭后两侧都失效。禁止用一个同名端口模拟另一份 ABI。各独立根按下表验收。SQL 组合资格还要按适用后端取得 S3、S6 和 CF4 的真实证据，F10 与 F26 各自判定。

每个入口的审核分开比较直接引用、还原的传递项目、实际编译与发布文件、生成绑定和宿主导入。恢复到工具缓存的 CLI、编译器服务及 SDK 文件不计为应用资源。产物中不允许有测试替身、管理客户端、迁移工具、通用编译器或 MCP 客户端。以审核通过的入口声明选择依赖，未授权能力即使未调用也阻断部署。升级只重建相应的适配器与宿主证据，对外契约保持版本化。

| 根 | W5 按能力重放及独有断言 |
| --- | --- |
| 回执 R2 | W7 读取 3 / null、旧包装拒绝。无 SQL、无正文，不跑 S3、S6、CF4、CF9 |
| D1 | S6 D1 原始序号读取、旧 statement 拒绝。无 DO，不跑 S3、CF4、CF9 |
| SQLite DO | 本根 S3、S6 DO、CF4 的 SQL 部分（旧 Exec 与同步子事务回滚）。不引 Runtime，不跑 CF9 |
| R2 与 SQLite DO | 本根 W7、S3、S6 DO、完整 CF4，双路旧包装拒绝。只查 Head，不跑 CF9 |
| F26 专用组合 | D1 和 DO 两组 S6、S3、完整 CF4、CF9 独立请求正文与 Streaming LifecycleTests。四个独立根的资产及执行证据分别保留，组合运行不代签 |

每根独立执行 W2、W3、W6、W8。W3 使用该根已有异步边界或宿主测试的延迟响应，不为仅同步 SQL 的根引入其他业务绑定。W1、W4 公共标量探针独立运行，SQL 部分只在 SQL 根执行。

### W10 原生方法、SDK 入口与可发布能力

Kx 当前仓库的 src/Kx.Hello 继承 net11.0 工程默认值。以下是新 Worker 消费者的验收边界。N 不改变仓库默认 TFM，独立工程用 W8 的全局版本属性和本机锁。C 使用同一 N 原件，不产生第二个编译目标。未来工具只在同一清单上做替换评审。既有 SQLite DO 执行器仍走 SQL 项目；CF18 的 SQLite 后端同步 KV 不访问 SQL，可单独启用。

| 用例 | 锁定版本可直接调用 | 单独待验证的能力 |
| --- | --- | --- |
| CF18、CF19 | CfEnv.GetDurableObject、GetByName、stub.FetchAsync、Storage.Handle | 命名对象附 locationHint、storage.transactionSync、storage.kv、同步回调失败穿透和对象重建。NewUniqueId 的 jurisdiction 参数不替代上述功能 |
| CF20 | CfQueue.SendBytesAsync，消息的 Ack、Retry、BodyBytes | 原始二进制入站类型和元数据核对，以及一次发多条的 Uint8Array 批桥。JSON 批次方法只支持它自己的序列化约定 |
| CF17、CF21 | 普通 Head、Get，含条件与区间选项，整件 Put 和 List | 公开返回值缺响应区间，PutOptions 缺条件写，分片四项也缺方法。命中区间字节不代表可执行 Section，不能打开依赖写条件的 P9 |

先运行最小 SDK 消费者，再用同一输入运行选定的 Runtime.SharpFlare 适配器，最后单列真实业务发布包。比较清单、出入字节、同步错误、取消、重试决定、重启持久记录和残留句柄。每项须区分可编译、SDK 直调、经桥本地通过、同原件远端通过。缺少任何所需证据都不能自动升级资格。跨 JS 回调需以实际 Release 模块证明同一调用代内同步返回、异常确实穿过宿主事务边界且未泄漏临时引用。每次新建临时状态，禁止复用另一次 DO 的回调槽。

**发布权利。** SharpFlare 与其 SDK 0.2.1 的发行包为 MIT。[NetWasm 0.17.1 的许可分区](https://github.com/zion-sati/NetWasm/blob/6bb456bed8b27139718147b1a163290faddedbbb/LICENSE.md#L3-L24) 将编译器、SDK、工具包及其资格套件列为 Community License 1.0。使用方须核对[完整条款](https://github.com/zion-sati/NetWasm/blob/6bb456bed8b27139718147b1a163290faddedbbb/LICENSES/LicenseRef-NetWasm-Community-1.0.txt)，评估用途有连续 30 天及用途限制，内部开发权不自动覆盖向第三方捆绑或托管编译服务。分别登记 MIT 的应用运行库、生成支持和 JS 宿主、Apache-2.0 的两个 GC 及第三方通知。Kx 包不再分发工具或上游测试，模板只声明引用和锁。缺构建权利即停相应构建，分发资格缺失则冻结该原件，保留已核准的完整旧部署及可移植包。不得用更换 SDK、抄入桥脚本或沿用旧资格规避审核。

## W10 的工具和运行库授权

本地锁文件对应的 13 个 NuGet 包须分开归档。SharpFlare、SharpFlare.Sdk 0.2.1 声明 MIT。NetWasm 0.17.1 的 App.Ref、App.Runtime、Hosting、Ref、Runtime.Wasm32 声明 MIT。Compiler.Tasks、Hosting.Build、Sdk 和 Toolchain 携带 NetWasm Community License 1.0。HostTools.osx-arm64 含相同许可约束的编译器及独立许可工具。Runtime.Pack 区分运行支持、收集器及 Emscripten 6.0.7 系统归档。主包标签不能替代内含组件及传递项的检查。

以[供应方许可说明](https://github.com/zion-sati/NetWasm#licensing)和锁定包 LICENSE.txt 为依据，分别记录内部构建主体及关联公司、受托开发者、构建服务、客户可调用的工具功能和实际生成产物。社区资格按原文核实组织类型、人数低于 250 和年收入低于 1000 万美元等条件，受托关系双方均须核验；限期内部评估不构成持续商用授权。向第三方交付工具或提供编译服务单列授权，不沿用内部使用结论。生成物适用第 8 节并保留各自携带的第三方许可。任一用途或依赖许可未确认，阻断对应发布。此处只列所需证据，不认定任何企业已获授权。

## 证据归属与不可测场景

能力键标识同一配置。每次执行再按产品提交、Design 锁、实际资产清单摘要、探针输入摘要与运行编号独立归档。flags 先去重再按 Ordinal 排序，缺省为空序列。环境固定为 managed、native、workerd 或 remote，纯编译阶段记录目标环境。Local 与 Remote 绑定不同环境键。Remote 引用除 environment 外同配置、同资产的 Local 原件，部署环境的绑定槽和权限单独比对。真实云端未运行时，不能将 Local 行升级为 Remote。

**资格查询。** 发布工具的输入为 `Resolve(Candidate identity, string positiveRunId, IReadOnlyList<string> controlRunIds)`，返回 Unknown、Blocked、Built、Local 或 Remote。Candidate 按十字段配置键、产品提交、Design 锁摘要、完整资产清单摘要、固定探针输入摘要逐项精确匹配。清单按规范化相对路径和 Ordinal 顺序冻结所有 DLL、wasm、JS、锁、工具、导入导出签名、绑定清单及生成资产的原字节摘要。实际资产重算与声明不符即 Blocked。新身份未登记为 Unknown。禁止只凭配置取最新或最高结果。

每次运行冻结角色 original 或 control。control 另存父原件身份、父运行号、唯一变更及独立预期。它只能向匹配原件贡献对应的预期拒绝证明，自身永不开放。评估先匹配原件及指定运行，再按本列预登记集合逐一核对必需正例、负例的父子关系、实际差异、拒绝阶段与零写入。缺行、重复或错关联不能提升，行为错判阻断本次候选。旧记录不得拼接，原件与故障副本的归档顺序不影响结论。回退仅能选上一套完整通过的身份，并另取新实例只读复验。

**宿主证明。** N 在隔离 workerd 运行，C 引用该构建的本地运行号、原件和工具摘要，只变更资源、权限及远端环境。缺少映射、任一参与者证据或实际部署记录时不得签收 C。没有云资格不影响已取得的本地结论。应用只调用可移植端口。编译导入、异步桥、绑定和资源终止由适配层实现。将来切换实现先在适配层运行相同业务、ABI 正负样本、事件身份与资源契约。禁止把未来工具安装、编译或试运行列为本期依赖。

| 证据 | 裁定 |
|---|---|
| 无 SDK、无隔离凭据、宿主不可达且尚未启动该探针 | 本次为环境阻塞，资格 Unknown，保留原因及最后成功步骤。以前的合格记录只供原部署使用 |
| 已发现必需资产缺失、恢复出错误 DLL、链接失败、ABI 不匹配或实际行为不符 | 对应身份 Blocked。失败样例命中单独算负例通过，仍不开放能力 |
| 还原、Release、裁剪与 ABI 核对通过，实际运行尚未完成 | 最多 Built。必须在 workerd 实际运行才可授予本地能力 |
| 本地实测通过、远程不可观测，或只取得远端样本没有可靠计数 | 本地保留 Local。缺少必要的远端正确性证据不得宣称 Remote。可选性能项写 unavailable、具体原因及替代观测，按[共同预算](testing.md)单独判定 |

纯工具、分析器及设计期生成器在构建机运行，设备侧验收的是最终消费程序集。没有适用 ABI 的工具不得通过伪造空 Worker 取得资格。若编译器完全消去了某个待测调用，则该正向路径无有效覆盖，须换成宿主提供运行期输入，校验可见输出与实际调度次数。删除导入的反例必须修改已证明可达的调用，不能只删除未用符号。


**W6 的宿主输入。** 由宿主维护者先在 `tests/wasm/fixtures/host-abi/` 为目标与脚本版本独立冻结全量表。头部为 target、SharpFlare、NetWasm、适配版本和所有相对脚本路径及 SHA-256，行按 (module,name) Ordinal 唯一，含 kind、有序参数与结果数组（无结果为空）、来源文件和声明位置、实际提供脚本、所属入口及能力。按入口独立列出必需集合。全表与摘要同工具锁审核，不能由待测 guest、interop.json、JS 函数 length 或自报类型填入。未知、同名冲突、缺行或多余导入均拒绝，非函数导入本版拒绝。宿主基线含 SDK 内置、组件低层函数与运行库，另按 CF-Assets 合入已选薄桥。

宿主维护者从 [内建签名](https://github.com/zion-sati/NetWasm/blob/6bb456bed8b27139718147b1a163290faddedbbb/src/NetWasm.Compiler.Wasm/Emission/WasmRuntimeImports.cs#L12-L94)、[等待接口](https://github.com/zion-sati/NetWasm/blob/6bb456bed8b27139718147b1a163290faddedbbb/src/NetWasm.CoreLib/Runtime/InteropServices/Concurrency/WaitableSetImports.cs)、[流与文件接口](https://github.com/zion-sati/NetWasm/blob/6bb456bed8b27139718147b1a163290faddedbbb/src/NetWasm.CoreLib/Runtime/InteropServices/FileSystem/WasiFileSystemImports.cs) 和 [SharpFlare 导入声明](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Interop/CfInterop.cs#L106-L133) 对照宿主实现逐项登记。wasm32 指针、句柄、状态码用 i32，long 为 i64。同步 status 调用末尾追加描述符地址，返回状态，逻辑结果写入描述符。以 resCreateText 为例，四个逻辑参数对应五个 i32，结果为单个 i32。异步另在描述符前加异步句柄，不能把 Promise 当返回值。

本地 W1 原件的 33 个函数与独立表逐项相符。脚本集合摘要为 `aeb02645882b3e9a36ea941a777d7ed07367b9edbd7e0062f8efe542ccec7fc7`，按相对路径 Ordinal 连接每个 mjs 的路径、TAB、原字节 SHA-256 小写十六进制和 LF，以 UTF-8 求 SHA-256。另在隔离脚本副本计数，workerd 单次 fetch 调 resCreateText 一次。只改此项宿主声明的结果为 i64，静态核对在实例化前命中结果错型。此对照没有运行产品判定器，也不授予其他入口资格。

下表是该 W1 样本独立冻结的宿主类型输入。每行按 ASCII 空格依次为模块、符号、参数、结果，全部是函数，I 表示 i32，L 表示 i64，短横为零项。SDK 低层名称保持原样。其他入口须按其宿主实现另行审核。

```text
$root [subtask-drop] I -
$root [thread-yield] - I
$root [waitable-join] II -
$root [waitable-set-new] - I
$root [waitable-set-wait] II I
cm32p2|wasi:cli/environment@0.3 get-environment I -
cm32p2|wasi:cli/stderr@0.3 write-via-stream I I
cm32p2|wasi:clocks/monotonic-clock@0.3 now - L
cm32p2|wasi:filesystem/preopens@0.3 get-directories I -
cm32p2|wasi:filesystem/types@0.3 [method]descriptor.read-via-stream ILI -
netwasm.host.v1 capture_managed_exception_v1 IIIII I
netwasm.host.v1 error_offer_export I -
netwasm.host.v1 error_pending_managed - L
netwasm.host.v1 error_pending_message I I
netwasm.host.v1 error_take - I
netwasm.host.v1 interop_copy_string_utf16 II I
netwasm.host.v1 interop_release_handle I -
netwasm.host.v1 interop_string_length I I
netwasm.host.v1 raise_terminal_exception - -
netwasm.host.v1 report_terminal_exception_v2 IIIII -
netwasm.host.v1 value_copy I I
netwasm.host.v1 value_release I -
sharpflare.host headersCreate I I
sharpflare.host headersHas III I
sharpflare.host headersSet IIII I
sharpflare.host resCreateText IIIII I
wasi:cli/stderr@0.3.2 [async-lower][stream-write-0]write-via-stream III I
wasi:cli/stderr@0.3.2 [stream-new-0]write-via-stream - L
wasi:filesystem/types@0.3.2 [async-lower][future-read-1][method]descriptor.read-via-stream II I
wasi:filesystem/types@0.3.2 [async-lower][method]descriptor.open-at II I
wasi:filesystem/types@0.3.2 [async-lower][stream-read-0][method]descriptor.read-via-stream III I
wasi:filesystem/types@0.3.2 [future-drop-readable-1][method]descriptor.read-via-stream I -
wasi:filesystem/types@0.3.2 [stream-drop-readable-0][method]descriptor.read-via-stream I -
```

W6 对每个 guest 导入先核对模块、名称、种类，按导入段的函数类型索引解析类型段（索引仅限该 guest，不跨文件比较），再比对有序参数与有序结果的数量及每个类型，最后验证实际配套脚本摘要。负例每次只变更宿主一项，guest 仍为原始合法模块，独立记录变更后清单与父清单的差异。仅报摘要不同或 guest 无效不能证明签名拒绝正确。校验在实例化并执行测试写入之前完成。
