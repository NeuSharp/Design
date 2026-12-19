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

Install once per clone. The staged and outgoing checks run on isolated Git snapshots. Check that every new input is tracked. Never depend on sibling repositories, local outputs or an unstaged source. A new branch push at this baseline compares against `origin/main` in the hook. Also check the PR diff against `origin/sqlite`. Preserve existing hook semantics for other branches. Scoped verification does not replace the tooling check.

**The SQLite target is a deliverable of SQ-CI.** Add `VerifySqlite` to the same [Build.cs](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Build.cs). The public targets dispatch to the same C# planner and validators without recursively launching another copy of NUKE. The default `Verify` and CI must include affected enabled SQLite checks. A focused target is useful for diagnosis. The following commands become usable after that integration.

```sh
dotnet run --project eng/Kx.Build -- VerifySqlite --suite surface --mode inventory
dotnet run --project eng/Kx.Build -- VerifySqlite --suite differential
dotnet run --project eng/Kx.Build -- VerifySqlite --suite wrangler
dotnet run --project eng/Kx.Build -- VerifySqlite --suite surface --mode closure
dotnet run --project eng/Kx.Build -- VerifySqlite --suite all
```

| Owner | Stable boundary |
| --- | --- |
| SQ-BUILD | Solution, project items, central SDK and package versions, framework-specific assets and reviewed locks. The five SQLite sources have a single shared test project. Keep ordinary projects independent. |
| SQ-CI | Existing build host, project discovery, selection, hook integration, workflow routing, `eng/Kx.Build/Sqlite/Runner/` and the final result check. Check raw arguments for unknown, malformed or repeated options before NUKE can ignore them or bind defaults. Validate modes, suite names, empty shards and missing producer inputs before launching a child. Help and list output never supply test evidence. |
| Every packet | One C# adapter under `eng/Kx.Build/Sqlite/Suites/<suffix>/` and its self-tests under `eng/Kx.Build.Tests/Sqlite/<suffix>/`. The suffix is the lowercased packet ID without `SQ-`. Public suite names use that suffix except `diff` → `differential` and `worker` → `wrangler`. Keep test fixtures and expected evidence in the packet's own test paths. |
| SQ-PACKAGE | Build one isolated candidate set using the shared graph, package verifier and staging helpers. Never publish. Pass the same digests to all independent consumers. |
| SQ-ACCEPT | Reconcile the full set of expected and observed cases for a single integrated commit and input set, including all profile restrictions and the final [surface](../surface/README.md) closure. |

## Discovery, scope and workflow invariants

1. Keep [Projects.CheckSolution and Discover](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Projects.cs) strict. Require all tracked `.csproj` files under `src`, `tests` and `eng` in `Kx.slnx` exactly once. Preserve ordinary per-library test and consumer pairing. Validate the shared `tests/Kx.Sqlite.Tests` project once with direct references to exactly the five SQLite sources, all members accounted for and no unpaired projects. Validate its members as a group for shared test changes. Keep test dependencies separate from production dependency edges.
2. Track only reviewed `.csproj.in` templates for the external bridge, compile, managed, native and Worker fixtures under `tests/sqlite/`. Materialize actual projects in private scratch directories, check their evaluated identities and dependencies and fail unexpected templates. Never exclude an entire tests subtree from discovery. Include every relevant lock, template, migration and configuration in input hashes.
3. Apply [Selection.cs](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Selection.cs) to both paths of a rename, deletions and the affected graph. Use `[all]` for shared integration, changed tooling, unowned inputs or project removal. Where a narrower scope is legal, derive keys from the current project names. For example `Kx.Sqlite.Local` maps to `sqlite-local`. Reject unknown keys, missing direct owners and invented packet prefixes. Propagate production changes to transitive dependents and affected tests. Keep pure test changes from becoming fictitious source changes.
4. Preserve [Pipeline.cs](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/eng/Kx.Build/Pipeline.cs) and the [CI workflow](https://github.com/NeuSharp/Kx/blob/cc7271ba1f76bded94879bd1c0ef5a6f3ae78ac8/.github/workflows/ci.yml) checks on PR edits, head changes and merge groups. Add `sqlite` push verification alongside the existing `main` route during implementation. Preserve security, platform handling and release trust boundaries. Only enabled, planned jobs may contribute positive results. Exercise cancellation, missing output, a wrong SHA, title edits and a failed shard behind a successful aggregator. Keep `CI / Verification` stable.
5. A disabled future suite remains pending. Reject requests for unavailable suites or full acceptance with pending packets. Construct the expected roster before execution. Validate the actual discovery, results, input digests and evidence at each join. Keep every failure for review. Product changes invalidate dependent results. A predicate that quietly turns a failed required check into a successful skip breaks the contract.

## Candidate boundary

The inherited `src` defaults enable packing. Override them for all five new projects. Only the private rehearsal opts in the core, local adapter, Cloudflare adapter and CLI tool. Bundle the generator in the core analyzer assets. Verify four packages and four symbol packages, their IDs, version, commit, per-target contents, locks, compiler diagnostics and loaded assets. Use fresh isolated feeds and caches. Run packaged managed and desktop NativeAOT consumers, then the packaged AOT Worker via local Wrangler on both bindings. Keep the source-based bridge qualification separate. No release tag, upload to a public feed or remote deployment is part of this contract.

Plan and Design have a smaller NUKE entry point, `dotnet run --project eng/Docs.Build -- Verify`, for document checks. Their Python validators inspect pinned artifacts and independent SQL controls. A passing document run gives no product or Worker verdict.
