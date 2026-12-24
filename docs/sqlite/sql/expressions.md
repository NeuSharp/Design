# Typed expressions, predicates and nested collections

Each entry in the [member inventory](../surface/api.tsv) for a [column expression](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/) or [predicate](https://www.jooq.org/doc/3.21/manual/sql-building/conditional-expressions/) needs a node or an explicit alias to one, ordered operands, accepted types, output type and nullability, precedence, determinism, required host functions, lowering and acceptance vectors. Generate field methods and Dsl factories from the same definitions. Test the static, instance, scalar-value, field, subquery, vararg, collection and dynamic-degree forms that exist upstream. Give every overload a compile case. Reuse execution vectors only for equivalent lowerings.

All values below use the [shared fixture and reference protocol](queries.md). Preserve [SQLite operator rules](https://sqlite.org/lang_expr.html) and SQL UNKNOWN through projection, CASE, filtering and row decoding.

Cross-check the [manual examples](../surface/manual.tsv) by anchor and example number, including entries marked unsupported. The observations in this chapter are from the pinned OSS renderer and its **inlined SQL** on the two control engines. They describe the raw cells before Java conversion. For example, use these expressions with the shared `ctx`, `x` and `b`. Execute each rendered statement separately so one failing function cannot mask another.

```java
var j = inline(JSON.valueOf("{\"a.b\":9,\"a\":{\"b\":3},\"k\":null,\"bool\":true}"));
var ja = inline(JSON.valueOf("[1,2,3]"));
for (var q : java.util.List.of(
    select(bitCount(-1L), bitGet(inline(-1L), 63), acoth(2)),
    select(trunc(-12.39, 1)),
    select(product(x)).from(b),
    select(x.sumOver()).from(b),
    select(jsonGetAttribute(j, "a.b"), jsonGetAttributeAsText(j, "a.b")),
    select(jsonArray(ja).absentOnNull()),
    select(jsonArray(select(x).from(b).orderBy(x).limit(3)).absentOnNull())
)) {
    System.out.println(ctx.renderInlined(q));
    System.out.println(ctx.render(q));
    System.out.println(ctx.extractBindValues(q));
}
```

Record both the observed result and the intended result for every correction below. Run normal bound statements separately, including the actual result codecs.

## Conditions and rows

| Input family | Required behavior |
| --- | --- |
| And, Or, Not, Xor, negated combinations, EXISTS | Preserve explicit left nesting. `a.Or(b).And(c)` groups the OR first. For XOR compare two normalized three-valued predicates for inequality. Unknown propagates. Handle `TrueCondition`, `FalseCondition` and `NullCondition` as actual values. `NoCondition` is omitted in dynamic conjunctions/disjunctions and an empty WHERE disappears. In a projection its slot remains SQL NULL as in the probe. An empty clause that would make the statement illegal must fail validation. |
| Eq and synonyms, ordering and BETWEEN | Bind a typed null with `=` as requested. Use `IS NULL` only for an explicit null test. Lower symmetric BETWEEN to the disjunction of both endpoint orders and negate the whole result for its inverse. Avoid evaluating volatile operands twice. For distinctness use SQLite `IS DISTINCT FROM` or `IS [NOT]` with typed operands. Avoid a literal TRUE/FALSE on the right of IS when ordinary null-safe equality is intended. SQLite considers `2 IS TRUE` true and `2 IS 1` false. |
| IN, NOT IN, quantified and set predicates | An empty list yields false, its negation true, even for null input. Keep null members. `3 NOT IN (1,NULL)` yields unknown. Implement `Unique(select)` by seeking repeated groups with every operand non-null. Projected EXISTS yields 0 or 1 regardless of nulls in the inner row. |
| Row, RowN, row subqueries | Validate equal degree and positional compatibility. Use native [row comparisons](https://sqlite.org/rowvalue.html) for degree ≥2, ordinary comparison for one. Lexicographic ordering stops at the first decisive slot. `(1,NULL)=(2,NULL)` gives 0, `(1,NULL)=(1,NULL)` gives NULL. Row IS NULL means every component is null. Row IS NOT NULL means every component is non-null. Mixed rows satisfy neither. |
| Row IN lists and subqueries | OR corresponding row equalities as in the probe, or use `IN (VALUES ...)` if affinity and collation agree. For negative membership negate the entire test. Row IN against a SELECT preserves its null behavior. `(p,x) IN ((1,2),(2,1))` matches the duplicate twice. For `(p,x) IS DISTINCT FROM (1,2)` expect `(1,1),(2,NULL),(NULL,8)`. |
| Row2.Overlaps | Use `right.start <= left.end AND left.start <= right.end` for explicit endpoints, converting duration operands to end instants first. Preserve the reference's inclusive endpoints, original orientation and unknown propagation. Test touching, disjoint, reversed and null endpoints. |
| LIKE, GLOB, Contains, StartsWith, EndsWith and negations | Raw LIKE accepts caller wildcards. Literal-match helpers escape the escape character first, then % and _, then append any wildcards and use an explicit single-character ESCAPE clause. Validate the final pattern in UTF-8 bytes when known. ASCII case behavior depends on the connection. Keep collation separate from Unicode normalization. |

Treat `NoField`, `NoTable`, `NoPath` and `NoJsonEntry` as context-specific omission markers. In a projection NoField keeps a null slot. In a sort or optional clause remove the marker. A skipped joined table also removes its join condition. Never leak that condition into WHERE. Reject remaining references to a removed occurrence. Optional IN-list padding repeats the final bound element up to the configured power, counting every occurrence against the host limit. Do not pad an empty list, a volatile expression or a subquery. If padding alone exceeds the budget, compile the original list. REGEXP requires a qualified implementation on the local connection. Unsupported Worker regex operations have a pre-dispatch error.

### Predicate construction

* Empty `And`, `Or` and `Xor` reductions produce 1, 0 and 0. An explicit `NoCondition` is the identity during composition. The Java probe projects `noCondition().not()` as 0 even though projecting the bare marker gives NULL. Preserve both cases. Round-trip a nullable Boolean through `Field(condition)` and `Condition(field)`.
* For [query by example](https://www.jooq.org/doc/3.21/manual/sql-building/conditional-expressions/query-by-example/) use non-null current values in field order. `condition(ctx.newRecord(p,x).values(1,null))` matches three rows on b. An all-null example yields true. For a map, combine **all** entries with AND using the key's data type. An explicit null for x compares by equality and projects UNKNOWN on all five rows. An empty map yields true. Preserve the same semantics in context fetch methods.
* `Field.IsTrue` and `IsFalse` use equality to 1 and 0 for numbers and to the corresponding value for Boolean fields. Null stays unknown. For strings use membership under the actual collation in the pinned `org.jooq.impl.Convert` sets. The true set contains `1, 1.0, 1E0, 1e0` and lower/upper spellings of y, yes, true, t, on, enabled. The false set contains `0, 0.0, 0E0, 0e0` and lower/upper spellings of n, no, false, f, off, disabled. Test 2, 'Yes' and 'ON' as false, false and true with BINARY. Use deterministic literal order in snapshots.
* `EqualIgnoreCase` and its inverse lower both operands. Apply the same folding to patterned comparisons. Preserve the caller's ESCAPE character. Use GLOB's own case-sensitive wildcard grammar. Binary LIKE needs byte-level conformance including zero bytes and the host's BLOB matching behavior. A successful prepare or always-false result cannot qualify it. Keep regex replacement, regex matching and SIMILAR TO distinct.
* Quantified value lists work even where a quantified SELECT fails. Use OR for ANY and AND for ALL with the operator applied **inside** each term. For `"x"` against `["x","q"]`, NOT LIKE ANY is true and NOT LIKE ALL is false. Include NULL and zero-length lists, bound fields, degree-N rows and a correlated SELECT with its own ORDER BY and LIMIT. Keep the SQL spelling SOME as an alias of ANY where accepted by the parser.

The scalar `id.eq(any(select(p).from(b)))` and `id.gt(all(select(p).from(b)))` probes produced invalid SQLite. Equality ANY can use IN and inequality ALL can use NOT IN. For general scalar or row predicates, reduce all truth values inside the correlated subquery after preserving its original distinctness, limits and grouping. With ANY assign 2 to true, 1 to unknown and 0 to false. With ALL assign 2 to false, 1 to unknown and 0 to true. Reduce with MAX and map an empty result to the identity. This independent control yields `(1,0),(2,0),(3,NULL)`. The ANY equality variant yields `(1,1),(2,1),(3,NULL)`.

```sql
SELECT a.id, (
  SELECT CASE max(CASE (a.id > b.p) WHEN 1 THEN 0 WHEN 0 THEN 2 ELSE 1 END)
         WHEN 2 THEN 0 WHEN 1 THEN NULL ELSE 1 END
  FROM b
) FROM a ORDER BY a.id;
```

## Scalar registry

Implement [core functions](https://sqlite.org/lang_corefunc.html) directly where signatures coincide. Provide typed `Function(Name, type, ...)` and aggregate constructors for user-registered extensions. A dynamic function needs an explicit identifier, result codec and backend permission. Named extensions do not satisfy a missing standard member.

| Family | SQLite rules and boundary cases |
| --- | --- |
| Constants, names and types | Keep Val/Value, Param, Inline, Cast, CastNull, Coerce, DefaultValue, aliasing, collation and sort direction separate. A SQL cast can change comparison affinity. Coerce only changes decoding. Probe `typeof` and comparisons on both sides of a column and across derived tables. |
| Case, When, Choose, Decode, If, Iif, Nvl, Nvl2, Coalesce, Nullif | Use lazy CASE and native functions where equivalent. Preserve null-equal matches for Decode, one-based Choose indices and branch result type. Preserve the single evaluation of a simple CASE operand. Lower variable-arity IIF to CASE on older engines. |
| Arithmetic, numeric, trigonometric, exponential and logarithmic | Match SQLite integer division, signed remainder, zero division and overflow behavior. `3/2,-5%2,1/0` gives `1,-1,NULL`. For real-valued APIs promote before division. Probe [math functions](https://sqlite.org/lang_mathfunc.html) by signature. Check logarithm base/argument ordering, negative and zero domains, precision and NaN handling. Lower square, reciprocal trigonometric functions, degree conversions, root and width buckets with tested sign, boundary and null cases. |
| Bitwise and shifts | SQLite integers are signed 64-bit. Mask to the declared width before bit extraction. Include the sign bit using `(x >> i) & 1`. Use `(x\|y) & ~(x&y)` for XOR and complement at the target width for NOR, NAND and XNOR. Validate indices, counts, zero, negative inputs, sign extension and width 64. |
| Text and binary | Cover length, character/octet/bit lengths, case, trim, pad, left/right/mid, substring, position, concat with and without separators, overlay, repeat, replacement, formatting, hex and digits. Distinguish NULL propagation of `\|\|` from CONCAT's omission behavior. Check empty text, non-ASCII, embedded NUL, binary zeros and negative positions. Use `octet_length` on the baseline for byte counts. The Java probe rendered length for text octet length. Test `'你'` as one character and three UTF-8 bytes. |
| Temporal | Follow [SQLite time values and modifiers](https://sqlite.org/lang_datefunc.html). Keep date, time, timestamp, offset and instant codecs distinct. Use numeric casts on strftime fields, Sunday-based day = %w + 1, ISO day = ((%w+6)%7)+1. Test Sunday, leap days, month overflow, negative durations, subsecond precision, explicit offsets, UTC and epoch ranges. Two-argument DateDiff follows the argument order end minus start. The probe returned 1 for 2020-02-29 vs 2020-02-28. Gate later modifiers and formats by result probes. |
| Context and volatile values | Java rendered the empty string for CurrentCatalog, CurrentSchema and CurrentUser. Keep those values distinct from Worker identity. Test random number range and UUID version/variant via invariants. Rewrites must preserve evaluation count. No folding or duplication of random, clock or unknown functions. |

### Types and SQLite-specific entry points

For every data type in manual section 3.14 and every descriptor in `SQLDataType` and `util.sqlite.SQLiteDataType`, distinguish declaration text, [affinity](https://sqlite.org/datatype3.html), allowed STRICT spelling, bind class, cast target, comparison behavior and [reader](../api/mapping.md). Test declaration and CAST examples separately. For instance `CAST('bad' AS INTEGER)` gives 0, so a TryCast contract returning NULL on failure needs validation. NUMERIC affinity can change decimal text and an unsigned integer above the signed limit into REAL. Carry precision, scale, length, signedness, domain and converter metadata even when the engine does not enforce them. A declared XML, spatial, array, interval or vendor-specific type needs a proven encoding and operator semantics before advertising those operations. Track unsupported operators and edition-only examples individually.

Keep both [rowid](https://sqlite.org/rowidtable.html) spellings. `Table.rowid()` (`b98f3bbf119f6399`) renders the qualified `b.rowid` on b. The deprecated `util.sqlite.SQLiteDSL.rowid()` (`05a0c296b2851621`) renders unqualified `_rowid_`. Both read 1 through 5 on the fixture. Test shadowing of rowid, _rowid_ and oid, ambiguous joins and WITHOUT ROWID. Distinguish a user column from a request for an inaccessible pseudo-column. A printed `level` from the hierarchy example is an identifier in SQLite. There is no corresponding public `DSL.level()` in the pin. Use a recursive query with an explicit depth column.

### Scalar lowering checks

| Operation | Evidence and implementation rule |
| --- | --- |
| Greatest, Least, sorting | One argument is an identity. Two or more use scalar max/min, preserving null propagation and argument collation. One-argument max/min would collapse rows. `Sort(map)` emits a CASE with no ELSE, sorted ascending. In SortAsc/SortDesc use the last weight for repeated keys. Test unmapped values, explicit null placement and an empty preference list. |
| Powers and logarithms | Probe pow and power, ceil and ceiling, ln, log, log2, log10 and log(base,value) separately. `Log(8,2)` gives 3. The [3.40+ LN mapping](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/numeric-functions/ln-function/) gives about 4.60517 for 100. Verify unary log's base on the actual host before using it for Log10. For negative radicands and odd integral degrees factor out the sign. The pin returned NULL for Cbrt(-8), require -2. Guard zero degree. |
| Trigonometry | Check radians, degrees, pi, tau = 2π and e = exp(1). Probe ordinary, inverse and hyperbolic functions individually, including atan2(y,x) in each quadrant. Use π/2 − atan(x) for Acot, cos/sin for Cot, 1.0/tanh for Coth and atanh(1.0/x) for Acoth. The pin evaluates `acoth(2)` as 0 by integer division. Expect about 0.549306144334055. |
| Trunc and WidthBucket | The SQLite-labelled two-argument overload `7ef83e0478b4ad3e` emits an invalid two-argument trunc. For finite REAL inputs use unary trunc on the scaled value, then divide by the same real power of ten. Check scale zero, negative scale, scale overflow and exact-decimal policy separately. `Trunc(-12.39,1)` gives about -12.3. For n positive ascending buckets over [l,h), return 0 below l, n+1 at or above h, otherwise 1 + floor(n × (x−l)/(h−l)). Test exact boundaries, invalid bounds and NULL in each slot. |
| Bit operations | The pin returned 62 and -1 for `bitCount(-1L)` and `bitGet(inline(-1L),63)`. Require 64 and 1 for signed 64-bit input. Sum [one-bit extractions](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/bitwise-functions/bit-get-function/) at the declared width. BitSet with no replacement sets the bit. With 0 clear it, with 1 set it, and test NULL and invalid replacements against the CASE branches. |
| Text operations | Dsl.Concat uses the concatenation operator. ConcatWs skips null values and a null separator yields NULL. For Position with positive start, apply instr to the suffix and add start minus one only to a nonzero result. Overlay uses prefix, replacement and suffix after the requested deletion length. Repeat may use `replace(hex(zeroblob(n)),'00',s)` with explicit null and size guards. For pad, truncate to the requested width or repeat and trim the filler to the gap. The pin leaves 'abc' intact at width 2, returns 'abc' for Right('abc',0) and a space for Space(0). Require 'ab', empty, empty. |
| Binary and formatting | Despite the `other` annotation, BinaryLength, BinaryOctetLength, BinaryPosition and BinarySubstring executed on both controls. On `X'410042'` expect 3, 3, 2 for a zero-byte search and `X'0042'` for the suffix starting at 2. Concatenation and overlay must return BLOB. Assert hex, storage and nulls. Text trim is unsafe for arbitrary bytes. Use printf('%X',n) with a null guard for numeric ToHex. Hex of a BLOB is a separate operation. [Digits](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/string-functions/digits-function/) uses the absolute unscaled integer padded to precision. Require '0123450' for DECIMAL(7,2) 1234.50. The pin gave '123450.0'. Honor a supplied ToChar mask or reject the format. |
| Clock and calendar | [DateDiff(part,start,end)](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/datetime-functions/datediff-function/) counts the requested boundaries. From Jan 31 to Feb 2, 2020 expect one month. The pin's LocalDateDiff with MONTH returned two days. Two-argument TimestampDiff across midnight from 23:59:59.900 to 00:00:00.100 returned 1000 ms. Require 200 ms at millisecond precision. Use normalized integral ticks and signed subtraction. Keep timediff's calendar string separate. Test ExtractLarge/EpochLarge past 2038, quarter and century boundaries, ISO week transitions, and DateAdd/Sub with explicitly supported parts. The pin failed to render LocalDateAdd with QUARTER. Use three months per quarter. CurrentInstant and current offset casts yielded the numeric year or hour. Format a UTC instant with an explicit offset at the supported precision. |
| [Rand](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/numeric-functions/rand-function/) and [Uuid](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/string-functions/uuid-function/) | The pin projected signed random integers and repeated one UUID across b via an uncorrelated scalar subquery. For Rand scale a nonnegative 53-bit sample by 2⁻⁵³ to stay in [0,1). For Uuid evaluate per row, set version 4 and the variant bits and use canonical hyphen placement. Check the lowering with a counting substitute and fixed samples. Avoid golden random strings. |

Inventory SQLite helpers separately from Java methods. Exercise char/unicode, hex/unhex, quote, printf/format, zeroblob/randomblob, typeof, likely/unlikely/likelihood, changes/total_changes, last_insert_rowid, sqlite_version, source ID, compile options and soundex where available. Connection state belongs to its owning session. A function list can be unavailable or include blocked functions. Qualify actual arities and results, including newer if/iif forms, unistr and unistr_quote. Keep extension loading subject to the local executor policy. A CLI with a bundled regexp function cannot qualify the library or a Worker.

## Aggregation and analytics

Use [SQLite aggregates](https://sqlite.org/lang_aggfunc.html) with the proper order of arguments, aggregate-local ORDER BY, FILTER, then OVER. Keep the separate OVER ordering in [window expressions](queries.md). Validate unsupported combinations before issuing SQL.

- Count rows versus non-null values, DISTINCT, CountLarge, Sum, Avg, Min, Max, AnyValue, ApproxCountDistinct, Boolean aggregates and Every need empty, all-null and mixed input vectors. On `b` the Java probe gave `count(*)=5`, `count(distinct p)=2`, `anyValue(p)=1` via MIN, exact approximate distinct count 2, BoolAnd/BoolOr of `x>0` as 0 and 1 via CASE with unknown mapped to 0, and sum 13. Preserve the reference Boolean treatment separately from ordinary three-valued predicates. For count distinct over multiple values, deduplicate a tuple projection in a derived relation. Never serialize keys with a delimiter.
- For ListAgg, StringAgg and GroupConcat render `group_concat(x, '|' ORDER BY x)` when ordered. In the Java probe `groupConcat(x).orderBy(x).separator("|")` placed the separator after the order key and returned `1,2,2,8`. Require the independent control result `1|2|2|8`. DISTINCT with a custom separator requires pre-deduplicating in the same group after FILTER. Test values containing commas, missing rows and nulls.
- For bit aggregates evaluate each bit over non-null inputs with MIN, MAX or parity, reconstruct using bitwise OR and guard empty input. Apply FILTER, DISTINCT and window frames consistently. Never duplicate expensive or volatile arguments per bit. Preserve a negative result at the highest bit.
- Product needs separate counts for non-null values, zeros and negative values. The empty group returns NULL, a zero factor gives zero, otherwise apply the parity sign to the exponentiated sum of logarithms of absolute real values. Deduplicate signed inputs before taking absolute values. Test `[-2,2,2,NULL]` giving approximately -8 or -4 with DISTINCT. Use a declared precision and range policy.
- Probe the [percentile module](https://sqlite.org/percentile.html) by function and argument order. For an independent numeric control, filter out nulls and rank values by the requested order. Interpolate adjacent values around zero-based position `p*(count-1)` for continuous percentiles. For the SQLite discrete function take the lower position. Test empty groups, ties, endpoints and p=0.5 over `[1,2,5,9]`, yielding 3.5 continuous, 2 discrete. Distinguish SQLite's discrete convention from ordered-set functions using the first cumulative fraction at least p. Test p=0.3 to separate the two.
- Use real-valued arithmetic for variance, covariance, regression, ratio-to-report and analytic distributions. For regression filter to pairs where both x and y are non-null. Compute count, means, centered sums Sxx, Syy, Sxy, then slope Sxy/Sxx and intercept meanY minus slope times meanX. Guard zero divisors, sample size and constant dependent values in R². Test `VarPop(x)=7.6875` on the fixture and near-equal large inputs against an independent high-precision calculation. Aggregate windows need equivalent partition/frame handling. Compare counts exactly, floating values with the declared test tolerance.
- Implement row number, rank, dense rank, percent rank, cumulative distribution, NTILE, lag, lead, first/last/nth value with native windows. Exercise tied keys, default versus full frame, missing offset and a real null at a valid offset. Do not replace a real null with the offset's default.

### Aggregate and window qualification

* Keep a separate input relation per distinct filter and tuple key when aggregates share a group. For the Kx tuple extension, `SELECT count(*) FROM (SELECT DISTINCT x,p FROM b)` gives 4 including partial nulls. The pin's `countDistinct(x,p)` fails at prepare. For `Count(table)` count matched rows via a proven non-null key or a private presence flag added **before** an outer join. For distinct table counts use the complete identity tuple and exclude unmatched rows. Test single, composite and unavailable identity. The dynamic `count(b)` emitted a nonexistent column b.
* Preserve both legacy instance and static factories. On b, `x.countOver()`, `x.sumOver()`, `x.avgOver()` and `x.varPopOver()` gave 4, 13, 3.25 and 7.6875 on every row despite their annotations. BitAndAgg, BitOrAgg and BitXorAgg gave 0, 11 and 9. Their complements gave -1, -12 and -10. The pin returned 0 for BitXorAgg over no non-null inputs. Record the Kx empty-input NULL guard as a correction.
* [Product](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/aggregate-functions/product-function/) (`edd432a45fc5bbfb`) and ProductDistinct ran on both math-enabled controls despite support metadata. Expect approximately 32 and 16 on b. The pin returned NULL for `product(inline(0))` over b. Select the zero branch **before** multiplying by any logarithmic result. Where math functions are unavailable, qualify an ordered recursive fold with the same overflow and null policy.
* Median (`25db92e82e3b3ca4`) gave 2 on the 3.55 build and failed to prepare on the 3.45 build. Probe the module independently of ordered-set syntax. For [SQLite percentile functions](https://sqlite.org/percentile.html) percentile takes 0…100 and percentile_cont/disc take 0…1. At p=0.3 on the four values above expect 1 from native percentile_disc and 2 from ordered-set PercentileDisc. Reject out-of-range or group-varying fractions. Test the exact fallback for approximate variants separately.
* For ordered-set Rank, DenseRank, PercentRank and CumeDist insert one flagged hypothetical row per group, compute the corresponding window on the combined rows, then retain the flagged result. Keep tie keys identical. For Mode count frequencies after null removal. MaxBy and MinBy select the payload at the extremal non-null key. Preserve an actual null payload. Test empty inputs and ties using admissible winners or an explicit tie order. These are independent rewrites where the renderer emits unavailable syntax.
* Use the ordinary window default for RespectNulls and FromFirst. The pin emits unsupported keywords for explicit RespectNulls. IgnoreNulls and FromLast need a ranked lookup over eligible rows with the **original frame and exclusions**. For lag/lead apply the offset in the partition, independent of the frame. For ordered aggregate windows without an existing order or frame the pin moved the order into OVER with a full frame, as in `jsonArrayAgg(x).orderBy(x).over()`. Where the orders differ, preserve both by aggregating the current frame in a separate scope. A partition-wide DISTINCT shortcut cannot implement a sliding frame.

Use this control for `RegrCount(y,x)`, `RegrSXY(y,x)`, `CovarPop(y,x)` and `RegrSlope(y,x)`. Expect (2,0.5,0.25,1). For sample covariance divide by n−1, returning NULL for n less than two. For Corr divide Sxy by the product of the centered norms. R² is NULL for zero predictor variance, 1 for constant response with varying predictor, otherwise squared correlation. The pin's Corr and RegrR2 depend on an unavailable stddev_pop on both controls.

```sql
WITH r(y,x) AS (VALUES (1,1),(2,2),(9,NULL),(NULL,9)),
pairs AS (SELECT * FROM r WHERE x IS NOT NULL AND y IS NOT NULL),
m AS (SELECT avg(x) AS mx, avg(y) AS my FROM pairs)
SELECT count(*), sum((x-mx)*(y-my)), avg((x-mx)*(y-my)),
       sum((x-mx)*(y-my))/nullif(sum((x-mx)*(x-mx)),0)
FROM pairs CROSS JOIN m;
```

## JSON, JSONB and MULTISET

Map the [jOOQ JSON families](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/json-functions/) to [SQLite JSON functions](https://sqlite.org/json1.html). Track SQL NULL, absent path, JSON null, JSON text and JSONB blob separately.

1. Encode paths as data. Use `json_type(doc,path) IS NOT NULL` for existence. On `{"k":null}`, path `$.k` exists and extraction returns SQL NULL. Preserve JSON via `->`, scalar storage via `->>` or `json_extract`, and explicit TEXT conversion when the API promises text. Exercise object attributes with punctuation, array indices, missing values, malformed input and paths. Validate index syntax against the active version.
2. Map JsonArray, JsonObject, key/value entries and their aggregates to JSON constructors with explicit SQL-null handling. Omit absent members without deleting real JSON nulls. Preserve duplicate array elements, aggregate order and FILTER. Use `json(...)` to re-mark encoded children crossing a subquery boundary. Re-quoting a nested document yields the wrong type. Use `json_each` for keys, `json_tree` for recursive structure, and test insert, set, replace and remove for present and missing paths.
3. Probe each JSONB operation. Keep SQLite binary JSON opaque to the host. Convert explicitly at the boundary when the API represents textual JSON. Do not pass arbitrary blobs to JSON constructors. A host without one binary function may use an equivalent validated text operation plus conversion if representation and errors are preserved.
4. For [Multiset](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/multiset-value-constructor/) compile a correlated child projection with stable positional aliases. Retain its ordering, limits and distinctness. Aggregate arrays of values in the child query, use an empty array for no child rows and decode into the generated nested record shape. MultisetAgg aggregates the current group. An outer join's synthetic null row remains a row unless the caller filters it out.

Keep JSON Merge Patch separate from path edits. Patching `{"k":1,"a":[1]}` with `{"k":null,"a":[2]}` removes k and replaces the whole array, yielding `{"a":[2]}`. Reject invalid documents using the same error policy on all executors.

### JSON qualification

Apply each case to both Json and Jsonb overloads, literal and field paths, keys and indices, and any returning step. The Java JSONB wrapper can carry serialized text. SQLite's [binary format and legacy text BLOB handling](https://sqlite.org/json1.html#the_json_blob_input_bug) require separate transport tests. For `inline(JSONB.valueOf("{\"k\":null}"))` the pin rendered the bytes of the UTF-8 text. Attribute access failed on 3.45.0 and returned JSON null on 3.55.0. Bind validated text through `jsonb(?)` for conversion, or accept an opaque binary value with `json_valid(blob,8)`. Check the BLOB storage class and decode via `json(...)`. Text returned by the pin's `jsonbArray(inline(1))` cannot establish native JSONB support.

| Case | Required lowering and checks |
| --- | --- |
| Predicates and accessors | The pin rendered `'[]' IS JSON` as a comparison to a column called json. Use json_valid with explicit text/JSONB policy for IsJson and preserve UNKNOWN on SQL NULL in its inverse. Test strict text flag 1 versus JSON5 flag 2 on `{a:1}`. For the earlier j fixture JsonKeyExists(k) is true. GetAttribute("a.b") gave JSON 9 and GetAttributeAsText("a.b") read nested 3. Use one quoted path segment, e.g. `$."a.b"`, or exact key comparison in json_each. Require text '9'. Include quotes, dollar prefixes, numeric labels and duplicate labels. |
| Array access | Positive indices start at zero. For -1 on ja, the pin's JSON accessor yielded NULL on the floor and JSON 3 on 3.55. Its text accessor built an invalid `$[-1]` on both. Use `$[#-1]` for last-element access on both. Test missing, SQL NULL, non-array and empty array separately. JsonArrayLength of j gave 0. JsonKeys on ja returned numeric keys [0,1,2] via json_each. |
| [JsonValue](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/json-functions/json-value-function/) and [JsonQuery](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/json-functions/json-query-function/) | Distinguish scalar and structured targets. Test wrong kind, absent path, explicit JSON null and malformed input before result conversion. The pin ignored `default_(inline(5)).onEmpty()` for a missing scalar and `errorOnEmpty()` for a missing document. Require 5 and an error respectively. Implement lazy default, null and error branches per available step. Both manual `$[*]` examples fail on SQLite arrays. A wildcard needs explicit row expansion and a cardinality policy. Reject unproved dynamic paths or error modes before dispatch. |
| Constructors and edits | Keep ordinary text as text even when it looks like JSON. Encode typed Booleans as JSON true/false and typed bytes as hex with a null guard. Test null object labels before construction. In the probe json_group_object with a null key produced malformed JSON on the floor and omitted the pair on 3.55. Require a defined rejection or explicit filtering. Preserve edit order, including array indices shifted by removals. Probe json_error_position, json_quote, json_pretty, json_array_insert and available binary variants independently. |

For ABSENT ON NULL, filter SQL nulls at the original input boundary. The pin used recursive json_tree for scalar constructors, so `jsonArray(ja).absentOnNull()` leaked three extra members. Its ordered, limited query in the example returned `[null,1,2]`. Require `[[1,2,3]]` and `[1,2]`. Apply omission **after** the child limit. Keep the caller's aggregate FILTER in conjunction with omission. The following control uses pre-encoded JSON values and returns `[null,true,[1,2,3]]`.

```sql
WITH args(i,j) AS (VALUES (1,'null'),(2,NULL),(3,'true'),(4,'[1,2,3]'))
SELECT json_group_array(json(j) ORDER BY i) FILTER (WHERE j IS NOT NULL)
FROM args;
```

For JsonTable and JsonbTable the pin exposes a document and string path, or two fields. A chain such as `jsonTable(ja,inline("$[*]")).column("n").forOrdinality().column("v",INTEGER).path("$")` renders unsupported JSON_TABLE syntax. For an array iterate json_each at the array's path, map the integer key to one-based ordinality, and apply typed column paths relative to each element. Use atom for scalar SQL values and type to distinguish Boolean, JSON null and a missing outer row. Re-encode nested JSON before applying another path. For json_tree preserve parent links within the invocation. Do not treat internal traversal IDs as stable keys. Probe jsonb_each and jsonb_tree separately.

```sql
WITH src(id,doc) AS (VALUES (1,'[1,null,3]'),(2,'[]'))
SELECT src.id, e.key+1, e.type, e.atom
FROM src LEFT JOIN json_each(src.doc) AS e ON 1
ORDER BY src.id,e.key;
```

Expect `(1,1,'integer',1), (1,2,'null',NULL), (1,3,'integer',3), (2,NULL,NULL,NULL)`. Test empty input, missing paths, object members and nested arrays separately.

### Nested record shape

```java
ctx.select(id, multiset(select(x).from(b).where(p.eq(id)).orderBy(x)).as("xs"))
   .from(a).orderBy(id).fetch();
```

```csharp
await ctx.Select(id, Multiset(Select(x).From(b).Where(p.Eq(id)).OrderBy(x)).As("xs"))
    .From(a).OrderBy(id).FetchAsync();
```

The reference probe and this direct control agree on the logical children.

```sql
SELECT a.id,(SELECT json_group_array(json_array(x) ORDER BY x)
             FROM b WHERE b.p=a.id)
FROM a ORDER BY a.id;
```

| Parent | Nested rows |
| --- | --- |
| 1 | `[[1],[2],[2]]` |
| 2 | `[[null]]` |
| 3 | `[]` |

Use an explicit hex codec with a separate null branch for binary cells. Test zero-length blobs, nested collections inside collections, duplicate labels, integers beyond the JS safe range, deep nesting, truncated JSON and result size limits. A host may return the payload as text for direct .NET parsing. Compare unordered multisets by typed element multiplicities, including nested values. Never compare their raw JSON strings as bags. Preserve explicit output order by including child sort keys in the aggregation order where legal. A single fetch must not issue one query per parent.

Budget hidden slots and constructor arguments. A [Durable Object](https://developers.cloudflare.com/durable-objects/platform/limits/) documents 32 function arguments, so a 17-pair JSON object cannot use one 34-argument constructor there. [D1](https://developers.cloudflare.com/d1/platform/limits/) documents 127. Use a tested representation preserving order, duplicate keys, nulls and types or return a capability error before dispatch. Passing a probe on a permissive local emulator cannot relax the published bound.
