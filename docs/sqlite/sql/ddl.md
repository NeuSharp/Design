# Schema operations, extensions and inspection

Use the [jOOQ DDL API](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/) for existing spellings. Add explicit SQLite builders for storage options, triggers, virtual tables, PRAGMAs and maintenance where jOOQ has no matching entry point. Keep the SQLite additions separately identifiable in the product API manifest. The [schema snapshot](../api/codegen.md) is both generator input and the target for round-trip checks. Apply the [transaction contract](../runtime/transactions.md) to each schema operation.

## Table definitions

```java
ctx.createTable("tmp").column("id", INTEGER.generatedAlwaysAsIdentity())
   .column("name", VARCHAR(32).notNull()).primaryKey("id").execute();
```

```csharp
await ctx.CreateTable("tmp").Column("id", SqlDataType.Integer.GeneratedAlwaysAsIdentity())
    .Column("name", SqlDataType.Varchar(32).NotNull()).PrimaryKey("id").ExecuteAsync();
```

The [reference protocol](queries.md) rendered one `INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL` followed by `name VARCHAR(32) NOT NULL`. Require exactly one primary-key definition for the identity column. The name “tmp” does not request a TEMP table. An ordinary VARCHAR length is not enforced by SQLite. A length limit requires an explicit CHECK.

The [CREATE TABLE family](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/create-statement/create-table-statement/) must accept fields, individual columns and ordered table elements. Follow the [SQLite grammar](https://sqlite.org/lang_createtable.html). Quote identifiers separately and preserve declaration order, collations, defaults, named column and table constraints, key ordering and ON CONFLICT clauses. Keep the following distinctions observable in the metadata.

| Definition | Rule and test |
| --- | --- |
| Ordinary primary keys | Preserve exact declared type and syntax. INTEGER PRIMARY KEY can alias rowid. INT PRIMARY KEY and inline INTEGER PRIMARY KEY DESC do not. Ordinary non-alias primary keys may contain NULL. A sole identity column cannot also form a second table-level key. |
| [AUTOINCREMENT](https://sqlite.org/autoinc.html) | Only legal on an INTEGER rowid alias. Plain integer primary keys need no AUTOINCREMENT for automatic assignment. Delete the current maximum then insert again in both variants and compare key reuse. Preserve high-water history through a rebuild. |
| [STRICT](https://sqlite.org/stricttables.html) and [WITHOUT ROWID](https://sqlite.org/withoutrowid.html) | Accept INT, INTEGER, REAL, TEXT, BLOB and ANY on STRICT tables. Test a lossless conversion and a rejected one. ANY preserves text such as `'000123'`. WITHOUT ROWID requires a primary key, rejects AUTOINCREMENT and has no synthetic rowid. Emit the two table options comma-separated when combined. |
| DEFAULT, CHECK, generated columns | Distinguish literal NULL from missing default. Keep expression defaults parenthesized where required. CHECK fails on zero and permits SQL NULL. [Generated columns](https://sqlite.org/gencol.html) retain VIRTUAL or STORED and their expressions. Reject nondeterministic generation, subqueries, cyclic dependencies, explicit writes and a STORED addition to a populated table. |
| Foreign keys | Preserve named and unnamed keys, composite order, optional parent column lists, update/delete actions, deferred mode and collations. Verify parent uniqueness and [foreign key enforcement](https://sqlite.org/foreignkeys.html) on the actual connection. Test a missing parent, a null component, CASCADE, SET NULL, SET DEFAULT, RESTRICT and a deferred failure at commit. |

Do not bind schema literals into persisted definitions. Compile reviewed constants through the same lossless literal codecs as explicit Inline. Reject live data parameters in defaults, checks, index predicates, generated columns, trigger bodies and view definitions. A CTAS source is an executed SELECT and can use legal binds. Reject a raw storage clause unless it maps to a known option or the trusted fragment contract.

### Declaration and constraint controls

* Pair `CreateTable` and `CreateTableIfNotExists` on string, Name and Table roots. Test `Column`, `Columns`, `TableElements`, `Constraint` and `Constraints` as single, collection and variadic inputs where declared. Emit columns before table constraints, preserving order within each group. Compare shorthand PrimaryKey, Unique and Check with both detached and named constraint builders. A Java `column("i", INTEGER).primaryKey("i")` rendered `i int, primary key(i)`. After DEFAULT VALUES, `(rowid,i)` was `(1,NULL)`, also true of inline INTEGER PRIMARY KEY DESC. Table-level `i INTEGER, PRIMARY KEY(i DESC)` gave `(1,1)`. Preserve these physical choices in the schema descriptor, including when both map to the same CLR type.
* Compare explicit NULL, implicit nullability and NOT NULL. Only apply a constraint conflict policy where it has the requested effect. A table CHECK cannot be made to ignore a failing row by appending ON CONFLICT IGNORE. Refuse per-constraint NotEnforced and unsupported enforcement changes. Do not disable validation for a whole connection to emulate one constraint. The [OSS table renderer](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/CreateTableImpl.java#L593) adds an IN check for EnumType literals. Round-trip an apostrophe, reject an unknown literal and test nullable enum storage. Keep an explicit computed expression separate from identity. The OSS `INTEGER.generatedAlwaysAs(i.plus(1))` probe logged a commercial limitation and created an ordinary column. Require a generated flag and a recomputed value independently.
* Exercise `Constraint("fk").ForeignKey(...).References(...)` with typed degrees 1–22, dynamic N, known parent key and omitted parent columns. Test both action enums and OnUpdate/OnDelete convenience methods. For parent `(s TEXT COLLATE NOCASE,k INT,UNIQUE(s,k))` and child `(x,y)` referencing `(s,k)`, parent `('A',1)` admits `('a','1')` and `(NULL,9)`. A child-only nullable component exempts that row. A partial or incorrectly collated parent unique index cannot establish this key. Verify RESTRICT immediately even on a deferred key, NO ACTION at the configured check point and SET DEFAULT with and without a matching default parent. SQLite uses MATCH SIMPLE semantics. Preserve declared MATCH text separately and never promise MATCH FULL enforcement.

For `CreateTable(...).As(query)`, `WithData` and `WithNoData`, derive columns from the actual result projection. CTAS does not copy original keys, NOT NULL constraints or indexes. Explicit column definitions combined with data copying require separate create and insert statements in one supported atomic scope. For schema-only CTAS wrap the **entire** select and filter its output. The following pair yielded one zero-valued row in z1 and no rows in z2 on both control engines. Use the second shape.

```sql
CREATE TABLE z1 AS SELECT count(*) AS cnt FROM a WHERE 0;
CREATE TABLE z2 AS SELECT * FROM (SELECT count(*) AS cnt FROM a) WHERE 0;
```

For [CTAS](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/create-statement/create-table-statement/create-table-as-select/) distinguish names alone from declared types. The OSS `createTable("tt").columns("num","txt").as(select(id,n).from(a)).withData()` produced a column list before AS, rejected by both engines. Rename by projection ordinal, for example `CREATE TABLE tt AS WITH s(num,txt) AS (SELECT id,n FROM a) SELECT * FROM s`. Expect names num and txt, declared types INT and TEXT, BINARY default collation and three rows. Add an outer WHERE 0 for WithNoData and check identical columns with zero rows. Verify aggregate, distinct, compound and limited sources. When a guarded create skips an existing table, any associated insert and index steps must also respect that decision.

## Indexes, views and triggers

- Support CreateIndex, CreateUniqueIndex, named and generated names, IF NOT EXISTS, ON fields/expressions, collations, ASC/DESC, Include, ExcludeNullKeys, Where and DropIndex. Validate the [index expression](https://sqlite.org/expridx.html) and [partial predicate](https://sqlite.org/partialindex.html) against the indexed table. Reject parameters, subqueries, nondeterministic functions and outer references. Keep the original expression tree for planner matching. An index on x+y need not serve y+x.
- In the [pinned index renderer](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/CreateIndexImpl.java#L319) additional included columns become trailing ordinary terms for a non-unique SQLite index. Keep its key order. With a UNIQUE index preserve the original uniqueness set. Report the unavailable covering hint and never append columns that would weaken uniqueness. ExcludeNullKeys synthesizes all key components IS NOT NULL when there is no explicit predicate. Test two nulls and two equal non-null keys.
- For [views](https://sqlite.org/lang_createview.html) preserve an optional explicit column list and ordered projection. Require stable unique exposed names when used by generation. A view is read-only unless a corresponding INSTEAD OF trigger handles the write. Do not simulate CREATE OR REPLACE by an unprotected DROP followed by CREATE. Validate dependent views and triggers in migration tests.
- A [trigger](https://sqlite.org/lang_createtrigger.html) definition holds timing, operation, UPDATE OF columns, relation, WHEN and an ordered statement body. Restrict OLD and NEW to valid operations. Validate UPDATE OF names against metadata because SQLite can ignore an unknown column. Parse the body as a grammar including CASE ... END, comments and literal semicolons. Preserve RAISE actions and trigger recursion settings. A SQLite trigger is row-level. Test ABORT undoing all changes from one statement, FAIL preserving earlier affected rows, and a post-trigger read against [RETURNING](mutations.md).
- Keep IF EXISTS and IF NOT EXISTS guards on the correct object. Existence alone proves no shape equivalence. A migration expecting an existing object must compare the declared shape. Dropping a table can invoke foreign-key actions. Resolve dependent schema objects before composing a destructive migration.

Use this direct control to compare shape, expression indexing and generated-column behavior.

```sql
CREATE TABLE doc(
  k INTEGER PRIMARY KEY AUTOINCREMENT,
  v TEXT NOT NULL,
  label TEXT GENERATED ALWAYS AS (lower(v)) STORED
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS a_lower ON a(lower(n)) WHERE n IS NOT NULL;
PRAGMA table_xinfo(doc);
PRAGMA index_xinfo(a_lower);
```

On SQLite 3.45.0 and 3.55.0 the reported hidden code for label was 3. Index terms had cids -2 and -1 and only the first was a key. Verify insertion of `'AA'` into a.n now fails, a second NULL succeeds and `doc.v='ABC'` yields label `'abc'`.

### Cases where the reference needs a separate control

* The [index API](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/create-statement/create-index-statement/) supports names, Index objects, order fields and collection forms. `ctx.createIndex().on(a,n).include(id).excludeNullKeys()` produced a_n_idx on (n,id) with n IS NOT NULL. Passing `n.desc()` instead raised IllegalArgumentException in the OSS rendering path. Extract the underlying expression for null checks and keep DESC on the index term. Require `CREATE INDEX main.i ON a(n DESC,id) WHERE n IS NOT NULL`. The Java qualified form `ON main.a` failed. Qualify the index name, validate table ownership for `DropIndexIfExists("i").On(a)` and emit no ON suffix. Never drop a constraint autoindex. For `CreateTable(...).Index(...)` or Indexes, extract standalone CREATE INDEX steps in the same supported atomic scope. SQLite rejected the emitted inline UNIQUE INDEX.
* Check `CreateView` and its guarded form with explicit columns, a field naming function, a ResultQuery and trusted SQL. Require a legal SELECT body of matching width. For [WithReadOnly](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/create-statement/create-view-statement/create-view-with-read-only/) and mutable SetWithReadOnly, `ctx.createView("v","p").as(select(p).from(b).withReadOnly())` appended a [zero-row UNION](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/SelectQueryImpl.java#L1639). This still removed duplicates. Both engines returned `[NULL,1,2]` ordered by p. Use native `CREATE VIEW v(p) AS SELECT p FROM b` to retain `[NULL,1,1,1,2]` and reject writes absent a suitable trigger. Treat INSTEAD OF triggers as a separate write capability. Refuse WITH CHECK OPTION without a proved equivalent.
* [DROP TRIGGER](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/drop-statement/drop-trigger-statement/) has a manual SQLite rendering but no factory in the pinned OSS inventory. Supply SQLite-specific CreateTrigger, DropTrigger and their existence guards. Fire the trigger, drop twice with IF EXISTS, repeat the write and verify the effect disappeared. Inside a trigger require unqualified DML targets, enforce schema rules, and reject direct WITH prefixes, DEFAULT VALUES, INDEXED BY, NOT INDEXED, UPDATE/DELETE ORDER BY or LIMIT, and RETURNING. Test embedded SELECT CTEs separately. Probe [expression RAISE messages](https://sqlite.org/lang_createtrigger.html#the_raise_function) from 3.47.0. A BEFORE INSERT raising `RAISE(ABORT,'bad ' || NEW.id)` failed to parse on 3.45.0 and raised 'bad 4' for id 4 on 3.55.0. Test literal messages on both and RAISE(IGNORE) preserving earlier effects.

## ALTER and migration lowering

Route [AlterTable](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/alter-statement/alter-table-statement/) through a capability check for the **specific** operation. Rename table, rename column, add legal columns and drop unreferenced columns directly using [SQLite ALTER TABLE](https://sqlite.org/lang_altertable.html). Validate existing rows for new constraints. Reject drops invalidating an index, CHECK, generated expression, foreign key, trigger or view unless an explicit migration also repairs those dependencies.

[SQLite's release history](https://sqlite.org/changes.html) records newer constraint alterations. Probe these exact statements on independent copies after filling a.n's existing NULL. Both failed with syntax errors on 3.45.0, succeeded on 3.55.0 with valid data and failed constraint checks on 3.55.0 with the original NULL. SET/DROP NOT NULL starts at 3.53.0. Use a scratch schema to probe add/drop named CHECK independently.

```sql
ALTER TABLE a ALTER n SET NOT NULL;
ALTER TABLE a ADD CONSTRAINT n_nonnull CHECK (n IS NOT NULL);
```

The [manual ADD CHECK entry](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/alter-statement/alter-table-statement/alter-table-add-check/) lists SQLite as unsupported. OSS rendered the ADD form above, `DropConstraint` and `Alter(n).SetNotNull()` / `DropNotNull()` despite their support annotations. Repeat the following tests per engine and record `sqlite_source_id()`. Intermediate controls used the [3.53.0](https://www.sqlite.org/2026/sqlite-amalgamation-3530000.zip) and [3.54.0](https://www.sqlite.org/2026/sqlite-amalgamation-3540000.zip) amalgamations. Enable foreign keys and reset this additional table before each operation.

```sql
CREATE TABLE z(
  id INT CONSTRAINT fk REFERENCES a(id),
  n TEXT CONSTRAINT n_txt NOT NULL CONSTRAINT ck2 CHECK(length(n)>0),
  CONSTRAINT uk UNIQUE(n),
  CONSTRAINT c CHECK(id>0),
  CONSTRAINT fk2 FOREIGN KEY(id) REFERENCES a(id)
);
```

| Operation on fresh data | Observations and acceptance |
| --- | --- |
| `ALTER TABLE z DROP CONSTRAINT` followed by n_txt, ck2 or c | Syntax error on 3.45.0, succeeded on 3.53.0, 3.54.0 and 3.55.0. Verify the removed rule by inserting a previously invalid row. Test ALTER COLUMN n DROP NOT NULL separately. A new SET NOT NULL can replace the old conflict policy. |
| Drop fk or fk2 by name | OSS `alterTable("z").dropForeignKey("fk")` emitted DROP CONSTRAINT. Syntax error on 3.45.0, refused on 3.53.0, succeeded on 3.54.0 and 3.55.0. Each success reduced foreign_key_list from two rows to one. Verify which constraint remains in sqlite_schema. On 3.55.0 a pending deferred violation blocked a named FK drop. Do not infer ADD FOREIGN KEY support from DROP. |
| Drop uk, drop a missing constraint, or use DROP CONSTRAINT IF EXISTS | Require a failure or guarded capability decision. On 3.55.0 dropping the **name** of `CONSTRAINT d DEFAULT 'memo'` succeeded but retained DEFAULT. Inspect both the stored definition and the effective default. |
| `ALTER TABLE a ADD COLUMN rowid TEXT` or rename n to oid | Succeeded on 3.45.0 and 3.53.0. [Newer rules](https://www.sqlite.org/releaselog/3_54_0.html) rejected these on 3.54.0 and 3.55.0. Exercise all three rowid aliases including mixed case. |
| `ALTER TABLE a RENAME COLUMN id TO k` with a dependent NATURAL JOIN view | Create src(id INTEGER) with just id 1 and a view defined by `SELECT a.n FROM a NATURAL JOIN src`. On 3.45.0 the rename changed the view from one row to three. On 3.55.0 it failed and preserved one row. Require dependency analysis before dispatch. Include self-joins with USING and both legacy_alter_table settings. |

For Add and AddColumn on populated a, reject a primary key, UNIQUE, a required field with no non-null default, a nonconstant default, STORED generation and a REFERENCES column with a non-null default when enforcement is on. Test a VIRTUAL column, nullable reference and a failed CHECK against existing rows. The empty-table STORED addition succeeded on 3.45.0 and 3.55.0 despite the portable ADD restriction. Require a verified empty-table capability or use the explicit migration path. For multi-column add/drop, positional FIRST/BEFORE/AFTER, ALTER IF EXISTS, column guards, type/default/identity changes, key alterations and renaming constraints or indexes, check the exact operation. SQLite rejected OSS `ADD (f int,g int)`. Use atomic single-column steps when equivalent. Require a guarded catalog check in the same write scope for non-native guards, otherwise refuse. Never swallow an arbitrary schema error as an existence check.

An unsupported direct ALTER can produce a **reviewable rebuild plan** only in an explicit migration. Never silently rebuild during a single ordinary Execute. Follow the [documented rebuild sequence](https://sqlite.org/lang_altertable.html#making_other_kinds_of_table_schema_changes).

1. Capture schema digest, original definitions, all dependent views, triggers, indexes, foreign keys, row identity and sequence high-water values. Reject unrecognized dependencies. Test recovery on a disposable copy and acquire a single migration owner.
2. For local SQLite use a dedicated lease. Read foreign_keys and change it before opening the transaction only when the reviewed rebuild needs it. Verify the actual state. Begin a write transaction and recheck the original schema and migration journal.
3. Create a fresh uniquely named replacement with the intended definition. Copy named writable columns with explicit conversions, preserving identity and any required rowids. Recompute generated fields. Check row counts, keys, content and conversion failures before dropping the old relation.
4. Drop affected views as planned, drop the old table, rename the replacement into place and reconstruct dependent indexes, triggers and views in dependency order. Preserve AUTOINCREMENT history. Check foreign_key_check, integrity, expected metadata and data. Update the journal only on success, then commit and restore the original connection settings on every path.
5. Inject failure at copy, rename and index recreation. Require the old schema, content and journal after rollback. Invalidate plans tied to the old schema at commit. Never edit sqlite_schema manually.

For [D1 migrations](https://developers.cloudflare.com/d1/reference/migrations/) qualify the exact ordered script under Wrangler. A [deferred foreign key](https://developers.cloudflare.com/d1/sql-api/foreign-keys/) still permits cascades. A drop of a referenced parent can remove children even during deferral. Require an alternative preserving dependents, a verified migration with recovery, or reject the operation before dispatch. Never assume a result-producing PRAGMA inside a batch will abort a commit on a non-empty result. Use an enforced database constraint or a transaction callback for checks that must roll back. For Durable Objects qualify the migration per object in one supported storage transaction and verify persistent schema version on reopening.

## SQLite modules and administrative statements

| Family | Exposure and acceptance |
| --- | --- |
| FTS5 | Model virtual tables, tokenizer options, MATCH, rank, bm25, highlight, snippet and fts5vocab. Bind search text. Distinguish literal search terms from an intentional FTS expression. Test unicode61 and trigram separately, prefix matching, missing tokens and external-content synchronization. Avoid changing shadow tables. |
| R*Tree | Probe [rtree and rtree_i32](https://sqlite.org/rtree.html) separately. For boxes spanning [0,1] and [2,3], the inclusive query [1,2] must hit both. Recheck exact geometry against source values when outward float rounding matters. Close an active scan before writes. An absent module is a capability result. |
| TEMP and attached databases | Keep temporary tables, indexes, triggers, views and ATTACH/DETACH on explicitly pinned local connections only. Test separate connection visibility and cleanup before a pooled lease returns. Use an isolated database and quoted schema segments. No cross-file atomicity guarantee. |
| PRAGMA | Use an operation allowlist, typed arguments and expected result columns. [SQLite may ignore unknown PRAGMAs](https://sqlite.org/pragma.html). Read settings back and verify effects. Cover table_list, table_xinfo, index_list, index_xinfo, foreign_key_list, foreign_key_check, quick_check, user_version, recursive_triggers and optimize individually. |
| Maintenance | Treat ANALYZE, REINDEX, VACUUM, optimize and EXPLAIN as different operations with separate capabilities. VACUUM requires a suitable local context outside a transaction. Verify EXPLAIN QUERY PLAN by access properties, without pinning unstable numeric plan IDs. Never schedule expensive maintenance during query rendering. |
| User extensions | A local connection may explicitly register functions, collations or modules. Track their lifetime and determinism. Dynamic loading requires separate explicit local opt-in. Reject Worker extension loading and unqualified custom functions. Verify capability and lifetime again when a lease is reused. |

### Connection and catalog controls

* Despite the missing SQLite annotation, `CreateTemporaryTableIfNotExists` rendered working TEMPORARY syntax. Both engines rejected literal LOCAL/GLOBAL TEMPORARY and ON COMMIT PRESERVE ROWS. Map local and preserve-rows intent to connection-scoped TEMP only when equivalent. Refuse global visibility and unproved commit actions. The OSS DropTemporaryTableIfExists rendered an unqualified DROP TABLE. Shadow main.a with temp.a, issue `DROP TABLE IF EXISTS temp.a` twice and verify main.a still has three rows. Create indexes on TEMP tables through the temp schema. Test an attached file with the same names and detach after closing readers. Resolve `main`, `temp` and attachment aliases explicitly.
* In [PRAGMA metadata](https://sqlite.org/pragma.html#pragma_table_list) read columns by name. For `CREATE TABLE aq(t TEXT, seq INTEGER, PRIMARY KEY(t,seq)) WITHOUT ROWID, STRICT` and `CREATE INDEX aqseq ON aq(seq)`, both wr and strict equal 1. The primary index has origin pk. Ordered index_xinfo for aqseq reports `(cid,name,key)=(1,seq,1),(0,t,0)`. Preserve the auxiliary key separately. Verify origin u for a UNIQUE constraint and c for a created index. Join foreign_key_list on id and seq, recovering names and deferral from the declaration. Prefer schema-qualified table-valued PRAGMAs with bound object names where available. Keep internal statistics and module shadow tables out of generated public tables.
* Probe database_list, foreign_keys, defer_foreign_keys, integrity_check and module_list alongside the allowlist above. Check foreign_key_check separately from integrity_check. Compare REINDEX by name, collation and the [EXPRESSIONS variant](https://sqlite.org/lang_reindex.html) in a scratch schema without an object named expressions. The latter failed on 3.45.0 and ran on 3.55.0. Test VACUUM INTO with a disposable destination and compare reopened content. EXPLAIN on a mutation must leave data unchanged. Test registration, unregistering and replacing a collation used by an index, including required reindexing before reuse.
* Keep an explicit unsupported decision for server database/schema, domain, type, sequence, stored function and procedure DDL, materialized view, COMMENT ON, grant/revoke, session SET, catalog switching and unsupported CASCADE/RESTRICT requests. ATTACH, type affinity, AUTOINCREMENT, local function registration, storage fragments and PRAGMA are separate facilities. Do not silently map unrelated operations to them.

[D1 SQL support](https://developers.cloudflare.com/d1/sql-api/sql-statements/) and [Durable Object storage](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) document FTS5, JSON and math. Probe actual options under both Worker hosts. An available desktop extension does not imply an equivalent Worker capability.

The following [FTS5](https://sqlite.org/fts5.html) control yielded `(2,'[alpha]'),(1,'[alpha] beta')` on both local engines. Test a missing term separately for zero rows.

```sql
CREATE VIRTUAL TABLE docs USING fts5(body);
INSERT INTO docs(rowid,body) VALUES (1,'alpha beta'),(2,'alpha'),(3,'gamma');
SELECT rowid,snippet(docs,0,'[',']','…',4)
FROM docs WHERE docs MATCH 'alpha' ORDER BY rank,rowid;
```

Create `voc USING fts5vocab(docs,'row')` and require ordered `(term,doc,cnt)` values `('alpha',2,2),('beta',1,1),('gamma',1,1)`. In table_xinfo, body has hidden=0 and docs and rank have hidden=1. For external content, populate the backing table before creating synchronization triggers, demonstrate the missing MATCH, rebuild the index, update and delete a document, then check old and new tokens and content consistency. For [contentless-delete](https://sqlite.org/fts5.html#contentless_delete_tables) use `fts5(a,b,content='',contentless_delete=1)`. A one-column UPDATE failed on both engines. Test an all-column update, DELETE and INSERT OR REPLACE separately from ordinary contentless mode. Setting secure-delete succeeded without useful effect on the older build and failed on 3.55.0. Reject that combination.

For each R*Tree variant create `bbox USING rtree(id,lo,hi,+label)` with the appropriate module name. Insert `(1,0,1,'a'),(2,2,3,'b')`. Require `SELECT label FROM bbox WHERE lo<=2 AND hi>=1 ORDER BY id` to return `['a','b']`, and [rtreecheck('bbox')](https://sqlite.org/rtree.html#integrity_check_using_the_rtreecheck_sql_function) to return 'ok' where available. Both local controls used SQLITE_ENABLE_RTREE. Test an invalid inverted interval and rollback. Treat limits, module arguments, auxiliary fields and available control commands as part of the module contract.
