# Data changes and returned rows

Keep [jOOQ INSERT](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/insert-statement/), [UPDATE](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/update-statement/) and [DELETE](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/delete-statement/) step order on both `Dsl` and `DslContext`. Each mutable query variant freezes into the same node as the fluent form. Bind the target occurrence once. Give source SELECTs, conflict predicates, excluded rows, assignments and RETURNING their own visibility rules. Each test starts from the [shared fixture](queries.md).

## Insert sources

| Chain | Compilation rule |
| --- | --- |
| InsertInto(table, fields…), Columns, Values, ValuesOfRows, ValuesOfRecords | Preserve column order. Check degree, target membership, writeability, per-slot conversion and null/default semantics for each row before dispatch. Use one multi-row VALUES statement. Reject a missing source. |
| Set, SetNull, Set(record), maps and NewRecord | Distinguish an omitted column, a default, a supplied null and a value. Translate record state according to the configured dirty-tracking policy. Resolve map keys against one table. Reject ambiguous, unknown and generated targets, duplicate positional columns and overlapping row assignments. Preserve deterministic evaluation and bind order. |
| DefaultValues | Emit `INSERT INTO a DEFAULT VALUES`. On the fixture `RETURNING id,n` gives `(4,NULL)`. SQLite disallows UPSERT on this source and a per-cell `DEFAULT` token in VALUES. Omit a column defaulted across every row. For mixed defaults use a proven equivalent from trusted schema metadata or require an explicit atomic batch with compatible trigger, conflict and result semantics. |
| Select, With and WithRecursive | Validate source projection degree after star expansion. Attach the CTE to its consumer. A SELECT with no WHERE followed by ON CONFLICT needs an explicit `WHERE 1` to remove join ambiguity. For a compound, sorted or limited source wrap it as a derived table and add the predicate in the wrapper. |
| InsertQuery | Map AddValue, AddRecord, NewRecord, SetSelect, SetDefaultValues, conflict setters and SetReturning to the same validators as above. Read GetReturnedRecord and GetReturnedRecords only from the completed execution. A reused builder must not retain a stale result after a failure or no-op. |

Follow the [SQLite INSERT grammar](https://sqlite.org/lang_insert.html). The direct probe `INSERT INTO a(id) SELECT p FROM b ON CONFLICT(id) DO NOTHING` failed near DO. A real predicate `WHERE p IS NOT NULL` resolves parsing and leaves all three parent rows unchanged. The Java reference emits a tautology for a missing predicate. Including the orphan null in the source would generate a fresh INTEGER PRIMARY KEY.

### Overload and default controls

Use `u(id INTEGER PRIMARY KEY, mail TEXT CONSTRAINT uk UNIQUE, note TEXT DEFAULT 'memo')` as a second fixture. In Java declare the primary key, uk and the note default on the table descriptor as well. Run each case with those descriptors and with bare dynamic names. Keep evidence for both [DEFAULT VALUES](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/insert-statement/insert-default-values/) and [individual defaults](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/Default.java#L66).

* Compare fixed degrees 1–22 and dynamic N, including a 23-column case. Pair positional values, a row or record, their bulk forms, `Columns(...).Select(...)` and direct field-list entry. Without a field list resolve positional input by SQLite's implicit insert order, excluding generated and hidden columns. A positional record supplies its slots. `Set(record)` applies the record's write mask. Exercise repeated record collections, a trailing `NewRecord()` with no assignments, and empty input. Never invent a default row at a boundary.
* The OSS probe for `insertInto(u).set(u.id,1).set(u.note,"v").newRecord().set(u.id,2)` bound `[1,"v",2,null]`. That changes an omitted default to NULL. Require `(1,'v'),(2,'memo')` for the omission case and `(2,NULL)` for explicit `SetNull`. Compare `Default()` and `DefaultValue()` including the field, data type and type-token overloads in VALUES, SET, UPDATE and conflict assignments. Java substituted the known default or NULL for missing metadata. In Kx use omission where legal, otherwise require a known default, including a **known absence** meaning NULL. A bare field's missing descriptor proves neither. Evaluate expression defaults per affected row in SQLite. Keep volatile expressions out of client constant folding.
* Compare scalar value, field, scalar select, map and record assignments wherever the step exposes them. For mutable `InsertQuery`, test `OnConflictWhere` separately from `AddConditions`, plus `AddValueForUpdate`, `AddValuesForUpdate` and `SetRecordForUpdate`. For `UpdateQuery` and `DeleteQuery` replay `AddFrom` or `AddUsing`, operator-grouped `AddConditions`, `AddOrderBy`, numeric and field `AddLimit`, and `SetReturning`. Compare with fluent `WhereExists`, `WhereNotExists`, grouped And/Or/Not continuations and trusted SQL overloads. Test `Delete` and `DeleteFrom` aliases on the receivers that declare them. Keep context-only mutable factories separate from detached factories.
* Repeating a scalar setter replaces its value in the same slot. The probe `ctx.update(a).set(n,"x").set(n,"y").where(id.eq(1))` bound only `["y",1]`. The analogous INSERT bound `[4,"y"]` with id 4. Test String, Name and Field map keys plus a Row key paired with a Row or Select in an [update map](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/FieldMapForUpdate.java#L442). Omit optional NoField assignments before allocating slots. Reject an empty explicit SET before dispatch. Verify changing a mutable duplicate-key action to ignore clears old assignments and update conditions.
* Test [ExecuteInsert, ExecuteUpdate and ExecuteDelete](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/DefaultDSLContext.java#L6005) against the equivalent mutable queries. The record-only update and delete helpers use every primary-key field, taking original values for updatable primary keys and current values otherwise. Require a complete safe identity. Overloads taking an explicit condition use that condition and can affect multiple rows. Exercise a dirty key and a predicate matching two rows. Verify dirty masks and counts independently of [record lifecycle operations](../api/mapping.md).

## Conflict actions

```java
ctx.insertInto(a, id, n).values(1, "z").values(4, "d")
   .onConflict(id).doUpdate().set(n, excluded(n))
   .returningResult(id, n).fetch();
```

```csharp
await ctx.InsertInto(a, id, n).Values(1L, "z").Values(4L, "d")
    .OnConflict(id).DoUpdate().Set(n, Excluded(n))
    .ReturningResult(id, n).FetchAsync();
```

The independent control must return the bag `{(1,'z'),(4,'d')}` and leave ids 2 and 3 untouched. The portable bind sequence is `[1,'z',4,'d']`. Host rendering applies its declared transport conversions.

```sql
INSERT INTO a(id,n) VALUES(?,?),(?,?)
ON CONFLICT(id) DO UPDATE SET n=excluded.n
RETURNING id,n;
```

- Preserve both WHERE positions of [ON CONFLICT](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/insert-statement/insert-on-conflict/). The index predicate identifies a partial unique index and must match its definition. Require a trusted schema expression for a constant needed in the target predicate. The update predicate can compare existing and excluded values. If false, the conflicting row is unchanged and absent from RETURNING.
- Resolve `OnConflictOnConstraint` from a named unique key or its immutable schema descriptor into key expressions, collation and predicate. SQLite lacks the named constraint syntax. Unknown keys and ambiguous partial predicates fail before writing. The targetless action may only appear last in a chain of [SQLite UPSERT clauses](https://sqlite.org/lang_upsert.html). Process each proposed row independently and use its first matching action.
- Lower `OnConflictDoNothing` and `OnDuplicateKeyIgnore` to a targetless DO NOTHING. Lower `OnDuplicateKeyUpdate` to a targetless DO UPDATE SET. Keep the separate [SQLite conflict algorithms](https://sqlite.org/lang_conflict.html) ROLLBACK, ABORT, FAIL, IGNORE and REPLACE distinct. REPLACE can delete an existing row and fire cascading effects. IGNORE can suppress non-unique violations. Neither substitutes for UPSERT.
- `SetAllToExcluded` enumerates supplied writable columns. `SetNonKeyToExcluded` removes columns of any known unique key, `SetNonPrimaryKeyToExcluded` removes primary key columns, and `SetNonConflictingKeyToExcluded` removes the resolved conflict key columns. Resolve against the actual inserted column list, including the SET form. An empty update list requires an explicit alternative action.
- Create a unique index on `n`. Insert `(4,'z'),(5,'z')` with conflict target id. The independent control raises a uniqueness error and neither row persists. Also test a violation introduced by the DO UPDATE branch, duplicate proposed keys, null unique fields, a partial index and a foreign-key failure at commit.

### Distinguishing conflict cases

On u supply id, mail and note in that order and use `OnConflict(mail).DoUpdate()`. The four [excluded helpers in declaration order](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/InsertImpl.java#L1268) assigned `(id,mail,note)`, `(note)`, `(mail,note)` and `(id,note)` in the probe. With a targetless duplicate-key update the last helper saw an empty explicit key and assigned all three. Preserve this expansion. For a named key test Name, Constraint and UniqueKey separately. The probe emitted illegal `ON CONFLICT ON CONSTRAINT uk` for all three and failed to exclude mail with the last helper. Resolve the key before expanding that helper. Verify the actual SET list with an `UPDATE OF mail` trigger even when old and new mail compare equal.

```sql
CREATE UNIQUE INDEX ix ON a(n) WHERE id > 0;
INSERT INTO a(id,n) VALUES(?,?)
ON CONFLICT(n) WHERE id > 0 DO UPDATE SET n=excluded.n
WHERE a.id > ? RETURNING id;
```

Bind `[4,'aa',1]` and require zero rows and zero changes. Reset and bind `[4,'bb',1]` for id 2 and one direct change. The index predicate's zero stays literal. On a fresh copy with an unconditional unique index on n, run these independent controls.

1. Insert `(4,'aa'),(2,'b'),(5,'c') ON CONFLICT(n) DO NOTHING ON CONFLICT DO UPDATE SET n=excluded.n RETURNING id,n`. Expect only `(2,'b'),(5,'c')`. Multiple clauses are a SQLite extension to the public chain.
2. Insert `OR IGNORE` with `(4,'new'),(1,'bb') ON CONFLICT(id) DO UPDATE SET n=excluded.n`. Require a uniqueness error and the original fixture. [DO UPDATE always uses ABORT](https://sqlite.org/lang_upsert.html#limitations). No conflict target handles CHECK, NOT NULL or foreign-key errors. Reject UPSERT on virtual tables.
3. Repeat id 2 with n values `'f'` and `'g'` in a VALUES list updating n from excluded.n. Expect both versions in the returned bag, two changes and final n equal to `'g'`.

For a local algorithm control begin a transaction, insert `(9,'prior')`, then run `INSERT OR <algorithm> INTO a VALUES(4,'a'),(1,'z'),(5,'b')`. Inspect on that same connection before cleanup, even on error. ROLLBACK leaves only the fixture and ends the transaction. ABORT retains 9, FAIL retains 9 and 4. IGNORE and REPLACE retain 9, 4 and 5 with id 1 equal to 'aa' and 'z' respectively. The observed `changes()` sequence in this order was `0,0,1,2,3`. Verify the corresponding UPDATE algorithms and the REPLACE insert alias. REPLACE's implicit deletion fires delete triggers only with recursive triggers enabled. It contributes no extra direct change. Check foreign-key cascades independently. On Workers follow the [host-specific FAIL and ROLLBACK controls](../runtime/transactions.md). A direct FAIL persisted a partial write on the tested Durable Object and rolled back on D1. Reject known full-rollback paths on the tested Worker profile before dispatch.

## Update, delete and key selection

```java
ctx.update(a).set(n, "z").orderBy(id).limit(1).returningResult(id, n).fetch();
```

```csharp
await ctx.Update(a).Set(n, "z").OrderBy(id).Limit(1).ReturningResult(id, n).FetchAsync();
```

The probe changed only id 1 and returned `(1,'z')`. Its Java SQL used a rowid subquery. Generalize it with a verified key. Do not depend on the optional SQLite UPDATE/DELETE LIMIT build flag.

1. Resolve scalar and row assignments, including row subqueries. Render bare target columns on the SET left side. Evaluate right sides against the old row in one [UPDATE](https://sqlite.org/lang_update.html). Verify a two-column swap, a zero-row subquery and correlated reads. Test both target aliases and source aliases in self-joins.
2. Lower `Update(...).From(...)` to native UPDATE FROM. If several source rows match the same target SQLite chooses one arbitrarily. Never assert a specific winner without a unique source. Derive `s(p,v)` via `SELECT p,max(x) FROM b GROUP BY p`, join by `s.p=a.id` and assign `CAST(s.v AS TEXT)`. Require the returned bag `{(1,'2'),(2,NULL)}`. Preserve id 3. For an update join move the inner source and join predicate together only when target membership and source multiplicity agree.
3. For [DELETE](https://sqlite.org/lang_delete.html) USING express the source as a correlated EXISTS. Place predicates referencing source symbols in the correlated scope. The direct control `DELETE FROM a WHERE EXISTS (SELECT 1 FROM b WHERE p=a.id) RETURNING id` removes 1 and 2 once each. An absent join condition still requires a non-empty source. Preserve outer-join null extension when constructing a source relation.
4. For ORDER BY and LIMIT select the affected target keys inside the same statement, then update or delete only those keys. For USING or FROM with duplicate matches select distinct target identities **before** limiting. Preserve source values needed for assignments, via a keyed source with one selected row per target. Use materialization where needed to avoid reading already changed values. Order controls membership only. Require a non-null unique tuple or an accessible rowid on a rowid table. Verify `rowid`, `oid` and `_rowid_` have not been shadowed. A nullable composite primary key on an ordinary rowid table is insufficient. Fail an unprovable rewrite.
5. Use tuple membership for composite keys. On `CREATE TABLE t(u TEXT,v INTEGER,n TEXT,PRIMARY KEY(u,v)) WITHOUT ROWID` with `('k',1,'a'),('k',2,'b')`, deleting the first row by descending n must return `('k',2)` and leave `('k',1,'a')`. Exercise the same pattern for a key-changing UPDATE, limit zero and a predicate matching nothing.
6. Preserve explicit full-table UPDATE and DELETE. Apply configured missing-WHERE guards after dynamic omission and before dispatch. A caller's explicit true predicate remains observable. `Truncate` and `TruncateTable` lower to a full DELETE as observed. Preserve triggers, checks, foreign keys and AUTOINCREMENT history. Reject unsupported restart-identity or cascade modifiers.

### Assignment and membership counterexamples

* In [UpdateSetFirstStep](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/UpdateSetFirstStep.java#L82) the row assignment returns `UpdateFromStep`. Require a compile failure for chaining another Set after it. Scalar assignments can repeat. OSS split the two-slot row SELECT into two scalar queries, repeating its binds. Use SQLite's native `SET (p,x)=(SELECT ...)` and verify a counted source executes once per intended evaluation. `UPDATE b SET (p,x)=(x,p) WHERE p=1 RETURNING p,x` returns two copies of `(2,1)` and one `(1,1)`. In a fresh fixture assigning `(SELECT 7,9 WHERE 0)` to the pair where p=2 returns one `(NULL,NULL)`.
* The [DELETE USING example](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/delete-statement/delete-using/) uses key membership. On the shared fixture `ctx.deleteFrom(a).using(b).where(id.eq(p)).orderBy(id).limit(2).returningResult(id)` selected rowid 1 twice inside the OSS subquery and deleted only 1. Require the bag `{1,2}` with the following target-based limit. Repeat with UPDATE FROM assigning a constant and with a CTE. Test ORDER BY without LIMIT separately. SQLite cannot promise mutation or result order. Refuse an ordering guarantee and never emit a dangling ORDER BY.

```sql
DELETE FROM a WHERE id IN (
  SELECT a.id FROM a WHERE EXISTS (SELECT 1 FROM b WHERE p=a.id)
  ORDER BY a.id LIMIT 2
) RETURNING id;
```

### TRUNCATE and MERGE

The [manual](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/truncate-statement/) shows one table. The [OSS implementation](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/TruncateImpl.java#L161) emitted a single DELETE even with `RestartIdentity().Cascade()`, but unsupported TRUNCATE for two tables. Exercise string, Name, Table, varargs and collection overloads. Preserve ContinueIdentity. A multi-table request requires an explicit atomic plan with validated dependencies, triggers and order or a refusal. Test deleting the only AUTOINCREMENT row with id 7, observing the DELETE trigger and receiving id 8 on the next default insert.

General [MERGE](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/merge-statement/) is outside SQLite grammar. Both `MergeInto(t).Using(s).On(...)` and deprecated `MergeInto(t,fields).Key(...).Values(...)` rendered MERGE in OSS. Keep these distinct from record Merge and BatchMerge. Classify UsingDual, SELECT sources, matched UPDATE or DELETE, not-matched INSERT, BY SOURCE, BY TARGET, conditional branches and DeleteWhere separately. Preserve source and target visibility in each branch.

For a restricted rewrite prove an exact unique non-null match key, one source per key, compatible comparisons, legal insert candidates on both paths and matching action, omission, version and side-effect semantics. A BEFORE INSERT trigger can fire on a conflicting proposal, invalidating equivalence to a matched-only UPDATE. Reject unproved branches before writing. On unmodified a with source `(1,'x'),(4,'y')`, match by id, update n and insert missing rows. The following positive control returns `{(1,'x'),(4,'y')}`. Repeat with duplicate source keys and a BY SOURCE delete as negative cases for this rewrite.

```sql
WITH c(i,v) AS (VALUES (1,'x'),(4,'y'))
INSERT INTO a(id,n) SELECT i,v FROM c WHERE 1
ON CONFLICT(id) DO UPDATE SET n=excluded.n RETURNING id,n;
```

## RETURNING and atomicity

Use native [SQLite RETURNING](https://sqlite.org/lang_returning.html) for INSERT, UPDATE and DELETE. `Returning()` or `Returning(fields)` yields a table record with known loaded slots. `ReturningResult(...)` yields an ordered projection with the same degree and mapping rules as SELECT. Project only target-visible expressions and unqualify target references in the RETURNING scope. Preserve real inner subquery qualification. The probes rejected both a target alias `RETURNING u.id` and an UPDATE FROM source `RETURNING s.v`. Reject top-level aggregates, windows, forbidden virtual-table variants, DML inside a returning CTE body and other unsupported placements.

The [jOOQ RETURNING documentation](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/insert-statement/insert-returning/) and [pinned implementation](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/AbstractDMLQuery.java#L1047) need separate tests. Default OSS rendering omitted INSERT RETURNING in the example and retained UPDATE and DELETE RETURNING. Compare the native profile using `FetchTriggerValuesAfterReturning.NEVER`. The legacy INSERT path re-reads by last insert rowid, which can point to a different row after an upsert. Require the correct affected rows even when the default Java result diverges.

```sql
CREATE TRIGGER a_up AFTER UPDATE OF n ON a WHEN NEW.n='z'
BEGIN UPDATE a SET n=upper(NEW.n) WHERE id=NEW.id; END;
INSERT INTO a(id,n) VALUES(2,'z')
ON CONFLICT(id) DO UPDATE SET n=excluded.n RETURNING id,n;
SELECT id,n FROM a WHERE id=2;
```

On both control engines RETURNING produced `(2,'z')` and the subsequent read produced `(2,'Z')`. Trigger side effects do not add returned rows. A requested post-trigger refresh requires an explicit key and a host scope guaranteeing the read, with no implicit follow-up on an unrelated connection. Never correlate returned rows to input order by position. Drain and dispose the statement before declaring success. Distinguish affected-row count, rows returned, provider metadata, mapping failure and transaction outcome.

* Exercise star, qualified star, exclusions, Identity where declared, collections, typed degrees and computed results. SQLite rejected OSS `RETURNING a.*`. Expand it to visible target columns or bare `*` for a complete target. Keep duplicate labels by ordinal. The mutable [GetReturnedRecord](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/AbstractDMLQuery.java#L296) is null or the first row of GetReturnedRecords. It has no uniqueness assertion. Avoid deterministic expectations for subqueries reading the changing table. SQLite buffers the output internally, so disposing after one fetched row cannot enforce a mutation limit.
* On a view of a with an INSTEAD OF INSERT trigger inserting `(NEW.id,upper(NEW.n))`, inserting `(4,'x') RETURNING id,n` produced `(4,'x')`, zero direct changes and stored `(4,'X')`. On a fresh `fts5(body)` table, inserting just `'z'` returned rowid -1 while the stored rowid was 1. Never infer a generated key from that virtual-table result. Probe module-specific INSERT separately from unsupported virtual UPDATE and DELETE RETURNING.
* [Data change delta tables](https://www.jooq.org/doc/3.21/manual/sql-building/table-expressions/data-change-delta-tables/) have nine entry points. OldTable takes Update, Delete or Merge. NewTable and FinalTable each take Insert, Update or Merge. OSS emitted illegal table expressions for representative OLD, NEW and FINAL queries. A single direct projection of OLD DELETE or NEW INSERT/UPDATE can lower to top-level RETURNING if its scope and evaluation match. Using the trigger above, NEW is 'z', FINAL is 'Z', and OLD UPDATE would have been 'bb'. Require a verified preimage for OLD UPDATE and a stable post-trigger read for FINAL. Reject unsupported captures, repeated references, joins, DML CTE bodies and unproved MERGE variants before mutation. A successful direct RETURNING test alone cannot qualify general table composition.

Preflight **every** statement and parameter in a batch before the first dispatch. Preserve heterogeneous query order and homogeneous bind-set arity. Loader bulk size controls rows per statement, batch size controls statements per dispatch and commit size controls the transaction. Treat these as independent dimensions. Enforce a host's limits after expansion. An oversized atomic operation cannot silently become two commits. Test cancellation before dispatch, duplicate-key failure in the middle, callback exceptions, per-row loader failures and uncertain outcomes after dispatch under the [transaction contract](../runtime/transactions.md).

## Returning after INSERT SELECT and limited joined deletes

Exercise the conflict-update arm of INSERT SELECT with an AFTER trigger separately from VALUES. In the 32 frozen OSS 3.21.10 INSERT SELECT controls the default terminal returned an empty collection while the trigger still changed the stored row. The VALUES control can instead read a stale last-insert identity. Keep both as negative comparisons. Require the direct SQLite RETURNING value before the trigger, with the correct changed row from a separate final read. The independent Java configuration with FetchTriggerValuesAfterReturning.NEVER provides the direct-value comparison.

In the related DELETE USING controls two matches for one target consume both limit positions when the join is limited first. Deduplicate target identities before applying the victim order and limit. Delete by that identity set. Compare the full returned bag and every survivor with a fresh read. A one-row result from two source matches cannot satisfy the two-victim fixture.
