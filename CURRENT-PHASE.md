# 2026-12-23 · 框架契约审查

本批次在 [2026-12-21 的 SQLite 合并点](https://github.com/NeuSharp/Design/tree/39af68a0a210f1db219cc61973c9b991b40e5bfa/docs/sqlite) 之上引入[框架总设计](docs/framework/README.md)。原 sqlite 分支和其下的审查记录仍可复核，旧文中的分支指令和只研究数据库的范围仅描述那次交付。新增或更正通过面向 main 的 PR，修改数据库细节时必须保持目录摘要、合同修订、Plan 的输入锁和行为对照同步。

当前状态为设计和计划。已有本地机制证据限定于 [SQLite](docs/framework/sqlite.md)、[WASM](docs/framework/wasm.md) 等各页记载的版本、环境和实测子集。公开包回退到桌面 DLL 的失败记录保留。不得以临时源码包替代公开资产，或以模拟器、语料校验代替产品发布与云端验收。
