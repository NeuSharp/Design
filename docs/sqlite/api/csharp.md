# C# query surface

This is the proposed public contract for `Kx.Sqlite`. The parity reference is jOOQ OSS 3.21.10 with the SQLite dialect. Start with the [member inventory](../surface/README.md) when generating overloads. Read the [schema contract](codegen.md) for tables and [mapping contract](mapping.md) for terminal methods. A signature example describes a required consumer compile test.

## A query in both languages

Use an ordinary table named `user` with `id INTEGER PRIMARY KEY` and `name TEXT NOT NULL`. Bind the same integer in both runs. Compare the projection order, bound value and result rows.

```java
var rows = ctx.select(USER.ID, USER.NAME)
              .from(USER)
              .where(USER.ID.eq(id))
              .fetch();
```

```csharp
using Kx.Sqlite;
using static Demo.Generated.Tables;

static async Task<Result<Record2<long, string>>> Find(DslContext ctx, long id)
{
    return await ctx.Select(User.Id, User.Name)
        .From(User)
        .Where(User.Id.Eq(id))
        .FetchAsync();
}
```

Both `ctx.SelectFrom(User).Where(User.Id.Eq(id)).FetchOneAsync()` and `ctx.FetchOneAsync(User, User.Id.Eq(id))` return `Task<UserRecord?>`. `ctx.Select(User)` selects one nested table-valued item, `Record1<UserRecord>`. A projected table asterisk expands to individual columns. Preserve these distinctions for aliases, derived tables and RETURNING. jOOQ documents [projection type safety](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/select-clause/select-clause-type-safety/), [table records](https://www.jooq.org/doc/3.21/manual/code-generation/codegen-object-types/codegen-records/) and [row degrees](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/row-value-expressions/).

## Translating a public signature

1. Resolve the upstream declaring type, method descriptor, generic signature, nullability and annotations from the pinned artifact. Expand inherited members where callable. Group synonyms by meaning and preserve each callable spelling. Use PascalCase at the public surface. Keep SQL terms in chain order, including `SelectDistinct`, `OnKey`, `AndNotExists`, `OrderBy`, `SeekAfter`, `OnConflict`, `DoUpdate`, `ReturningResult` and `FetchSingle`. The inventory's `cs` candidate does not settle CLR signature collisions.
2. Map static construction on Java `DSL` to `Dsl`, importable with `using static Kx.Sqlite.Dsl`. `Dsl.Using(...)` returns a `DslContext` bound to one configuration. Mirror query factories on both entry points. Detached expressions compose freely. A detached statement can render and be passed to `ctx.FetchAsync(query)` or `ctx.ExecuteAsync(query)`. A terminal with no executor fails before I/O. A composed subquery never dispatches independently.
3. Map Java interfaces for query parts and stages to C# interfaces such as `IQueryPart`, `ISelectField<T>`, `ISelect<R>`, `IResultQuery<R>` and `ISelectSelectStep<R>`. Keep user-facing expressions as `Field<T>`, `Table<R>`, `Condition`, `Row2<A,B>` and peers. `RenderContext` is a visitor for one render. Expose no JDBC result, Java class token, JS handle or native statement in the shared signatures.
4. Translate Java bounded wildcards into interface constraints or dedicated overloads. Use invariant write targets. Replace `Class<E>` with an explicit generic argument and a generated or supplied mapper. Replace Java function types with typed delegates. Use `params` arrays and `IEnumerable<T>` variants for repeated arguments. Materialize input sequences exactly once in caller order. Snapshot blobs and collections.
5. Retain synchronous terminal names where execution is synchronous. Add `Async` and a final optional `CancellationToken cancellationToken = default` for asynchronous I/O. Since [C# requires params to be last](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/keywords/method-parameters#params-modifier), emit a tokenless `params` forwarding overload and an `IEnumerable<T>` overload with the final token. Supply fixed arities where required. Keep a zero-rest overload for cases such as `FetchAsync(User, ct)`. Reserve the token argument even when `object[]` is applicable. Collapse upstream `fetch` and `fetchAsync` onto one async implementation and keep the synchronous entry for local and synchronous Durable Object execution. A D1 sync call raises `CapabilityUnavailable` before dispatch. Never block on a Task. For a JVM-only resource or scheduler, specify the observable .NET equivalent in the parity record and test disposal, cancellation and error delivery.
6. For signatures which become identical after translation, record every upstream ID against one tested C# declaration if semantics agree. Split by a typed wrapper or a named overload when semantics differ. Require both compile fixtures and differential execution for SQLite-capable variants. A supported spelling cannot be closed by a `string` escape hatch or an exception stub.

The runtime targets `net10.0` and `net11.0` with SDK 11.0.101. Generated files and consumer signatures stay within the C# 14 and .NET 10 shared surface. Also compile using C# 15. The SharpFlare host must independently prove the same generated code works on its selected Worker target.

## Query types and stages

| Declaration or family | Contract |
| --- | --- |
| `ISelectField<T> : ISelectField` | A typed projection item. The non-generic parent extends `ISelectFieldOrAsterisk : IQueryPart`. An asterisk implements only the latter projection role. Each typed item supplies an ordered shape and a closed reader. |
| `Field<T> : ISelectField<T>` | Carries a SQLite type descriptor, null contract and codec. `As` changes label, `Cast` changes SQL, `Coerce` changes client type. Preserve the distinction in predicates and decoding. |
| `Condition : Field<bool?>` | SQL true, false and unknown. Combine via `And`, `Or`, `Not`, `AndNot` and equivalent predicate methods. `Eq` builds SQL. CLR equality never substitutes for a SQL predicate. |
| `Table<R> : ISelectField<R>` | A named table, alias, CTE, derived table or table expression with ordered fields. `TableField<R,T> : Field<T>` retains the binding of its owning table. |
| `ISelect<R> : IResultQuery<R>, ISelectOperand<R>` | A complete projection, usable as derived table, scalar query when degree one, set operand and row predicate operand. Query result type `R` is a reference type implementing `IRecord`. |
| `ISelectSelectStep<R>` and subsequent steps | Expose only legal next clauses. An incomplete `Join(table)` requiring `On` or `Using` has no fetch terminal. Completed stages implement the corresponding query interface. Preserve jOOQ's overloaded continuation choices. |
| `SelectQuery<R>`, `InsertQuery<R>`, `UpdateQuery<R>`, `DeleteQuery<R>` | Explicit mutable query model for dynamic construction with `AddSelect`, `AddFrom`, `AddConditions`, `AddValue` and family-specific setters. Freeze a copy on composition, rendering or dispatch. Validate the same rules as the fluent path before I/O. |

Build each fluent continuation as a new query snapshot. Branching one variable into two filters cannot leak a predicate to the other. The separate mutable API is single-owner. The dynamic idiom follows [jOOQ's dynamic SQL examples](https://www.jooq.org/doc/3.21/manual/sql-building/dynamic-sql/).

```csharp
var u = User.As("u");
Condition p = Dsl.NoCondition();
if (prefix is not null) p = p.And(u.Name.StartsWith(prefix));
var baseQuery = ctx.Select(u.Id, u.Name).From(u);
var a = baseQuery.Where(p).OrderBy(u.Id).Limit(10);
var b = baseQuery.Where(u.Id.Eq(id));
```

A null prefix leaves no WHERE clause in `a`. `b` still has one equality. Escaping LIKE wildcards inside `StartsWith` is part of the predicate contract. Keep the SQL name and C# symbol separate. Use `Dsl.Name("main", "user")` for two identifiers, `Dsl.Name("main.user")` for one. Render identifiers through the quoting visitor. Plain SQL overloads require the same explicit trust checks as their wrapper forms. Never infer a raw expression from a data value.

## Degree and overload generation

Generate the families from one degree model in the product build. For each degree 1 through 22, emit `RecordN<T1,…,TN>` and `RowN<T1,…,TN>` with the integer substituted for N, plus their `Select`, `SelectDistinct`, `Row`, `Values`, insert-column, row assignment, row predicate, CTE field, mapping, returning and seek overloads where the upstream API has them. Examples of closed declarations follow.

```csharp
ISelectSelectStep<Record2<A,B>> Select<A,B>(ISelectField<A> a, ISelectField<B> b);
ISelectSelectStep<RecordN> Select(params ISelectFieldOrAsterisk[] fields);
ISelectSelectStep<RecordN> Select(IEnumerable<ISelectFieldOrAsterisk> fields);
Row2<A,B> Row<A,B>(ISelectField<A> a, ISelectField<B> b);
[OverloadResolutionPriority(-1)]
Row2<A,B> Row<A,B>(A a, B b);
```

* The literal types `RecordN` and `RowN` without generic arguments carry dynamic degree, including projections over 22 items. The dynamic path validates degree, order, nullability and assignability before dispatch whenever metadata is known. An unknown star requires actual column metadata before mapping. Reject a scalar subquery of degree two and a row `IN` of unequal degree.
* A degree-two record exposes `Field1()`, `Field2()`, `Value1()`, `Value2()`, the corresponding fluent value setters, `Component1()`, `Component2()`, `Values(...)`, `FieldsRow()`, `ValuesRow()`, `Deconstruct` and zero-based `Get`. Keep positional access separate from SQL aliases. Generate matching `MapperN<T1,…,TN,TResult>` delegates for all degrees to avoid the `Func` arity ceiling. Test arities 1, 2, 8, 16, 17, 22 and 23 explicitly.
* Keep field and generic value candidates on the same declaring type. Lower the value overload's [overload resolution priority](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/proposals/csharp-13.0/overload-resolution-priority) where a more precise field overload competes. Reserve the lowest priority for untyped catch-alls. Keep `Row(params ISelectField[])` and `Row(IEnumerable<ISelectField>)` at ordinary priority so a collection cannot become one scalar in `Row1<T>`. Match a fixed field tuple ahead of expanded `params`. Support an explicit `Row(object?[])` array role via the untyped varargs declaration, with a dedicated named `values:` argument or explicit collection adapter when `Row<T>(T)` wins. A `byte[]` is one blob. Do not accidentally bind a query part as a literal. Wrap the value side of mixed `Row` input with `Dsl.Val(...)` or supply a generated typed mixed overload where jOOQ defines one.
* For `Field<T>.Eq`, support `T`, `Field<T>`, `ISelectOperand<Record1<T>>` and the quantified-select variant with its own dialect gate. Apply the same distinction to other comparisons. Add paired lifted extensions for `Field<T?>` with `Field<T>` in either direction for value types. Preserve SQL three-valued logic. `IsNull()` tests for NULL. `Eq((string?)null)` on `Field<string?>` binds SQL NULL with `=` and yields unknown. A bare `Eq(null)` may be ambiguous. Use a typed null or typed `Val`. Keep user-supplied null references for AST nodes invalid.
* A non-null column on the nullable side of an outer join needs a nullable projection. A call to `.Nullable()` changes the projected reader without emitting a SQL CAST. Implement the value and reference lifts in separate extension classes with `where T : struct` and `where T : class`. For optional tables offer the corresponding `Table<R>.Nullable()` projection producing a nullable nested record. A subsequent join cannot change the CLR result type chosen by an earlier `Select`. Diagnose provable mismatches, then guard actual nulls on read. [Nullable reference annotations](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/builtin-types/nullable-reference-types) alone cannot perform this runtime check.

### Preserve positional types across generated records

Use public `Record1<T>` through `Record22<…>` **interfaces** extending `IRecord`. Concrete projection records and generated table records of that visible degree implement the same contract. `Row2<A,B>` is itself one `ISelectField<Record2<A,B>>`. The names `RecordN` and `RowN` remain the runtime-degree forms. Keep the [Java generator's optional RecordN mode](codegen.md) enabled in this comparison. Preserve distinct result types in these cases.

| Call | Record type or next step |
| --- | --- |
| `Select(Row(User.Id, User.Name), User)` | `Record2<Record2<long,string>,UserRecord>` |
| `Select(User, User.Asterisk())` | `RecordN` with one nested item followed by every visible column |
| `Select(User.Id).Select(User.Name)` | `ISelectSelectStep<RecordN>` with two ordinals, as in [SelectSelectStep](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/SelectSelectStep.java#L113) |
| `SelectFrom(User.As("u"))` | `UserRecord` with the aliased occurrence, also assignable to the positional interface |
| `SelectFrom(User).Join(Item)` | Illegal on the restricted single-table starting step. Use `Select(User).From(User).Join(Item)` for an explicit join. |

Implement Java `? extends R` operand positions with [covariant interfaces](https://learn.microsoft.com/en-us/dotnet/csharp/programming-guide/concepts/covariance-contravariance/creating-variant-generic-interfaces). Declare `IResultOperand<out R>` and `ISelectOperand<out R> : IResultOperand<R>`. Let `IResultQuery<R>` extend `IResultOperand<R>`. These read-only views carry access to a frozen plan and shape. Keep `ISelect<R>`, `IResultQuery<R>`, `Result<R>` and writable fields invariant. This permits a generated `SingleRecord : Record1<string?>` in `nick.Eq(ctx.SelectFrom(Single))` when `nick` is `Field<string?>`. It keeps a two-field record and a DML result out of the scalar SELECT role. A set operation accepts a compatible right operand, returns the left shape and rechecks storage and nullability. Lift the left reader explicitly before composition if a right arm can contribute a null that its CLR type cannot represent. Reject incompatible types before I/O. Derive `AsField()` for a single-column subquery with a nullable reader even if the source is non-null, since the inner result may be empty.

Use the same degree model for `NewRecord`, `NewResult`, record and result `Into`, query `Coerce`, `Functions.NullOnAnyNull`, `Functions.NullOnAllNull` and context `FetchSingle`. Test each family against its actual descriptors. Preserve `With`, `Mapping` and conversion overloads on their respective receivers. The return type of `Records.Mapping` is `Func<Record2<A,B>,U>` at degree two, which also accepts generated implementations as inputs through delegate contravariance.

### Context overloads that overlap

* The pinned [context](https://github.com/jOOQ/jOOQ/blob/3c58109e7ab69772de75e640852935ee7e284177/jOOQ/src/main/java/org/jooq/impl/DefaultDSLContext.java#L5635) has 58 `fetchSingle` declarations. Emit both field tuples and the table plus conditions family, including fixed condition counts 2 through 22. Prefer the table form when the first argument is a table and the rest are conditions. A condition is itself a projection, so use higher priority on those table overloads on the same type. Verify `ctx.FetchSingleAsync(User, c1, c2, ct)` returns `Task<UserRecord>` and ANDs the predicates. `ctx.FetchSingleAsync(Val(1L), c1, c2, ct)` is a source-free projection of three fields when both conditions are source-free.
* A generated one-column table also implements `IScalarTable<T,TLift>`, where `TLift` is the result after allowing absence, e.g. `long?` for either `long` or `long?`. Define the context **instance** method `Task<TLift> FetchValueAsync<T,TLift>(IScalarTable<T,TLift> table, CancellationToken cancellationToken = default)`. Put the more general `ISelectField<T>` scalar overloads in extensions. This makes the ordinary call return the column value. Passing the table explicitly as `ISelectField<SingleRecord>` requests its nested record. Keep `FetchValues` elements at `T`. For `FetchValue` on a query, infer `T` from `IResultOperand<Record1<T>>`, since C# cannot infer type arguments from a constraint alone.
* For the query, expression and mapped-value overloads returning a possibly absent scalar, use separate extension classes constrained to `where T : class?` and `where T : struct`. In the latter supply distinct argument forms for `T` and `T?`. Keep them in the same namespace. Preserve sync, async, custom converter and optional-result cases. Use `Optional<T>` for Optional results as described in [mapping](mapping.md).

## Consumer diagnostics and checks

Produce an error at the offending operation for a statically provable mistake. Use the offending argument expression for KXSQL001 and KXSQL004, the projected item for KXSQL002, the mismatched operand for KXSQL003 and the invalid call or callback argument for KXSQL005. Follow resolved symbols, aliases and conversions, including reduced extension methods. Dynamic input still passes through the runtime checks. Package the analyzer alongside the generation tooling. Test the ID, severity, source span and proposed correction with distinct positive and negative fixtures.

| ID | Error and correction |
| --- | --- |
| `KXSQL001` | Query part inferred as a CLR literal, including mixed `Row` arguments. Wrap scalars with `Val` to select the field overload. |
| `KXSQL002` | Non-null projected field on a proven null-producing join side. Use `Nullable()` or an explicit non-null fallback. |
| `KXSQL003` | Literal or statically assembled degree mismatch in a dynamic row, subquery, insert or compound query. Correct the field list. |
| `KXSQL004` | Untrusted interpolated or concatenated SQL reaches a plain-SQL overload. Use identifiers, bound values or a reviewed constant template. |
| `KXSQL005` | Sync terminal on a proven async-only binding, or async lambda, async-void method, unobserved task, async terminal or awaitable result in a synchronous transaction callback. Select the proper executor contract. |

### Compiler evidence

A disposable signature-only probe with nullable analysis, warnings as errors and SDK 11.0.101 compiled for `net10.0` and `net11.0` using both C# 14 and 15. It checked the example query, a covariant generated table alias, paired nullable lifts, a 22-field projection and a 22-argument mapper. To reproduce the overload test, give `User.Id` and `User.Name` the types `TableField<UserRecord,long>` and `TableField<UserRecord,string>`, implement the four declarations above with throwing bodies and compile the following assignments.

```csharp
Row2<long,string> fields = Row(User.Id, User.Name);
Row2<long,string> values = Row(1L, "x");
```

Run `dotnet build --no-incremental -c Release -p:LangVersion=14` and repeat with 15. The priority attribute made both assignments compile. Removing it produced CS0029 on both target frameworks because C# selected a row of two `TableField` objects. Adding `Field<string?>.Eq(null)` as an instance call with both value and field overloads produced CS0121 on both frameworks.

A second signature probe on the same SDK and matrix compiled the generated one-field operand, mapped two-field table record, competing `FetchSingleAsync` calls, scalar-table instance method, nullable field lifts and `Row` calls over a field array, field list and byte array. The negative control moved the numeric scalar-table method to a struct extension with priority 1 alongside the general field method in a separate reference extension class. Passing a table implementing both `IScalarTable<long>` and `ISelectField<NumRecord>` produced CS0121 on both frameworks under C# 14. Priority does not resolve a tie across those classes. Retain these controls in product compile tests. The probes exercised language mechanics only. No Kx query was executed.

### Fix the overload inputs before generating code

Use the [runtime and tooling catalogs](../surface/README.md) as declarations.
Use a second index keyed by public receiver and declaration ID for the compiler
view. Keep both original and substituted signatures, even if erasure changes.
On the pinned JARs the JDK 25 compiler reports 257,588 public method projections,
232,568 inherited. In 17,279 projections erasing the substituted signature
produces a different descriptor from erasing the declaration. Record the
original ID in all three cases. There are 92 receiver/name/erased-parameter
groups with two source declarations each. Resolve those through compiled
calls. Preserve both routes and their applicable Java and C# witnesses.
Do not generate two identical C# methods to represent a diamond.

Perform the following checks before emission.

1. Preserve the original declaring assembly, qualified type, receiver role,
   method type arguments, argument order and result shape. Form a C# collision
   key from the **target** declaring type, final member name, method generic
   arity and ordered parameter types after substitutions. Include the receiver
   parameter on static extensions. Normalize aliases, `dynamic` to `object`,
   tuple names, reference null annotations and method type variable names.
   Distinguish value from by-reference parameters, collapsing by-reference
   modifiers for overload identity. Preserve `Nullable<T>` for value types.
   Return type, static modifier, parameter names, constraints, optional
   defaults and `params` cannot disambiguate otherwise identical declarations.
   See the [C# signature rules](https://learn.microsoft.com/en-us/dotnet/csharp/language-reference/language-specification/basic-concepts).
2. Compare argument and result roles before merging. Alias genuinely equivalent
   candidates and test both spellings. For different roles require typed
   operands or an explicit adapter. Compile the shortest ordinary call,
   explicit type arguments where available, array, list, expanded argument
   and cancellation-token variants. Reject a compile success selecting the
   wrong overload. Check the inferred closed symbol in addition to the
   assignment, including an ordinary call with no target type.
3. Freeze field/sequence priority at 0, the same-type generic value tuples
   at −1 and the `params object?[] values` catch-all at −2. Keep the
   single-scalar parameter name distinct from `values`. For lengths 1 through
   22 alternate a generated long field and string field in `Select`,
   `SelectDistinct` and `Row`. Repeat `Row` with alternating long and string
   values. At 23 require the runtime-degree forms. Do not treat array length
   as compile-time arity.

The 2026-12-20 signature-only test compiled those 92 assignments and eight
array, sequence, blob and mixed-role controls for net10.0 and net11.0 under
C# 14 and 15. The fixture used independent interfaces for dynamic and fixed
rows. Removing −1 lost all 22 fixed field-row assignments and the field-list
assignment on every target. An unnamed `object?[]` inferred
`Row1<object?[]>`, while `Row(values: array)` inferred `RowN`.
The first spelling cannot silently expand into several slots during rendering.
Diagnose unsupported scalar arrays and direct the user to the named argument.
A single `byte[]` must retain its blob codec.

For `a` of type `Field<Long>`, Java `row(a, "x")` actually binds the generic
value overload `9794cdad7c3d71fd`. jOOQ OSS 3.21.10 infers
`Row2<Field<Long>,String>` but SQLite returns a Long in the first ordinal.
Reading that value as a field threw `ClassCastException`. Preserve the
operation through `Row(a, Val("x"))`, which must infer `Row2<long,string>`.
Apply KXSQL001 if a query part would occupy a scalar role. Record the
mixed call as an adaptation, including both the bad inference and the
corrected consumed value. Keep the separate `Field` and scalar input
witnesses even when both produce the same SQL. These tests qualify compiler
mechanics. Run the candidate assembly and generated reader separately.
