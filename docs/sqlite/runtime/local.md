# Local SQLite execution

Use this executor for an embedded application, schema replay and the local half of a differential test. [Cloudflare](cloudflare.md) runs the same query model against two distinct services. A successful local execution does not establish Worker access to a function, virtual table or statement.

## Contract and ownership

The `Kx.Sqlite.Local` package targets `net11.0` and references [Microsoft.Data.Sqlite 11.0.1](https://www.nuget.org/packages/Microsoft.Data.Sqlite/11.0.1). The portable assembly has no dependency on ADO.NET, the SQLite native binary or the provider. The following are declarations in the local package.

```csharp
public static DslContext Local(SqliteConnection connection);
public static DslContext Local(SqliteConnection connection, SqliteTransaction transaction);
```

Call `SqliteContexts.Local(connection)` on an open connection. The factory borrows the connection. Reject null and closed inputs, a transaction for another connection, an ended transaction and an externally active transaction without its matching handle. The overload with an existing transaction enlists every command and uses savepoints for child scopes. The caller alone completes or disposes the borrowed transaction. An executor owns any command, parameter copy, reader and transaction it creates. It never closes the caller's connection. A context ends before the connection is closed, returned to a pool, reopened or handed to a different owner.

* Use one lease per connection. Reject overlapping commands, parallel enumeration or use of the root while a child scope owns the lease. Independent connections permit concurrency. Application code must not use a borrowed handle directly while leased. See [provider concurrency and retry behavior](https://learn.microsoft.com/en-us/dotnet/standard/data/sqlite/database-errors).
* Use a dedicated non-pooled in-memory connection for a single-session test. For locking, cross-connection visibility or durability use a fresh temporary file, two separate connections and an independent reopen. Never assume two `:memory:` connections share data. Verify that cleanup can remove the database and any journal, WAL and shared-memory files after all handles close.
* For parity fixtures configure `Foreign Keys=True;Pooling=False` before opening and verify `PRAGMA foreign_keys` returns 1. Record journal mode, timeout, busy policy, registered functions/collations and connection settings. The library must not change WAL, FK enforcement, synchronous mode, shared cache or isolation as a side effect of constructing a context.

## Capability snapshot

The baseline is SQLite 3.45.0, matching the [jOOQ SQLite dialect](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/SQLDialect.java#L583). Qualify the actual loaded native library. A managed package version alone cannot identify build options or available modules.

1. Read `sqlite_version()`, `sqlite_source_id()`, `PRAGMA compile_options` and accessible function, collation and module metadata locally. Compare numeric version tuples, including patch. Reject an older engine for this profile. Keep a limited-connection profile when introspection is restricted, requiring separate evidence for its floor. Never copy these introspection calls into a Worker bootstrap.
2. Run feature probes on a disposable database with the identical native library and connection configuration. Record successful execution and expected values for recursive CTE, window frames, RETURNING, UPSERT, STRICT, generated columns, JSON/JSONB, math, ordered aggregation, FTS5 and RTree. Qualify newer syntax such as later ALTER operations separately. A failure of one optional capability disables its affected nodes. It cannot remove the builder or bypass an available equivalent rewrite.
3. For limits use the actual native limits where exposed, a declared tested profile otherwise. [SQLite limits](https://www.sqlite.org/limits.html) depend on the build and can be lowered on a connection. A profile must name the implementation and coverage of expression depth, compound terms, columns, parameters, SQL bytes and host extensions. Test the limit and first rejected input for each. Invalidate caches after schema, function, collation or profile changes.
4. Local customization such as an application-provided scalar, aggregate or collation requires a named registration, declared arity, determinism, nullable codecs and AOT-safe closed delegates. Verify the registration on this connection. Never infer that an enabled local extension exists on D1 or Durable Objects.

## Dispatch a command

1. Freeze the [command plan](../contracts/architecture.md). Each physical occurrence maps to a unique `$p0`, `$p1`, … rendered by the visitor. Build a fresh `SqliteCommand` and set the active transaction and finite timeout. The default inherits `SqliteConnection.DefaultTimeout`. Bound values go through the [parameter API](https://learn.microsoft.com/en-us/dotnet/standard/data/sqlite/parameters). Omit the truncating `Size` property.
2. Bind `SqlValue` cells explicitly. Pass integer as signed `long`, finite real as `double`, text as `string`, blob as an owned byte array and NULL as `DBNull.Value`. Provide the declared `SqliteType` when known. Convert bool to 0 or 1. Apply the shared, invariant converter for decimal, time, GUID, enum and application types before binding. Do not let [provider defaults](https://learn.microsoft.com/en-us/dotnet/standard/data/sqlite/types) independently choose formats.
3. Prepare after binding, just before execution. A later statement may depend on an earlier schema change within the same validated plan. Never pre-prepare the whole batch against the old schema. Treat a trigger definition containing internal semicolons as one statement. Validate statement boundaries using the [SQL parser](../contracts/services.md).
4. For a result query use a reader. Capture field count and ordered labels even with zero rows. Read NULL, Int64, Double, String and Byte[] by **ordinal** without first coercing to the declared column type. Copy blobs before stepping again. Decode using the closed projection mapper. Two fields both labelled `id` occupy two distinct slots. Reject a missing field, unexpected NULL or narrowing overflow with its ordinal.
5. For DML with RETURNING, consume the statement to completion before observing affected rows or ending a transaction. Preserve the first cardinality or mapping failure while finalizing. For other writes execute once. Use the [direct count protocol](transactions.md) on the same lease. Keep result rows, changes, generated key and diagnostics separate. Never use a subsequent unscoped connection to recover a key.
6. Dispose reader then command on success, exception, cancellation or early exit. A live cursor holds the lease until exhaustive iteration or disposal. A second terminal on that lease fails immediately. Materialized results own their cells and require no live database handle. Do not return a cursor from a transaction callback.

`ExecuteAsync` and `FetchAsync` preserve the shared task shape. Microsoft documents [synchronous I/O even for async SQLite APIs](https://learn.microsoft.com/en-us/dotnet/standard/data/sqlite/async). Perform the synchronous provider call directly. Do not dispatch every command to a thread pool. Check cancellation before dispatch, between read steps and before commit, then finish cleanup without cancellation. Never promise that cancelling a token interrupts a native step. A completed write keeps its actual outcome.

## Failure and qualification

Translate `SqliteException.SqliteErrorCode` and `SqliteExtendedErrorCode` at prepare, step, read, finalization and commit. Keep both numeric codes and the failing statement index. Classify constraint (19), busy (5), locked (6), read-only (8), interrupt (9), full (13), schema (17) and too-big (18) independently. Respect the provider's busy/locked timeout. Do not layer a second retry loop over it. Test read-only files, two writers, a deferred FK commit failure, result conversion failure, early disposal, and recovery on a subsequent command. Follow the [transaction outcome rules](transactions.md) if a rollback also fails.

A disposable macOS arm64 `dotnet run -c Release` using SDK 11.0.101, Microsoft.Data.Sqlite 11.0.1, SQLitePCLRaw 3.0.5 and SQLite 3.53.4 produced the following results. This checks the provider, before Kx implementation. Repeat on native AOT and every qualified RID with the resolved package lock.

| Reproduction step on one open in-memory connection | Observed |
| --- | --- |
| Select `typeof($pN), $pN` for `long.MaxValue`, `1.0d`, bytes 00 7F FF, Unicode text with a quote and `DBNull.Value` | integer/Int64 9223372036854775807, real/Double 1, blob/Byte[], text/String and null/DBNull |
| Enable FK checks. Create `p(id INTEGER PRIMARY KEY)` and `c(pid INTEGER REFERENCES p(id) DEFERRABLE INITIALLY DEFERRED)`. Begin immediate, insert 1, save s1, insert 2 then 1 again | Primary 19, extended 1555 |
| Roll back to s1, release s1, insert 3, commit | Two parents remained |
| Begin deferred, insert parent 4 and child 9999, attempt commit, roll back after the exception | Primary 19, extended 787. Two parents remained |
| Execute BEGIN IMMEDIATE, save sA, insert 8, save sB, insert 7, roll back to sA, release sA and commit using SQL controls | Two parents remained |
| Start with SAVEPOINT sA, insert 8, save **sA again**, insert 7, roll back to sA and release sA twice | Three parents remained. The most recent sA was the rollback target. |
