# One build contract for Kx.Sqlite

The implementation branch is [NeuSharp/Kx · sqlite](https://github.com/NeuSharp/Kx/tree/sqlite), created at [cc7271b](https://github.com/NeuSharp/Kx/tree/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8). This is the existing NUKE build from [PR 4](https://github.com/NeuSharp/Kx/pull/4). The [product layout](architecture.md) adds SQLite to it. Read the target's current [AGENTS.md](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/AGENTS.md) and compare subsequent changes before touching build files. Plan owns execution order, suite assignments and case inputs.

## Rules that apply to every owner

* Use English in Kx. Explain observable behavior beyond the signature with concise C# XML comments, including ownership and failure boundaries where relevant. Keep them accurate under tests. Keep plans, reports and standalone documentation outside Kx. Generate package-only readmes during rehearsal.
* Keep projects independently buildable, testable and releasable. Evaluate the Release MSBuild project graph and its actual direct references. Do not maintain an independent source registry. A package release is distinct from a SQLite verification run.
* Share C# implementation between NUKE targets, Git hooks and Actions. Add no shell scripts. Keep provider-required JS glue confined to the SharpFlare boundary. A pinned JVM consumer can establish jOOQ behavior, while C# owns orchestration, expected keys, timeouts, comparisons and the verdict. The product build has no dependency on a checkout of Plan or Design.
* Select by PR title and actual diff. Validate dependent projects. For an all-Markdown Kx change skip builds and tests. Always run the final decision. Never bypass hooks, downgrade a check, accept a skipped required job or promote a selected subset to complete coverage.

## Existing build and proposed addition

Use Git 2.54+ and the pinned .NET SDK 11.0.101. [Kx.Build](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Kx.Build.csproj) uses NUKE 10.1.0 with central versions and lock files. Keep the existing executable, `UseAppHost=false`, working directory at the Kx root and the local [hook installer](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/GitHooks.cs). Do not require a global NUKE tool. These commands already exist in Kx.

```sh
dotnet run --project eng/Kx.Build -- InstallHooks
dotnet run --project eng/Kx.Build -- Verify
dotnet run --project eng/Kx.Build -- Verify --projects hello
dotnet run --project eng/Kx.Build -- CheckTooling
```

Install once per clone. The staged and outgoing checks run on isolated Git snapshots. Check that every new input is tracked. Never depend on sibling repositories, local outputs or an unstaged source. At the reviewed baseline the hook compares a new ref only against `origin/main`. Preserve this check and add `origin/sqlite` automatically. For an all-zero previous SHA compute both merge bases against each outgoing revision in the original repository. Verify once per distinct base with private receipts. Missing or ambiguous ancestry triggers full verification. Preserve comparison with the previous remote revision on existing refs and actual PR base selection in Actions. Scoped verification does not replace the tooling check.

**The SQLite target is a deliverable of SQ-CI.** Add `VerifySqlite` to the same [Build.cs](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Build.cs). The public targets dispatch to the same C# planner and validators without recursively launching another copy of NUKE. The default `Verify` and CI must include affected enabled SQLite checks. A focused target is useful for diagnosis. The following commands become usable after that integration.

```sh
dotnet run --project eng/Kx.Build -- VerifySqlite --suite portable
dotnet run --project eng/Kx.Build -- VerifySqlite --suite ports
dotnet run --project eng/Kx.Build -- VerifySqlite --suite surface --mode inventory
dotnet run --project eng/Kx.Build -- VerifySqlite --suite differential
dotnet run --project eng/Kx.Build -- VerifySqlite --suite wrangler
dotnet run --project eng/Kx.Build -- VerifySqlite --suite surface --mode closure
dotnet run --project eng/Kx.Build -- VerifySqlite --suite all
```

| Owner | Stable boundary |
| --- | --- |
| SQ-BUILD | Solution, seven source projects, shared managed test project, central SDK and package versions, framework-specific assets and eight new project locks. Keep ordinary projects independent. |
| SQ-CI | Existing build host, project discovery, selection, hook integration, workflow routing, `eng/Kx.Build/Sqlite/Runner/`, the aggregate `portable` check and the final result check. Check raw arguments for unknown, malformed or repeated options before NUKE can ignore them or bind defaults. Validate modes, suite names, empty shards and missing producer inputs before launching a child. Help and list output never supply test evidence. |
| SQ-PORTS | BCL-only `src/Kx.Cloudflare.Abstractions/Bindings/` and reusable contract tests with doubles in `tests/Kx.Sqlite.Tests/Ports/`. Keep doubles out of published assets. |
| SQ-BRIDGE | `Kx.Cloudflare.SharpFlare` binding implementation, companion bridge, guest targets and source and package bridge fixtures. No Worker dependency in the NUKE host or shared test assembly. |
| Every packet | One C# adapter under `eng/Kx.Build/Sqlite/Suites/<suffix>/` and its self-tests under `eng/Kx.Build.Tests/Sqlite/<suffix>/`. The suffix is the lowercased packet ID without `SQ-`. Public suite names use that suffix except `diff` → `differential` and `worker` → `wrangler`. Keep test fixtures and expected evidence in the packet's own test paths. |
| SQ-PACKAGE | Build one isolated candidate set using the shared graph, package verifier and staging helpers. Never publish. Pass the same digests to all independent consumers. |
| SQ-ACCEPT | Reconcile the full set of expected and observed cases for a single integrated commit and input set, including all profile restrictions and the final [surface](../surface/README.md) closure. |

## Discovery, scope and workflow invariants

1. Keep [Projects.CheckSolution and Discover](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Projects.cs) strict. Require all tracked `.csproj` files under `src`, `tests` and `eng` in `Kx.slnx` exactly once. Preserve ordinary per-library test and consumer pairing. Validate the shared `tests/Kx.Sqlite.Tests` project once with direct references to the five `Kx.Sqlite*` sources including Generator and the sixth source `Kx.Cloudflare.Abstractions`. Pair the seventh source `Kx.Cloudflare.SharpFlare` explicitly with the external bridge fixture. Verify both target groups through MSBuild from bootstrap onward. Until SQ-BRIDGE lands, report guest qualification pending. A missing active fixture fails discovery. Keep fixture and test edges separate from production dependency edges.
2. Track only reviewed `.csproj.in` templates for the external bridge, compile, managed, native and Worker fixtures under `tests/sqlite/`. Materialize actual projects in private scratch directories, check their evaluated identities and dependencies and fail unexpected templates. Never exclude an entire tests subtree from discovery. Include every relevant lock, template, migration and configuration in input hashes. Keep separate locks for the bridge's `source`, `source-sql` and `package` graphs. The first and last resolve only the two platform libraries from Kx. The SQL integration fixture adds core and `Kx.Sqlite.Cloudflare`. Verify the resolved closure even when an edge is transitive.
3. Apply [Selection.cs](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Selection.cs) to both paths of a rename, deletions and the affected graph. Use `[all]` for shared integration, changed tooling, unowned inputs or project removal. Where a narrower scope is legal, derive keys from the current project names. For example `Kx.Sqlite.Local` maps to `sqlite-local`. Reject unknown keys, missing direct owners and invented packet prefixes. Propagate production changes to transitive dependents and affected tests. Keep pure test changes from becoming fictitious source changes.
4. Preserve [Pipeline.cs](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Pipeline.cs) and the [CI workflow](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/.github/workflows/ci.yml) checks on PR edits, head changes and merge groups. Add `sqlite` push verification alongside the existing `main` route during implementation. Preserve security, platform handling and release trust boundaries. Check ordinary and SQLite partitions independently against the plan. Guard an empty ordinary matrix at job level before expansion. Only enabled, planned jobs may contribute positive results. Exercise cancellation, missing output, a wrong SHA, title edits and a failed shard behind a successful aggregator. Keep `CI / Verification` stable.
5. A disabled future suite remains pending. Reject requests for unavailable suites or full acceptance with pending packets. Construct the expected roster before execution. Validate the actual discovery, results, input digests and evidence at each join. Keep every failure for review. Product changes invalidate dependent results. A predicate that quietly turns a failed required check into a successful skip breaks the contract.

Changes to `Kx.Cloudflare.Abstractions` must select both the SQL executor and the SharpFlare implementation, contract tests and downstream consumers. Changes to the implementation or its targets select the bridge and Worker consumers even though the SQL executor has no dependency on the concrete implementation. Preserve this relation through test and consumption edges. Check it by deleting a bridge input and by changing a port signature in separate disposable fixtures.

## Portable verification

The `portable` route is an independent proof of isolation within SQ-CI. Dispatch it before any eager full-graph evaluation, including in the build host's initialization. Validate tracked paths and solution membership statically. Evaluate only the six managed source projects and their shared tests by project path, including inner targets and analyzer edges. Use locked restore on a clean Linux x64 runner with SDK 11.0.101, .NET 10 targeting assets and desktop NativeAOT prerequisites. Exclude .NET 12, daily feeds, SharpFlare, NetWasm, Java, Node and Wrangler. Isolate SDK and NuGet caches and prohibit host-package resolution. Do not restore the solution, call full `Discover`, evaluate an excluded SDK or add a fallback host stub. Repeat with a deliberately unresolvable SDK in the excluded project. Any attempt to resolve it fails the isolation check.

Start the isolated proof and full planner as sibling jobs, each depending only on the pre-SDK routing decision on every code change. Use the same tested Git SHA, including the actual merge revision for a PR. A broken host SDK must leave the isolated job runnable and still fail full verification. The isolated proof runs independently of the full plan, its artifacts and its conclusions. The `ports` packet uses the same restricted discovery path for its managed checks before the aggregate is ready.

SQ-CI prepares a read-only file feed separately, from reviewed third-party lock identities and pinned SDK pack hashes. Include both NUKE project locks. Keep every Kx package, provider and guest SDK out of that feed. Preparation gives no verification credit. Apply restrictions before the first NUKE host restore inside the proof, including SDK resolution and every staged consumer. Audit all dependencies via an explicit [NuGet audit source](https://learn.microsoft.com/en-us/nuget/reference/nuget-config-file#auditsources) with current metadata. Prohibit public package downloads. A local package folder alone cannot establish successful auditing. Fail missing audit configuration, unavailable data or any attempt at host resolution. Distinguish dormant central version declarations from evaluated dependencies and imports.

At bootstrap verify the managed source graph. Once the pack and consumer inputs exist, build and consume the five portable package and symbol pairs in a separate private feed, run the test doubles against the public ports and execute the linux-x64 NativeAOT consumer. Check evaluated references, imports, selected assets, archive contents and assembly references. Inject a forbidden SDK import and a transitive host dependency separately. Both must fail before any host tools can be installed. Preserve this evidence with the source revision. Record pending steps until all checks run. A portable result cannot supply the candidate archives, JVM oracle, Worker or full-verification result.

## Candidate boundary

The inherited `src` defaults enable packing. Override them for all seven new projects. Only the private rehearsal opts in the core, local executor, SQL Cloudflare executor, CLI tool and both platform libraries. Bundle the generator in the core analyzer assets. Verify six packages and six symbol packages, their IDs, version, commit, per-target contents, locks, compiler diagnostics and loaded assets. The full build restores the implementation separately from the shared test graph and exercises both target frameworks. The portable set omits only `Kx.Cloudflare.SharpFlare`.

Use fresh isolated feeds and caches. Run packaged managed and desktop NativeAOT consumers and the package-only platform bridge. The AOT Worker resolves core, SQL Cloudflare executor and both platform packages from the same six-package candidate. Run that Worker via local Wrangler on both bindings. Reject installation of a second platform version or substitution of a source reference. Keep the source-based bridge qualification separate. No release tag, upload to a public feed or remote deployment is part of this contract.

Keep one reviewed lock per distinct staged application graph and host. Use centrally pinned direct versions and versionless `PackageReference` items. Permit candidate-only version and content-hash updates in disposable locks, then repeat a locked restore with fresh caches. Verify independent examples separately from combined installation. Execute both fake platform bindings from a separate managed consumer with core and the SQL adapter. Resolve Abstractions transitively. Copy only the reviewed doubles from the test tree. Never reference a test assembly or its framework. Require identical public query sources and separate execution evidence for packaged local, fake-platform and real guest cases.

This contract governs Kx only. Plan and Design keep their fast Python document checks. These validate the specification, pinned artifacts and independent SQL controls. They give no product or Worker verdict.
