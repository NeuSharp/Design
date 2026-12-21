# NeuSharp Design · SQLite

Design contracts for a SQLite-only C# library with jOOQ-style queries, source generation and AOT execution in SharpFlare. The proposed product name is **Kx.Sqlite**. These documents specify behavior and report research. No package has been built here.

[Start with the architecture and examples](docs/sqlite/README.md) · [Current phase](CURRENT-PHASE.md) · [Contract index](docs/sqlite/contracts/index.json) · [Document CI](eng/ci/README.md)

The [implementation plan and evidence](https://github.com/NeuSharp/Plan/tree/sqlite/docs/sqlite) live on the `sqlite` branch of NeuSharp/Plan. Start with that branch and use the exact revision of this repository named in [design-inputs.json](https://github.com/NeuSharp/Plan/blob/sqlite/docs/sqlite/design-inputs.json). Fetch both repositories from `sqlite`. No review branch is needed.

[The project graph](docs/sqlite/contracts/projects.tsv) separates the portable database interfaces from the SharpFlare implementation. The [binding contract](docs/sqlite/runtime/cloudflare.md) limits the current work to D1 and SQLite-backed Durable Objects. WebSocket transport is a future extension point only.

The [host upgrade procedure](docs/sqlite/runtime/upgrades.md) separates changes to the guest toolchain from changes to selected assemblies, generated code and public behavior. The [ten checks](docs/sqlite/contracts/upgrades.tsv) apply to existing packets. A future .NET 12 host still needs its own qualification.

Follow the [NUKE contract](docs/sqlite/contracts/nuke.md) for Kx. Design uses Python for document verification.

```sh
python3 eng/ci/run.py --all
python3 eng/ci/run.py --event pull_request --base origin/sqlite --head HEAD --list
```

## 中文导读

[本地验收与优化](docs/sqlite/contracts/local-verification.md)将 117 项行为和另外 10 项工程任务逐项配上对照实验。使用[条件判断表](docs/sqlite/contracts/qualifications.tsv)核对 64 个依赖版本、模块或适配器的组合。云端验证留到后续阶段。

[设计索引](docs/sqlite/README.md)按调用方式、SQL 语义和执行环境组织。要核对某个方法，请先查 [jOOQ 重载清单](docs/sqlite/surface/README.md)，再读对应章节和[三端行为矩阵](docs/sqlite/contracts/features.tsv)。矩阵描述目标和验证方法。实际的 JVM、NativeAOT 和 Wrangler 实验记录放在 Plan。

第二轮审查把 [jOOQ 运行时](docs/sqlite/surface/api.tsv)、[元数据与代码生成](docs/sqlite/surface/tooling.tsv)和[手册示例](docs/sqlite/surface/manual.tsv)分开核对。31,732 个审查项都有初始负责的任务。实际支持范围仍须通过消费者编译、独立 SQLite 对照和对应宿主的执行证据来确认。

```sh
python3 eng/surface/queue_index.py --packet SQ-SELECT
```
