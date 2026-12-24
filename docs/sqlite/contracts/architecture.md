# Query construction, compilation and execution

## What the caller gets

```csharp
using static Shop.Tables;
using static Kx.Sqlite.Dsl;

var recent = Order.As("o");
var paid = Exists(SelectOne().From(recent)
    .Where(recent.UserId.Eq(User.Id).And(recent.Total.Gt(0L))));
var rows = await ctx.Select(User.Id, User.Name)
    .From(User).Where(User.Id.Eq(id).And(paid))
    .OrderBy(User.Id).FetchAsync();
```

The same expression objects work with a detached renderer, an attached local context, a D1 request or one Durable Object instance. The SQL dialect is always SQLite. Host capability, statement ownership and value transport vary. This design sets a **full SQLite behavioral target**. The [inventory](../surface/README.md) enumerates candidates, the [feature matrix](features.tsv) specifies behavior families, and the implementation must produce a tested disposition for every member. A successful render alone cannot establish support.

## Source decisions

Use [jOOQ QueryParts](https://www.jooq.org/doc/3.21/manual/sql-building/queryparts/) and [dynamic construction](https://www.jooq.org/doc/3.21/manual/sql-building/dynamic-sql/) as the conceptual model. In the [pinned context traversal](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/AbstractContext.java#L304) the visitor tracks declaration modes. [DefaultRenderContext](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/DefaultRenderContext.java#L804) collects parameters during traversal and [AbstractQuery](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/AbstractQuery.java#L276) coordinates preparation and binding. Public Java `QueryPart` does not itself promise the internal visitor. Keep the C# public surface stable while changing the compiler. Implement original C# against the observed contracts. Java and JDBC remain independent test inputs, with no JVM dependency in the package.

| Component | Contract and ownership |
| --- | --- |
| `Dsl`, `DslContext` | Static factories build detached objects. `Dsl.Using(IExecutor, …)` holds an immutable configuration snapshot, dialect profile, codecs, settings, interceptors and executor. `Derive` overrides per scope. An attached root supplies execution. Reattaching a fragment cannot transfer a connection or transaction. |
| `IQueryPart` | Marker shared by names, params, fields, rows, tables, conditions, definitions and statements. A closed internal node interface dispatches to the visitor. Custom parts declare shape, child order and capability requirements through a public adapter. Unknown implementations fail validation. |
| `Field<T>`, `Condition`, `Table<TRecord>` | A typed expression carries SQL type, conversion, nullable read policy, volatility and provenance. Conditions retain SQL UNKNOWN. Table occurrences own distinct alias tokens and a record factory. Metadata names contain segments, never prequoted SQL. |
| Statement and result steps | Legal next calls narrow by interface. Immutable fluent steps share persistent children. Mutable `*Query` builders own editable lists and freeze to the same tree before compilation. Freeze takes a copy of value arrays and rejects cycles. Recursive CTE references use symbols instead of object cycles. |
| `RenderContext` | One per compilation. Owns lexical frames, declaration mode, alias allocator, precedence, token sink, bind slots and source map. No static mutable context, provider objects or ambient transaction. |
| `CommandPlan` | Immutable ordered statements, typed bind occurrences, ordinal projection, effect (read/write/schema/control), resource limits, result mode and atomicity requirement. A plan may require a connection or a particular transaction scope. |
| `IExecutor` | Reports effective capabilities, dispatches one prepared command or a validated batch and owns leased resources. Provides buffered results, supported cursor mode and transaction strategy. Rows are positional tagged `SqlValue` cells with optional names. Consume through the generated mapper. |

### Execution protocol

1. Snapshot settings, value sources and parameters once at the terminal. Resolve overload, operation kind, schema identity and static projection. Reject detached execution, disposed scopes, cross-context transactions and already cancelled calls. Rendering a detached object is legal.
2. Bind symbols and collect scopes before rewriting. Validate degree, aggregate/window placement, CTE arity, visible aliases and nullability. Track duplicate output names by ordinal. Preserve SQL three-valued logic and SQLite affinity/collation. Treat a custom expression as volatile unless its contract proves purity.
3. Lower child statements from the inside out, then transform the parent. Resolve semi/anti joins and row predicates, grouping and windows, post-window filters and distinct-per-group, set operand isolation, seek and final limits. Retain original output order and names via a final projection. Rebind synthetic symbols after each change. See [queries](../sql/queries.md), [expressions](../sql/expressions.md), [mutations](../sql/mutations.md) and [DDL](../sql/ddl.md). Each rewrite consumes a specific unsupported node or fails. Bound expansion, depth, statement count, bind occurrences and UTF-8 size. Reject cycles and volatile duplication. A transform cannot silently change row multiplicity, ordering, cardinality errors or transaction boundaries.
4. Visit the final tree once to issue SQL tokens and ordered bind occurrences together. Plan every statement, including all batch members, before first dispatch. Consult capabilities once more after expansion. A capability may require a successful probe on this engine and host. No provider fallback after a failed write.
5. Execute only after capability, cancellation, type, limit and scope checks. Trace the stages recorded in [services](services.md). Map in column order, capture row counts and provider metadata separately, drain or dispose once, and restore the previous frame in a finally path. A mapper failure after autocommit cannot undo a write. In an active callback transaction propagate it to the owner for rollback.

### Traversal invariants

* Push a frame on query block, projection, CTE, table declaration and subquery entry. Pop on every exit, including visitor exceptions. Register CTE and explicit aliases before generating deterministic `kx_0`, `kx_1`, … names. Avoid case-insensitive ASCII collisions. A nested scope shadows local names and can capture a known outer occurrence only in a legal correlated position.
* [Declare and reference](https://www.jooq.org/doc/3.21/manual/sql-building/queryparts/declaration-vs-reference/) separately. `a.Id.As("key")` declares `"a"."id" AS "key"` once. Refer to `"key"` where a visible output alias is legal, otherwise use the underlying expression or a derived table. In a self-join, fields from the unaliased table must not guess an occurrence. Preserve parenthesization for subtraction, division, concatenation, collation, NOT, BETWEEN and compound operations.
* Quote each identifier with double quotes, doubling embedded quotes. `Name("a.b")` is one segment, `Name("a","b")` is two. Reject empty segments and NUL. Stars are dedicated nodes. Never interpret a bound string as an identifier, a keyword, an ordering or a JSON path fragment. Trusted grammar tokens come from enums.
* For each visit to a value, append one typed slot and one placeholder, even if the same param object was previously visited. Logical names are lookup keys, physical slots are occurrences. Bind repeated named values together, reject contradictory declarations, wrong counts and unbound values. Freeze a mutable blob. Preserve typed null. Lower seek and array expansion **before** numbering. Local uses `$p0`, `$p1`, … and Workers use anonymous `?`. Format tokens directly. Never replace markers in SQL text.
* Expose `Render`, `RenderNamedParams`, `RenderNamedOrInlinedParams`, `RenderInlined`, `ExtractParams`, `ExtractParam` and `ExtractBindValues` on the same frozen tree. Render-only mode uses portable positional markers by default. Explicit inline nodes require a lossless SQLite literal codec (e.g. doubled string quotes and hex blobs). Reject unsupported representations. Logs always use redacted placeholders, including explicit inlines. Limit overflow must never enable implicit literal substitution.
* Cache only value-free templates, bounded per configuration and keyed by structure, schema digest, settings, projection, capabilities and host marker style. Keep ordinary caching off until hits and invalidation have tests. Never cache sessions, results, bindings, Worker handles, transaction tokens or mutable ASTs. A command leased for one connection stays there.

### Worked trace

For user 7 with two matching orders, the opening query emits one user. With quoted physical names `user`, `orders`, `id`, `name`, `user_id`, `total` the portable rendering before host-specific marker lowering is

```sql
SELECT "user"."id", "user"."name" FROM "user"
WHERE "user"."id" = ? AND EXISTS
  (SELECT 1 FROM "orders" AS "o" WHERE "o"."user_id" = "user"."id" AND "o"."total" > ?)
ORDER BY "user"."id"
```

Slots carry integers `[7, 0]`. For this Worker plan emit `(+CAST(? AS INTEGER))` for each marker and bind decimal strings `["7","0"]` per the [transport specification](../runtime/cloudflare.md). A bare JS number can change integer division and JSON output. The unary plus removes CAST affinity. A second rendering with a different user cannot reuse 7. Projecting the same user ID twice requires two result cells. For `(k > p) OR (k = p AND v < q)` with `p=1, q=2` and a bound limit 2, the physical sequence is `[1,1,2,2]`. Reordering the builder calls must leave this sequence unchanged.

## Product layout and source boundary

[NeuSharp/Kx at cc7271b](https://github.com/NeuSharp/Kx/tree/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8) is the baseline for the `sqlite` branch. Follow the [NUKE contract](nuke.md) for the existing MSBuild graph, hooks, package rehearsal and target ownership. Its SDK pin is 11.0.101, default TFM net11.0 and MSTest 4.5.3. The identifiers below are design choices pending product implementation. Preserve all existing libraries.

Use the [project contract](projects.tsv) to review the planned graph against Release MSBuild evaluation. It lists **direct project references** including the build-only analyzer edge. External package dependencies appear in the table below. The `portable` and `shared_test` columns specify membership in the isolated build and direct references from the shared test assembly. NUKE must take its actual build graph from the Kx projects.

| Unit | Build and dependency direction |
| --- | --- |
| `Kx.Sqlite` | Shared typed DSL, compiler, projection runtime and execution ports. Explicitly clear the inherited singular TargetFramework before setting TargetFrameworks to `net10.0;net11.0`. Target the shared BCL subset and test sources on both. No database provider, compiler service, JDBC, dynamic code or filesystem dependency. |
| `Kx.Sqlite.Generator` | Analyzer assembly targeting netstandard2.0 bundled under `analyzers/dotnet/cs` in the core package. Compiler dependencies private. Consumers reference core directly when using generation. |
| `Kx.Sqlite.Local` | net11.0, core and Microsoft.Data.Sqlite 11.0.1. No provider types escape into core. SQLite 3.45.0 floor per [jOOQ dialect](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/SQLDialect.java#L583), with probes for optional modules and later grammar. |
| `Kx.Cloudflare.Abstractions` | `net10.0`, BCL only. Own the minimal [D1 and Durable Object storage contracts](../runtime/cloudflare.md) in `Bindings/`. Describe borrowed bindings, owned resources, tagged values and failures independently of SQL compiler and interop types. |
| `Kx.Sqlite.Cloudflare` | `net10.0`, direct production references to `Kx.Sqlite` and `Kx.Cloudflare.Abstractions` only. Own D1 and DO executors, statement plans, capability checks, transaction policy, parameter and result conversion. No Worker SDK or host build assets. |
| `Kx.Sqlite.Tool` | Local net11.0 tool with a direct Microsoft.Data.Sqlite 11.0.1 dependency, `kx-sqlite` command, migration replay and schema export. Restore from an isolated feed for build tests. No design-time connection from a source generator. |
| `Kx.Cloudflare.SharpFlare` | `NetWasm.Sdk/0.16.1` library with `net10.0;net10.0-netwasm` after clearing the inherited singular framework. Reference `Kx.Cloudflare.Abstractions` and [SharpFlare 0.2.1](https://github.com/sebastienros/SharpFlare/tree/88b9809fc8d9d5eebc8f53dede2d2a9756c38941). Adapt public bindings first. Supply missing interop, host handle management and the guest-only `buildTransitive/Kx.Cloudflare.SharpFlare.targets` here. No dependency on any SQL project. |

The first six projects use `Microsoft.NET.Sdk`. The seventh is the sole library allowed to import the Worker toolchain. Keep the app on `SharpFlare.Sdk/0.2.1`, `net10.0-netwasm`. The pinned guest needs the net10.0 assets of core, SQL executor and abstraction, and the guest-specific assets of both the implementation and SharpFlare. Reject a desktop substitute for either guest asset. Neither a local driver nor a native SQLite library belongs in this Worker. Keep desktop NativeAOT and guest AOT checks independent, including trimming and dynamic-code warnings.

### Composing a Worker

The Worker and the SQL integration fixture directly reference three Kx units, `Kx.Sqlite`, `Kx.Sqlite.Cloudflare` and `Kx.Cloudflare.SharpFlare`. Verify a single transitive `Kx.Cloudflare.Abstractions` shared by both adapters. The platform-only bridge fixture directly references just the implementation among Kx units and verifies its transitive abstraction.

Only the application knows both sides of the boundary. In a D1 request it wraps the live database with `SharpFlareBindings.D1(db)`, then passes the returned `ID1Database` to `CloudflareContexts.D1`. In the receiving object it passes `SharpFlareBindings.DurableObject(State.Storage)` as `IDurableSqlStorage` to `CloudflareContexts.DurableObject`. Both context factories yield a `DslContext`. Dispose the binding wrapper after all work in that scope and before releasing its owner. No global cache of these objects is valid. The [binding contract](../runtime/cloudflare.md) defines ownership, including after an exception or a nested callback.

| Responsibility | Boundary during a host upgrade |
| --- | --- |
| SQL and mapping | Core and generated readers operate on `CommandPlan` and `SqlValue`. The SQL executor translates between these and the platform contracts. A change in the host ABI alone must preserve SQL, bind order, ordinal mappings and user code. |
| Platform contract | Callers see only BCL and abstraction types. Keep existing method signatures, lifetime rules, control flow and failure semantics stable. New capabilities require an explicit opt-in. Adding a required member to a published port can break an existing implementation. |
| Platform implementation | Isolate SDK types, handles, target-specific compilation, JS imports and exports, generated shim assumptions and bridge packaging here and in the Worker entry project. Prefer a public binding when it proves equivalent to a bridge path. Confirm identical error timing, rollback and cleanup before retiring that path. |

Changing the guest compiler is an adapter and application build change first. Qualify a replacement side by side using the [host substitution checks](local-verification.md#substituting-the-host) and [upgrade decision rules](../runtime/upgrades.md#paired-upgrade-trial) before selecting it. Compare the actual portable DLLs chosen by restore and passed to AOT. An unchanged package digest alone cannot establish binary reuse. The current release requires no second compiler. A real change in provider semantics must reopen the affected capability checks. The shared platform has no standalone `Kx.Cloudflare` umbrella package and adds no transport or messaging API in this batch.

## Rebinding and statement lifetime

Keep three distinct views. The immutable expression references logical parameter objects. The executable facade owns a per-query binding snapshot. The compiled plan owns physical occurrences after lowering. Neither a listener nor a subsequent bind may alter a running command. A new facade sharing the same expression starts with an independent snapshot. Return the query for fluent rebinding. Errors leave its previous snapshot intact.

* Follow [AbstractQuery.bind](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/AbstractQuery.java#L137) and [ParamCollector](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/ParamCollector.java). Build an ordered multimap on the input query and a flat view with the last representative at each key's first insertion position. Anonymous keys use decimal visit positions starting at one. Keep inlined nodes in parameter inspection and exclude them from physical binds. Test numeric names against positional keys and diagnose ambiguous collisions. Test index 0 and out-of-range indices.
* For `Select(Val(4), Param("x",2), Param("x",2))` the flat keys are `1,x`. `Bind("x",7)` applies to every matching logical object and yields values `4,7,7`. `Bind(2,9)` targets the second flat representative and yields `4,7,9`. Reusing one identical object in both positions instead changes both occurrences. Validate the type and codec of all destinations before updating any. Distinct nodes may have different values. A contradictory single logical declaration is an error. Expanding seek or a repeated predicate cannot introduce a new public bind index.
* Expose per-query `QueryTimeout`, `Poolable`, `KeepStatement`, `Cancel` and `Close` with deterministic disposal. Document units, default inheritance, zero timeout and invalid negative values. Retention defaults off and requires a matching executor lease, connection generation, scope, SQL and parameter shape as specified for [local commands](../runtime/local.md#retained-local-commands). Invalidate on changed literal text, statement failure, scope end, detach or close. Verify preparation and disposal counts for success, repeated close, listener failure and concurrent reuse. An executor without retained handles or pool control rejects an explicit unsupported setting before dispatch. A timeout or late cancel cannot certify rollback. Use the [transaction outcome rules](../runtime/transactions.md).
* Keep [plain SQL substitutes and parser slots](services.md) distinct from these keys. Validate all paths with separate lexical and semantic fixtures. Never use the output of an inline diagnostic render to execute an untrusted bind.
