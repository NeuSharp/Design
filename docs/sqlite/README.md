# A typed SQLite DSL for local and Cloudflare execution

```java
ctx.select(USER.ID, USER.NAME).from(USER).where(USER.ID.eq(id)).fetch();
```

```csharp
await ctx.Select(User.Id, User.Name).From(User).Where(User.Id.Eq(id)).FetchAsync();
```

Keep jOOQ clause order, method families, aliases, argument roles, inferred degrees and legal continuations. The C# translation uses PascalCase, typed delegates and async terminals. SQL construction remains pure managed code. A request never needs an expression compiler or reflection-based record builder.

## SQLite and the Cloudflare packages

The [project graph](contracts/architecture.md#product-layout-and-source-boundary) separates the SQL executor from the host binding. `Kx.Sqlite.Cloudflare` consumes `Kx.Cloudflare.Abstractions`. The Worker supplies `Kx.Cloudflare.SharpFlare` for each live request or object scope. Both platform packages are independent of the SQL engine. This phase covers only the D1 and Durable Object SQLite operations required by the [binding contract](runtime/cloudflare.md). Future WebSocket use is a feasibility note only.

Run the proposed [portable verification](contracts/nuke.md#portable-verification) on a clean machine without a Worker toolchain. The full three-profile verdict also requires [the original controls and packaged Worker](contracts/local-verification.md#substituting-the-host). A passing test double gives no credit for Cloudflare behavior.

## Reading order

| ID | Specification | First review question |
| --- | --- | --- |
| ARCH | [Pipeline and packages](contracts/architecture.md) | What owns scopes, SQL, slots, results and resources? |
| NUKE | [Kx build, hooks and CI](contracts/nuke.md) | How do MSBuild discovery, NUKE targets and real package consumers agree? |
| VERIFY | [Local verification and optimizations](contracts/local-verification.md) | Which baseline, failure and measurement must each owner preserve? |
| UPGRADE | [Host compatibility](runtime/upgrades.md) and [ten checks](contracts/upgrades.tsv) | Can the same portable assemblies, generated readers and consumer sources run under the replacement host? |
| QUAL | [Conditional capabilities](contracts/qualifications.md) | Which operation, fallback or refusal applies on each host? |
| SCOPE | [Upstream inventory and regeneration](surface/README.md) | Which overload, ancestor, annotation and edition are being compared? |
| API | [C# types and fluent syntax](api/csharp.md) | Which call is legal and what does the compiler infer? |
| EXPR | [Predicates, functions and aggregates](sql/expressions.md) | Do NULL, affinity, volatile expressions and collations survive? |
| QUERY | [Query blocks and rewrites](sql/queries.md) | Are grouping, windows, sets, nested results and page boundaries preserved? |
| DML | [Mutations](sql/mutations.md) | Which row changed and which returned? |
| DDL | [Schema and SQLite-specific operations](sql/ddl.md) | Is the operation legal on this engine, connection and host? |
| MAP | [Mapping and record lifecycle](api/mapping.md) | What is the exact cardinality, field order and write state? |
| GEN | [Schema snapshot and generation](api/codegen.md) | What makes drift fail a build? |
| LOCAL | [Embedded SQLite](runtime/local.md) | Who owns the connection, native assets and outstanding readers? |
| CF | [D1 and Durable Objects](runtime/cloudflare.md) | How do the Worker bindings preserve positional results and exact values? |
| TX | [Transactions and batches](runtime/transactions.md) | What can actually roll back after a failure? |
| SERV | [Model API, parser and services](contracts/services.md) | How do non-fluent inputs, listeners, metadata and loaders reuse the same rules? |

## Coverage contract

Join the [127 comparisons](contracts/experiments.tsv) by feature or infrastructure packet to the [three-host matrix](contracts/features.tsv). For every conditional cell join by both feature and host. Run the prescribed controls on the locked local stack. Future remote measurements are separate from this acceptance.

The [contract index](contracts/index.json) fixes revisions. [api.tsv](surface/api.tsv) enumerates 25,679 runtime declarations and inherited candidates, including 22,237 methods. Add [4,719 metadata and generator declarations](surface/tooling.tsv) and [1,334 manual topics and examples](surface/manual.tsv). The [review queues](surface/README.md) account for 31,732 keys across these three inputs. The [feature matrix](contracts/features.tsv) groups required behaviors into 117 rows. Each row maps to a contract, a Plan owner and a falsifiable test. A row can require many overloads, extensions and combinations. Read it alongside the [SQLite language index](https://sqlite.org/lang.html) and the complete [jOOQ SQL building manual](https://www.jooq.org/doc/3.21/manual/sql-building/). Include SQL builders, context and detached entry points, mutable models, generated APIs, execution and ancillary services. Java-only infrastructure, third-party SPI classes and unsupported database dialects need explicit dispositions. Preserve every SQLite-capable spelling even if an annotation omits SQLite. Keep independently implemented improvements such as post-window filtering labelled separately from OSS behavior.

| Policy in local, d1 and do columns | Required implementation evidence |
| --- | --- |
| N | Native SQLite construct. Prepare and execute with the target's limits, bindings and result codec. |
| R | Equivalent lowering required. An available native primitive may replace the lowering after equivalence tests. |
| A | Library or provider behavior. Compile a consumer and test observable behavior or resource ownership. |
| P | Qualify individual combinations against a version, module, bridge or host rule. For each, execute a native form or a proven rewrite when possible. Preserve a negative fixture for unavailable cases. Execute the pinned [64 decisions](contracts/qualifications.tsv) and the required edge cases. A policy letter alone is never a passing verdict. |
| X | That specific facility does not exist in the profile or belongs to a different provider. Test a typed refusal before I/O or an absent provider-specific API. Preserve applicable equivalent operations elsewhere. |

**Evidence takes priority over an annotation.** For example, the `qualify` method has a SQLite annotation but the pinned OSS renderer requests a commercial transformation. The query contract supplies a SQLite wrapper with an independent control. In contrast, a `FOR UPDATE` string cannot confer a row lock. The transaction contract distinguishes D1 batches, object callbacks and local savepoints. Host restrictions must never erase a method from the review queue.

A parity claim requires a final, reviewed disposition for every inventory ID, full coverage of eligible receiver transitions, actual compiled C# examples and semantic checks on each capable host. No fixed number of example queries proves every possible composition. Retain bounded generated compositions, minimized regressions and cross-language control results. Future jOOQ versions, commercial binaries, arbitrary loadable extensions and remote Cloudflare deployments have no implicit qualification here.
