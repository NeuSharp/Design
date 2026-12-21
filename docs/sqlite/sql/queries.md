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

### Dynamic construction

Use the same binder for [dynamic lists and optional parts](https://www.jooq.org/doc/3.21/manual/sql-building/dynamic-sql/), generated overloads and [SelectQuery](https://www.jooq.org/javadoc/3.21.x/org.jooq/org/jooq/SelectQuery.html). Exercise detached, attached and WITH-prefixed factories where declared.

* `SelectFrom(t)` starts at the WHERE step with the source record type. To add a join, supply the joined table up front or start with `Select(...).From(t)`. Repeated `Select` appends fields in call order and can widen to dynamic degree. `Select()` alone renders `SELECT 1`. Explicit [Dual()](https://www.jooq.org/doc/3.21/manual/sql-building/table-expressions/dual/) is a one-row relation with one text field DUMMY equal to `'X'`.
* Snapshot each enumerable once. `GetQuery()` yields a separately editable builder in C#. Append projections, sources, grouping keys, window definitions, distinct-on keys, ordering and cursor components. Apply the last limit and offset independently. `SetDistinct` sets a flag. `AddConditions`, `AddHaving` and `AddQualify` each maintain a separate predicate tree. A collection uses its supplied operator internally and against the previous group, defaulting to AND. Preserve call order for mixed AND, OR, negation and EXISTS variants.
* Remove optional parts before validating references or numbering binds. In the probe, `select(id,noField(n)).from(a).leftJoin(noTable()).on(p.eq(id).and(x.gt(3))).where(noCondition()).orderBy(noField()).limit(noField(INTEGER))` retained only id and a null slot from a, with zero binds. A real join still needs a valid join condition. Keep an explicit empty grouping set distinct from an absent clause.

The following builder yielded id 3 with slots `[1,1,2,2,1]`. Compare the equivalent fluent predicate `id.Gt(1L).Or(id.Eq(1L)).And(id.Ne(2L))`. A later edit must leave a previously captured subquery unchanged.

```java
var q = ctx.selectQuery();
q.addSelect(id);
q.addFrom(a);
q.addConditions(id.gt(1));
q.addConditions(Operator.OR, id.eq(1));
q.addConditions(id.ne(2));
q.addOrderBy(1);
q.addLimit(8);
q.addLimit(1, 2);
```

### Result and effect boundaries

* Support [aliased joins](https://www.jooq.org/doc/3.21/manual/sql-building/table-expressions/aliased-tables/aliased-join-tables/) and [derived column lists](https://www.jooq.org/doc/3.21/manual/sql-building/table-expressions/aliased-tables/derived-column-lists/) across `As`, `AsTable` and `Table(select)`. Alias the whole joined output after resolving USING. Hide operand qualifiers outside the wrapper. For a known table degree, fill omitted aliases from the remaining field names and ignore excess aliases per `Table.as`. Both `asTable("r","v")` and `asTable("r","v","k","z")` over `select(id,n).from(a)` returned two columns, named (v,n) and (v,k) respectively. CTE headers still require matching arity. Allocate stable aliases for anonymous derived tables. A local variable alone introduces no SQL alias. Test the same label on two columns by ordinal and by field identity. With the untyped fixture table, Java emitted illegal `* EXCEPT (...)` for `asterisk().except(n)`. Expand from known metadata or request the missing shape.
* Bind [Table.Rowid()](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/table-columns/system-table-columns/) to the exact table occurrence. Represent the [SQLite row locator](https://sqlite.org/rowidtable.html) as a signed 64-bit value, nullable after null extension. Use an unshadowed `rowid`, `_rowid_` or `oid` spelling or a verified INTEGER PRIMARY KEY alias. Fail when no locator is accessible, including WITHOUT ROWID and derived sources lacking a projected locator. Keep a real column named rowid addressable separately. Do not cache a synthetic locator as a persistent key.
* Support a SELECT on the left of comparisons, BETWEEN, IN, distinctness and quantified predicates through the [row and scalar rules](expressions.md). For `Select.IsNull()` and `IsNotNull()` use native scalar tests at degree one. For higher degrees reproduce the OSS `SelectIsNull` and `SelectIsNotNull` tests over the completed derived result. Count rows with every component null or every component non-null respectively and test that count for equality to one. Both tests are false on zero rows and on the single mixed row (2,NULL). For `select(p,x).from(b).orderBy(x.desc()).limit(2)` exactly one row passes the all-non-null test. Keep any limit inside the counted query.
* [Into(table)](https://www.jooq.org/javadoc/3.21.x/org.jooq/org/jooq/SelectIntoStep.html) and `SetInto` create a table. Mark the root as a schema operation, pass the complete source to [CREATE TABLE AS](ddl.md) and disallow nesting or reading it as a rowset. The probe `select(id.as("z")).into(table(name("snap"))).from(a).where(id.lt(3)).orderBy(id)` created snap with one column z and rows 1 and 2. Verify the bind, resulting schema and refusal on a read-only executor.
* [WithReadOnly](https://www.jooq.org/javadoc/3.21.x/org.jooq/org/jooq/SelectForUpdateStep.html) and `SetWithReadOnly` mark a read-only relation. SQLite [views](https://sqlite.org/lang_createview.html) already reject direct writes absent INSTEAD OF triggers. Preserve the query and prevent targeting the marked relation for DML. This flag confers no connection-level protection. Java rendered `select(x).from(b).withReadOnly()` with an empty `UNION SELECT NULL WHERE 1=0` arm. Both engines lost one 2. Require all five cells `{NULL,1,2,2,8}` in C#. Do not emulate WITH CHECK OPTION with this flag.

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

### Join scope and path resolution

1. Attach a step join to the last FROM item. In `From(a,b).LeftJoin(c)` preserve the subtree `a, (b LEFT JOIN c …)` when other outer joins are present. Bind its ON expression against the two operands and legal outer references. Check `Join(table, JoinType)` at freeze time when the type is dynamic. The OSS probe silently dropped `join(b,JoinType.JOIN)` without ON. Reject that incomplete join and an ON attached to a NATURAL join. Cross-test `AddJoin`, `AddJoinUsing` and `AddJoinOnKey` against both fluent forms.
2. A generated [explicit path](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/from-clause/explicit-path-join/) supplies the FK condition and may add a predicate to it. For [implicit to-one paths](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/from-clause/implicit-join/) use INNER for a mandatory relationship and LEFT for a nullable one. Nest the next mandatory hop inside its nullable parent. Share prefixes by root occurrence, direction, FK identity, alias, policy and filter. A genuinely [to-many inverse path](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/from-clause/implicit-to-many-join/) outside an explicit scope fails by default. A unique inverse can use LEFT. Honor the two implicit join settings independently, including forced INNER, LEFT, rejection and scalar lookup with proven cardinality.
3. In a [correlated path](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/from-clause/implicit-path-correlation/) rooted in an outer occurrence, put the FK correlation in the inner block. With the relation `b.p → a.id` declared, selecting each id and its child count gives `(1,3),(2,1),(3,0)`. A correlated EXISTS for a child with x=2 keeps only id 1. `AsMultiset` and `Multiset` retain both copies. An explicit child join may produce multiple rows per parent. No implicit join may introduce this fanout under the default policy.
4. Keep [Table.Where and its EXISTS variants](https://www.jooq.org/doc/3.21/manual/sql-building/table-expressions/inline-derived-tables/) on their input when moving them changes preservation. `a FULL JOIN (SELECT * FROM b WHERE x<2) f ON f.p=a.id` returns `(id,p,x)` values `(1,1,1),(2,NULL,NULL),(3,NULL,NULL)`. Moving the predicate to ON resurrects filtered right rows. For `l(k)={1,2}`, `r(k)={2,3}`, `SELECT *,l.k,r.k FROM l FULL JOIN r USING(k) ORDER BY 1` gives `(1,1,NULL),(2,2,2),(3,NULL,3)`. Also compare two (id,n) aliases with `Table.Eq` and `Ne` as row comparisons. Equality matches only two pairs because the third name is NULL.

For `OnKey` and generated paths use the [parent key's affinity and collation](https://sqlite.org/foreignkeys.html) on every pair. With TEXT primary keys '1' and '01' and INTEGER child 1, the ordinary equality used in OSS `JoinTable.onKey0` joins both parents. `parent.k = (+child.k)` removes the [child expression's affinity](https://sqlite.org/datatype3.html) and finds only '1' on both controls. Preserve explicit `On` comparisons exactly. Verify a NOCASE parent with a BINARY child and a composite FK containing a NULL.

For `Table(record)`, record arrays and `Table(result)` bind a copy of each record's current values in field order. Retain converters and labels. `Table(collection)` and array overloads follow UNNEST. The [ordinality example](https://www.jooq.org/doc/3.21/manual/sql-building/table-expressions/with-ordinality/) requires checking the input form. OSS successfully lowered `unnest(new Integer[]{2,null,2}).withOrdinality().as("t","v","r")` via UNION ALL and a window. Require `(2,1),(NULL,2),(2,3)` ordered by r. Distinguish an empty typed input from one null element and from a row-producing function with unknown shape.

Treat `Hint`, `Option` and mutable counterparts as trusted SQL fragments in their declared positions. Test inert comments there. Reject unsupported vendor tokens, including STRAIGHT_JOIN, force/use/ignore index directives, partitioned outer joins, TABLESAMPLE and lock variants with OF or WAIT. Keep manual-only FOR XML and FOR JSON syntax separate from SQLite JSON expressions. Reject data change delta tables inside SELECT. An explicit RETURNING statement has separate [effect and result rules](mutations.md).

## WITH and set algebra

Follow [SQLite WITH](https://sqlite.org/lang_with.html). Bind both standalone named CTE objects and fluent `With(...).As(...).With(...)` definitions. Register headers before resolving bodies, including acyclic forward references. Reject duplicate names in one block, mutual recursion and mismatched header or arm degree. Preserve nested shadowing and bind order in declaration order. For `AsMaterialized` and `AsNotMaterialized` emit the corresponding planner hints. Assert rows and SQL without promising a particular evaluation count. A CTE body is a SELECT, even when its consuming statement writes.

Place all anchors before recursion. Each recursive arm must contain exactly one top-level FROM reference to itself and no nested self-reference, aggregate or window at that level. Use one consistent UNION or UNION ALL operator from the last anchor through the recursive arms. Prevent set-operation wrappers from burying the recursive reference. Keep queue ordering, LIMIT and OFFSET on recursion, separate from consumer pagination. No implicit depth cutoff may truncate a result. Supply an explicit limit or cycle condition for cyclic test inputs.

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

The following queue control returns `[1,2,4]`. Changing DESC to ASC returns `[1,2,3]`. With ASC and `LIMIT 3 OFFSET 1` expect `[2,3,4]` because the skipped root still generates children. With limit 10 the two paths to 4 both survive UNION ALL. Switching to UNION leaves one 4.

```sql
WITH RECURSIVE edge(u,v) AS (VALUES(1,2),(1,3),(2,4),(3,4)),
walk(k,d) AS (
  VALUES(1,0) UNION ALL
  SELECT e.v,w.d+1 FROM walk AS w JOIN edge AS e ON e.u=w.k
  ORDER BY 2 DESC,1 LIMIT 3
)
SELECT k FROM walk ORDER BY k;
```

For compound queries preserve the actual binary expression tree. SQLite associates left to right. Wrap nested right children, arm-local sort/limit/offset or inner WITH in `SELECT ... FROM (...)` as needed. Normalize all arms to equal logical and physical degrees. Keep the first arm's labels and the resolved collation. Do not inject coercions that change SQLite's duplicate comparisons. Order the whole compound by output columns, or wrap once before applying a computed order expression. On the fixture the first id ascending UNION ALL the first x descending, each with its own limit, yields the bag `{1,8}`.

Map `UnionDistinct`, `IntersectDistinct` and `ExceptDistinct` to the default SQLite operators. Preserve the left record type and positional mapping through a [set operation](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/set-operations/). Widen nullable readers where a contributing arm can supply NULL. A right-nested `selectOne().except(selectOne().except(selectOne()))` yields 1, while the left-nested tree yields no rows. Resolve outer ordering against compound output positions, including alternate arm labels accepted by SQLite. Wrap a trailing VALUES arm before attaching an ORDER BY or LIMIT.

Use native UNION, UNION ALL, INTERSECT and EXCEPT. For the additional `IntersectAll` and `ExceptAll` forms, Java rendered unsupported keywords. Number duplicates in both inputs with `row_number() OVER (PARTITION BY ...)` using the same resolved comparison collations. Match every component with affinity removed, e.g. `+l.v IS +r.v`, and match occurrence numbers. Use an inner join for intersection and a left join with a missing right occurrence for difference. Project only original left slots. For `b.x` against `a.id` require `{1,2}` and `{2,8,NULL}`. Include `1`, `1.0`, `'1'`, blobs, nulls and NOCASE text in differential tests. Require a known comparison contract before this rewrite.

## Aggregates, windows and post-filtering

Apply logical stages in order. Resolve source and WHERE, grouping and HAVING, windows, QUALIFY, projection and distinctness, then the enclosing compound or final ordering and pagination. Preserve predicates introduced by each stage within its own scope. See [window functions](https://sqlite.org/windowfunctions.html) and [expression lowering](expressions.md).

- For an aggregate without grouping preserve its one group even on empty input. The Java probe used a synthetic group for HAVING. On the control query `SELECT count(*) FROM a WHERE 0 HAVING count(*)=0` SQLite returns `[0]`. Adding `GROUP BY (SELECT 1)` loses that row. For an explicit empty grouping set without any aggregate introduce a hidden count and project it away. Preserve SQLite bare-column behavior and flag nondeterministic cases in test oracles.
- Support [grouping by a table](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/group-by-clause/group-by-tables/), by expressions and by one-based output index. Expand a table to the complete PK when that key guarantees functional dependence. Otherwise include all visible fields, including when a nullable primary key can repeat or a derived table has lost uniqueness. Resolve `GroupBy(Inline(1))` against the visible projection. A parameter valued 1 is a constant expression. Grouping `b` by p with `count(*)` and `sum(count(*)) OVER ()` ordered by position 1 gives `(NULL,1,5),(1,3,5),(2,1,5)`.
- GROUPING SETS, ROLLUP and CUBE require independent lowering beyond native syntax. Enumerate the grouping sets in order with duplicates. For each, project typed nulls for omitted keys and a grouping bit for each omission, rightmost key least significant. Apply HAVING per arm, combine using UNION ALL, then apply outer windows, filters and ordering. Preserve the grand total for empty input. Avoid repeated volatile source evaluation. Reject expansion before constructing an oversized tree. On `b`, grouping by `(p)`, `(x)`, `()` gives 3 + 4 + 1 rows, with distinguishable real and subtotal nulls.
- Expand ROLLUP to prefixes, CUBE to subsets and combinations to their Cartesian product. In the `GroupByDistinct` extension deduplicate the resulting key sets before evaluation. `((p),(p),())` yields seven rows on b by default and four with this option. A final SELECT DISTINCT could incorrectly merge real and subtotal NULLs. OSS printed invalid `GROUP BY DISTINCT` on SQLite.
- Keep named WINDOW definitions, chaining, partitioning, collation, order, frame type, endpoints and EXCLUDE. Validate frame ordering and RANGE offset's single sort key. Only aggregate windows take FILTER. SQLite rejects DISTINCT in a window aggregate. Rewrites must prove frame and duplicate semantics. Rank over `x DESC` within `p=1` gives `1,1,3`. Counting with `ORDER BY x GROUPS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW EXCLUDE TIES` gives `1,2,2` in ascending order.

Bind `Over()`, `Over(name)`, `Over(definition)` and `Over(specification)` in their query block. Test this [window chain](https://sqlite.org/windowfunctions.html#window_chaining) through both step families and `AddWindow`. The derived specification cannot add PARTITION BY, replace an existing ORDER BY or extend a framed base. Refer directly to a framed named window with `OVER w`. Copying it via `OVER (w)` fails.

```java
var w = name("w").as(partitionBy(p));
var u = name("u").as(w.orderBy(x).groupsBetweenUnboundedPreceding()
    .andCurrentRow().excludeTies());
ctx.select(x,count().over(u)).from(b).where(p.eq(1)).window(w,u).orderBy(x);
```

The counts are `[1,2,2]`. Compare EXCLUDE NO OTHERS `[1,3,3]`, CURRENT ROW `[0,2,2]` and GROUP `[0,1,1]`. Validate nonnegative constant offsets, integral for ROWS and GROUPS. Check endpoint categories including the implicit end CURRENT ROW. A start at 1 PRECEDING and end at 2 PRECEDING is legal and empty. Reject a start at UNBOUNDED FOLLOWING or end at UNBOUNDED PRECEDING. Keep native RESPECT NULLS and FROM FIRST behavior by omitting these defaults. Gate IGNORE NULLS, FROM LAST and aggregate-local ORDER BY inside a window on a proven rewrite. A named window does not order the final rows.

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

The `SelectDistinct(...).On(...)` spelling and `AddDistinctOn` share this lowering. Rank candidates for DISTINCT ON **after** QUALIFY. Changing the example predicate to rank > 1 and adding DISTINCT ON p must retain `(1,1)`. For ordinary DISTINCT, `SELECT DISTINCT x FROM (SELECT x,row_number() OVER (ORDER BY x DESC) rn FROM b) WHERE rn<=4 ORDER BY x DESC LIMIT 1 OFFSET 2` returns 1. Leaking rn into DISTINCT returns 2.

## Pagination and budgets

- Resolve `OrderBy(1)` and `AddOrderBy` indexes against one-based visible columns before introducing private slots. Reject out-of-range indexes. Map ordinals to the corresponding fields before reusing them in a window, where an integer is a constant. Preserve collations and explicit null placement. For [custom sort orders](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/order-by-clause/order-by-case/) compile a simple CASE with a null default. `SortAsc` assigns ranks from zero, `SortDesc` from list length down to one. Repeated keys use the last rank. `Sort(map)` uses supplied ranks and an empty map omits the key. On a, `orderBy(id.sortAsc(3,1),id)` returns `[2,3,1]` with binds `[3,0,1,1]`. SortDesc returns `[2,1,3]`.
- Accept numeric and field forms of both LIMIT and OFFSET, including `Offset(...).Limit(...)`. Preserve jOOQ's `Limit(offset, count)` argument order when emitting `LIMIT count OFFSET offset`. Recompute bind order from the final tree. The OSS offset-only probe supplied a limit of 2147483647. Use `LIMIT -1 OFFSET ?` for an unbounded suffix. For native pagination preserve SQLite's negative count (unlimited), negative offset (zero) and invalid NULL or non-integral value error. A current-row column is out of scope in LIMIT. Keep seek and offset mutually exclusive in the fluent API and reject a conflicting mutable request.
- [Seek, SeekAfter and SeekBefore](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/seek-clause/) require the ordered tuple's degree and types. Use a strict row comparison only for uniform direction with non-null keys and compatible collations. Otherwise expand a lexicographic disjunction. For each key compare the explicit null rank first, then the non-null value in that direction. Prefix equality uses null-safe equality. Reverse **both** the null-bucket comparison and the value comparison for Before, then retain the requested output order and limit. Resolve grouped or compound seeks against the resulting relation. A total order with a unique final key is required for stable page walks. On `ORDER BY p ASC,x DESC`, seeking after `(1,2)` on non-null p gives `(1,1),(2,NULL)`. Include the null-p row last when ordering p NULLS LAST.
- In a field-valued cursor, `NoField` occupies a position and skips that comparison, including its use in later prefixes. Retain the corresponding ORDER BY term. All skipped means no seek predicate. The probe `select(id,n).from(a).orderBy(n.asc(),id.asc()).seek(noField(n),val(1))` binds only 1, filters id > 1 and returns ids `[3,2]`. A typed null instead participates in the null ordering. Test forced row-comparison and redundant-leading-predicate settings only where they preserve the full comparison, including skipped components.
- For each cursor in a sorted control containing null and duplicate keys, compare the entire strict prefix and suffix with SeekBefore and SeekAfter. Cross ASC and DESC on both the nullable column and unique tie-breaker with both explicit null orders. Use the sorted control as the expected result for deprecated Before. Implement the nearest previous page separately by inverting **all** order components, seeking after, taking the limit and restoring output order.
- Treat WithTies as an additional lowering. The Java probe for descending x with limit one lost its ordering and emitted a plain LIMIT. Compute both row number and rank over the requested order in a single wrapper after distinctness. For positive count retain `row_number > offset AND rank <= offset + count`, check overflow and order by row number. Count zero returns zero rows. Offset one, count one on descending x yields two 2s. Require an order.
- As a separate extension define Percent for an integral percentage 0 through 100 of the rows left after offset. Derive `remaining=max(count(*) OVER () - offset, 0)`. Compute the count rounded up using quotient and remainder to avoid multiplication overflow. Apply the same row number and optional tie logic. Test zero, an empty relation, 50% of three rows giving two, and 100% with an offset larger than the row count. Upstream marks Percent for H2 only, so keep this rule separate from SQLite parity evidence.
- Check budgets after every expansion, including hidden columns, repeated binds and compound arms. [D1](https://developers.cloudflare.com/d1/platform/limits/) allows five terms per compound SELECT. [Durable Objects](https://developers.cloudflare.com/durable-objects/platform/limits/) have their own limits. Prefer VALUES for homogeneous literal rows. Never split a sorted, recursive, distinct, grouped or paged result into separate client requests to evade a limit. Test an exact-limit and a one-over-limit case per host.

## Winner selection before seeking

For a DISTINCT ON page, project private sort values and a deterministic tie key in a ranked inner query. Retain the winning row per partition. Apply the seek predicate on **that resulting relation**, then the outer order and limit. Preserve direction, null rank, collation and the total-order key both in the winner definition and where applicable in the page order. Strip the helpers last. Never remove a page anchor before selecting winners or compare it to the original unranked source.

The locked OSS 3.21.10 combination of DISTINCT ON, descending NULLS LAST, two ascending keys, SEEK and LIMIT rendered only the limit parameter in the 32 frozen page controls. Capture that rendering as a negative reference. The derived-winners control with the outer seek preserves the three anchor values. Compare exact subsequent keys and rebind the anchor independently. A page that starts again at the first partition fails even if its length is right.
