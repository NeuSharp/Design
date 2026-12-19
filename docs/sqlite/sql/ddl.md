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
| DEFAULT, CHECK, generated columns | Distinguish literal NULL from missing default. Keep expression defaults parenthesized where required. CHECK fails on zero and permits SQL NULL. [Generated columns](https://sqlite.org/gencol.html) retain VIRTUAL or STORED and their expressions. Reject nondeterministic functions, subqueries, cyclic dependencies, explicit writes and an ADD of a STORED column. |
| Foreign keys | Preserve named and unnamed keys, composite order, optional parent column lists, update/delete actions, deferred mode and collations. Verify parent uniqueness and [foreign key enforcement](https://sqlite.org/foreignkeys.html) on the actual connection. Test a missing parent, a null component, CASCADE, SET NULL, SET DEFAULT, RESTRICT and a deferred failure at commit. |

Do not bind schema literals into persisted definitions. Compile reviewed constants through the same lossless literal codecs as explicit Inline. Reject live data parameters in defaults, checks, index predicates, generated columns, trigger bodies and view definitions. A CTAS source is an executed SELECT and can use legal binds. Reject a raw storage clause unless it maps to a known option or the trusted fragment contract.

For `CreateTable(...).As(query)`, `WithData` and `WithNoData`, derive columns from the actual result projection. CTAS does not copy original keys, NOT NULL constraints or indexes. Explicit column definitions combined with data copying require separate create and insert statements in one supported atomic scope. For schema-only CTAS wrap the **entire** select and filter its output. The following pair yielded one zero-valued row in z1 and no rows in z2 on both control engines. Use the second shape.

```sql
CREATE TABLE z1 AS SELECT count(*) AS cnt FROM a WHERE 0;
CREATE TABLE z2 AS SELECT * FROM (SELECT count(*) AS cnt FROM a) WHERE 0;
```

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

## ALTER and migration lowering

Route [AlterTable](https://www.jooq.org/doc/3.21/manual/sql-building/ddl-statements/alter-statement/alter-table-statement/) through a capability check for the **specific** operation. Rename table, rename column, add legal columns and drop unreferenced columns directly using [SQLite ALTER TABLE](https://sqlite.org/lang_altertable.html). Validate existing rows for new constraints. Reject drops invalidating an index, CHECK, generated expression, foreign key, trigger or view unless an explicit migration also repairs those dependencies.

[SQLite's release history](https://sqlite.org/changes.html) records newer constraint alterations. Probe these exact statements on independent copies after filling a.n's existing NULL. Both failed with syntax errors on 3.45.0, succeeded on 3.55.0 with valid data and failed constraint checks on 3.55.0 with the original NULL. SET/DROP NOT NULL starts at 3.53.0. Use a scratch schema to probe add/drop named CHECK independently.

```sql
ALTER TABLE a ALTER n SET NOT NULL;
ALTER TABLE a ADD CONSTRAINT n_nonnull CHECK (n IS NOT NULL);
```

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

[D1 SQL support](https://developers.cloudflare.com/d1/sql-api/sql-statements/) and [Durable Object storage](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/) document FTS5, JSON and math. Probe actual options under both Worker hosts. An available desktop extension does not imply an equivalent Worker capability.

The following [FTS5](https://sqlite.org/fts5.html) control yielded `(2,'[alpha]'),(1,'[alpha] beta')` on both local engines. Test a missing term separately for zero rows.

```sql
CREATE VIRTUAL TABLE docs USING fts5(body);
INSERT INTO docs(rowid,body) VALUES (1,'alpha beta'),(2,'alpha'),(3,'gamma');
SELECT rowid,snippet(docs,0,'[',']','…',4)
FROM docs WHERE docs MATCH 'alpha' ORDER BY rank,rowid;
```
