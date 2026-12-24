# 2026-12-24 · 框架契约审查

当前范围以[产品需求与交付规则](docs/framework/product.md)和[可验收的用户结果](docs/framework/requirements.tsv)为准。Worker 采用 NetWasm 0.17.1。旧 SQLite 资料保留原始工具链作为历史记录，执行时按[当前构建约定](docs/framework/wasm.md)替换主机安装与版本要求，保留原行为向量。未来运行时仅保留宿主适配边界。

本批次在 [2026-12-21 的 SQLite 合并点](https://github.com/NeuSharp/Design/tree/39af68a0a210f1db219cc61973c9b991b40e5bfa/docs/sqlite) 之上引入[框架总设计](docs/framework/README.md)。原 sqlite 分支和其下的审查记录仍可复核，旧文中的分支指令和只研究数据库的范围仅描述那次交付。新增或更正通过面向 main 的 PR，修改数据库细节时必须保持目录摘要、合同修订、Plan 的输入锁和行为对照同步。

当前状态为设计和计划。已有本地机制证据限定于 [SQLite](docs/framework/sqlite.md)、[WASM](docs/framework/wasm.md) 等各页记载的版本、环境和实测子集。不得以临时源码包替代公开资产，或以模拟器、语料校验代替产品发布与云端验收。
