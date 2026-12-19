# From SQLite migrations to typed C# symbols

The [jOOQ table generator](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-object-types/codegen-tables/) associates typed fields with a table occurrence and preserves the concrete type when aliased. Its [generated records](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-object-types/codegen-records/), [forced types](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-advanced/codegen-config-database/codegen-database-forced-types/) and [DAOs](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-object-types/codegen-daos/) are the reference for the corresponding C# outputs. Use the SQLite catalog to drive those outputs. The generator never connects to a database.

## Consumer workflow

These are product commands to implement. A consumer pins `Kx.Sqlite.Tool` in a [local tool manifest](https://learn.microsoft.com/en-us/dotnet/core/tools/global-tools#invoke-a-local-tool), references the matching `Kx.Sqlite` package and keeps a reviewed snapshot under source control.

```sh
dotnet tool restore
dotnet kx-sqlite snapshot --migrations migrations --out schema/shop.kxsqlite.json
dotnet kx-sqlite snapshot --migrations migrations --out schema/shop.kxsqlite.json --check
dotnet build -c Release
```

```xml
<ItemGroup>
  <AdditionalFiles Include="schema/shop.kxsqlite.json" />
  <AdditionalFiles Include="schema/shop.kxsqlite.options.json" />
</ItemGroup>
```

The second file is optional. For the [lookup example](csharp.md), a configuration of `{"namespace":"Demo.Generated"}` suffices. The filename stem `shop` is the logical database ID. A consumer with no input files can use the dynamic DSL. A consumer declaring options without the matching snapshot gets a diagnostic. CI runs the same `--check` before compiling. A build using a stale snapshot alone cannot detect an external database change.

## Extract once with Kx.Sqlite.Tool

1. Accept exactly one input, `--migrations DIRECTORY` or `--database FILE`. In migration mode enumerate top-level `*.sql` files in ordinal filename order, require a non-empty set and reject case-only duplicates. Apply each complete UTF-8 file to a fresh private SQLite database with foreign keys enabled on the same connection. Use SQLite's statement parser so quoted semicolons and trigger bodies survive. Reject incomplete transactions at file boundaries. Disable extension loading. Run only reviewed migrations in the disposable build environment. In database mode open an existing local file read-only, hold one consistent read transaction and inspect metadata only. Neither path deploys to Cloudflare.
2. Pin the tool and local SQLite provider alongside the consumer fixture. Read `sqlite_version()`, `PRAGMA main.user_version`, `main.sqlite_schema` and `PRAGMA main.table_list`. Check the supported minimum version and the expected metadata columns by name. Ignore temp and attached schemas in this export. Exclude internal `sqlite_*` objects and module shadow tables from user types. Keep the autoindexes of retained relations in their metadata. Preserve exact SQL Unicode spelling and the original DDL returned by the [schema table](https://sqlite.org/schematab.html). Do not store root pages, machine paths, credentials or data rows.
3. For each relation read `table_xinfo`, `foreign_key_list`, `index_list` and `index_xinfo`. Pass names through bound table-valued PRAGMA arguments or correctly quoted identifier segments. Read by column name and normalize the fields below. [SQLite's PRAGMA reference](https://sqlite.org/pragma.html#pragma_table_xinfo) distinguishes generated and hidden columns, index expressions, auxiliary columns, key position, origin and partial indexes. Verify the expected metadata exists. An unavailable virtual module or unreadable view fails extraction with the relation identity.
4. Read flags and expression text absent from PRAGMA output with a SQLite-aware tokenizer over the stored DDL. Track nested parentheses, comments, quoted strings, delimited identifiers and trigger boundaries. Preserve exact fragments for checks, generated expressions, collation, indexed expressions, partial predicates and deferrability. Retain the full DDL even when the parser categorizes a fragment as opaque. Fail when unresolved syntax affects a key, writable field, matching rule or mapped type. Never evaluate SQL defaults in the compiler.
5. Validate the graph and serialize in memory. Replace the destination atomically on success. Exit 0 on success, 1 on invalid input or extraction failure and 2 for a missing or different snapshot in `--check`. Check mode performs no write. Report the first differing schema element or source digest, with no bound data. A subsequent build must fail at every incompatible call site after dropping or retyping a referenced column.

### Snapshot v1

Write one object using the following keys in listed order. Use UTF-8 without BOM, compact JSON with one trailing LF, invariant decimal integers, lowercase JSON booleans, and JSON null for absent optional SQL properties. Use the default System.Text.Json encoder from the pinned tool. Reject duplicate properties, unknown versions, unknown keys, malformed Unicode and invalid references. Preserve SQL null separately from literal text such as `"NULL"`.

| Object | Ordered members and constraints |
| --- | --- |
| Root | `format` integer 1, `id` filename stem, `sqliteVersion` string, `userVersion` integer, `sources`, `relations`, `triggers`. The SHA-256 of these complete bytes is the snapshot identity. Do not embed a self-hash. |
| Source | `name`, `sha256` lowercase hex of exact migration bytes. Preserve replay order. Enforce LF for migrations in Git. Database mode uses an empty list. |
| Relation | `schema` equal to `main`, `name`, `kind` in `table/view/virtual`, `strict`, `withoutRowId`, `sql`, `columns`, `indexes`, `foreignKeys`, `checks` as ordered SQL fragments. Sort relations and triggers by exact ordinal name. |
| Column | `cid`, `name`, `declaredType`, `notNull`, `defaultSql`, `pk`, `hidden`, `collation`, `generatedSql`, `rowIdAlias`, `autoIncrement`. Sort by cid. Keep the reported NOT NULL bit and one-based PK order independently. |
| Index | `name`, `unique`, `origin` in `c/u/pk`, `partial`, `sql`, `whereSql`, `terms`. Sort by exact ordinal name. Internal index DDL can be null. |
| Index term | `seqno`, `cid`, `name`, `desc`, `collation`, `key`, `expressionSql`. Sort by seqno. Keep cid -1 for rowid and -2 for expression. Auxiliary terms have `key=false`. |
| Foreign key | `id`, `name`, `parent`, `onUpdate`, `onDelete`, `match`, `deferrable`, `initiallyDeferred`, `pairs`. Sort by numeric ID. Each pair has `seq`, `from`, `to` in sequence order. A missing referenced column list resolves by parent PK order. Support cycles by resolving after all relations exist. |
| Trigger | `name`, `relation`, `sql`. Include schema-declared triggers and the INSTEAD OF definitions on views. |

Compare the **logical schema** in Wrangler fixtures. Use the same user migrations, filter host bookkeeping explicitly, and compare exposed columns, keys, constraints and behavior. SQLite versions, PRAGMA availability and internal catalog rows may differ across hosts. Record any unobservable property and test its effect where possible. A digest match in a local rebuild cannot certify remote migration state.

## Type and write policy

Use [SQLite affinity rules](https://sqlite.org/datatype3.html#determination_of_column_affinity) in order. `INT` wins over `CHAR/CLOB/TEXT`, followed by `BLOB` or no declaration, then `REAL/FLOA/DOUB`, with NUMERIC as fallback. Record the declared type even for an affinity override. The [mapper](mapping.md) checks the cell value. SQLite can store other classes in many ordinary columns.

| Input | Default result |
| --- | --- |
| INTEGER, TEXT, REAL affinities and declared binary BLOB | `long`, `string`, `double`, `byte[]` respectively. Add `?` if nullable. No implicit narrowing to 32 bits for integer keys. |
| Undeclared type, NUMERIC, `ANY`, indeterminate view expression | Tagged `SqlValue` with a distinct SQL NULL tag. Resolve enum, decimal, date, time, JSON and domain representations by configured converter. Preserve the [STRICT ANY behavior](https://sqlite.org/stricttables.html#the_any_datatype). |
| Ordinary or STRICT rowid table | Detect the [INTEGER PRIMARY KEY rules](https://sqlite.org/lang_createtable.html#rowid) including the inline `PRIMARY KEY DESC` exception. The alias has a non-null read and can be omitted on insert. A missing value differs from assigning SQL NULL. `AUTOINCREMENT` is a separate property. Never generate a synthetic rowid field that conceals a real column. |
| Other primary keys | Enforce NOT NULL on STRICT and WITHOUT ROWID primary keys. Ordinary rowid tables can allow null in a primary key. Keep such components nullable. A null key cannot uniquely address a stored row. Reject an update or delete by such an instance before dispatch. |
| `hidden=0/1/2/3` | Ordinary, module-hidden, virtual generated and stored generated respectively. Include 2 and 3 in ordinary projections, omit 1 from stars. Expose hidden fields for explicit module calls. Generate no write setters for computed fields and reject generic DML assignment. See [generated columns](https://sqlite.org/gencol.html). |
| Views and virtual tables | Generate table and read record. Expose explicit DML where a corresponding trigger or module contract permits it. Require verified identity and write support before generating update helpers. Keep virtual module parameters and shadow tables separate. |

## Deterministic Roslyn output

Package `Kx.Sqlite.Generator` under `analyzers/dotnet/cs` in the core package. Target `netstandard2.0` for the analyzer. Keep compiler references private and ship required analyzer dependencies alongside it. Test the packed consumer with a clean package cache. Use Roslyn's [incremental pipeline](https://github.com/dotnet/roslyn/blob/main/docs/features/incremental-generators.md) and [value equality guidance](https://github.com/dotnet/roslyn/blob/main/docs/features/incremental-generators.cookbook.md).

1. Filter `AdditionalTextsProvider` by the two suffixes, forward cancellation, pair by ID and parse once per changed file. Default namespace is `Kx.Generated.<DatabaseId>` with the sanitized ID. Accept an explicit `namespace`, object `include` and `exclude` lists, `names`, `types`, `keys`, `versions`, and boolean `daos` and `dtos` options. Default to all objects, no overrides, DAOs and DTOs off. An enabled DAO requires a DTO and is emitted only for a relation with a verified write identity. Refer to SQL objects by arrays of exact name segments, never by splitting an identifier on dots. Exclusions win. Preserve references to filtered parents in metadata and omit only the unavailable navigation.
2. Each override uses `path` plus `name` for a CLR symbol, `clrType` and `converter` for a forced type, `columns` for an override key, or `column` and `kind` for a version. Version kinds are `counter` for a non-null INTEGER and `timestamp` for a non-null timestamp with a monotonic codec. Require unique paths per override family. Validate public converter types against `IConverter<TStorage,TDomain>`. Keys require a complete, non-partial unique constraint over ordinary columns. Require an explicit audited key declaration for views with no native constraint and test uniqueness before enabling helpers. Keep the actual SQLite constraints intact.
3. Construct structurally equatable value models per relation. Extract closed type identities and nullability from symbols, discard Roslyn symbols and syntax trees promptly. Use `ForAttributeWithMetadataName` for user-declared mapper targets. Avoid combining every row model with a whole compilation. Join only the relation and parent signatures needed for each output. The aggregate descriptor alone owns the complete snapshot digest.
4. Form PascalCase names from underscore, hyphen and whitespace-separated words. Preserve plurality unless an explicit naming override applies. Fold all-uppercase ASCII words before capitalization, preserve mixed-case interiors, prefix a leading digit with underscore and encode other invalid identifier scalars as `_uHEX_`. Preserve Unicode letters without culture-sensitive folding. Escape C# keywords. Check generated type, member, hint-name and inherited member collisions, then require explicit renames. Leave SQL names unchanged. Use `GetName()` for table metadata so a `Name` column is legal. Escape every emitted C# string and XML comment.
5. Emit stable `AddSource` hints keyed by the database, relation and output kind. Use fully qualified C# names, `#nullable enable`, LF and no timestamp or machine paths. Emit `Tables`, `Keys`, `Indexes`, schema descriptor, concrete table and record types, ordinal readers and optional DTOs, mappers, interfaces and DAOs. A `UserTable.As("u")` call returns a new `UserTable` with all `TableField<UserRecord,T>` descriptors rebound. Resolve cyclic key graphs after constructing table singletons. Never execute constructors of application converters in the compiler.
6. Generate composite key records in PK order and navigation methods in FK order, disambiguated per FK. DAO convenience methods cover find, exists, count, column predicates, fetch by key, insert, update, merge and delete with synchronous and asynchronous counterparts gated by the executor. Reuse the core DSL and [record state machine](mapping.md). No extra transaction, identity map or implicit load on property access.

## Failure and reproducibility tests

All following diagnostics are errors in the consumer build. Report the conflicting input path and source span, avoid raw values, and suppress output for the invalid model. A cancelled generation reports cancellation instead of a malformed-file diagnostic.

| ID | Condition |
| --- | --- |
| `KXSG001` | Invalid JSON, missing required property, duplicate property or unsupported format |
| `KXSG002` | Missing snapshot for options, duplicate database ID or mismatched filename |
| `KXSG003` | Invalid ordinal, relation, generated flag, index term or unresolved foreign key |
| `KXSG004` | Invalid namespace, symbol collision, inherited member conflict or conflicting hint |
| `KXSG005` | Ambiguous override, unmatched required path or incompatible option combination |
| `KXSG006` | Unknown converter, inaccessible constructor or inconsistent codec types |
| `KXSG007` | Unsafe identity, invalid version field or illegal generated write target |
| `KXSG008` | Missing or ambiguous DTO constructor, unbound member or incompatible nullable assignment |
| `KXSG009` | Incompatible generator, runtime contract or language baseline |

Run clean generation twice in different working directories and cultures, compare bytes, then rerun a tracked generator driver after editing one table, one converter and one unrelated source file. Check stable outputs for unaffected tables. Rename a selected column, require `--check` to fail, regenerate, and require the old query to fail compilation. Switch a column to nullable, verify the new annotation or value type and check warnings as errors. Cover quoted names, cyclic FKs, compound keys, FTS, partial indexes, hidden columns and a view with a trigger.

### SQLite metadata probe

The following in-memory fixture ran on local SQLite 3.54.0. It exercises metadata decisions independently of the proposed generator.

```sql
CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT NOT NULL,
    n INTEGER AS(length(name)) STORED,
    n2 INTEGER AS(length(trim(name))) VIRTUAL, attrs ANY) STRICT;
CREATE UNIQUE INDEX a_x ON t(lower(name) DESC, n COLLATE NOCASE)
    WHERE n IS NOT NULL;
CREATE TABLE x(id INTEGER PRIMARY KEY DESC);
CREATE TABLE y(id INTEGER, PRIMARY KEY(id DESC));
CREATE TABLE z(k TEXT PRIMARY KEY);
INSERT INTO t VALUES (NULL,' A ','000123');
INSERT INTO x VALUES (NULL);
INSERT INTO y VALUES (NULL);
INSERT INTO z VALUES (NULL),(NULL);
PRAGMA table_xinfo(t);
PRAGMA index_xinfo(a_x);
PRAGMA index_list(x);
PRAGMA index_list(y);
SELECT t.id,t.n,t.n2,typeof(t.attrs),x.id,y.id,
       (SELECT count(*) FROM z WHERE k IS NULL) FROM t,x,y;
```

Observed the tuple `(1,3,1,'text',NULL,1,2)`. The reported NOT NULL bit for `t.id` was zero. The generated flags were 3 and 2. The index had cids -2, 2 and -1 with only the first two as key terms. A primary-key index was present on x and absent on y. A generator using only `table_info`, the SQL type name or the PK flag would lose at least one of these distinctions.

### Java generation control

The runtime inventory excludes the metadata and generator JARs. A separate [programmatic generation](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-execution/codegen-programmatic/) probe used the same SQL fixture in a file. The [pinned SQLite metadata reader](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ-meta/src/main/java/org/jooq/meta/sqlite/SQLiteTableDefinition.java#L116) consults `pragma_table_xinfo`. Use these two additional dependencies with the pinned runtime, Xerial SQLite JDBC 3.55.0.0, reactive-streams 1.0.4, r2dbc-spi 1.0.0.RELEASE and jakarta.xml.bind-api 4.0.2.

| Artifact | Observed SHA-256 |
| --- | --- |
| [jooq-meta 3.21.10](https://repo.maven.apache.org/maven2/org/jooq/jooq-meta/3.21.10/jooq-meta-3.21.10.jar) | `a943adbcdb558a54a2cbed1882761db04a26e64ab0a55ede6cf7ee7c705bf830` |
| [jooq-codegen 3.21.10](https://repo.maven.apache.org/maven2/org/jooq/jooq-codegen/3.21.10/jooq-codegen-3.21.10.jar) | `92689cb41113f56b5f872568776e5f270039f22bcb9d5af769a81cab5296520a` |

On GraalVM JDK 25.0.5.1 set the JDBC driver to `org.sqlite.JDBC`, URL to `jdbc:sqlite:fixture.db`, metadata reader to `org.jooq.meta.sqlite.SQLiteDatabase`, generation flags `daos` and `pojos` to true, target package `sample` and output directory `out`. Call `GenerationTool.generate(configuration)`. Compile all Java files in `out` into an isolated classes directory with the same classpath. The run emitted 20 files and compiled with a deprecation note. Compare these observations against the engine before deriving a binding.

* The generated record for y lacked update methods and no DAO for y was emitted. The metadata reader reported a failed lookup of `id DESC`. The generated index description for `a_x` retained only n. The C# snapshot must retain the complete key and expression metadata demonstrated above.
* Query `var u = sample.Tables.T.as("u")`, then `ctx.select(u.ID,u.NAME,u.N,u.N2,u.ATTRS).from(u).where(u.ID.eq(1)).fetchSingle()`. It returned `(1,' A ',3,1,'000123')`.
* Insert `(2147483648,'wide')` into `t(id,name)` with autocommit disabled. Fetch the largest ID with `ctx.select(u.ID).from(u).orderBy(u.ID.desc()).limit(1).fetchSingle()`. The generated Java `Integer` reader failed with an out-of-range JDBC error. Projecting `u.ID.coerce(Long.class)` returned 2147483648. Rollback left one row. This case determines the C# default of `long` even when using the Java generator as a structural reference.
