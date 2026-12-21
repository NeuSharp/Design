# Cloudflare D1 and Durable Object SQLite

Run the C# query engine in the Worker. The Worker binding executes the SQL in D1 or in the receiving Durable Object (DO). Keep the [schema, query model, visitor and bind plan](../contracts/architecture.md) shared with [local SQLite](local.md). No local SQLite binary, native loader, JDBC or ADO.NET connection belongs in this Worker.

## Package boundary

`Kx.Cloudflare` names a family of two packages. This SQLite increment needs only D1 and SQL-backed DO storage. Keep the [project references](../contracts/architecture.md#product-layout-and-source-boundary) directional.

| Owner | Contract |
| --- | --- |
| SQ-PORTS · `Kx.Cloudflare.Abstractions` | Define small BCL-only interfaces, values, failures and capability reports for the two bindings. Keep fake implementations in tests. No provider, JS, runtime SDK or Kx.Sqlite reference. |
| SQ-BRIDGE · `Kx.Cloudflare.SharpFlare` | Implement those interfaces over SharpFlare. Reuse a public binding where it preserves the required semantics. Own the version-specific handle access, JS imports, exports, callback dispatch, generated companion and `buildTransitive` assets here. No Kx.Sqlite reference. |
| SQ-D1 and SQ-DO · `Kx.Sqlite.Cloudflare` | Reference only Kx.Sqlite and Kx.Cloudflare.Abstractions. Implement `IExecutor`, typed transport planning, validation, batch policies, session and transaction semantics, ordinal mapping and translation to SQL errors. No SharpFlare types, guest compiler directives or JS glue. |
| Worker application | Reference the SQL adapter and concrete SharpFlare implementation together. Bind the SDK resources at the entry point. SQL consumers receive a `DslContext`. |

### Binding contracts

Use `Kx.Cloudflare.Abstractions` as the namespace for these types. Each binding reports its supported operations for the current scope. Report D1 session, session batch, raw ordinal access, sync and async DO transactions and the supported nesting pairs independently. The executor intersects available operations with the qualified SQL profile. An unknown capability is unavailable. A test double can implement the same interfaces without a Worker, JavaScript or SQL engine.

Freeze these public signatures in SQ-PORTS. All referenced types outside this namespace come from the BCL. A returned collection is an immutable snapshot. Use net10.0 with nullable reference types enabled.

```csharp
public interface ID1Commands : IDisposable
{
    CloudflareCapabilities Capabilities { get; }
    ID1Statement Prepare(string sql);
    Task<IReadOnlyList<D1BatchItem>> BatchAsync(
        IReadOnlyList<ID1Statement> statements, CancellationToken cancellationToken);
}
public interface ID1Database : ID1Commands
{
    ID1Session OpenSession(string constraintOrBookmark);
}
public interface ID1Session : ID1Commands
{
    string? GetBookmark();
}
public interface ID1Statement : IDisposable
{
    ID1Statement Bind(IReadOnlyList<CloudflareValue> values);
    Task<D1RawResult> RawAsync(CancellationToken cancellationToken);
    Task<CloudflareMetadata> RunAsync(CancellationToken cancellationToken);
}
public interface IDurableSqlStorage : IDisposable
{
    CloudflareCapabilities Capabilities { get; }
    IDurableSqlCursor Exec(string sql, IReadOnlyList<CloudflareValue> values);
    void TransactionSync(Func<IDurableSqlStorage, SyncExit> body);
    Task TransactionAsync(Func<IDurableSqlStorage, CancellationToken, Task> body,
                          CancellationToken cancellationToken);
}
public interface IDurableSqlCursor : IDisposable
{
    IReadOnlyList<string> ColumnNames { get; }
    bool MoveNext();
    IReadOnlyList<CloudflareValue> Current { get; }
    CloudflareMetadata Metadata { get; }
}
```

| Public payload | Members and rules |
| --- | --- |
| `[Flags] CloudflareCapabilities` | `None = 0`, `RawOrdinals = 1`, `Session = 2`, `SessionBatch = 4`, `TransactionSync = 8`, `TransactionAsync = 16`, `SyncInSync = 32`, `SyncInAsync = 64`, `AsyncInAsync = 128`. Require RawOrdinals for RawAsync and Exec, Session for OpenSession and SessionBatch for a session batch. Require the child route and its exact pair. Never admit async inside sync. |
| `CloudflareValue` | Immutable struct with `CloudflareValueKind Kind` (Null, Number, Text, Bytes), static `Null` and factories `Number(double)`, `Text(string)`, `Bytes(ReadOnlySpan<byte>)`. Default means Null. Reject non-finite numbers and null references. `GetNumber()`, `GetText()` and `GetBytes()` return double, string and a fresh byte[] respectively. Wrong tag throws `InvalidOperationException`. Copy the selected byte range at construction. |
| `D1RawResult` | Record of `IReadOnlyList<string> ColumnNames` and `IReadOnlyList<IReadOnlyList<CloudflareValue>> Rows`. Require exact width, duplicate labels and the header even with zero rows. Raw need not supply metrics. |
| `D1BatchItem` | Record of `IReadOnlyList<IReadOnlyDictionary<string, CloudflareValue>> Rows` and `CloudflareMetadata Metadata`. Preserve key presence with ordinal case-sensitive comparison. Each item represents one successful physical entry. Check length and every success flag before returning. Run returns checked metadata on success. Surface failures as exceptions. |
| `CloudflareMetadata` | Record of `CloudflareMetric Changes, LastRowId, RowsRead, RowsWritten` in that order. Each metric has `CloudflareMetricState State` (Missing, Exact, Unsafe) and `long? Value`, present only for an exact integer. Never substitute zero or use billing counters for direct effects. |
| `SyncExit` | Enum with `Invalid = 0` and `Completed = 1`. Require Completed inside the sync closure. A Task-returning or async-void delegate cannot satisfy this signature. |

Use sealed records with read-only properties and a public constructor in the listed member order for each record and metric. Unless specified, enums use int values numbered from zero in listed order. Snapshot input lists and maps deeply. The SQL adapter encodes logical integers and validates projections under [value transport](#value-transport). Keep SQL inference, marker rewriting and record construction out of both platform packages. Never serialize a managed row again just to pass an interface.

* Prepare returns an unbound lease. Bind snapshots ordered physical cells and creates a new owned statement from that source. Batch snapshots the list and validates each live lease against the exact database or session before dispatch. Pin repeated references once. Reject overlapping session use. Keep prepared statements pinned through completion even on cancellation. Only the owner releases its leases. Dispose is idempotent and invalidates descendants immediately. Defer physical release until all submitted calls settle.
* Exec opens one synchronous ordinal cursor. Current is valid only after a true MoveNext, Metadata only after natural exhaustion. Repeated exhaustion returns false. Early disposal, failure or scope exit closes the iterator and invalidates the cursor. An explicitly copied row survives movement. Never suspend with a live cursor.
* Both callbacks borrow an exclusive child storage port. Reject parent use until the child closes. Invoke once, reject a null task, and await the async body inside the host closure. Verify no live children or outstanding operations and check cancellation again before successful exit. On any fault throw inside the closure. Invalidate the child on all exits. Retain the managed result in the calling frame until the enclosing method succeeds. The bridge transports only callback status.

### Failure evidence

`CloudflareFailure : Exception` has a public constructor and read-only properties in this order, `string Operation` (port member name), `CloudflarePhase Phase` (Validate, Prepare, Bind, Dispatch, Receive, Decode, Read, Callback, Complete, Dispose), `CloudflareObservation Observation`, `CloudflareFailureKind Kind` (InvalidLease, Overlap, Unsupported, Cancelled, InvalidPayload, NonFinite, Provider, Transport, Callback, Cleanup), `int? PhysicalIndex` (zero-based batch entry when known), `string? ProviderCode`, `Exception Cause` (also InnerException) and `IReadOnlyList<Exception> CleanupFailures` in occurrence order. Classify failures at the boundary so the SQL executor can reject missing capabilities and precision loss without inspecting a host exception. Keep host-specific causes opaque. Retain the original managed callback exception instance. The SQL adapter alone translates the [six observations](transactions.md#cloudflare-control-path) into SQL outcomes and the [SQL exception contract](../contracts/services.md). Do not assign a specific entry or code from untrusted error text.

Reject invalid leases, overlap and missing capabilities with Validate and NotSubmitted before entering a host operation. For a token already cancelled throw `OperationCanceledException` with that token before dispatch. Once submitted, wait for real settlement. Preserve a known success even if decoding fails or cancellation arrives late. Preserve cancellation as a cause when a callback aborts. A cleanup fault never overwrites an earlier cause or observation. Redact raw values and provider messages from diagnostics.

## Pinned Worker and entry points

Use [SharpFlare 0.2.1](https://github.com/sebastienros/SharpFlare/tree/88b9809fc8d9d5eebc8f53dede2d2a9756c38941) and .NET SDK 11.0.101 as the host, explicitly target `net10.0-netwasm` in the Worker and pin NetWasm.Sdk 0.16.1. Set `SharpFlareDisableImplicitReference=true` in the Worker under Kx central package management, add a versionless SharpFlare reference and put 0.2.1 in the central version file. Inspect resolved guest assets and keep a lock per compiler host. The experimental WASI target is outside this baseline. [SDK settings](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Sdk/Sdk.props#L25) import NetWasm before [target selection](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Sdk/Sdk.targets#L97-L101). Verify actual imports and restore inputs when changing compilers. Review [toolchain terms](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/docs/_content/SharpFlare/guide/licensing.md) before adopting the compiler for distribution.

```csharp
// Worker's FetchAsync
using var db = env.GetD1("DB");
using var d1 = SharpFlareBindings.D1(db);
var ctx = CloudflareContexts.D1(d1);
var rows = await ctx.Select(User.Id, User.Name).From(User).Where(User.Id.Eq(id)).FetchAsync();

// Inside the DurableObjectBase instance's FetchAsync
using var storage = SharpFlareBindings.DurableObject(State.Storage);
var local = CloudflareContexts.DurableObject(storage);
var count = local.SelectCount().From(User).FetchSingle().Value1();
```

Expose `CloudflareContexts.D1(ID1Database database)` and `CloudflareContexts.DurableObject(IDurableSqlStorage storage)` returning `DslContext`. The partial `CloudflareContexts` class belongs to the SQL adapter. Only the implementation package's `SharpFlareBindings.D1(CfD1Database database)` and `SharpFlareBindings.DurableObject(CfDurableObjectStorage storage)` accept SDK wrappers at the composition boundary. Their return types are `ID1Database` and `IDurableSqlStorage` respectively.

The binding factories return disposable scope adapters borrowing those SDK resources. Dispose the D1 adapter before the caller releases the database. Leave DO storage ownership with the addressed instance. The SQL context borrows the adapter for the operation. Database, storage, session, statement and cursor ports implement `IDisposable`. Release owned resources and callback registrations exactly once in reverse acquisition order. Scope disposal invalidates descendants, including contexts retained past the request. Reject null, unavailable, cross-scope, disposed or expired inputs before host calls. Never hold a request binding in a global cache. A namespace or stub only routes a request. Migrate the class with `new_sqlite_classes`. An existing KV-only class cannot be assumed to offer SQL.

## Operation mapping

The SQL executor chooses an operation through the ports above. The SDK names in this table identify the corresponding implementation inside `Kx.Cloudflare.SharpFlare`.

| Logical operation | D1 | DO SQLite |
| --- | --- | --- |
| Materialized select | `Prepare(sql)`, then `Bind(params object?[] values)` when nonempty, then `RawJsonAsync(includeColumnNames: true)`. Split header from value arrays. | Always use the ordinal bridge below. Exec carries no verified projection map. |
| DML | Use `RunAsync()` for a status result, raw rows for a returning projection and the same-batch count protocol for direct counts. | Synchronous ordinal `Exec`, followed immediately by `SELECT changes()` when required. |
| Fixed atomic batch | `CfD1Database.BatchAsync(params CfD1PreparedStatement[] statements)` or the session equivalent. Keep statements alive until completion. | Run all commands synchronously inside a single `storage.transactionSync`. |
| Transaction callbacks | Reject before invoking the delegate. | Two separately qualified bridge routes, sync and async. See [transactions](transactions.md). |
| Session | Use the dedicated session handle for every prepare and batch. | No D1 session. Object identity defines storage. |
| Lazy or streaming fetch | `raw` buffers. Expose a buffered adapter for client enumeration and reject required server streaming. | A native cursor may iterate **within a synchronous turn**. Materialize before an await. A result enumerated later owns a buffer. |

Use [SharpFlare D1 bindings](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Bindings/CfD1Database.cs) and [DO bindings](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Bindings/CfDurableObject.cs#L426-L636). D1 `Bind` returns a **new** disposable statement. Dispose it and the unbound statement exactly once, including failure and cancellation paths. Never use `FirstAsync` for a terminal that must detect a second row. The SDK's DO `State.Storage.Sql.Exec` materializes object rows. D1 `AllAsync`, `RunAsync` and batch also use object rows. Do not enumerate object keys to determine projection order.

For duplicate names use native ordinal data first. D1 [`raw({columnNames:true})`](https://developers.cloudflare.com/d1/worker-api/prepared-statements/#raw) and DO `cursor.raw()` preserve duplicates. For an object-only batch assign deterministic, unique, prototype-safe physical names at the final legal projection, retain the original ordered labels, rewrite any alias references consistently and read by physical key. Check own properties, including null-valued keys. A D1 batch returning `results: []` supplies no column labels. Derive empty metadata from a verified projection. Refuse an unknown shape requiring metadata before dispatch, even if the fixture usually returns rows. Reject renaming that changes semantics. Never fall back to the last property with the same name. Verify zero rows, zero values, duplicate aliases, integer-like names, `__proto__`, stars, NULL, JSON, BLOB and two identically named joined fields.

**Unique labels alone are insufficient.** On the pinned local bindings, `SELECT 5 AS "3",6 AS "1",7 AS "__proto__",8 AS "constructor",9 AS x,10 AS x` returned all six labels and values via both raw routes. Both object routes reordered numeric keys and retained only the last x. DO object rows also lost `__proto__`. Keep the SDK object path as a control only. Require DO `RawOrdinals` even for static shapes in this contract. Test the empty and nonempty variants separately.

Validate one complete parsed statement per prepared operation, including plain SQL. A multi-statement input may return only the last result. Preserve trigger body semicolons via the grammar. Do not split strings, run free-form maintenance scripts with `ExecAsync`, issue `BEGIN` or `SAVEPOINT`, use cross-call last-insert state or fetch a generated key in a second unscoped call.

### Repeated execution and cursor ownership

* For D1 keep the unbound statement local to one execution scope, database or exact session and final SQL shape. Freeze each row independently, copying only the selected range of a byte view. Rebind from the unbound statement. A repeated reference in a batch must keep its handle alive until completion and release it once. Test values 11, 27 and 11 in one batch. Keep separate counters for client prepare, bind, batch dispatch and physical entries. A reduced prepare count does not prove fewer database compilations. Use a batch only when the caller requested or allowed the same order, atomicity and visibility and no entry needs a previous result.
* The [pinned workerd implementation](https://github.com/cloudflare/workerd/blob/7eef6fae3a32acd7063619ef211bb18420e31c48/src/workerd/api/sql.c%2B%2B#L18-L85) can cache DO statements by SQL text. Render stable text for the same shape. Do not hold a native statement in the C# context or depend on cache capacity, hits or eviction. Compare identical SQL with equal-length distinct comments under the same bind distribution. Check output and final row counters before measuring wall time. Do not sacrifice a selective index to force a common text.
* A DO cursor and its raw iterator consume one sequence. A live cursor must retain its state even if the host sees the same SQL again. Test the direct binding by taking one of three ordered rows, draining a second identical query with a different lower bound, then resuming the original. Do not relax the managed lease to run this test. Consume raw rows exactly once before returning a buffered result. Report final counters after exhaustion. An error on a later pull fails the operation and must escape a transaction closure. Release the managed reader and invalidate the token on failure or early disposal. Never publish a truncated materialization as successful.

### D1 sessions

The SQL adapter provides the extension method `D1Session WithSession(this DslContext ctx, string constraintOrBookmark = "first-unconstrained")` and instance methods `DslContext D1Session.Dsl()` and `string? D1Session.GetBookmark()`. The wrapper owns one `ID1Session` and implements `IDisposable`. Fail before I/O on a non-D1 context, null or empty input, nested session creation or use after disposal.

```csharp
using var session = ctx.WithSession(previousBookmark ?? "first-primary");
var scoped = session.Dsl();
await scoped.Update(User).Set(User.Name, nextName).Where(User.Id.Eq(id)).ExecuteAsync();
var row = await scoped.Select(User.Id, User.Name).From(User).Where(User.Id.Eq(id)).FetchSingleAsync();
var bookmark = session.GetBookmark();
```

Create exactly one `database.withSession(input)` handle. Serially run both `prepare` and `batch` on it. Concurrent use fails immediately. Return the native bookmark unchanged, including null when unavailable. Keep bookmark values opaque, scoped to the correct database and user flow, never logged or shared from a global cache. Default database calls use the primary. `first-primary` starts a session there, `first-unconstrained` permits any replica, and a prior bookmark provides a lower bound. [D1 sessions](https://developers.cloudflare.com/d1/worker-api/d1-database/) provide [sequential consistency](https://developers.cloudflare.com/d1/best-practices/read-replication/). A later failure cannot roll back an earlier successful session call. Local Wrangler can verify binding behavior. Geographic replica routing requires separate remote evidence.

## Value transport

A `SqlValue` represents the intended SQLite storage class, value and NULL state. Preserve the logical bind occurrences in the [compiler](../contracts/architecture.md). The Worker visitor emits the following **physical tokens**, without replacing text in a rendered SQL string. Count bytes and limits after this step.

| Logical input | Physical token | Bound value |
| --- | --- | --- |
| NULL | `?` or the typed marker of its prepared template | null, never undefined |
| Integer, bool | `(+CAST(? AS INTEGER))` | Signed 64-bit range-checked, invariant decimal text. Bool maps to `"0"` or `"1"`. |
| Real | `(+CAST(? AS REAL))` | Finite binary64 number. Reject non-finite values before serialization. |
| Text | `?` | Unmodified Unicode string, including quotes and SQL-looking text |
| Blob | `?` | Owned byte array, converted to typed bytes at the JS boundary |

Never cast arbitrary strings to recover integer semantics. Validate type and range before encoding, because SQLite CAST may clamp or truncate. SQLite gives a cast [expression affinity](https://www.sqlite.org/datatype3.html#affinity_of_expressions). Unary plus removes that affinity and preserves the converted storage class. In local D1 and DO probes, binding JS numbers 5 and 2 made `? / ?` equal 2.5. With the integer markers it was 2. For text bind `"1"`, `'1'=CAST(? AS INTEGER)` returned 1 while `'1'=+CAST(? AS INTEGER)` returned 0, matching a native integer parameter. An explicit user-authored CAST remains outside the marker. Include storage class in the physical template key for untyped bind sets.

On reads apply [D1 type conversion](https://developers.cloudflare.com/d1/worker-api/) and [DO cursor semantics](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) before calling a generated mapper.

* Reject numeric INTEGER results outside ±9,007,199,254,740,991 or with fractional bits. A value already rounded by JS cannot be repaired. For full signed range select `CAST(id AS TEXT)` in the transport projection and parse the validated decimal string with checked Int64 conversion. Retain original numeric comparison and ordering, grouping, distinctness, set semantics and limits. Only synthesize this transport change where equivalence is proven. Otherwise require an explicit text projection or report `PrecisionLoss`. Preserve nested JSON text for managed parsing without passing it through JS number conversion. Apply the same safe-number check to generated keys and [D1 metadata](https://developers.cloudflare.com/d1/worker-api/return-object/).
* Numeric 1 and 1.0 can arrive with the same JS representation. A typed projection needs a verified SQL result contract or an explicit conversion. For a dynamic column requiring storage-class fidelity, project a companion `typeof(value)` from a single evaluated value and protect integer payloads as text. Keep companion slots private. Never duplicate volatile expressions or change the output of a DISTINCT or compound query. Reject a missing discriminator when the storage class is ambiguous.
* D1 blobs arrive as byte arrays. The [SharpFlare DO host](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/runtime/sharpflare-host.mjs#L752-L774) converts blob properties to base64 strings. Decode only declared or tagged blobs. The ordinal bridge must detect ArrayBuffer or a typed view before JSON and tag the exact byte range, distinguishing empty bytes, empty text and NULL. Check each returned byte. Never infer blob type from base64-looking text.
* The [SDK parameter serializer](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Internal/SqlParameterSerializer.cs) can send large integers as strings. Applying it alone leaves SQL affinity and result precision unresolved. Apply the shared codecs before host serialization. Use closed mappers and source-generated JSON metadata or explicit readers. Do not load reflection metadata at runtime.

### Values lost before managed decoding

These controls ran on the pinned local Worker stack below, both through direct bindings and a Release SharpFlare guest.

* `SELECT typeof(1e999),1e999,NULL` returned `["real",null,null]` from D1 raw, already in JavaScript. A DO raw cursor exposed infinity. The [SharpFlare DO serializer](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/runtime/sharpflare-host.mjs#L752-L774) turned it into null. For DO inspect numeric values before stringification in the ordinal bridge. For D1 guard even **typed nullable** results that can contain a non-finite REAL. Use a proven finite range or project a private SQL discriminator from the same value. Accept null only with SQL type `null`. A REAL paired with null, or any observed infinity, fails with `PrecisionLoss`. Refuse an unprotectable shape before execution. Checking `Number.isFinite` in the D1 bridge alone misses this case.
* Insert `9223372036854775807` into `t(id INTEGER PRIMARY KEY)` with `RETURNING CAST(id AS TEXT) AS k`. In a D1 batch the returned text was exact and the next `SELECT changes() AS kx_count` returned 1. The JS metadata serialized `last_row_id` as `9223372036854776000`. [SharpFlare's metadata parser](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Bindings/CfD1Database.cs#L52-L61) reported **0** after failed Int64 conversion. Capture required metadata in the JS bridge before this fallback. Omit untrustworthy optional fields with a diagnostic. Never interpret a wrapper default as a checked value or fail an exact projection solely because unused metadata was unsafe.

## Capability and limit checks

Use the [D1 limits](https://developers.cloudflare.com/d1/platform/limits/), [DO limits](https://developers.cloudflare.com/durable-objects/platform/limits/) and the [pinned local engine](https://github.com/cloudflare/workerd/blob/7eef6fae3a32acd7063619ef211bb18420e31c48/src/workerd/util/sqlite.c%2B%2B#L1489-L1511) as separate sources. Requalify on a Worker compatibility date, SDK, runtime or service change. These are per-statement limits unless stated otherwise.

| Dimension | D1 service profile | DO service profile and observed local restrictions |
| --- | --- | --- |
| SQL bytes, bind slots, table columns | 100,000 bytes, 100 slots, 100 columns | 100 KB, 100 slots, 100 columns. Local workerd uses 100,000 bytes. |
| Output width, compound SELECT terms | 100 columns, 5 terms | Local workerd uses 100 and 5. Six VALUES rows still work. |
| Function arguments | 127 | Documented 32. Local workerd accepted 127 and rejected 128. Retain 32 in the portable profile. |
| LIKE or GLOB pattern | 50 UTF-8 bytes | 50 UTF-8 bytes |
| Text, blob or row | 2,000,000 bytes | 8 MB. Budget for row overhead and the smaller usable transport size. |
| Time and result | 30 seconds per query and 50 MB result, subject to Worker limits | Apply DO CPU and isolate memory budgets. The D1 query result cap is not a DO quota. |
| Invocation | D1 queries per Worker invocation, 50 Free or 1,000 Paid. A batch counts once for this limit. | Budget storage calls and billing separately. |

Enforce profile and application ceilings on the final lowered plan, including generated columns, bind repetition and helper queries. Count each compound block separately. Local workerd also bounds expression depth to 100 and trigger depth to 10. Report `LimitExceeded` with the dimension, limit and attempted size where known. Avoid silently splitting a query, changing row multiplicity, inlining values or dropping columns. Permit a one-slot `json_each` list rewrite only after proofs for empty lists, NULL/NOT IN, numeric and text affinity, duplicates, JSON precision and result ordering. Unknown row sizes or provider-only limits still require provider error tests. Bound object materialization and base64/JSON expansion within Worker memory.

The local simulator also accepts larger rows than the portable profile. Replacing rowid 1 in `width(x BLOB)` with `zeroblob(n)` succeeded at 8,388,637 bytes on both bindings and failed at 8,388,638. The old length survived the failed replacement. The [engine limit](https://github.com/cloudflare/workerd/blob/7eef6fae3a32acd7063619ef211bb18420e31c48/src/workerd/util/sqlite.h#L71-L72) includes padding and SQLite counts encoded row overhead. Never raise a profile limit based on this fixture. Reject known excessive values before dispatch, including a known oversized generated BLOB. Keep provider errors distinct when final row size depends on stored data. Compare multibyte SQL at 99,999, 100,000 and 100,001 UTF-8 bytes, left-associated sums of 99, 100 and 101 operands, and chains of 9, 10 and 11 trigger invocations. The highest input in each triple failed on both pinned local bindings.

The [D1 SQL reference](https://developers.cloudflare.com/d1/sql-api/sql-statements/) and [DO reference](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) document JSON, FTS5 and math subsets. Probe exact functions, arity and PRAGMAs. The [local authorizer](https://github.com/cloudflare/workerd/blob/7eef6fae3a32acd7063619ef211bb18420e31c48/src/workerd/util/sqlite.c%2B%2B#L397-L606) limits functions and PRAGMAs. The [virtual table filter](https://github.com/cloudflare/workerd/blob/7eef6fae3a32acd7063619ef211bb18420e31c48/src/workerd/util/sqlite.c%2B%2B#L1423-L1438) includes FTS5 and RTree modules. Local probes succeeded on `jsonb`, `json_each`, `sqrt`, `pow`, FTS5 and RTree creation. Both rejected `sqlite_version()`, `PRAGMA user_version` and `PRAGMA compile_options`. Use per-feature smoke queries and a migration ledger table. Never infer a remote SQLite version. Fail denied controls and reserved internal names before dispatch.

## Bridge generation and failure boundaries

SharpFlare 0.2.1 exposes neither D1 sessions nor DO transaction callbacks on the public wrappers. Its [generated shim](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Tasks/GenerateSharpFlareWorkerTask.cs#L649-L721) creates `sharpflare.host` and the session used for JS exports. Keep a small, pinned companion generated at Worker build time.

Keep the internal ABI identifier `kx.cf.sqlite.v1` in the SharpFlare implementation and its companion. Generate a manifest with the identifier, exact host versions, operation names, parameter and result layouts, sync or promise mode, value tags, required exports and module digests. Check it against both managed and host signatures after linking. Reject a mismatched pair at build time and check the ABI on initialization before accepting an operation. Neither SQL assembly nor the abstractions package may depend on this private identifier.

1. Emit reachable, typed `[JSImport]` methods plus one synchronous and one asynchronous `[JSExport]` dispatcher in the guest. Use the public database and storage `Handle` only under NETWASM. Keep the shared library independent of JS. Verify the real `interop.json` import/export names and signatures in Release after trimming.
2. Generate the sibling entry from the pinned shim with one guest-application target using `AfterTargets="SharpFlareBuildWorker"` on the [0.2.1 NetWasm path](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare.Sdk/Sdk/Sdk.targets#L143-L154). Two independent hooks on Build would leave their relative order unspecified. Verify exactly one import and one generated entry for each application build. Fail the artifact check if the SDK target did not run or its expected output is missing. Validate input SDK, host ABI, expected module structure and single insertion points. Compose the original host with namespaced imports and bind dispatchers to **that session's** exports. Preserve all generated named DO exports, imports and the default Worker. Point Wrangler at the sibling. Never patch installed packages. Reject missing, ambiguous or changed inputs at build time. Repeat the build and compare generated bytes. On this pin require `SharpFlareRuntime=netwasm`, `_NetWasmWorkerKind=jsexport` and `NetWasmGuestFramework=true` outside design-time builds, then verify actual SDK outputs. JsModule evaluates to `OutputType=Library`. An Exe check misses the guest. Skip ordinary libraries, design-time and WASI builds. Fail the separate artifact gate for an intended guest with a missing hook or output.
3. The session bridge owns a real `withSession` handle. Its prepared, batch and bookmark calls retain the same handle until disposal. The ordinal bridge advances one `cursor.raw()` iterator on each MoveNext, pairs values with `columnNames`, normalizes tagged bytes and finite numbers, then reads `rowsRead` and `rowsWritten`. Guard against object-name collisions and non-finite values before stringification. Where the SDK JSON wrappers erase required information, perform conversion in the bridge.
4. Register each transaction callback using a unique token scoped to the current Wasm instance, operation and object. Invoke the managed export *inside* the host transaction. Store the managed result or exception in the operation frame, return an explicit success/failure status, and throw from JS on failure **inside the closure**. Propagate the original failure after rollback. Only the async route may await. Trap invalid, reused, missing or late tokens and mismatched invocation identity. Dispose tokens in finally on either side, including rejected promises and session loss. Do not retain request handles beyond a live callback.
5. If a bridge capability is missing, keep verified direct operations usable. Fail a dependent operation as `CapabilityUnavailable` before dispatch. A packaging or probe failure blocks claiming that capability. Never mix requests to fake transactions, sequential consistency or cursor semantics.
6. Capture [D1 errors](https://developers.cloudflare.com/d1/observability/debug-d1/), false success flags, malformed response lengths and DO exceptions at the binding boundary. Preserve the first failure through cleanup. Translate it in the SQL executor using the [shared error contract](../contracts/services.md). Record stage, operation index and provider code when trustworthy. Keep raw messages containing SQL out of logs. D1 sync calls fail without blocking. Check cancellation before dispatch. Once submitted, settle the real task and preserve the known or unknown write outcome. No automatic retry of a write, callback or batch. Keep service retry metrics distinct from client dispatches.

D1 accepts [neither a per-query timeout nor an AbortSignal](https://developers.cloudflare.com/d1/worker-api/d1-database/). A [lost response or caller deadline](https://developers.cloudflare.com/d1/best-practices/retry-queries/) cannot establish rollback. Preserve a known service success before decoding result values, including any failure in the bridge. If confirmation is lost, mark the write `Unknown`. A fresh independent read is a test witness and cannot retroactively justify replay. Exercise [conflict algorithms](transactions.md) separately from the explicit transaction-control ban.

## Replacement and regression checks

1. In SQ-PORTS supply test bindings and capture operation order, arguments, callback counts, result positions and release counts. In SQ-D1 and SQ-DO, replay the SQL adapters against these bindings. Require zero host calls for stale leases, cross-session batches, unsupported callbacks and pre-dispatch cancellation. Inject a late exception, a truncated result and a repeated handle. Keep the first failure and release each owned resource once. Repeat the managed tests in [portable verification](../contracts/nuke.md#portable-verification) with no SharpFlare or NetWasm assets. Check direct and transitive references and exported signatures.
2. Replay the binding contract on the SQ-BRIDGE source guest and require actual D1 and DO evidence from the packaged Worker under local Wrangler. Reject a changed ABI, missing callback export, swapped sync and async signature, changed shim anchor or leaked SDK dependency. Confirm the [transaction and batch outcomes](transactions.md), including failed inner and outer scopes, with fresh reads. A substitute alone cannot establish a binding capability.
3. On any SDK, compiler, shim or compatibility-date change, apply the [upgrade contract](upgrades.md) and retain the last passing candidate. First change only the implementation, host tooling and composition root. Reuse the same abstraction, SQL packages and consumer sources. Compare public API, actual asset selection, generated SQL and binds, rows, outcomes, error categories and lease counts against the pinned controls. Keep separate host locks, manifests and results. Requalify the replacement before retiring the old path. Retire a companion operation only when a public binding passes the same positive and negative cases. A changed public contract requires its own compatibility review. No second runtime is required for this SQLite increment.

## Future WebSocket feasibility

SharpFlare 0.2.1 already exposes [DO socket acceptance and lookup](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/Bindings/CfDurableObject.cs#L387-L415) and [text, binary, close and error callbacks](https://github.com/sebastienros/SharpFlare/blob/88b9809fc8d9d5eebc8f53dede2d2a9756c38941/src/SharpFlare/DurableObjectBase.cs#L75-L114). This gives a future SignalR transport a plausible path through a separate socket abstraction in the same package family. A DO can lose its in-memory state during [hibernation](https://developers.cloudflare.com/durable-objects/best-practices/websockets/). Connection recovery and Hub protocol compatibility remain unverified. Keep socket lifetimes independent of disposable SQL scopes. Defer design until the Java implementation matures. This SQLite increment adds no WebSocket or SignalR API, project, task, dependency, test or acceptance claim.

## Disposable bridge experiment

The commands below reconstruct an earlier research fixture only. For product verification the [NUKE contract](../contracts/nuke.md) assigns preparation, HTTP, timeouts and cleanup to the C# bridge and Worker suites. Retain the required JS interop in the guest. Generate the bridge via the packaged build assets. Do not ship the experimental rewriting helper or use this run as evidence for the packaged adapter.

On 2026-12-19, macOS arm64, .NET SDK 11.0.101, SharpFlare.Sdk 0.2.1, NetWasm 0.16.1, Node 24.23.0, Wrangler 4.176.0 and workerd 1.20261216.1, the following local HTTP experiment passed in Release. D1 returned `[true,42,true,43]`. A session changed from no bookmark to a bookmark and executed a prepared read and batch. DO returned `2,-2,2,3,3`. A failed nested synchronous transaction removed its insert. The outer transaction retained two rows. A failed asynchronous transaction after an awaited storage read left two rows. A subsequent async commit brought the count to three. Separate runs also forced duplicate-key and managed failures in both routes and rolled back an outer scope after a nested success.

Repeat the nesting test for sync-in-sync, sync-in-async and async-in-async. In an outer scope insert 1, let a child insert 2 and abort, catch the error in the parent and assert one row. Let a second child insert 3 and succeed, then commit the outer scope. In a new outer transaction insert 4 in a successful child and assert three rows before aborting the parent. An async callback must await a same-object storage read between the write and the exit. Local runs of all three combinations retained only two rows after the final outer rollback. An async child in a synchronous parent must be rejected.

This is a mechanism check. The fixture has fixed routes, a small token map and sentinel values. It deliberately omits the product's full bridge ABI, diagnostics, mapping, lifecycle and concurrency guards. No deployed D1 instance, remote storage or Kx implementation was tested. Run the block in a **fresh temporary directory** with ports 28915 and 28916 free, outside Kx and its central package policy. The shell creates an isolated project and checks both responses. Use the product lockfiles and full acceptance suite for qualification.

```sh
set -eu
test "$(dotnet --version)" = 11.0.101
npm install --no-audit --no-fund --save-exact wrangler@4.176.0
cat > Probe.csproj <<'EOF'
<Project Sdk="SharpFlare.Sdk/0.2.1">
  <PropertyGroup>
    <TargetFramework>net10.0-netwasm</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
  </PropertyGroup>
</Project>
EOF
cat > wrangler.jsonc <<'EOF'
{
  "name": "bridge-probe", "main": "build/worker/bridge.mjs",
  "compatibility_date": "2026-12-01",
  "d1_databases": [{"binding":"DB","database_name":"probe",
                    "database_id":"00000000-0000-4000-8000-000000000002"}],
  "durable_objects": {"bindings":[{"name":"OBJECTS","class_name":"Probe"}]},
  "migrations": [{"tag":"v1","new_sqlite_classes":["Probe"]}]
}
EOF
cat > Probe.cs <<'EOF'
using SharpFlare;
using SharpFlare.Bindings;
using System.Runtime.InteropServices.JavaScript;

[Worker]
public sealed partial class Worker : WorkerEntrypoint
{
    [JSImport("d1Probe", "sharpflare.host")]
    internal static partial Task<string> D1(JSObject db);

    public override async Task<CfResponse> FetchAsync(CfRequest req, CfEnv env, CfExecutionContext ctx)
    {
        if (req.Path == "/d1")
        {
            using var db = env.GetD1("DB");
            return CfResponse.Text(await D1(db.Handle));
        }
        using var stub = env.GetDurableObject("OBJECTS").GetByName("a");
        return await stub.FetchAsync(req);
    }
}

[DurableObject("Probe")]
public sealed partial class Probe : DurableObjectBase
{
    [JSImport("syncProbe", "sharpflare.host")]
    internal static partial int Sync(JSObject db, int key);
    [JSImport("asyncProbe", "sharpflare.host")]
    internal static partial Task<int> Async(JSObject db, int key);
    static int next;
    static readonly Dictionary<int, Probe> owners = new();

    void Add(int n) => State.Storage.Sql.Exec("insert into t values (?)", n);
    int Count() => State.Storage.Sql.Exec("select count(*) n from t").Rows[0].GetProperty("n").GetInt32();

    [JSExport("probe_sync")]
    public static int Callback(int key)
    {
        var p = owners[Math.Abs(key)];
        if (key < 0) { p.Add(2); return -1; }
        p.Add(1);
        if (Sync(p.State.Storage.Handle, -key) != -2 || p.Count() != 1) return -1;
        p.Add(3);
        return p.Count();
    }

    [JSExport("probe_async")]
    public static async Task<int> CallbackAsync(int key)
    {
        var p = owners[Math.Abs(key)];
        p.Add(4);
        await p.State.Storage.GetRawJsonAsync("absent");
        if (key < 0) return -1;
        return p.Count();
    }

    public override async Task<CfResponse> FetchAsync(CfRequest request)
    {
        var s = State.Storage;
        s.Sql.Exec("create table if not exists t(i integer primary key)");
        s.Sql.Exec("delete from t");
        int id = ++next;
        owners.Add(id, this);
        try
        {
            int a = Sync(s.Handle, id);
            int b = await Async(s.Handle, -id);
            int c = Count();
            int d = await Async(s.Handle, id);
            return CfResponse.Text($"{a},{b},{c},{d},{Count()}");
        }
        finally { owners.Remove(id); }
    }
}
EOF
dotnet build Probe.csproj -c Release
python3 - <<'PY'
from pathlib import Path
root = Path("build/worker")
shim = (root / "shim.mjs").read_text()
assert shim.count("createSharpFlareHost()") == shim.count("  return session;") == 1
source = shim.replace("createSharpFlareHost()", """{
  ...createSharpFlareHost(),
  async d1Probe(db) {
    const s = db.withSession("first-primary");
    const a = s.getBookmark();
    const [[v]] = await s.prepare("select ?").bind(42).raw();
    const b = s.getBookmark();
    const [r] = await s.batch([s.prepare("select ? as x").bind(43)]);
    return JSON.stringify([a === null, v, b != null, r.results[0].x]);
  },
  syncProbe(db, id) {
    try { return db.transactionSync(() => check(api.probe_sync(id))); }
    catch (e) { if (e !== abort) throw e; return -2; }
  },
  async asyncProbe(db, id) {
    try { return await db.transaction(async () => check(await api.probe_async(id))); }
    catch (e) { if (e !== abort) throw e; return -2; }
  }
}""")
prefix = """let api;
const abort = new Error("abort");
function check(code) { if (code === -1) throw abort; return code; }
"""
source = source.replace("  return session;", "  api = session.exports; return session;")
(root / "bridge.mjs").write_text(prefix + source)
PY
WRANGLER_SEND_METRICS=false ./node_modules/.bin/wrangler dev --local --no-latest \
  --ip 127.0.0.1 --port 28915 --inspector-port 28916 --persist-to ./state \
  --no-show-interactive-dev-session > worker.log 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
test "$(curl -fsS --retry 10 --retry-delay 1 --retry-connrefused http://127.0.0.1:28915/d1)" = '[true,42,true,43]'
test "$(curl -fsS http://127.0.0.1:28915/do)" = '2,-2,2,3,3'
```
