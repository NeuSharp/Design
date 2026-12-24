# Transactions, ordered batches and write outcomes

A transaction may need a value from a previous statement to decide what to execute next. A fixed batch can be fully rendered before its first write. Preserve that distinction at API selection time. The shared syntax follows [jOOQ transaction management](https://www.jooq.org/doc/3.21/manual/sql-execution/transaction-management/) and [batch execution](https://www.jooq.org/doc/3.21/manual/sql-execution/batch-execution/).

| Operation | Local SQLite | D1 | SQLite-backed Durable Object |
| --- | --- | --- | --- |
| Single guarded DML, including RETURNING | One statement | One prepared statement | One SQL call |
| Atomic fixed batch | One transaction or nested savepoint | One database or session `batch` | One `transactionSync` |
| Sync result-dependent callback | One connection | Unavailable | `storage.transactionSync` |
| Async result-dependent callback | Same leased connection across awaits | Unavailable | Separate `storage.transaction` bridge |
| Nested callback | Provider savepoint | Unavailable | Sync inside sync, sync inside async and async inside async on a qualified bridge. Async inside sync is forbidden |
| Explicit BEGIN, COMMIT, ROLLBACK, SAVEPOINT, RELEASE | Same pinned connection, tracked controls | Rejected | Rejected |
| Read-your-writes between separate requests | Reopen after commit | Session bookmark | Route to the same object ID |

A host lacking the indicated primitive must raise `SqliteDslException` with `Code=CapabilityUnavailable` before any callback, write or transaction start. Keep render-only construction available. Never simulate isolation with independent calls, a process lock, a D1 session or a DO concurrency gate. A transaction belongs to one database or object. There is no distributed commit across the three executors.

## C# entry points

The public convenience signatures on `DslContext` are shown below. Keep the [surface inventory](../surface/README.md) overloads for explicit properties, configuration callbacks, collections, template strings, named and positional bind sets and scheduler-aware execution.

```csharp
void Transaction(Action<DslContext> body);
T TransactionResult<T>(Func<DslContext, T> body);
Task TransactionAsync(Func<DslContext, Task> body, CancellationToken cancellationToken = default);
Task<T> TransactionResultAsync<T>(Func<DslContext, Task<T>> body,
                                  CancellationToken cancellationToken = default);
IBatch Batch(params IQuery[] statements);
IBatchBindStep Batch(IQuery template);
```

* Derive the callback context from a new transaction configuration. `tx.Dsl()` returns this context so the explicit jOOQ idiom also works. Support typed configuration-delegate overloads with lower overload priority to keep untyped lambdas unambiguous. A context-free callback is only valid with a provider that routes all commands to its scope. Built-in executors require explicit routing. Capture of an unrelated context cannot enlist that context.
* SQ-CORE supplies the provider-independent transaction SPI on `IExecutor`. SQ-LOCAL, SQ-D1 and SQ-DO implement the applicable routes with hand-built `CommandPlan` fixtures. SQ-TX composes the public API, listener flow and integration cases over the same SPI. Keep the contract free of Cloudflare types. Provide it with properties, begin, commit and rollback plus provider-owned callback execution for hosts where those operations cannot be separated. Preserve transaction listener order. Validate properties before begin. Implement local immediate and deferred modes and nested policy explicitly. A provider cannot silently weaken a requested isolation or nesting guarantee. See the upstream [provider](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/TransactionProvider.java) and [default implementation](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/DefaultTransactionProvider.java#L195).
* Diagnose async lambdas, async-void methods, unobserved tasks, async terminals and awaitable results passed to sync callbacks with [KXSQL005](../api/csharp.md). Include compile-error overloads for direct Task-returning sync lambdas. For dynamic misuse reject a returned awaitable and invalidate leaked scopes. An async-void delegate erased to `Action` cannot be made safe by inspecting the result. Reject such constructions in the analyzer and document the synchronous delegate precondition.
* Map Java deferred publishers to cold asynchronous enumeration for qualified executors. Acquire on first iteration, retain one scope, commit only on normal exhaustion and roll back on error, cancellation or early disposal. Do not emit a success signal until completion. Reject an unavailable streaming or scheduling requirement explicitly. Never invoke a user callback again automatically.

Example with a branch inside an interactive transaction, using generated non-null integer fields. For a sync transaction use `TransactionResult` and `Execute()` in the same order.

```csharp
var moved = await ctx.TransactionResultAsync(async tx =>
{
    int n = await tx.Update(Account)
        .Set(Account.Balance, Account.Balance.Sub(amount))
        .Where(Account.Id.Eq(fromId).And(Account.Balance.Ge(amount)))
        .ExecuteAsync(ct);
    if (n == 0) return false;
    if (await tx.Update(Account)
        .Set(Account.Balance, Account.Balance.Add(amount))
        .Where(Account.Id.Eq(toId)).ExecuteAsync(ct) != 1)
        throw new InvalidOperationException("Missing recipient");
    return true;
}, ct);
```

Preconditions for this example are distinct IDs, primary-key uniqueness, a positive amount, and schema constraints preventing overflow or invalid balances. A zero-row UPDATE is successful SQL. Running both updates as an unconditional D1 batch could credit a recipient after a failed debit. On D1 model the whole change as one constrained operation, for example a validated transfer insert with a trigger using `RAISE(ABORT,...)` on unmet preconditions. Otherwise require an interactive executor. A single conditional transition can use `UPDATE ... WHERE ... RETURNING ...` directly. See [D1 transaction guidance](https://developers.cloudflare.com/d1/sql-api/sql-statements/).

## Scope state and recovery

1. Validate host, scope ownership, mode and cancellation. Acquire a lease and unique child token. Reject concurrent operations, a closed parent or a second begin on an active manual scope. The child sees inherited settings and the parent's uncommitted writes. Use the derived context for all SQL.
2. Enter the provider transaction. The body runs once. A synchronous body cannot yield. An asynchronous body is awaited before the transaction ends. A callback may compose result-dependent commands, each fully validated before dispatch. No outstanding cursor, operation or unawaited work may outlive the body.
3. On success finish all reads, check cancellation and commit or release. Return the result only after this succeeds. Success of a nested scope merges into its parent. A later outer rollback must still undo those writes. A successful DO scope completes inside the object's storage turn and remains subject to its output gate.
4. On an escaping exception, cancellation, stale write, mapping error, leaked resource or unsuccessful commit, attempt rollback while the scope is active. Preserve the original error plus rollback and disposal failures. Do not issue a second rollback if the provider already aborted. On uncertain state invalidate the context, report the uncertain outcome and require a fresh connection or invocation. Never automatically replay a write or a callback.
5. Invalidate the child token, detach transaction-local state, release owned handles and restore the parent in a finally path. A parent may catch a failed nested scope and continue **only after** verified rollback to the nested boundary. A closed-over child query must fail on later execution. A root command must fail while its child owns the lease.
6. Distinguish `NotDispatched`, `RolledBack`, `PendingParent`, `Committed` and `Unknown` in write diagnostics. A received provider success followed by a client mapping error keeps the provider outcome. A transport failure after dispatch may leave the outcome unknown. Never report a rollback from a cancelled token alone. Preserve prior record snapshots for a confirmed rollback, merge staged changes on parent commit and require a refresh after an unknown outcome. For an externally owned transaction a released savepoint is still `PendingParent`. If the library cannot observe the owner's final decision, require reconciliation before publishing persistent record state.

### Statement errors inside and outside a transaction

Distinguish a statement's SQL status from its effects and the fate of the containing transaction. [SQLite conflict handling](https://www.sqlite.org/lang_conflict.html) allows three different outcomes for a uniqueness violation.

| Algorithm | Recovery and proof |
| --- | --- |
| ABORT | SQLite undoes this statement and leaves an explicit transaction active. Verify the earlier successful write is still visible inside that transaction. An exception escaping a callback must still roll back its scope. |
| FAIL | Earlier changes **within the same statement** can survive. Track possible partial effects on the error and retain the containing scope's outcome. For an autocommitted statement without proof of which changes survived, report `Unknown` and require reconciliation. Only report full rollback after an enclosing rollback or equivalent host confirmation. |
| ROLLBACK | A full rollback can end the transaction and all savepoints. Invalidate every affected scope even if the application catches the error. Check the [local provider state](local.md) before attempting cleanup. Never continue in autocommit mode as if the parent were alive. |

For a reproducible control seed `t(id INTEGER PRIMARY KEY,n INTEGER UNIQUE)` with `(1,2),(2,3)`. Run `INSERT OR FAIL INTO t VALUES(4,5),(5,2)`, catch the failure and read from a fresh request. In pinned local Wrangler, a direct DO SQL call retained `(4,5)`. D1 and a D1 session retained only the seed. Local SQLite also preserved the first new tuple on a standalone FAIL. In a fixed batch add `INSERT INTO t VALUES(3,4)` first and let the FAIL escape. Require **only** the seed on every host. A request that catches an error and returns successfully is a different case from a throwing transaction closure.

Repeat the standalone and batch controls with `OR ROLLBACK` in disposable host fixtures. Local Wrangler returned an internal error instead of a usable constraint failure on D1, a D1 session and a DO, with only the seed visible in a later request. A DO async callback with an intervening storage read also failed. Keep rendering available. On this Worker profile reject known full-rollback paths as `CapabilityUnavailable` before execution until the specific combination has a qualified implementation. Include conflict policies from known schema and trigger definitions in that check. If an unanticipated host failure occurs, invalidate the scope, retain uncertain status and verify state separately. Never substitute ABORT or infer the outcome of a live request from a prior probe.

### Local control path

* For an owned outer transaction use `BeginTransaction(IsolationLevel.Serializable, deferred: false)` by default. Allow deferred reads on explicit request. An upgrade to a write may fail with BUSY. Propagate the failure, including commit-time FK failure, and roll back if active. Respect [provider transactions](https://learn.microsoft.com/en-us/dotnet/standard/data/sqlite/transactions) and [SQLite transaction modes](https://www.sqlite.org/lang_transaction.html).
* For a nested or externally enlisted scope allocate a unique reserved name, call `Save(name)`, and `Release(name)` on success. On failure call `Rollback(name)` **then** `Release(name)`. [ROLLBACK TO leaves the target savepoint active](https://www.sqlite.org/lang_savepoint.html). A conflict policy causing full rollback invalidates every child. Test this independently of statement-level ABORT.
* Expose `StartTransaction()`, `Commit()`, `Rollback().ToSavepoint(name)`, `Rollback()`, `Savepoint(name)` and `ReleaseSavepoint(name)` as executable control queries. Map SQLite BEGIN modes and END, quoting names as identifiers. Use a separate manual-control path on a dedicated connection with no provider-owned transaction. Track the transaction plus a LIFO stack with SQLite's most-recent-name semantics. An initial SAVEPOINT starts a transaction and releasing the outermost one commits it. Validate missing names, rollback-to retaining the named entry, and release discarding descendants. Never mix raw SQL control, callbacks and provider transaction objects in the same scope. A failed manual commit can leave the transaction active. Require explicit rollback or another legal commit before releasing the connection.

### Cloudflare control path

D1 rejects executed transaction-control SQL and exposes atomic [prepared batches](https://developers.cloudflare.com/d1/worker-api/d1-database/). The same applies to `session.batch`. A failure to execute or commit the batch rolls back all its writes. Failure to validate or deserialize a *returned* result is too late to roll back. See [Worker transport and bridge](cloudflare.md).

On a DO, a thrown error must escape the callback **inside** [transactionSync or transaction](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/). Keep SQL synchronous, fully consume every cursor before awaiting, and allow only operations on the same object's storage inside asynchronous transactions. Do not perform network calls, enqueue external work or depend on static isolate state. A promise returned to `transactionSync` is an error. Async handlers use the distinct promise-aware API. The [pinned workerd implementation](https://github.com/cloudflare/workerd/blob/7eef6fae3a32acd7063619ef211bb18420e31c48/src/workerd/api/actor-state.c%2B%2B#L742-L787) uses internal savepoints. Qualify nesting with rollback cases per bridge and host, including [the asynchronous path](https://github.com/cloudflare/workerd/blob/7eef6fae3a32acd7063619ef211bb18420e31c48/src/workerd/api/actor-state.c%2B%2B#L660-L741). This conveys no permission to emit user SQL savepoints.

Only the SQL adapter translates the [binding evidence](cloudflare.md#failure-evidence). Use the following `CloudflareObservation` enum for a failed operation. Attribute evidence to the affected boundary. A completed child call cannot establish its parent's outcome.

| Observation | Required evidence | SQL write outcome |
| --- | --- | --- |
| `NotSubmitted` | Validation or ownership failure before sending work. Pre-dispatch cancellation carries the same evidence via the caller's token. | `NotDispatched` for this command |
| `Unconfirmed` | Submitted with no trustworthy reply, including a lost response | `Unknown` |
| `SuccessConfirmed` | Definitive provider success before client decoding, mapping or cleanup fails | `Committed` for a confirmed D1 write. Keep pending if enclosed by a still-open scope. |
| `RollbackConfirmed` | Explicit abort proof for the affected scope, such as a recognized batch execution failure under atomic rollback or the matching closure abort propagated after successful transaction unwind | `RolledBack` for this scope only |
| `ScopeCompleted` | Inner release or a DO completion still subject to the output gate | `PendingParent` until the outer boundary resolves |
| `FailureUnresolved` | A failure response without reliable evidence of effects, including opaque internal errors and uncertain unwind | `Unknown` |

Keep a DO mapping or cancellation fault inside the callback until the host aborts. The bridge must correlate the original callback failure with that abort. A generic rejection, a failed rollback, or losing the response during unwind leaves the outcome unknown. Re-throw the original user exception with its stack after a verified rollback. Preserve the first cause, remaining cleanup failures and uncertainty if rollback cannot be established. A later output-gate failure invalidates provisional success. Never assume a failure can undo a prior completed D1 call. Preserve the last confirmed caller bookmark on ambiguous failure and discard that session before reuse. No automatic retry or inference from a later test read.

### Deferred checks and late failure on Workers

Keep the [deferred foreign key window](https://developers.cloudflare.com/d1/sql-api/foreign-keys/) inside one D1 batch or an outer DO transaction. On a disposable database create parent p(k) and child c(k) with integer primary keys and a child reference to p(k). Set `PRAGMA defer_foreign_keys=ON`, insert the child and insert the corresponding parent **before** the scope ends. Require both rows on a new request. Do not try to repair a failed COMMIT from a later Worker call.

* Without the parent, pinned local D1 returned an internal error with a changing reference. A new read showed no new child. Preserve an opaque post-dispatch failure as `Unknown` without a positive rollback signal. Do not infer a specific constraint code or replay. A successful response containing nonempty check rows would already be too late to force D1 rollback.
* On a DO an unresolved reference can cause an output-gate failure seen by the caller even after a callback returns. In a migration that owns the outer boundary and requires a clean database, run `PRAGMA foreign_key_check` inside the callback before returning, consume all rows and throw there on any violation. Do not run a whole-database check after every statement or child savepoint. A parent may still repair deferred references. Verify the unguarded failure separately using a disposable object and independent post-state reads.
* For late read failure, seed ordered keys 1 through 3 in a ledger, write key 6, then read `CASE WHEN k=3 THEN abs(-9223372036854775808) ELSE n END` in key order inside the batch or callback. Pinned DO yielded a row before the overflow. Both binding controls lost key 6 when the error escaped. Settle reads before releasing the transaction. The observation does not make a managed exception after a confirmed D1 response transactional.

## Batch contract and direct counts

Follow [BatchSingle](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/BatchSingle.java#L110-L204). Support `ctx.Batch(q1,q2)`, `ctx.Batch(q).Bind(...).Bind(...)`, dictionaries keyed by logical parameter, collections, `Queries`, template overloads and `BatchStore/Insert/Update/Merge/Delete`. Freeze record state, original keys, settings and bind buffers. Preserve input order for observable effects, audit triggers and returned counts.

* Copy each positional row and check arity and type before I/O. Named rows start from the original defaults each time. Update **all** occurrences of a repeated logical name. Never inherit previous-row overrides. A missing required value fails. For upstream compatibility, unrecognized named keys leave the default untouched and produce a diagnostic. An empty statement list is a no-op. A single template with no added bind rows executes its original values once, even though `Size()` reports zero added sets.
* For a fixed batch, fully validate and budget the complete physical plan, execute atomically on one host and return one count per input. `Execute()` and `ExecuteAsync(ct)` return `int[]` and `Task<int[]>` with checked narrowing. `ExecuteLarge()` and its async equivalent retain `long[]`. `Size()` counts logical entries. Exclude internal helper statements. Reject result-bearing queries on a count-only path when their semantics cannot be represented. Use ordered result execution for mixed queries and RETURNING. Validate count, order, success and shape before exposing any results.
* Validate the entire batch structure before any I/O, including command count, static dependencies and bind rows. Resolve schema-dependent commands in execution order. A D1 prepared wrapper can precede creation of the table it references. In one D1 batch or DO transaction create table born, insert key 1 and select it. A separate group creating gone, inserting 10 and selecting an unknown column must leave only born. Reject known-invalid shapes before dispatch and keep a provider-resolved failure variant to prove actual rollback.
* Keep `Batched` and `BatchedResult` deferred execution distinct. Group compatible consecutive writes only, flush on SQL or bind-shape change, limit, read barrier, transaction boundary and successful completion. Discard queued writes on error and report earlier flush outcomes. A flush is a separate batch unless enclosed by a real transaction. Do not claim cross-flush atomicity on D1.
* Use [SQLite direct changes](https://www.sqlite.org/c3ref/changes.html) for UPDATE, INSERT and DELETE. DDL reports zero. Local and DO read `SELECT changes()` immediately after the completed DML on the same lease, before any other operation. On D1 when direct counts are needed, append `SELECT changes() AS kx_count` immediately after each corresponding DML in **one** prepared batch. Map every physical result to its logical entry and role. Require exactly one nonnegative, safe integer in each helper result. Discard helpers from user-visible results. Missing, reordered or malformed results fail decoding and cannot undo a committed batch. Never issue a separate D1 request for the count. An eligible single-table RETURNING operation can use the returned row count where proven equivalent. Do not infer direct counts from billing, total changes, last row ID or D1 `meta.changes`.
* Prove the distinction with an updatable view backed by an INSTEAD OF INSERT trigger. On both Wrangler hosts an insert into the view returned one projected row and inserted one base row, yet `changes()` returned **zero**. Also test a same-value matched update (one), an unmatched update (zero), a suppressed insert (zero), REPLACE's implicit deletion, cascades and DDL after nonzero DML. A count check performed after releasing the lease can observe an unrelated operation.
* In a local Wrangler probe an AFTER INSERT trigger copied one row into a second table. D1 returned `meta.changes=2` and `rows_written=2` for the insert. The adjacent `SELECT changes()` returned 1. Preserve this regression test for version checks and optimistic locking. For atomic D1 multi-record optimistic writes, detecting a zero count after a batch is insufficient. Require a server-side abort on mismatch or decline the atomic operation before dispatch.

## Acceptance

Exercise commit, uncaught application error, SQL failure on the second write, cancellation before dispatch and before commit, nested rollback caught by the parent, outer rollback after inner success, a lost response and a failing cleanup. Compare durable rows after reopening or a fresh request. Verify the transaction listener sequence, lease count, original exception, outcome and record state. Unsupported cases must invoke neither SQL nor the body. Test both batch forms with repeated parameters, a malformed final bind row, trigger side effects and a stale version. Measure dispatch count as well as rows. A sequential list of successful writes cannot prove atomicity.
