# Local decisions for conditional capabilities

The [qualification table](qualifications.tsv) is the execution contract for every P cell of [features.tsv](features.tsv). Its 64 rows cover 27 behaviors on 19 local, 22 D1 and 23 DO paths. Join on the exact pair `(feature,host)`. Inherit the packet, contract and mandatory check from the feature row. A case expands to every variant named in its fixture, positive, negative and assertion fields. Preserve a separate outcome for each variant. The host-specific decisions below apply to **local execution only**, including local Wrangler. They grant no cloud or product sign-off.

## Decision procedure

1. Before running the candidate, freeze the profile, input hashes, known positive, negative and fallback cases. Record the actual SQLite library and options where exposed, registrations, migrations, settings, bridge, compatibility date, lock hashes and binding mode. Read the [provider](../runtime/local.md), [Worker](../runtime/cloudflare.md), [transaction](../runtime/transactions.md) and [statement](architecture.md#rebinding-and-statement-lifetime) contracts with this table.
2. Start with an empty non-pooled database or fresh binding state. Set foreign keys on for local tests. Use the same library or runtime as the candidate in a **separate disposable control**. Never discover a capability by trying a destructive operation against application data. Run the exact positive control and its counterexample first. Querying the function list or parsing a statement alone cannot establish capability.
3. For the pinned builds, require the direct behavior below, including raw refusals. A changed result breaks that profile's baseline. For an explicitly different supported build, use an available native operation with the same contract, otherwise its specified equivalent. If neither route applies, require a typed refusal before dispatch. Missing tools, setup failures, transport faults and unexpected mismatches fail the test. They cannot disable the capability. A locally relaxed limit cannot raise a documented host ceiling.
4. Use the owning packet's actual C# calls. For each enabled alternative, run once with the normal profile and once with just the native capability masked. Prove the fallback changes the selected operation, keeps argument types, order, multiplicity, nulls and side effects, and remains inside the final budget. Mask all legal alternatives to cover refusal. A forced profile tests routing only. It cannot substitute for actual positive observations.
5. The `stage` column describes the principal counterexample. **preflight** requires no target SQL, callback or write. **execute** starts with provider invocation and includes preparing a later on-connection command, stepping, settlement and commit. Preserve the precise failing substage. **decode** injects a malformed result after execution. **verify** detects an invalid snapshot or journal before publication or application. Validate the [error and listener contract](services.md), dispatch count, surviving rows, outcome certainty and releases. Independent setup and post-state reads have separate counters.
6. Keep the raw reference run, C# test, candidate package replay and failure injection distinct. Index evidence by feature, host, variant and case ID. Reject missing or duplicate IDs, inapplicable positives counted as successes, unobserved branches, stale hashes, unexpected skips and cross-host substitutions. Product results must use the locked NUKE suites. This procedure has no remote step.

## Direct reference runs

On 2026-12-20 the controls used Python SQLite 3.55.0, a separate Microsoft.Data.Sqlite 11.0.1 NativeAOT executable loading SQLite 3.53.4 on macOS arm64, and two direct JavaScript bindings on Wrangler 4.176.0, Miniflare 5.20261216.0, workerd 1.20261216.1, compatibility date 2026-12-01. The executable reported dynamic code disabled. Two duplicate debug-map warnings appeared during native linking. Use the [local Worker configuration](../runtime/cloudflare.md#disposable-bridge-experiment) with independent temporary state, loopback only and both modes recorded as local.

There were 69 direct cases, ten state sequences and eleven expanded cases (four fractions, four nested JSON iterators and three lazy expressions). These overlap other controls. Both Worker paths ran twice on fresh stores. Normalized results agreed, allowing only the opaque D1 error reference to vary in the deferred-constraint sequence. NativeAOT output agreed across two runs. Direct Worker controls use D1 prepare/raw with headers and DO exec/raw cursors. They exercise no SharpFlare or Kx wrapper. Use storage-class probes for values that JavaScript represents identically. The table also prescribes additional **candidate** failures, lifecycle checks and rewrites that require the eventual product.

### Minimum engine and required alternate paths

Here and below “both desktop builds” refers to Python 3.55.0 and the bundled 3.53.4. “All four” adds both local bindings. A fifth run used the **same NativeAOT executable** in an isolated copy with the [3.45.0 amalgamation](https://www.sqlite.org/2024/sqlite-amalgamation-3450000.zip) as its native library. Compile sqlite3.c with FTS5, RTree and math enabled. Confirm the [source identifier](https://www.sqlite.org/releaselog/3_45_0.html), the archive SHA-256 `bde30d13ebdf84926ddd5e8b6df145be03a577a48fd075a087a5dd815bcdf740` and loaded version 3.45.0. The two floor runs agreed. This macOS check leaves the Linux package gate intact.

The floor accepts three-argument iif but rejects the two-, four- and five-argument controls. It lacks if, unistr, unistr_quote, json_pretty, jsonb_each and jsonb_tree. The date floor modifier **returned NULL**. SET and DROP NOT NULL, ADD CHECK and REINDEX EXPRESSIONS failed. Record separate capabilities for these forms. The index search still used tn despite different numeric plan fields. The ranked control and all ten transaction sequences retained the same expected desktop outcomes.

Four further controls succeeded across all five paths, bringing this local experiment to 94 case definitions. These are separate fallback witnesses, including a stand-alone sequence history check. They do not prove general rewrite equivalence.

1. For pairs `('2024-02-29','+12 months')` and `('2024-01-31','+1 month')` called x,m, compute `b=date(x,'start of month',m)`. Use `date(b,printf('+%d days',min(CAST(strftime('%d',x) AS INTEGER),CAST(strftime('%d',b,'+1 month','-1 day') AS INTEGER))-1))`. Expect 2025-02-28 and 2024-02-29. Guard invalid, out-of-range and NULL input before formatting an offset.
2. Run both json_each and json_tree over `[[],1,"abc",null]`, exclude the root with `key IS NOT NULL` and order by key. Use `CASE WHEN type IN ('object','array') THEN jsonb(value) ELSE value END`. Require SQLite types blob, integer, text and null in that order.
3. Repeat the table and copy steps of M with only id 99 inserted and then deleted. Before updating sqlite_sequence, use `INSERT INTO sqlite_sequence(name,seq) SELECT 'repl',seq FROM sqlite_sequence WHERE name='t' AND NOT EXISTS(SELECT 1 FROM sqlite_sequence WHERE name='repl')`. After the sequence update, dropping t and renaming repl, the next id was 100. Repeat within the atomic M path for product acceptance.

### Functions and date policy

* `length(x'410042')`, `instr(x'410042',x'00')`, `hex(substr(x'410042',2))`, `unicode('中')` gave 3, 2, '0042', 20013. `hex(unhex('4142'))` gave '4142'. `iif(1,7,9)`, `iif(1,7)`, `iif(0,7,1,8)` and `iif(0,1,0,2,3)` gave 7, 7, 8, 3. Both `iif(1,42,json('!'))` and the equivalent searched CASE gave 42. Both Worker bindings denied `if(1,7,9)`, `unistr('\0041')` and `unistr_quote('abc')` where both desktop controls returned 7, A and the quoted literal. Render a lazy conditional with CASE on a build lacking the requested [core function](https://sqlite.org/lang_corefunc.html). Do not pass an unauthorized spelling through the typed API.
* Both local engines supported pow and power. Only pow succeeded on the bindings. Require the other [math and time controls](../sql/expressions.md) independently. In particular `date('2024-02-29','+1 year','floor')` gave 2025-02-28. The [date modifier](https://sqlite.org/lang_datefunc.html) is usable only if the observed value matches. An unsupported modifier can yield NULL. For clamping, move the first day of the original month by the month count, compute the end of that target month and add the smaller day number minus one. `timediff('2024-02-29','2024-02-28')` gave `+0000-00-01 00:00:00.000`. The two fractional clock readings in the table returned 59.900 and 00.100 with `strftime('%f',...)`.
* Bare REGEXP failed on all four controls. The NativeAOT test registered a nullable two-string predicate with pattern first, input second, culture-invariant matching and a finite 500 ms timeout. On the same lease it also registered checked integer doubling and reverse ordinal comparison. The named cases in the table gave the stated values. Attach an isolated in-memory catalog as aux, read both names, drain readers, detach, then open a fresh non-pooled connection. Neither custom function, the collation nor the attached table was available there. Preserve explicit opt-in and lifetime boundaries for [local extensions](../sql/ddl.md#connection-and-catalog-controls).

### J · JSON, typed paths and correlated expansion

Use this query four times with `json_each`, `json_tree`, `jsonb_each` and `jsonb_tree`. The join predicate eliminates only the root for these flat arrays. The SQL key is zero-based. The JsonTable ordinality is key plus one for a matched array element.

```sql
WITH p(id,j) AS (VALUES(1,'[7,null]'),(2,'[]'))
SELECT p.id,e.key,e.type,e.atom FROM p
LEFT JOIN json_each(p.j) e ON e.key IS NOT NULL
ORDER BY p.id,e.key
```

All four gave `(1,0,'integer',7),(1,1,'null',NULL),(2,NULL,NULL,NULL)`. Replace the array by `'[[]]'` and project `type,typeof(value),json(value)` at key 0. Each text iterator returned `('array','text','[]')`, each binary iterator `('array','blob','[]')`. [Binary iterators](https://sqlite.org/json1.html#jeach) first appear in 3.51. On an older target keep the text iterator and convert container values explicitly only where binary fidelity is proven. Test arbitrary-depth trees separately using parent links. For APPLY change the first array to `[7,7]` and use the two join forms in the table.

For `{"k":null}`, json_type returned text 'null' for $.k and SQL NULL for $.v and a NULL document. Both desktop engines and both bindings accepted the JSONB round-trip, the append and merge-patch controls and rejected the text-looking blob under binary validation. `json_pretty('[1]')` worked only on desktop. The binary validator is `json_valid(x,8)`. Always distinguish a malformed opaque input from a text input explicitly passed through jsonb.

### Q · Ordered and discrete percentiles

The Python build returned 3.5, 3.5, 3.5 and 1 for the four direct calls in the table on group 1. The **bundled NativeAOT library and both bindings** lacked all four module functions. Use the following ranked control for bounded numeric inputs. Substitute a constant fraction 0.0, 0.3, 0.5 or 1.0 for each occurrence of the literal 0.3. In a product query bind the validated fraction. Divide a whole percentile by 100.0 once. Keep the group domain separate from the non-null observations.

```sql
WITH g(k) AS (VALUES(1),(2),(3),(4),(5),(6)),
src(k,x) AS (VALUES(1,1),(1,2),(1,5),(1,9),(1,NULL),(2,2),(2,9),(2,5),
                   (3,NULL),(5,3),(5,3),(5,8),(6,-5)),
r AS (SELECT k,x,row_number() OVER w - 1 AS i,
             count(*) OVER (PARTITION BY k) AS n,lead(x) OVER w AS y
      FROM src WHERE x IS NOT NULL
      WINDOW w AS (PARTITION BY k ORDER BY x)),
z AS (SELECT *,0.3*(n-1) AS pos FROM r)
SELECT g.k,
 max(CASE WHEN i=CAST(pos AS INTEGER)
          THEN CASE WHEN i=pos THEN 1.0*x
                    ELSE x+(pos-i)*(1.0*y-x) END END),
 max(CASE WHEN i=CAST(pos AS INTEGER) THEN 1.0*x END),
 min(CASE WHEN i+1 >= 0.3*n THEN x END)
FROM g LEFT JOIN z ON z.k=g.k GROUP BY g.k ORDER BY g.k
```

Read the three values as continuous, [SQLite discrete](https://sqlite.org/percentile.html) and first cumulative fraction at least p in ascending numeric order. For group 1 the triples were (1,1,1), (1.9,1,2), (3.5,2,2), (9,9,9). Group 2 at 0.3 gave (3.8,2,2), at 0.5 gave (5,5,5). Groups 3 and 4 always yielded three NULLs, group 5 at 0.5 gave (3,3,3), group 6 always gave (-5,-5,-5). Require identical null positions and absolute tolerance 1e-12 for this fixture. Use an independent sorted-array oracle. The final MIN relies on ascending order. With descending ordering select the first eligible rank under that order. Do not reuse this bounded arithmetic without guarding overflow, nonnumeric inputs, out-of-range fractions, group-varying fractions and unsupported window frames. The [expression contract](../sql/expressions.md) defines the distinct upstream families.

## Schema controls

### T · Catalog, direct ALTER and permissions

Use `t(id INTEGER PRIMARY KEY,n TEXT)`, index `tn ON t(n)` and row `(1,'hi')`. For ALTER remove the index and reset independently per operation. On both desktop builds and both bindings rename and drop of n worked. Both desktop builds accepted SET NOT NULL, DROP NOT NULL on a required column and ADD CONSTRAINT ok CHECK(length(n)>0). Both bindings denied the first and third via sqlite_fail and the second via sqlite_drop_constraint. Honor these denials in the portable profile. A future grammar change alone cannot prove authorization. Apply the [DDL version and dependency tests](../sql/ddl.md#alter-and-migration-lowering).

| Direct operation | Observed result and decision |
| --- | --- |
| table_list, table_xinfo(t), index_list(t), index_xinfo(tn) | All four controls exposed t with id,n and index tn with n as key and a rowid auxiliary entry. Filter unrelated metadata. |
| foreign_key_list(t), foreign_key_check, quick_check | No foreign key rows, no violations, then 'ok'. |
| recursive_triggers, foreign_keys, defer_foreign_keys | Initial values 0,1,0. Enabling recursion read back 1. Foreign keys OFF read back 0 on the desktop leases and 1 on both bindings. A separate read after enabling deferral yielded 1 on the desktop, 0 on D1 and 1 on the same DO turn. Use the atomic control below for the actual guarantee. |
| user_version, database_list, integrity_check, module_list, unknown_kx | Both bindings denied every entry. Desktop returned version 0, main, 'ok', registered modules and an empty result respectively. Refuse unknown directives even when the engine silently ignores them. |
| ANALYZE t, REINDEX tn, REINDEX EXPRESSIONS, PRAGMA optimize | All accepted these forms. On fresh copies the named ANALYZE produced stat '1 1' for tn and REINDEX preserved one row. An accepted optimize with zero rows makes no performance claim. |
| EXPLAIN QUERY PLAN for n='hi', EXPLAIN DELETE FROM t | Index search on tn before analysis and a program for DELETE. Check access properties rather than opcode numbers. Require independent count 1 after EXPLAIN. |
| VACUUM | Succeeded on both idle desktop connections. Both bindings rejected execution inside a transaction. |

### V · Virtual tables

Create q using `fts5(body,tokenize='trigram')`, insert 'alpha' at rowid 1 and select `snippet(q,0,'[',']','..',4)` where `q MATCH 'lph'`. Require 'a[lph]a' and no rows with 'xyz'. In a new fixture create q using `fts5(body)`, insert 'alpha beta', create qv using `fts5vocab(q,'row')` and order by term. The direct results were ('alpha',1,1) and ('beta',1,1). For `b USING rtree(id,lo,hi,+label)` the intersection in the table yielded a,b and `rtreecheck('b')` returned 'ok'. Inverted bounds failed with a constraint on all controls. Distinguish an absent module from a rejected argument or invalid data.

### M · Atomic rebuild with an existing sequence entry

Seed a fresh fixture. Execute each line as one complete SQL statement. A trigger body is part of the same statement. The small journal records the observed revision only. The product must additionally enforce the [migration history and script hashes](services.md#data-movement-and-metadata).

```sql
CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT,n TEXT);
INSERT INTO t VALUES(1,'a'),(99,'x');
DELETE FROM t WHERE id=99;
CREATE INDEX t_partial ON t(n) WHERE n IS NOT NULL;
CREATE VIEW v AS SELECT id,n FROM t;
CREATE TABLE audit(i INTEGER);
CREATE TRIGGER ins AFTER INSERT ON t BEGIN INSERT INTO audit VALUES(new.id); END;
CREATE TABLE journal(rev INTEGER PRIMARY KEY,ok INTEGER CHECK(ok=1));
INSERT INTO journal VALUES(1,1);
```

Execute these ten commands under BEGIN IMMEDIATE with rollback on error, one D1 batch or one DO transactionSync respectively. In a DO issue setup, operation and verification through separate requests. In D1 bind the complete ordered list in advance. A driver on a real SQLite connection prepares each operation only after the preceding schema change succeeds.

```sql
CREATE TABLE repl(id INTEGER PRIMARY KEY AUTOINCREMENT,n TEXT NOT NULL);
INSERT INTO repl(id,n) SELECT id,n FROM t;
UPDATE sqlite_sequence SET seq=max(seq,(SELECT seq FROM sqlite_sequence WHERE name='t')) WHERE name='repl';
DROP VIEW v;
DROP TABLE t;
ALTER TABLE repl RENAME TO t;
CREATE INDEX t_partial ON t(n) WHERE n IS NOT NULL;
CREATE VIEW v AS SELECT id,n FROM t;
CREATE TRIGGER ins AFTER INSERT ON t BEGIN INSERT INTO audit VALUES(new.id); END;
INSERT INTO journal VALUES(2,1);
```

Change only the specified line on each failure replay. These are controlled faults inside the reference execution. If candidate validation would already catch the injected text, test that earlier refusal separately and inject the corresponding provider failure through a test-only executor to exercise recovery.

| Line | Replacement | Expected failure |
| --- | --- | --- |
| 2 | `INSERT INTO repl VALUES(1,NULL)` | NOT NULL |
| 6 | `ALTER TABLE repl RENAME TO audit` | Name collision |
| 7 | `CREATE INDEX t_partial ON t(nope)` | Missing column |
| 10 | `INSERT INTO journal VALUES(2,0)` | CHECK |

Every direct success left revisions 1,2. Every failure retained only 1. Before another write, the table's sequence was 99, the selected schema names were ins,t_partial,v with no repl and v held (1,'a'). `INSERT INTO t(n) VALUES('next') RETURNING id` produced 100, audit held 100, foreign_key_check was empty and quick_check gave 'ok'. The candidate must also verify that n is required only on success, compare the original metadata after rollback and perform all supported [integrity checks](../sql/ddl.md#alter-and-migration-lowering). A demand for full integrity_check on either binding must fail preflight.

The sequence update assumes a retained row, positive source keys and both sequence records. Run an empty-after-delete variant with the old sequence present. If repl has no sequence row, insert the validated prior high-water value for repl exactly once before the update. Never infer the previous maximum from current rows. Refuse a migration if the original sequence cannot be read or the replacement history cannot be restored atomically. Independently test an inbound cascade and reject any plan that can lose its children. Never apply this control automatically to an unknown schema.

### Deferred constraints and ordered DDL

The remaining five state sequences use fresh `p(i INTEGER PRIMARY KEY)` and `c(i INTEGER REFERENCES p)`, with no rows. Use the same three atomic mechanisms as M. Verify all surviving rows **after** settlement from outside the scope. Reacquire the object stub following a reset.

| Operations in order | Observed result |
| --- | --- |
| Create t1(i INTEGER PRIMARY KEY), insert 1, drop t1 | Completed with no t1. |
| Create t1, insert 1, insert 1 again | Duplicate primary key. No t1 after rollback. |
| PRAGMA defer_foreign_keys=ON, insert child 1, insert parent 1 | One row in each table, no violations. |
| PRAGMA defer_foreign_keys=ON, insert child 1 only | Desktop failed at commit. D1 returned an internal error with a varying reference. The outer DO request reported a reset and rollback after a foreign key violation. Fresh reads found both tables empty. |
| PRAGMA foreign_keys=OFF, insert child 1 only | All four controls rejected the orphan. The assignment inside the transaction did not disable enforcement. |

A returned [PRAGMA](https://sqlite.org/pragma.html#pragma_defer_foreign_keys) result cannot force a rollback. On a DO check foreign_key_check **inside** the callback and throw there on any violation. Keep the outer-failure control as a separate test. On D1 choose an enforceable batch guard if rollback depends on a predicate. Without a usable confirmation, preserve Unknown and the first failure. Never mark a write successful based on the last statement alone or infer a general rollback guarantee from a fresh test read.

## Additional fixtures for candidate replay

* **C** uses `t(id INTEGER PRIMARY KEY,n INTEGER UNIQUE)` seeded with (1,2),(2,3). Use the [conflict matrix](../runtime/transactions.md#statement-errors-inside-and-outside-a-transaction) for ABORT, FAIL, ROLLBACK and IGNORE. For REPLACE delete the conflicting entry by proposing (4,2), check ids 2 and 4, one direct change and the deletion audit under separate recursive trigger settings. When the host cannot establish those settings, pin and verify the supported setting and refuse a requirement for the other one.
* **D** uses `a(id INTEGER PRIMARY KEY,n TEXT)` with (2,'bb') and the [AFTER trigger](../sql/mutations.md#returning-and-atomicity) that changes 'z' to 'Z'. In a scratch atomic scope select n for id 2, update it to 'z' with RETURNING n, then read n again. The three controls are bb, z, Z. For D1 all commands must be fixed before dispatch. Do not synthesize OLD or FINAL if row identity, conditional membership or trigger behavior invalidates that capture.
* **L** uses `t(id INTEGER PRIMARY KEY)` seeded with 1. Submit separate logical operations `SELECT id FROM t`, `INSERT INTO t VALUES(2)`, `SELECT id AS k FROM t WHERE 0`, `INSERT INTO t VALUES(2)`, `INSERT INTO t VALUES(9)`. The third result has one label k and no rows. The fourth operation fails before any sentinel effect. Use a mixed-result API for the list and a count-only batch for just the writes. Preserve a provider's unknown index if it cannot attribute a failure. In a second variant replace the last operation with an illegal raw transaction control. Complete preflight must suppress **all** dispatches.
* The remaining controls use the exact inputs in the table. Verify mapping and buffering per the [cursor contract](../api/mapping.md), handle lifetime per [statement retention](architecture.md#rebinding-and-statement-lifetime), and callback nesting per the [transaction protocol](../runtime/transactions.md). The explicit D1 retention path owns only an unbound handle for one request and scope. The DO path has no client statement handle to retain. Neither path depends on a server cache hit.
