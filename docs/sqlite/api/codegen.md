# From SQLite migrations to typed C# symbols

The [jOOQ table generator](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-object-types/codegen-tables/) associates typed fields with a table occurrence and preserves the concrete type when aliased. Its [generated records](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-object-types/codegen-records/), [forced types](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-advanced/codegen-config-database/codegen-database-forced-types/) and [DAOs](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-object-types/codegen-daos/) are the reference for the corresponding C# outputs. Use the SQLite catalog to drive those outputs. The generator never connects to a database.

## Consumer workflow

The [NUKE contract](../contracts/nuke.md) governs build automation in Kx. Treat the following CLI as the external consumer surface. The SQ-SCHEMA, SQ-GEN and SQ-CONSUMER C# adapters stage the required inputs and invoke the real tool, compiler and analyzer. Do not add a build dependency on the database, Plan or Design to a generated application.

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

Use the following reconciliation rules before generating symbols.

* Validate contiguous zero-based column, index-term and per-FK sequence numbers. Keep PK positions as a separate permutation starting at one. Reconstruct a rowid alias from the declared type, key shape, table kind and absence of a separate PK index. Match each index's key terms to the declaration separately from covering columns. Check referenced columns against the actual relation even when a view or table has changed.
* Group `foreign_key_list` rows by child relation and numeric ID, never by inferred constraint name or destination. Reconcile each group with the declaring column or table clause by ordered column pairs, actions and parent. Preserve duplicate constraints and declaration text. Keep absent `name` as null. Use the declared MATCH mode when present and record SQLite's effective simple matching in the model. Preserve defer flags from the clause. Fail on an ambiguous assignment of different names or defer modes. Resolve SQL references with SQLite ASCII folding while retaining declared spelling for lookup paths, including references to later tables and cyclic references.
* Verify [parent-key validity](https://sqlite.org/foreignkeys.html#fk_indexes) against a named PK or a complete unique key with the parent's declared collations. Preserve the FK's own order even for a permutation of a unique index. Reject a missing parent, hidden rowid reference, malformed omitted key list, partial or expression-only match and a mismatched collation. Check the schema even when the child has zero rows. A data scan alone cannot certify this.
* Keep artifact identity distinct from the logical schema. A comment-only migration edit changes the snapshot digest. A naming override changes generated code even when the snapshot is unchanged. Record a second build identity over length-prefixed snapshot bytes, reviewed options bytes (empty for absent), generator contract version and sorted converter and target signatures. Use ordinal sorting and UTF-8 throughout. An analyzer must use the supplied `AdditionalText` contents. Reject non-canonical snapshot text and any non-UTF-8 or BOM input visible to the compiler. Verify original bytes in the tool gate.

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

1. Filter `AdditionalTextsProvider` by the two suffixes, forward cancellation, pair by ID and parse once per changed file. Default namespace is `Kx.Generated.<DatabaseId>` with the sanitized ID. Accept an explicit `namespace`, object `include` and `exclude` lists, `names`, `types`, `typeRules`, `embeddables`, `keys`, `versions`, and boolean `interfaces`, `daos` and `dtos` options. Default to all objects, no overrides and all three flags off. An enabled DAO requires a DTO and is emitted only for a relation with a verified write identity. Refer to SQL objects by arrays of exact name segments, never by splitting an identifier on dots. Exclusions win. Preserve references to filtered parents in metadata and omit only the unavailable navigation.
2. Each override uses `path` plus `name` for a CLR symbol, `clrType` and `converter` for a forced type, `columns` for an override key, or `column` and `kind` for a version. Version kinds are `counter` for a non-null INTEGER and `timestamp` for a non-null timestamp with a monotonic codec. Require unique paths per override family. Validate public converter types against `IConverter<TStorage,TDomain>`. Keys require a complete, non-partial unique constraint over ordinary columns. A declared view key may describe lookup intent. Sampling uniqueness cannot prove safe writes. Require a proven mapping to an enforced base identity and an applicable trigger contract before enabling a write helper. Keep the actual SQLite constraints intact.
3. Construct structurally equatable value models per relation. Extract closed type identities and nullability from symbols, discard Roslyn symbols and syntax trees promptly. Use `ForAttributeWithMetadataName` for user-declared mapper targets. Avoid combining every row model with a whole compilation. Join only the relation and parent signatures needed for each output. The aggregate descriptor alone owns the complete snapshot digest.
4. Form PascalCase names from underscore, hyphen and whitespace-separated words. Preserve plurality unless an explicit naming override applies. Fold all-uppercase ASCII words before capitalization, preserve mixed-case interiors, prefix a leading digit with underscore and encode other invalid identifier scalars as `_uHEX_`. Preserve Unicode letters without culture-sensitive folding. Escape C# keywords. Check generated type, member, hint-name and inherited member collisions, then require explicit renames. Leave SQL names unchanged. Use `GetName()` for table metadata so a `Name` column is legal. Escape every emitted C# string and XML comment.
5. Emit stable `AddSource` hints keyed by the database, relation and output kind. Use fully qualified C# names, `#nullable enable`, LF and no timestamp or machine paths. Emit `Tables`, `Keys`, `Indexes`, schema descriptor, concrete table and record types, ordinal readers and optional DTOs, mappers, interfaces and DAOs. A `UserTable.As("u")` call returns a new `UserTable` with all `TableField<UserRecord,T>` descriptors rebound. Resolve cyclic key graphs after constructing table singletons. Never execute constructors of application converters in the compiler.
6. Generate composite key records in PK order and navigation methods in FK order, disambiguated per FK. DAO convenience methods cover find, exists, count, column predicates, fetch by key, insert, update, merge and delete with synchronous and asynchronous counterparts gated by the executor. Reuse the core DSL and [record state machine](mapping.md). No extra transaction, identity map or implicit load on property access.

### Options and binding

Treat options as a closed JSON object. All list options are arrays. A relation path is `[schema,relation]`, a column path appends the raw column name. `include` and `exclude` contain relation paths. Omitted `include` selects all, an empty one selects none. `names` changes the CLR stem of a relation or column. `keys` and `versions` use relation paths. `columns` is a non-empty ordered array of distinct column names. `types` uses column paths. Resolve `clrType` and `converter` by fully qualified CLR metadata name in the consumer compilation. For example, an optional TEXT column can use this override.

```json
{
  "types": [{
    "path": ["main", "user", "nick"],
    "clrType": "Demo.Alias",
    "converter": "Demo.AliasConverter"
  }]
}
```

Require a concrete closed converter with an accessible public parameterless constructor and exactly one matching storage and domain pair. Lift the domain type for nullable columns after matching. Resolve both conversion directions, type accessibility and any explicit null-aware contract before emission. Generate a typed factory per configuration and pass it to readers, binders and comparisons. A change to a converter's method body recompiles consumer code but does not by itself invalidate output text. Compare signatures, including nullability and interfaces, after symbol lookup. Changing a referenced converter to an incompatible signature reports KXSG006. Keep invalid model suppression scoped to affected outputs and their dependents. Validate global options and collisions before emitting any conflicting symbols.

Discover opted-in partial DTOs via the core `[SqliteRecord("shop", "main", "user")]` attribute. Use `[SqliteConstructor]` to choose a constructor and `[SqliteColumn("nick")]` on a parameter or member to override its mapped name. Resolve these symbols from ordinary user source, never from the generated compilation of the same pass. Match remaining names to the generated column stem by ordinal comparison, ignoring ASCII case for constructor parameters. Require exactly one match per mapped slot and an explicit mapping for ambiguity. Emit a direct constructor call and initialization per the [mapper rules](mapping.md). A failed mapper suppresses that mapper, while independently valid table models remain usable.

### Tooling coverage beyond the runtime JAR

Resolve metadata and generator entries in the [tooling inventory](../surface/tooling.tsv) separately from [manual examples](../surface/manual.tsv). For each SQLite-applicable option record the input, generated symbol or metadata effect, compiler witness and runtime check. Keep source tooling, generated consumer code and provider behavior distinct.

* Match [forced-type rules](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-advanced/codegen-config-database/codegen-database-forced-types/codegen-database-forced-types-matching/) after exact `types` overrides. Each `typeRules` item requires `clrType` and `converter` and accepts integer `priority` (default 0), boolean `nullable` and string patterns `includeExpression`, `excludeExpression`, `includeTypes`, `excludeTypes`. Match all specified tests against column identity and original declared type. Include patterns require a match and exclusions veto it. Order by descending priority then source order and take the first match. Use bounded culture-invariant whole-string regular expressions with a finite timeout. Test the column name and each dot-joined suffix of its qualified name. For identifiers containing dots use exact paths to disambiguate. Require explicit expansion of SQL-driven matches into reviewed paths during trusted extraction. Compiler execution never runs configuration SQL.
* For an [embeddable](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-embeddable-types/codegen-embeddable-types-configuration/) accept `{"path":["main","user"],"name":"Profile","columns":["name","nick"]}` in `embeddables`. Require a unique name within the relation, distinct visible components and consistent ordered types when sharing a definition. Emit a typed `ProfileRecord` and `User.Profile` row projection backed by the same two fields. Preserve the six physical user columns and the flat star. A projection of Profile is one nested item. Group assignment validates all writable components before updating individual slots and touched flags. Reject overlapping assignments in one DML list. Keep ordinary key metadata independent.
* Resolve naming strategies and matchers into the exact reviewed symbol map, including key, FK and index names. For those entries extend a relation path by the object kind (`key`, `foreignKey` or `index`) and a stable identifier (constraint name, decimal FK ID for unnamed references, index name, or `primary` for the unnamed main key). Apply a foreign-key name override to the key and both path suffixes. Preserve source declarations in the metadata. Validate spelling collisions across namespaces, nested classes, generated methods, explicit paths and aliases. For large schemas split initializers per relation and tables into bounded batches. Test a wide table and a large mutually referencing schema under AOT.
* Treat synthetic identities as explicit application metadata. Verify native generation or a proven trigger and refresh strategy before omitting a value. Never infer that a renamed field, synthetic key or Java configuration makes a SQLite column auto-increment. Route DDL and alternative metadata sources through the same validated snapshot. Register equivalents for build entry points, visibility, naming, conversion and artifact selection. Account separately for pure Java build adapters, language switches, XML serialization, commercial-only generators and non-SQLite objects. No such disposition can waive a supported SQLite schema behavior.

### Generated symbol contract

Compare generated public members, signatures, return stages and per-column code in addition to the [runtime surface](../surface/README.md). A runtime inventory cannot enumerate a consumer's generated field names. Use the following output groups even when the Java tool emits an incomplete descriptor.

| Artifact | Required API and behavior |
| --- | --- |
| Catalog and schema | A database descriptor for the snapshot ID exposes `Main`, original SQL segments, table and view lists, checks, indexes, identity, ordered constraints, trigger definitions and both artifact identities. `Tables.User`, `Keys` and `Indexes` reference the same definitions. Retain metadata for filtered objects without generating public table symbols for them. |
| Concrete table | Preserve the subtype through `As`, `Rename`, `Where`, `WhereExists` and `WhereNotExists`. Rebind aliased fields, key expressions, filters and paths. Rename changes the referenced SQL name, alias leaves the source intact. Preserve `FieldsRow`, `FieldsIncludingHidden`, `Asterisk`, table `Mapping` and the [degree and scalar contracts](csharp.md). Reuse field identity on repeated reads of one occurrence. |
| Record and row | Emit a partial reference class with an empty constructor, a constructor for writable values, typed properties, `From`, `Into`, ordinal methods, deconstruction and a closed reader. Visible degrees 1–22 implement the corresponding positional interface. Wide tables retain every named property and the dynamic positional contract. Expose typed key access in declared key order. Generate insert operations for insertable records and active updates for verified identities. A positional or generic setter reaching a read-only slot rejects before any mutation. Validate all slots of a multi-value setter first. |
| DTO and interface | `UserDto` exposes the full visible read shape and `IFromRecord<UserDto>`. Optional `IUser` shares the typed getters of record and DTO. Generate inverse mapping only for writable fields. Keep unset, explicitly null and default-valued writes distinct. A full DTO supplies every writable value. For omission use a new record and selected setters. |
| DAO | `UserDao(DslContext)` binds a typed table, mapper and scalar key. Use `LinksKey(long B,long A)` for the composite fixture. Implement the [DAO families](https://www.jooq.org/javadoc/3.21.x/org.jooq/org/jooq/DAO.html) including `FindAll`, `FindById`, `FindOptionalById`, `GetId`, `Exists`, `ExistsById`, 64-bit `Count`, `Fetch`, `FetchOne`, `FetchOptional`, `FetchRange`, `DeleteById` and single, varargs and collection CRUD. Expose the mapped CLR type via `GetDtoType()` to avoid hiding `object.GetType()`. |
| Column DAO methods | Generate `FetchByName` with IN semantics and `FetchRangeOfName` with inclusive bounds. A null bound omits that side. Both nulls mean all rows. Emit `FetchOneById` and `FetchOptionalById` for single-column unique keys. Never infer uniqueness from a partial or composite key component. An empty value list matches no rows. Use the configured codec and collation. |

DAO updates and deletes use the supplied key as an explicit target. When optimistic locking is enabled require the original lock token or a full verified snapshot for unversioned writes. Reject an unguarded ID-only write in this mode. A DTO alone cannot encode a changed key's old identity. Keep generated identities and returned defaults available in the operation result for immutable DTOs. Specify collection dispatch and partial success using the [batch contract](../runtime/transactions.md).

### Foreign keys and navigation

Generate a typed `ForeignKey<ChildRecord,ParentRecord>` and inverse per relationship. A path method on a generated table builds an [implicit joined-table path](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/from-clause/implicit-join/). Return a concrete path subtype preserving target fields and a distinct path role for the optional-ON overload. Use the target stem for an unambiguous method, e.g. `Item.User()`. For parallel keys append `By` and the ordered child stems, e.g. `Ticket.PersonByOwnerId()` and `Ticket.PersonByPersonId()`. Disambiguate residual collisions with the FK ID. Track the root occurrence, direction, ordered FK identities, filter and alias through a chain. Repeated identical paths in one block share a join. An explicit alias creates a distinct occurrence. Preserve optional parent rows and require nullable lifts on null-extended projections. Keep inverse to-many navigation explicit when it can multiply rows. Test an association table with two keys, a self-reference, multiple parents and a cycle.

Record parent assignment copies all referenced components atomically. Validate the parent key and nullable clearing before editing any component. `Parent`, `Parents` and `Children` build table expressions without I/O. `FetchParent` and `FetchChild` enforce One cardinality. `FetchParents` and `FetchChildren` accept a record, array, collection or result as declared. Skip incomplete null keys, reject unfetched components and inconsistent owners, and return an empty typed result for empty input. Use one set-based statement for a legal collection. Repeated input keys cannot multiply matching target rows. Preserve real duplicates in the target. Use a key relation with EXISTS if a simple IN predicate would change comparison semantics.

Use [SQLite FK comparison rules](https://sqlite.org/foreignkeys.html) in generated paths and navigation. Keep the parent column's declared collation and affinity. For a column comparison, `parent.k = (+child.k)` removes the child's competing affinity without converting its stored value. Test each component separately. On SQLite 3.54.0 with FK enforcement on, a parent `p(k TEXT PRIMARY KEY)` containing `'1'` and `'01'` and child `c(k INTEGER REFERENCES p(k))` containing 1 passed `foreign_key_check`. The plain join `p.k=c.k` returned both parents. `p.k=(+c.k)` returned just `'1'`. An explicitly authored equality keeps normal SQL behavior.

## Failure and reproducibility tests

All following diagnostics are errors in the consumer build. Report the conflicting input path and source span, avoid raw values, and suppress output for the invalid model. Use the offending JSON token, the second occurrence for duplicates, and the containing object for missing properties. Map UTF-8 byte locations to Roslyn UTF-16 spans. For missing input use the paired file's root. For C# targets use the conflicting symbol identifier. For a project-wide version mismatch with no source location use `Location.None`. A cancelled generation reports cancellation instead of a malformed-file diagnostic.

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

### Parallel-key and degree control

Run the same generator in another empty directory. Also enable `interfaces` and `recordsImplementingRecordN` and set the database's `recordVersionFields` regex to `person\.version`. These are explicit probe settings. Use this fixture for the [record tests](mapping.md) as well.

```sql
CREATE TABLE person(id INTEGER PRIMARY KEY, label TEXT NOT NULL,
  nick TEXT, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE ticket(id INTEGER PRIMARY KEY,
  person_id INTEGER REFERENCES person(id), owner_id INTEGER REFERENCES person(id));
CREATE TABLE links(a INTEGER, b INTEGER, PRIMARY KEY(b,a)) WITHOUT ROWID;
CREATE TABLE single(v TEXT PRIMARY KEY);
INSERT INTO person VALUES(1,'Ada',NULL,1),(2,'Lin','',1);
INSERT INTO ticket VALUES(10,1,1),(11,1,2);
INSERT INTO single VALUES('a');
```

Observed 24 generated files. All compiled. `PersonRecord` implemented `Record4<Integer,String,String,Integer>` and `IPerson`. The generated links key was ordered b,a. SQLite reported two FK IDs via `PRAGMA foreign_key_list(ticket)`. The [pinned reader](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ-meta/src/main/java/org/jooq/meta/sqlite/SQLiteDatabase.java#L286) synthesizes the same name for these unnamed references. `TICKET.getReferences().size()` was 1. The generated key paired both child columns to the same parent column and emitted one `person()` path. Require two C# keys and paths. Ticket 11 resolves to Ada via person_id and Lin via owner_id.

With `import static sample.Tables.*`, `ctx.fetchValue(SINGLE)` failed javac overload resolution between Table and SelectField. `ctx.<String>fetchValue(SINGLE)` and `ctx.fetchValue(SINGLE.V)` each returned `"a"`. Keep both the failure and the explicit Java call as controls for the [C# scalar-table binding](csharp.md).
