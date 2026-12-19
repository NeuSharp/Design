# NeuSharp Design · SQLite

Design contracts for a SQLite-only C# library with jOOQ-style queries, source generation and AOT execution in SharpFlare. The proposed product name is **Kx.Sqlite**. These documents specify behavior and report research. No package has been built here.

[Start with the architecture and examples](docs/sqlite/README.md) · [Current phase](CURRENT-PHASE.md) · [Contract index](docs/sqlite/contracts/index.json) · [Document CI](eng/ci/README.md)

The [implementation plan and evidence](https://github.com/NeuSharp/Plan/tree/docs/sqlite-jooq/docs/sqlite) live in NeuSharp/Plan. Both reviews target `sqlite`. The Plan pins the exact Design candidate separately.

```sh
python3 eng/ci/run.py --all
python3 eng/ci/run.py --event pull_request --base origin/sqlite --head HEAD --list
```

## 中文导读

[设计索引](docs/sqlite/README.md)按调用方式、SQL 语义和执行环境组织。要核对某个方法，请先查 [jOOQ 重载清单](docs/sqlite/surface/README.md)，再读对应章节和[三端行为矩阵](docs/sqlite/contracts/features.tsv)。矩阵描述目标和验证方法。实际的 JVM、NativeAOT 和 Wrangler 实验记录放在 Plan。
