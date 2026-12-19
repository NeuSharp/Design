# Typed expressions, predicates and nested collections

Each entry in the [member inventory](../surface/api.tsv) for a [column expression](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/) or [predicate](https://www.jooq.org/doc/3.21/manual/sql-building/conditional-expressions/) needs a node or an explicit alias to one, ordered operands, accepted types, output type and nullability, precedence, determinism, required host functions, lowering and acceptance vectors. Generate field methods and Dsl factories from the same definitions. Test the static, instance, scalar-value, field, subquery, vararg, collection and dynamic-degree forms that exist upstream. Give every overload a compile case. Reuse execution vectors only for equivalent lowerings.

All values below use the [shared fixture and reference protocol](queries.md). Preserve [SQLite operator rules](https://sqlite.org/lang_expr.html) and SQL UNKNOWN through projection, CASE, filtering and row decoding.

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
| Temporal | Follow [SQLite time values and modifiers](https://sqlite.org/lang_datefunc.html). Keep date, time, timestamp, offset and instant codecs distinct. Use numeric casts on strftime fields, Sunday-based day = %w + 1, ISO day = ((%w+6)%7)+1. Test Sunday, leap days, month overflow, negative durations, subsecond precision, explicit offsets, UTC and epoch ranges. DateDiff follows the argument order end minus start. The probe returned 1 for 2020-02-29 vs 2020-02-28. Gate later modifiers and formats by result probes. |
| Context and volatile values | Java rendered the empty string for CurrentCatalog, CurrentSchema and CurrentUser. Keep those values distinct from Worker identity. Test random number range and UUID version/variant via invariants. Rewrites must preserve evaluation count. No folding or duplication of random, clock or unknown functions. |

## Aggregation and analytics

Use [SQLite aggregates](https://sqlite.org/lang_aggfunc.html) with the proper order of arguments, aggregate-local ORDER BY, FILTER, then OVER. Keep the separate OVER ordering in [window expressions](queries.md). Validate unsupported combinations before issuing SQL.

- Count rows versus non-null values, DISTINCT, CountLarge, Sum, Avg, Min, Max, AnyValue, ApproxCountDistinct, Boolean aggregates and Every need empty, all-null and mixed input vectors. On `b` the Java probe gave `count(*)=5`, `count(distinct p)=2`, `anyValue(p)=1` via MIN, exact approximate distinct count 2, BoolAnd/BoolOr of `x>0` as 0 and 1 via CASE with unknown mapped to 0, and sum 13. Preserve the reference Boolean treatment separately from ordinary three-valued predicates. For count distinct over multiple values, deduplicate a tuple projection in a derived relation. Never serialize keys with a delimiter.
- For ListAgg, StringAgg and GroupConcat render `group_concat(x, '|' ORDER BY x)` when ordered. In the Java probe `groupConcat(x).orderBy(x).separator("|")` placed the separator after the order key and returned `1,2,2,8`. Require the independent control result `1|2|2|8`. DISTINCT with a custom separator requires pre-deduplicating in the same group after FILTER. Test values containing commas, missing rows and nulls.
- For bit aggregates evaluate each bit over non-null inputs with MIN, MAX or parity, reconstruct using bitwise OR and guard empty input. Apply FILTER, DISTINCT and window frames consistently. Never duplicate expensive or volatile arguments per bit. Preserve a negative result at the highest bit.
- Product needs separate counts for non-null values, zeros and negative values. The empty group returns NULL, a zero factor gives zero, otherwise apply the parity sign to the exponentiated sum of logarithms of absolute real values. Deduplicate signed inputs before taking absolute values. Test `[-2,2,2,NULL]` giving approximately -8 or -4 with DISTINCT. Use a declared precision and range policy.
- Probe the [percentile module](https://sqlite.org/percentile.html) by function and argument order. For an independent numeric control, filter out nulls and rank values by the requested order. Interpolate adjacent values around zero-based position `p*(count-1)` for continuous percentiles. For the SQLite discrete function take the lower position. Test empty groups, ties, endpoints and p=0.5 over `[1,2,5,9]`, yielding 3.5 continuous, 2 discrete. Distinguish SQLite's discrete convention from ordered-set functions using the first cumulative fraction at least p. Test p=0.3 to separate the two.
- Use real-valued arithmetic for variance, covariance, regression, ratio-to-report and analytic distributions. For regression filter to pairs where both x and y are non-null. Compute count, means, centered sums Sxx, Syy, Sxy, then slope Sxy/Sxx and intercept meanY minus slope times meanX. Guard zero divisors, sample size and constant dependent values in R². Test `VarPop(x)=7.6875` on the fixture and near-equal large inputs against an independent high-precision calculation. Aggregate windows need equivalent partition/frame handling. Compare counts exactly, floating values with the declared test tolerance.
- Implement row number, rank, dense rank, percent rank, cumulative distribution, NTILE, lag, lead, first/last/nth value with native windows. Exercise tied keys, default versus full frame, missing offset and a real null at a valid offset. Do not replace a real null with the offset's default.

## JSON, JSONB and MULTISET

Map the [jOOQ JSON families](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/json-functions/) to [SQLite JSON functions](https://sqlite.org/json1.html). Track SQL NULL, absent path, JSON null, JSON text and JSONB blob separately.

1. Encode paths as data. Use `json_type(doc,path) IS NOT NULL` for existence. On `{"k":null}`, path `$.k` exists and extraction returns SQL NULL. Preserve JSON via `->`, scalar storage via `->>` or `json_extract`, and explicit TEXT conversion when the API promises text. Exercise object attributes with punctuation, array indices, missing values, malformed input and paths. Validate index syntax against the active version.
2. Map JsonArray, JsonObject, key/value entries and their aggregates to JSON constructors with explicit SQL-null handling. Omit absent members without deleting real JSON nulls. Preserve duplicate array elements, aggregate order and FILTER. Use `json(...)` to re-mark encoded children crossing a subquery boundary. Re-quoting a nested document yields the wrong type. Use `json_each` for keys, `json_tree` for recursive structure, and test insert, set, replace and remove for present and missing paths.
3. Probe each JSONB operation. Keep SQLite binary JSON opaque to the host. Convert explicitly at the boundary when the API represents textual JSON. Do not pass arbitrary blobs to JSON constructors. A host without one binary function may use an equivalent validated text operation plus conversion if representation and errors are preserved.
4. For [Multiset](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/multiset-value-constructor/) compile a correlated child projection with stable positional aliases. Retain its ordering, limits and distinctness. Aggregate arrays of values in the child query, use an empty array for no child rows and decode into the generated nested record shape. MultisetAgg aggregates the current group. An outer join's synthetic null row remains a row unless the caller filters it out.

Keep JSON Merge Patch separate from path edits. Patching `{"k":1,"a":[1]}` with `{"k":null,"a":[2]}` removes k and replaces the whole array, yielding `{"a":[2]}`. Reject invalid documents using the same error policy on all executors.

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
