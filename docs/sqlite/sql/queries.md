# Query expressions, joins and result shape

The public chain follows the [jOOQ SELECT API](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/) and the [per-member inventory](../surface/api.tsv). Use [SQLite SELECT semantics](https://sqlite.org/lang_select.html) for execution. A method's presence in a Java interface, its support annotation, the SQL rendered by the open-source artifact and the result returned by SQLite are four separate assertions. Record all four for each mapped overload. A valid SQLite chain stays a requirement even if an individual Java reference case needs an independent oracle.

## Reusable test database

Reset this fixture before each case in the four SQL chapters. Small integers deliberately fit all transports. Create the same data independently on each backend. Bind values through the product in its acceptance run. The literal form below is the independent control.

```sql
CREATE TABLE a(id INTEGER PRIMARY KEY, n TEXT);
INSERT INTO a VALUES (1,'aa'),(2,'bb'),(3,NULL);
CREATE TABLE b(p INTEGER, x INTEGER);
INSERT INTO b VALUES (1,2),(1,2),(1,1),(2,NULL),(NULL,8);
```

For Java probes use `using(SQLDialect.SQLITE)`, `a = table(name("a"))`, `b = table(name("b"))`, `id = field(name("a","id"), INTEGER)`, `p = field(name("b","p"), INTEGER)`, `x = field(name("b","x"), INTEGER)` and `n = field(name("a","n"), VARCHAR)`. For C# examples use static imports from `Dsl`. Map id to `Field<long>`, p and x to `Field<long?>`, n to `Field<string?>` and `SqlDataType.Integer` to a signed 64-bit SQLite integer descriptor. In production tests run both generated tables and dynamically declared typed tables. Ordered examples specify the sort explicitly. Compare other results as bags including duplicates, storage classes and SQL nulls.

Research used the [jOOQ OSS 3.21.10 binary and sources](https://repo.maven.apache.org/maven2/org/jooq/jooq/3.21.10/) with GraalVM JDK 25.0.5.1, reactive-streams 1.0.4, r2dbc-spi 1.0.0.RELEASE and jakarta.xml.bind-api 4.0.2. Capture `renderInlined(q)`, `render(q)` and `extractBindValues(q)`. Observations below concern rendering and running the inlined SQL in separate local SQLite databases. They establish no Cloudflare, C# or JDBC driver result. The independent control engines were the [3.45.0 amalgamation](https://www.sqlite.org/2024/sqlite-amalgamation-3450000.zip) built with FTS5 and math enabled, and SQLite 3.55.0 from Python's sqlite3 module. The floor follows `org.jooq.SQLDialect.SQLITE` in this source release. Require actual preparation and result checks on each host, including optional modules.

## Select shape and nested scopes

1. Preserve select entry points `Select`, `SelectDistinct`, `SelectFrom`, `SelectOne`, `SelectZero`, `SelectCount`, `SelectCountLarge` and the mutable `SelectQuery` API. A generated single-table projection materializes its record. Explicit fields preserve order and degree. An empty dynamic select list resolves via the source asterisk or the source-free constant projection. Keep table-as-field and row-as-field as **one logical field** with a child projection map.
2. Allocate each query block its own symbol scope. A base name, its two aliases in a self-join, and a same-named CTE are separate symbols. Resolve columns in the nearest visible scope. Allow correlated references in scalar, row, EXISTS, IN and nested collection subqueries. A sibling derived table cannot capture its neighbor. A table-valued function can consume preceding columns. Diagnose ambiguous unqualified references before rendering whenever schema metadata is available.
3. Expand known `Asterisk()`, `table.Asterisk()`, exclusions and table records using ordered visible columns. Exclude virtual-table hidden columns, preserve visible generated columns. With unknown metadata keep a raw star only for a dynamic result that can consume physical ordinals. A transformation requiring explicit names must get a shape or fail before execution. Never key a joined row by labels alone.
4. Assign collision-free physical aliases by ordinal before wrapping a query. Preserve public labels, source identity, type, converter, nullability and child boundaries separately. Keep private ordering, grouping and window slots out of the mapper. Use a derived projection or a named CTE to implement `As("t", "v", "n")`. SQLite rejects a derived table suffix such as `AS t(v,n)`. The Java probe for aliased VALUES used a zero-row header plus `UNION ALL`. Verify text collations and affinity before using such a header.
5. A scalar subquery must have one column. On SQLite no row yields null and multiple rows yield the first row. Test explicit ordering and limit for deterministic selection. A row subquery checks arity and uses a row comparison or a multi-column assignment. A projected nested row flattens to consecutive physical fields. Preserve a nullable match discriminator for an optional nested record whose payload can be entirely null.

## Joins and tables

Both `a.LeftSemiJoin(b).On(...)` and the select-step form must compose as [joined tables](https://www.jooq.org/doc/3.21/manual/sql-building/table-expressions/joined-tables/). Bind keys and aliases on the join tree before lowering.

```java
ctx.select(id).from(a).leftSemiJoin(b).on(p.eq(id)).orderBy(id).fetch();
```

```csharp
await ctx.Select(id).From(a).LeftSemiJoin(b).On(p.Eq(id)).OrderBy(id).FetchAsync();
```

| Construct | Lowering and acceptance rule |
| --- | --- |
| Inner, left, right, full, natural and cross joins | Use native operators on the baseline. Preserve parentheses and operand order, especially a right subtree containing an outer join. Do not commute explicit CROSS JOINs. Keep ON predicates local. Left join gives five rows and full join gives six for `id=p`, including the orphan with `x=8`. |
| ON, AND, OR, USING, NATURAL | Resolve USING once per column pair. Unqualified star suppresses the duplicate right key, qualified stars preserve both. A full join's common key must also represent right-only values. NATURAL uses all shared visible names, including the zero-common-name case. Test collations with different left and right column definitions. |
| OnKey, implicit paths, table filters | Resolve an explicit foreign key or exactly one relation including every component. Ambiguous paths require a selected key. Deduplicate only paths with identical aliases, join type and filter. Place nullable to-one paths on a left join by default. A filter attached to the nullable input belongs inside that relation or in its ON clause. Test a parent with no child. |
| Left semi and anti | Lower to correlated EXISTS and NOT EXISTS. Preserve left multiplicity. Inside an outer join constrain the relevant operand in place, e.g. wrap it in a derived table. Hoisting to an outer WHERE can erase unmatched parents. Probe returned `[1,2]` and `[3]`. An unrelated null in `b.p` must leave the anti result intact. |
| DivideBy, On, Returning | Select distinct candidate fields from an outer alias of the dividend. Reject candidates for which a divisor row exists with no matching inner dividend row correlated by all candidate fields. Use ordinary key equality as in the Java implementation. Empty divisor returns every distinct candidate. Test nullable candidates separately. |
| VALUES, UNNEST and WithOrdinality | Preserve array order explicitly with a one-based ordinal. Use VALUES for bound arrays or a typed zero-row SELECT for empty input. Supply a column list via a CTE. For `json_each` on an array use integer key plus one. Ordinality over an unordered relation uses `row_number() over ()` and promises no stable row order. |
| Table functions, APPLY and LATERAL | `json_each(a.json)` and `json_tree` may read the left row. Lower a left-preserving function join with `ON 1`. Independent APPLY operands can use CROSS or LEFT JOIN. Require a proven equivalent for correlated derived tables, such as an ordered scalar lookup joined by a unique key. Generic CROSS APPLY rendered illegal SQLite in the probe. Reject unproved correlations and vendor join hints. |
| Hierarchies, locks and physical hints | Expose recursive CTEs for hierarchy traversal. Do not emit CONNECT BY, FOR UPDATE, FOR SHARE, NOWAIT or SKIP LOCKED. Row locks have no SQLite equivalent. A local write transaction has different semantics and requires its own explicit call. |

## WITH and set algebra

Follow [SQLite WITH](https://sqlite.org/lang_with.html). Give each definition an ordered field list, references to previous definitions and optionally a self-reference. Register the recursive header before resolving its body. Validate matching degree, an anchor preceding recursion and one reference to the recursive table in the FROM of each recursive arm. Disallow aggregates and windows in the recursive arm. Preserve `UNION` duplicate elimination versus `UNION ALL`, recursive queue ordering, bound limits, materialization hints and nesting. No implicit depth cutoff may truncate a result. Supply an explicit limit or cycle condition for cyclic test inputs. A CTE body is a SELECT, even when its consuming statement writes.

```java
var v = field(name("g", "v"), INTEGER);
ctx.withRecursive("g", "v").as(select(inline(1)).unionAll(
    select(v.add(2)).from(name("g")).where(v.add(2).le(4))))
   .select(v).from(name("g")).orderBy(v).fetch();
```

```csharp
var v = Field(Name("g", "v"), SqlDataType.Integer);
await ctx.WithRecursive("g", "v").As(Select(Inline(1L)).UnionAll(
    Select(v.Add(2L)).From(Name("g")).Where(v.Add(2L).Le(4L))))
    .Select(v).From(Name("g")).OrderBy(v).FetchAsync();
```

Expect `[1,3]`. For `GenerateSeries` use an inclusive endpoint test on the **next** value, guard direction on the seed, prevent integer overflow and reject a zero step. An expression-valued zero step must terminate with a defined invalid-input outcome. Test `(1,4,2)`, `(4,1,-2)`, `(4,1,2)` and equal endpoints. The reference implementation checks the current value against the upper bound, which can overshoot on non-divisible steps. Never run an unbounded negative-step reference as a test.

For compound queries preserve the actual binary expression tree. SQLite associates left to right. Wrap nested right children, arm-local sort/limit/offset or inner WITH in `SELECT ... FROM (...)` as needed. Normalize all arms to equal logical and physical degrees. Keep the first arm's labels and the resolved collation. Do not inject coercions that change SQLite's duplicate comparisons. Order the whole compound by output columns, or wrap once before applying a computed order expression. On the fixture the first id ascending UNION ALL the first x descending, each with its own limit, yields the bag `{1,8}`.

Use native UNION, UNION ALL, INTERSECT and EXCEPT. For the additional `IntersectAll` and `ExceptAll` forms, Java rendered unsupported keywords. Number duplicates in both inputs with `row_number() OVER (PARTITION BY ...)` using the same resolved comparison collations. Match every component with affinity removed, e.g. `+l.v IS +r.v`, and match occurrence numbers. Use an inner join for intersection and a left join with a missing right occurrence for difference. Project only original left slots. For `b.x` against `a.id` require `{1,2}` and `{2,8,NULL}`. Include `1`, `1.0`, `'1'`, blobs, nulls and NOCASE text in differential tests. Require a known comparison contract before this rewrite.

## Aggregates, windows and post-filtering

Apply logical stages in order. Resolve source and WHERE, grouping and HAVING, windows, QUALIFY, projection and distinctness, then the enclosing compound or final ordering and pagination. Preserve predicates introduced by each stage within its own scope. See [window functions](https://sqlite.org/windowfunctions.html) and [expression lowering](expressions.md).

- For an aggregate without grouping preserve its one group even on empty input. The Java probe used a synthetic group for HAVING. On the control query `SELECT count(*) FROM a WHERE 0 HAVING count(*)=0` SQLite returns `[0]`. Adding `GROUP BY (SELECT 1)` loses that row. For an explicit empty grouping set without any aggregate introduce a hidden count and project it away. Preserve SQLite bare-column behavior and flag nondeterministic cases in test oracles.
- GROUPING SETS, ROLLUP and CUBE require independent lowering beyond native syntax. Enumerate the grouping sets in order with duplicates. For each, project typed nulls for omitted keys and a grouping bit for each omission, rightmost key least significant. Apply HAVING per arm, combine using UNION ALL, then apply outer windows, filters and ordering. Preserve the grand total for empty input. Avoid repeated volatile source evaluation. Reject expansion before constructing an oversized tree. On `b`, grouping by `(p)`, `(x)`, `()` gives 3 + 4 + 1 rows, with distinguishable real and subtotal nulls.
- Keep named WINDOW definitions, chaining, partitioning, collation, order, frame type, endpoints and EXCLUDE. Validate frame ordering and RANGE offset's single sort key. Only aggregate windows take FILTER. SQLite rejects DISTINCT in a window aggregate. Rewrites must prove frame and duplicate semantics. Rank over `x DESC` within `p=1` gives `1,1,3`. Counting with `ORDER BY x GROUPS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW EXCLUDE TIES` gives `1,2,2` in ascending order.

```java
ctx.select(p, x).from(b)
   .qualify(rank().over(partitionBy(p).orderBy(x.desc())).le(1))
   .orderBy(p, x).fetch();
```

```csharp
await ctx.Select(p, x).From(b)
    .Qualify(Rank().Over(PartitionBy(p).OrderBy(x.Desc())).Le(1))
    .OrderBy(p, x).FetchAsync();
```

The [QUALIFY manual](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/qualify-clause/) shows a SQLite transformation. The OSS artifact threw a commercial-transformation error for this chain despite a SQLite annotation on `SelectQualifyStep.qualify(Condition)`. Implement the rewrite independently. Compute the predicate as a private inner expression, filter its alias in a wrapper, remove private slots before DISTINCT, and remap outer ordering by symbol. Resolve a reference to an existing window alias in a further scope to avoid illegal same-level alias references. Verify this control directly.

```sql
SELECT p,x FROM (
  SELECT p,x,rank() OVER (PARTITION BY p ORDER BY x DESC) AS k FROM b
) AS q WHERE k<=1 ORDER BY p,x;
```

Expect `(NULL,8),(1,2),(1,2),(2,NULL)`. For [DistinctOn](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/select-clause/select-clause-distinct-on/) compute `row_number()` partitioned by its keys using its supplied order, keep row one in an outer block, then apply final order and limit. The same sort with DISTINCT ON p keeps one of the identical `(1,2)` rows. Test a user column named `rn` and a QUALIFY predicate combined with DISTINCT and LIMIT.

## Pagination and budgets

- Use bound LIMIT and OFFSET. Offset alone can use `LIMIT -1 OFFSET ?`. Preserve jOOQ's `Limit(offset, count)` argument order when emitting `LIMIT count OFFSET offset`. Recompute bind order from the final tree.
- [Seek, SeekAfter and SeekBefore](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/seek-clause/) require the ordered tuple's degree and types. Use a strict row comparison only for uniform direction with non-null keys and compatible collations. Otherwise expand a lexicographic disjunction. For each key compare the explicit null rank first, then the non-null value in that direction. Prefix equality uses null-safe equality. Reverse **both** the null-bucket comparison and the value comparison for Before, then retain the requested output order and limit. Resolve grouped or compound seeks against the resulting relation. A total order with a unique final key is required for stable page walks. On `ORDER BY p ASC,x DESC`, seeking after `(1,2)` on non-null p gives `(1,1),(2,NULL)`. Include the null-p row last when ordering p NULLS LAST.
- For each cursor in a sorted control containing null and duplicate keys, compare the entire strict prefix and suffix with SeekBefore and SeekAfter. Cross ASC and DESC on both the nullable column and unique tie-breaker with both explicit null orders. Use the sorted control as the expected result for deprecated Before. Implement the nearest previous page separately by inverting **all** order components, seeking after, taking the limit and restoring output order.
- Treat WithTies as an additional lowering. The Java probe for descending x with limit one lost its ordering and emitted a plain LIMIT. Compute both row number and rank over the requested order in a single wrapper after distinctness. For positive count retain `row_number > offset AND rank <= offset + count`, check overflow and order by row number. Count zero returns zero rows. Offset one, count one on descending x yields two 2s. Require an order.
- As a separate extension define Percent for an integral percentage 0 through 100 of the rows left after offset. Derive `remaining=max(count(*) OVER () - offset, 0)`. Compute the count rounded up using quotient and remainder to avoid multiplication overflow. Apply the same row number and optional tie logic. Test zero, an empty relation, 50% of three rows giving two, and 100% with an offset larger than the row count. Upstream marks Percent for H2 only, so keep this rule separate from SQLite parity evidence.
- Check budgets after every expansion, including hidden columns, repeated binds and compound arms. [D1](https://developers.cloudflare.com/d1/platform/limits/) allows five terms per compound SELECT. [Durable Objects](https://developers.cloudflare.com/durable-objects/platform/limits/) have their own limits. Prefer VALUES for homogeneous literal rows. Never split a sorted, recursive, distinct, grouped or paged result into separate client requests to evade a limit. Test an exact-limit and a one-over-limit case per host.
