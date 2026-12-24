# NeuSharp Design · Kx

**Cloudflare 专项**　[分布式并行计算](docs/framework/parallel.md) · [多租户容量](docs/framework/governance.md) · [资源计量](docs/framework/usage.md) · [预付账本](docs/framework/credits.md) · [业务闭环](docs/framework/product.md)

**[按需安装与功能交接](docs/framework/product.md#按需安装与功能交接)** · [用户验收条件](docs/framework/requirements.tsv) · [当前 NetWasm 构建与验证](docs/framework/wasm.md)

为 C# WASM AOT 设计的 Spring 式企业框架。Cloudflare 优先，公开模块可独立引用，服务装配、代理、映射与诊断尽量前移至编译期。这里存放可审阅的设计、证据与测试条件。功能实现进度不能由文档数量推断。

**[完整设计与阅读顺序](docs/framework/README.md)** · [84 个项目的直接依赖](docs/framework/packages.tsv) · [42 个联合用例](docs/framework/gates.tsv) · [26 条端到端路径](docs/framework/flows.tsv) · [当前阶段](CURRENT-PHASE.md)

| 目标 | 阅读路径 |
| --- | --- |
| 新建应用并落一笔订单 | [Boot](docs/framework/boot.md) → [Repositories](docs/framework/repositories.md) → [Data](docs/framework/data.md) → [Sqlite](docs/framework/sqlite.md) |
| 独立实现底层装配 | [Core](docs/framework/core.md) → [Aop](docs/framework/aop.md) → [Generators](docs/framework/generators.md) → [Analyzers](docs/framework/analyzers.md) |
| 同一 DTO 走不同传输 | [Serialization](docs/framework/serialization.md) → [Rpc](docs/framework/rpc.md) → [Http](docs/framework/http.md) / [SignalR](docs/framework/signalr.md) |
| 判断一次写入能否安全重试 | [Sqlite 增量](docs/framework/sqlite.md) → [原始 jOOQ 合同](docs/sqlite/README.md) → [Reliability](docs/framework/reliability.md) → [Execution](docs/framework/execution.md) |
| 复核兼容性和成本 | [WASM 对照与资格](docs/framework/wasm.md) → [测试原则](docs/framework/testing.md) → [资源计量](docs/framework/usage.md) |

模块级实施步骤与 TestSpec 归 [NeuSharp/Plan](https://github.com/NeuSharp/Plan)。Plan 按提交锁定本仓内容。文档 PR 目标为 `main`。SQL 历史分支保留供差分审阅。

## 本地 Python 校验

在仓库根用 Python 3.11+ 和 Git 运行。检查不需要产品仓或宿主。`--impact` 可传任意模块 key。

```sh
python3 eng/ci/run.py --all
python3 eng/ci/framework.py --impact serialization
python3 eng/ci/run.py --event pull_request --base origin/main --head HEAD --list --json
```

[选择与最终判定](docs/framework/ci.md) · [维护说明](eng/ci/README.md)
