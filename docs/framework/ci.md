# 文档 CI · 影响范围、并行检查和最终判定

Plan 和 Design 的校验各自在文档仓根运行。只需 Python 3.11+ 标准库和 Git。Plan 的 SQL 对照还需 Python 链接 SQLite 3.45+，支持 JSON。默认不联网、不需要同级产品仓、编译器或宿主。显式跨仓核对读取本地 Design Git 对象。托管工作流仅在缺少事件历史时向本仓 origin 补取对象。

## 选择和隔离

1. [事件分界](../../eng/ci/run.py)以 PR 的共同祖先到事件 head、push 的 before 到 after 为准。首次 push 从空树起算，重命名按删加两边计算，NUL 分隔。事件 head 与 checkout 不同、找不到共同祖先、未注册新增路径或未知类型一律失败。不得通过 PR 标题缩小文档检查。
2. [注册表](../../eng/ci/registry.py)把路径映射到一个或多个类型，取影响闭包并对命令去重。基础设施、全量审计检查现存全部受控路径。纯说明可选零项。框架内未登记的文档不享受纯说明豁免。框架文档删除、改名、索引遗漏或重复列均失败，删除一个未触及的被引用文件也不能通过。
3. [框架检查](../../eng/ci/framework.py)始终验证 [项目图](packages.tsv) 与 [联合用例](gates.tsv) 的表头、唯一性、层次、引用、无环与覆盖。项目名省略 Kx.，按大小写不敏感检查冲突，引用时严格匹配。横跨多个模块的用例至少有一个明确归属者，首列 ID 稳定。无需展开 31,732 项 SQL 清单来验证普通服务模块。
4. 单文件改动从该模块拥有的全部项目出发，按拓扑顺序选依赖该项目的消费者。桥接包被选中不自动污染同模块其他包。将命中参与方的 F 用例和用例维护者纳入审查，不能把测试协作关系再递归扩成生产依赖。框架索引、四张共享表、版本锁、公共工具、生成器、分析器、Boot、Testing、WASM 变更做全框架检查。全框架与仓库全量区别在于独立的旧 SQL 重检查按自身注册路径触发。
5. 同一事件在一个调度入口中由线程并行启动独立 Python 子进程。[端到端路径](flows.tsv) 按 F 编号求交，漏掉任何一个 F 或引用不存在的编号均失败。每条检查只启动一次，互不写共享工作目录。所有结果汇总后再返回，任一失败均失败。框架内容在一个子进程中按选定小集合检查，避免每个文件创建解释器与冷读索引。`--list --json` 返回路径、原因、检查、模块与 F 清单。`--all` 强制执行每个已注册检查。同一变更的多次执行，所选集合必须一致。
6. [最终判定](../../eng/ci/verification.py)只接受唯一 documents job 成功。失败、取消、跳过、缺结果、额外 job、格式错误均失败。PR 与 push 使用不同状态名。工作流保持只读，重复提交按 ref 取消旧运行。保留事件两端和选择理由，以 head SHA 匹配实际结论。

### Design 路径和命令清单

`fnmatchcase` 在完整仓内路径匹配，星号可跨斜杠。所有匹配类型合并，递归取 affected types，再取去重的 checks。减号表示空集合。prose 只免自己的检查，不能排除其他匹配。现存文件没有任何类型即失败。已删除路径按仍有效的注册取并集，连同旧注册一起删除时允许零匹配。清单与本仓 registry 逐字校验。

```text
[paths]
docs/framework/*, README.md, CURRENT-PHASE.md, docs/sqlite/contracts/projects.tsv -> framework
LICENSE, .gitignore, .gitattributes, eng/ci/LICENSE, docs/*.md -> prose
eng/ci/README.md, README.md, CURRENT-PHASE.md, docs/sqlite/*.md -> contracts
eng/ci/*.py, .github/workflows/*.yml -> infrastructure
docs/sqlite/contracts/features.tsv, docs/sqlite/contracts/experiments.tsv, docs/sqlite/contracts/projects.tsv, docs/sqlite/contracts/upgrades.tsv, docs/sqlite/contracts/qualifications.tsv -> contracts
docs/sqlite/contracts/index.json, docs/sqlite/surface/README.md, docs/sqlite/surface/api.tsv, docs/sqlite/surface/tooling.tsv, docs/sqlite/surface/manual.tsv, eng/surface/*.py -> surface
[types: checks / affected types]
contracts -> contracts / -
framework -> framework / -
infrastructure -> ci-self-test / framework, surface
prose -> - / -
surface -> surface / contracts
[commands]
ci-self-test = python3 -m unittest discover -s eng/ci/tests -v
contracts = python3 eng/ci/contracts.py
framework = python3 eng/ci/framework.py
surface = python3 eng/ci/surface.py
```

## 两仓数据契约

Design 维护包边、模块签名、状态与验收语义。Plan 复制四张共享表，锁定 Design 的完整提交以及 docs/framework 下每个文件的 SHA-256。离线检查锁结构和本地复制表的实际字节。关联复核从锁定提交读取每个对象，不以当前分支目录或远端最新内容替代。锁更新顺序是审查 Design 变更、同步表、回写受影响步骤与负例、重锁、复验所有对象。旧 SQL 图另有自己的基线，不能用新锁覆盖历史证据。

Plan 检查四阶段顺序、联合调度和每页源码到验收的实施映射。映射逐行固定源码与测试的提交和位置，引用同一计划正文中的用例。数据样本仅按已知格式读取，文档中的程序片段不自动执行。Design 检查固定证据与本地链接。结构检查只能拦截形式错误。签名、状态机和测试预期是否一致仍须按 F 用例逐项审阅。文档工作流永不把计划标成产品通过。

## 增量校验不能遗漏的边界

单纯的无环约束不会阻止 Cache 静态引用 Sqlite、RPC 引入独立 Serialization、Testing 绑定领域包或 SQLite 端口上移。因此两仓对这些不形成环的反例也单独拒绝。F 覆盖率按整体和局部同时判断。E02 即使在别处已覆盖 F02 仍必须包含事务拦截，E05 必须具备对象读取、任务、模型与审批四方证据。E09 与 F27 独立，只依赖文档。

两仓共享 packages、gates、flows 和 requirements 四张表。Plan 另维护 acceptance.tsv 和 experience.tsv。按 gates.tsv 的参与者顺序逐一绑定正文用例、执行目标和负对照。运行列取场景中运行时参与方的交集，F08 仅为 R 与 M 两份编译证据。E01、E07 和 E15 另需 F07 的 R 证明；E10、E11、E13、E15 另需 F29 的 R 证明。E12 和 E18 附加宿主外的 F35@M、F35@A。E20–E22 用 M 与 A 双证据。E26 在 N 主列附 F39@M、F39@A，禁止向 Worker 打包管理端。F10 增加独立调用计量，日志与发布摘要同源才可用于云端对照。E02、E11、E12、E14、E18 增补 F09、F17 的本地 SQLite M 对照。出现 F25 或 F29 时各需额外的开发机 M 证据，M 主列只计一次。每条 @C 都要同门 @N 的原件。lane 记录所服务的场景列，云证明专有 sourceLane=N，sourceEvidence 引用对应 N 的原始证据摘要。拒绝使用同一文件冒充云记录或借用其他门的结果。附加的 B、C 逐门独立验证，不把浏览器当云环境。E09 仅使用 D。改动单页时校验该页及受影响模块的引用。变更分工表、关联表、首页或全量审计时检查全部。调度失效以验收边反向传播，操作只计算需重验的集合，不能修改既有结论。

## 应用体验回归

E23 至 E26 各自另交组合入口的 `E编号@N` 和 `E编号@C`（如 E23@N、E23@C）。N 记录组合构建、绑定、输入和本地恢复，C 以 sourceLane=N 和 sourceEvidence 指向该 N，保留同候选真实部署的独立记录。F 门的结果不能充当整场实测。E26 还须单独归档 `E26.cost@M` 的账期用量、完整发票和差额复核，以及 `E26.margin@M` 的净收入、成本、风险准备、批准目标、测算与开关裁决。两项均由管理宿主取证，lane 仍为服务的主列。审阅真实完成且正确拒绝不达标价格可以通过拒绝用例，不能开放定价。缺环境、证据或审批时保持 blocked，不生成 passed 替代件。各组合证据在同场内须有唯一摘要。

DX01 将每个工作单元绑定到一个可独立重放的入口。Plan 单独持有 experience.tsv。按 gates.tsv 的 owner 顺序取一行，列出起始模板、指定切片、该 owner 的消费用例、业务步骤、变体与断言。minimal 取 app，其他模板取同名切片。通用 app 仍单独执行。数据层的运行时引用必须符合项目表，禁止因测试从业务包反引 Boot、从 Data 反引仓库或让领域桥进入主包。E01–E22 各自核对 owner 和完整的前置清单，禁止从门的排列推导负责人。

改 AI 一页仍只选 framework，改数据页或仓库页时 Plan 另加小型离线 SQLite 正负对照。只改 Boot 做全框架检查，保留旧 SQL 大清单自身的触发路径。离线 Python 工作流不执行任何产品命令。全量交接时另从固定 Design 对象导出每个模块的最小材料，验证没有消费方缺失的公开签名。

### DX02 产品需求可追踪性

一项用户需求必须经模块主案例、该模块负责的联合门抵达一个含此门的实际场景。两仓共同校验稳定编号、负责人、优先级、用户任务、可观察结果和恢复办法。Plan 逐项查验案例确由对应负责人执行，独立实施包导出本行。改产品规则或需求表重查全框架，改叶页仍只检查受影响集合。移除需求不能由其他模块的通过记录抵消。

Design 在 boot 页直接解析应用与测试工程 XML，核对条件友元、Runner 名称、默认宿主与三个编译前守卫。在 wasm 页核对还原的两项锁参数和还原、构建的同一编译器版本。把实际示例改回旧程序名、删除守卫或丢失任一锁参数都必须失败。

完整交付另检查 42 项产品观察和 26 个场景清单，覆盖所有原始记录的实际内容摘要。F25 和 F29 的开发机证据必须包含默认 apphost、正确切片名、进程及清理结果。这些 Python 检查只能发现记录缺失、冲突和内容变动，判定真实业务输出和云环境归属需要复查原始产物。

## DX03 · 每条项目引用都可审查

依照 [Spring Modulith 的模块结构核验](https://docs.spring.io/spring-modulith/reference/verification.html)，同时验证无环、公开接口和允许的直接依赖。`packages.tsv` 描述提案，`eng/ci/boundaries.py` 在两仓独立限定每个项目的负责人、角色和直接边。只添加一条合法同层边也必须失败，去掉一条可通过传递依赖解析的直接边同样失败。两仓锁一致不能豁免架构审查。改边要同时交付受影响的消费正反例、变更前后资产差异及包含它的 F 和 E 回归。

`python3 eng/ci/framework.py --package Rpc.Http` 只解析 Core、Http、Rpc、Rpc.Http。多根取并集，未知、空根和重复根失败。编译期附件的 PrivateAssets 和工具清单单独验收，禁止从框架项目图推断发布文件。Plan 为每个项目设置 PK 验收点，在同一模块内独立领取。只改文档时继续按模块及其消费者选择最小检查集合。一个适配器失败不得使无该依赖的主包失效。

## DX04 · 独立领取与联合消费

一份交接固定两仓完整提交和逐文件 SHA-256。正文只含本模块的实施和设计，公开接口按稳定标题提取。项目行决定引用。消费者、模板、诊断样本或真实宿主所需的第二套接口单独标识，不能影响主包。没有真实上游实现时只核对手写期望。真实验收沿图中已经完成的上游运行，启动条件、额外结案条件都须递归成立。

每个模块签收它在各个联合门的输入、期望与对照，负责人汇合各参与者的实测。Boot 在 F02 提供重试代理装配，在 F03 用 Testing 复核实际配置来源，在 F04 和 F06 做代理默认值退让，在 F21 检查真实导出器注册。F16 验消息生成登记与提交后监听。它们都是独立消费者。E15 接入真实 Worker 和两种协议，E21 在管理进程外核对用量来源。移除任何一个参与者，只能保留已单独验证的模块结果。

CI 自己的实施包还要带六张审核表、独立引用策略、调度波次和撤销样例。Boot 另取完整项目图。单独分发与批量分发同一个模块的字节相同。复核对比原始提交重新生成的文件，混入其他模块、内容变化、符号链接、错误版本均失败。纯文档的 `D` 无产品运行前置。

## 成熟实现和测试依据 · 2026-12-23

* 继承 [Korda-Design 模块化文档 CI](https://github.com/IzuLoom/Korda-Design/tree/07c7798234b10a14c1d8bace16970843af16d057/eng/ci) 和 [Korda-Plan](https://github.com/IzuLoom/Korda-Plan/tree/f46dc25615da8278c73e3d9b2cf6c126688272d8/eng/ci) 的变更路由与最终判定，保留 [MIT 署名](../../eng/ci/LICENSE)。这是已有实现的来源锁。
* Python 3.15.3 的 [graphlib 文档](https://docs.python.org/3/library/graphlib.html)、开发线 [实现](https://github.com/python/cpython/blob/ebb6414ec0328e48c08f8d6a5226b24a7cfecbb4/Lib/graphlib.py) 和 [测试](https://github.com/python/cpython/blob/ebb6414ec0328e48c08f8d6a5226b24a7cfecbb4/Lib/test/test_graphlib.py) 中 test_cycle、test_invalid_nodes_in_done、test_order_of_insertion_does_not_matter_between_groups 对应环、伪造完成和并行层。只使用 3.11 已有接口。TopologicalSorter 会隐式加入仅作前置的节点，所以必须先验证目标存在。
* [GitHub Actions 矩阵与并发](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations)用于区分跨 runner 的隔离与单 runner 中并发。两仓选择后者，避免为小文档分发多个 checkout。现有 [并发测试](../../eng/ci/tests/test_parallel.py) 用相互等待的两个子进程排除串行假象，[事件测试](../../eng/ci/tests/test_routes.py) 用真实分叉历史，[边界测试](../../eng/ci/tests/test_framework.py) 注入逆向依赖、未登记引用、重复用例和跨桥传播。
