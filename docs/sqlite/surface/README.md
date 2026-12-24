# jOOQ surface and manual for SQLite

[api.tsv](api.tsv) is the overload index for the C# design. It records **25,679
declarations and ancestry entries** from the open-source runtime JAR. Each row
is an input to parity review. A row by itself proves neither runnable SQL nor a
working C# binding.

## Baseline and scale

| Pinned input | SHA-256 |
| --- | --- |
| [org.jooq:jooq:3.21.10](https://repo.maven.apache.org/maven2/org/jooq/jooq/3.21.10/jooq-3.21.10.jar) | `e02139e3f7538b969fccc0173650462b16bf60d909732a42b6f45f48f31a90cd` |
| [Matching source JAR](https://repo.maven.apache.org/maven2/org/jooq/jooq/3.21.10/jooq-3.21.10-sources.jar) | `84d16943700b34bc0adde812d7c67ca46df0d49648d1db75b913e63ec1312420` |
| [Reviewed TSV](api.tsv) | `27665fa8363f4b40181abfdf62f7fa98f713070b5f44c3415c5052d5dca735aa` |

The source JAR's `module-info.java` exports 26 packages. The published
[module overview](https://www.jooq.org/javadoc/3.21.x/org.jooq/module-summary.html)
also lists packages outside this open-source binary. Resolve conflicts using the
pinned artifacts. `org/jooq/SQLDialect.java` identifies the SQLite family with
a required version of 3.45. The actual SQLite build, options and accessible
functions on each host still need probes.

| Declaration set | Types | Methods | Fields | Constructors | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Public types in exported packages | 1,592 | 21,162 | 1,446 | 364 | 24,564 |
| Extra non-public ancestors marked `base` | 40 | 1,075 | 0 | 0 | 1,115 |
| Total | 1,632 | 22,237 | 1,446 | 364 | 25,679 |

| Method owner | Declared overloads | `all` | `sqlite` | `none` | `other` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `org.jooq.impl.DSL` | 2,165 | 990 | 550 | 44 | 581 |
| `org.jooq.DSLContext` | 941 | 434 | 123 | 126 | 258 |
| `org.jooq.Field` | 349 | 207 | 32 | 18 | 92 |
| `org.jooq.SelectJoinStep` | 111 | 60 | 32 | 0 | 19 |
| `org.jooq.ResultQuery` | 252 | 0 | 0 | 252 | 0 |
| All methods including bases | 22,237 | 6,544 | 1,188 | 12,649 | 1,856 |
| Entire index including non-methods | 25,679 | 6,584 | 1,196 | 16,028 | 1,871 |

The public static DSL alone has 552 distinct method names. A name-only
comparison loses 1,613 overloads there. For instance, `Field.eq(T)`,
`Field.eq(Field<T>)` and `Field.eq(Select<...>)` declare universal support.
`Field.eq(QuantifiedSelect<...>)` lists other dialects. All four spellings
share the stem `Eq`.

## What each row means

The [extractor](../../../eng/surface/inventory.py) reads class files directly.
It never loads jOOQ, submits SQL or resolves JDBC dependencies. Encoding is UTF-8
with LF, one header, no quoting, sorted by `(owner, kind, name, descriptor)`.

| Column | Contract |
| --- | --- |
| `id` | First 16 lowercase hex digits of SHA-256 over the UTF-8 encoding of those four sort keys joined by one tab, without a trailing newline. Reject collisions and retain the full key. |
| `family` | Deterministic work queue derived from the declaring type. The extractor's `family()` is the complete precedence list. A method on `impl.DSL` stays in `dsl` even when its result belongs to the aggregate implementation. |
| `owner` | Binary name relative to `org.jooq.`. Retain nested type separators such as `impl.QOM$Eq`. |
| `kind`, `name` | A `type` uses its package-relative binary simple name. A `ctor` uses `<init>`. A `method` or `field` uses its declared Java name. |
| `descriptor` | Exact erased [JVM descriptor](https://docs.oracle.com/javase/specs/jvms/se25/html/jvms-4.html#jvms-4.3) including method return type. Type rows use the corresponding reference descriptor. Use `--details` to recover generic signatures. |
| `support` | Direct [jOOQ Support annotation](https://www.jooq.org/javadoc/3.21.x/org.jooq/org/jooq/Support.html) interpreted below. |
| `flags` | Sorted comma-separated declaration hints or `-`. Access and shape flags are `base`, `static`, `varargs`, `signature`. Annotation hints are `blocking`, `deprecated`, `experimental`, `internal`, `nonnull`, `nullable`, `plain`. |
| `cs` | Candidate C# stem before interface, overload, async, generated-name and host decisions. Treat the C# contracts and compile fixtures as authoritative. |

Include public classes, interfaces, records, enums and annotations whose
enclosing types are also public. Include their declared public fields,
constructors and methods. Ignore synthetic and bridge members. Keep declaration
sites once, then walk supertypes when resolving consumers. A public type can
inherit public members from a hidden ancestor such as `impl.AbstractTable`.
Capture these ancestors and their public declarations conservatively, skipping
hidden constructors and static interface methods. Overrides and Java
accessibility rules decide actual callability. Protected members, private
implementation classes unrelated to public ancestry and declarations in JDK
or external dependency packages lie outside this count.

The runtime index is one of three inputs. The independent catalogs below cover
tooling and manual examples. Generated schema classes, commercial binaries and
host extensions require additional evidence. A runtime package such as
`util.postgres` stays visible for accounting. It supplies no second SQL dialect.

## How to interpret support

| Value | Evidence | Required follow-through |
| --- | --- | --- |
| `all` | An empty `@Support` applies to all jOOQ dialects. | Include every applicable overload. Check surrounding clauses, argument categories and required extensions. |
| `sqlite` | An explicit list includes `SQLITE`. | Include and execute. Test native rendering or jOOQ emulation and host behavior separately. |
| `none` | No annotation on this declaration. | Review general API, inherited steps, utility types, SPI, execution and configuration. Dropping this group would remove all 252 `ResultQuery` methods. |
| `other` | An explicit list omits `SQLITE`. | Reconcile SQLite documentation, implementation and executable probes before closing any exclusion. Preserve a working SQLite form even when metadata lags. |

Test both contextual and detached construction as described by
[DSLContext](https://www.jooq.org/javadoc/3.21.x/org.jooq/org/jooq/DSLContext.html).
For example, `SelectQualifyStep.qualify(Condition)` (`c971f9c09ee3e126`) and
`DSL.multiset(TableLike)` (`5cd910e17ab2bac8`) say `sqlite`. Test the
rewritten SQL and result shape. `SelectForUpdateStep.forUpdate()`
(`7c7edf22f7eecc5b`) says `other`. A printout of a locking clause alone
cannot establish row-lock behavior. `DSLContext.transaction(TransactionalRunnable)`
(`7964d3af2d14bcbe`) says `none`. Its transaction guarantees depend on
the executor.

`plain` identifies a direct `@PlainSQL` marker. Review indirect templates
and dynamic SQL independently. The flags encode declaration annotations only.
Inspect owner annotations, parameter annotations, type-use nullability and
overrides in the pinned sources when deriving a binding. Deprecated spellings
still require disposition. A provider restriction must leave row identity
and the portable query shape intact.

## C# spelling and type fidelity

Use `Dsl`, `DslContext` and `IQueryPart` at the API roots. Capitalize the
leading letter of ordinary methods. This yields `Eq`, `TrueCondition`,
`JsonbArray`, `JsonArrayAgg` and `BitAndAgg`. Strip the Java escape in
`case_`, `default_`, `else_`, `if_` and `null_`. A QOM method beginning
with `$` receives a `Qom` prefix so `$arg1` becomes `QomArg1`. Keep
Java constants recognizable. Record aliases and overloads explicitly whenever
two stems collide. Preserve type inference, arity and fluent continuation
when applying an execution suffix such as `FetchAsync`.

For `101080ad328e48e3`, both parameters erase to `SelectField`. The
[Signature attribute](https://docs.oracle.com/javase/specs/jvms/se25/html/jvms-4.html#jvms-4.7.9.1)
binds them independently to `T1` and `T2` and returns
`SelectSelectStep<Record2<T1,T2>>`. A consumer test must retain both
types and their order. A single `object[]` fallback would lose that evidence.

## Reproduce or update

From the Design checkout use Python 3.10+ and a disposable download directory.
The normal documentation checks use the checked-in TSV offline.

```sh
set -eu
dir="$(mktemp -d)"
url=https://repo.maven.apache.org/maven2/org/jooq/jooq/3.21.10
for file in jooq-3.21.10.jar jooq-3.21.10-sources.jar
do
  curl -fsSL "$url/$file" -o "$dir/$file"
done
python3 eng/surface/inventory.py "$dir"
python3 eng/surface/inventory.py "$dir" --inspect 101080ad328e48e3
python3 eng/surface/inventory.py "$dir" --details > "$dir/details.jsonl"
```

The default command checks both input hashes, regenerates in memory and
requires an exact byte match. The optional detail stream adds raw generic
signature, access bits, direct parent names, declaration annotation types and
explicit dialect values. Join it by `entry.id` and verify all TSV fields.
Use `entry.support` to distinguish an absent annotation from default values.

The initial extraction was cross-checked against an independent JDK 25
Class-File API reading the compiled module exports and declarations.
All 25,679 keys and direct support states matched. `javap -public` separately
confirmed the two entry-point method counts. These are structural checks.

For an upgrade, review both artifacts and update version and hashes together.
Check for new dialect version constants and module export or nesting changes.
Regenerate with `--write` in a review branch. Compare added and removed full
keys plus changes to generic signatures, inherited edges, annotation data,
spelling and support under unchanged IDs. Re-run the independent count and
affected oracle, compile and executor cases. Update counts, CI expectations,
the Design revision and the Plan pin together before accepting a new baseline.
Keep downloaded JARs and transient detail streams outside these repositories.

## Metadata and generator inputs

[tooling.tsv](tooling.tsv) covers the exported packages of [jooq-meta](https://repo.maven.apache.org/maven2/org/jooq/jooq-meta/3.21.10/) and [jooq-codegen](https://repo.maven.apache.org/maven2/org/jooq/jooq-codegen/3.21.10/). Keep both source and binary SHA-256 pins in [baselines.py](../../../eng/surface/baselines.py). Apply the runtime inclusion rules with one section per module. Each row adds `shape_sha256` over the tab-separated decimal access mask, raw Signature (empty if absent) and direct parents in declaration order. Compare raw detail fields as well as hashes on upgrades. The JDK 25 Class-File API independently matched all 4,428 exported public keys. The generator additionally inherits from a hidden ancestor with 290 public methods. No tooling declaration has a direct dialect annotation.

| Module | Types | Methods | Fields | Constructors | Including bases |
| --- | ---: | ---: | ---: | ---: | ---: |
| meta | 183 | 3,271 | 87 | 198 | 3,739 |
| codegen | 28 | 877 | 48 | 27 | 980 |

The build-time surface includes [configuration and generated objects](https://www.jooq.org/doc/3.21/manual/code-generation/). Resolve each relevant setting to the C# snapshot, generator, compiler diagnostic or generated consumer behavior. A Java plugin hook may need a different build-time interface. Include protected extension hooks documented for subclasses as additional consumer witnesses even when outside the public key set. Cross-check generated artifacts using the [generation contract](../api/codegen.md). Generating only fields and tables cannot close the generator review.

## Manual cross-check

[manual.tsv](manual.tsv) records every heading under chapters 3–5 of the [3.21 single-page manual](https://www.jooq.org/doc/3.21/manual-single-page/) on 2026-12-19. The original page SHA-256 was `afa8c6226dc05ae32755fc66670aa445b10ca2c780358eceb5b0eb5a766c2a66`. The publisher can rebuild this URL. Compare the normalized snapshot and investigate drift before changing a pin. Store only references and hashes here.

* Follow `#<anchor>` on that page. The example ordinal counts “Dialect support” blocks within the heading, starting at 1. Choose the dialect group matching SQLite 3.45.0. For example `ln-function` uses `SQLite 3.40+`. Fail on conflicting or missing groups. Fingerprint the Java and chosen SQL preformatted bodies after HTML unescape, CRLF to LF and outer whitespace removal, encoded as UTF-8. Review edition badges separately from dialect output.
* 642 headings contain 695 such examples. 639 more headings use ordinal 0 for topics such as materialization and settings. Review prose and non-dialect code examples in both groups. A topic may need many witnesses. The 1,281 headings cover SQL building, execution and generation. Introductory examples, product modules outside the catalog and language-specific extensions remain additional sources when they reveal an uncovered call.
* 385 OSS-badged examples and 5 other-edition examples show SQL. 227 and 78 respectively say unsupported. For example, other-edition DROP TRIGGER and spatial type examples still require independent SQLite analysis. A badge may describe the enclosing chapter. Resolve actual availability against the pinned artifact, Java compile, render, execution and an independent control. Classify a working SQLite operation even if a reference path rejects it. Distinguish optional modules, invalid Java renderings, unsupported semantics and separately implemented improvements.

## Reproduce all review queues

Continue in the shell used above. Review pins are `59ff3213ebdb4fbebc23755521020463fb7648abda1215f54e12b93a0ea988b2` for manual and `d04deee6991844b56a11b10bc1fa06ddd38760bfe7946692bed6dd94eb7d4490` for tooling.

```sh
for module in jooq-meta jooq-codegen
do
  for suffix in .jar -sources.jar
  do
    file="$module-3.21.10$suffix"
    curl -fsSL "https://repo.maven.apache.org/maven2/org/jooq/$module/3.21.10/$file" -o "$dir/$file"
  done
  python3 eng/surface/inventory.py "$dir" --module "$module" --details > "$dir/$module.jsonl"
done
curl -fsSL https://www.jooq.org/doc/3.21/manual-single-page/ -o "$dir/manual.html"
python3 eng/surface/baselines.py "$dir"
python3 eng/surface/queue_index.py
python3 eng/surface/queue_index.py --all > "$dir/review.tsv"
python3 eng/surface/queue_index.py --packet SQ-SELECT > "$dir/select.tsv"
```

[queue_index.py](../../../eng/surface/queue_index.py) assigns the first review of 31,732 keys to 14 packets. Read the exact input at the pinned commit. Each key is catalog plus ID or `anchor:ordinal`. A packet's [digest](../contracts/index.json) hashes the concatenation of UTF-8 rows `catalog TAB key TAB marker LF` in api, tooling and manual order, preserving source order. The marker is direct support or example result. Catalog hashes also protect all other fields. The initial route uses the declaring family, method and manual chapter. It says who checks a key first. It cannot decide applicability or override actual receiver resolution. Route a correction through SQ-SURFACE with the original key, source owner, new owner, reason and evidence. Retain one final accountable task and all consuming cases. No omission, including a missed overload reported after generation, can be closed just by changing a counter.
