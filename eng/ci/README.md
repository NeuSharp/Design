# Document CI

Run from the repository root with Git, Python 3.10+ and .NET SDK 11.0.101. The [NUKE build](../Docs.Build/Build.cs) shares its entry point between local development and Actions.

```sh
dotnet run --project eng/Docs.Build -- Verify
```

* `Verify` requests every registered check and audits all tracked paths. This is the default target.
* `Event` reads the Actions event through the same Python dispatcher. It requires `GITHUB_EVENT_NAME`, `GITHUB_EVENT_PATH` and a checkout at the event head. A missing event or mismatched checkout fails the target.
* Both targets run from the root, stream diagnostics and fail on any dispatcher error. The SDK restores NUKE 10.1.0 once per build in locked mode. The [version file](../Docs.Build/Directory.Packages.props) pins the same transitive patches as Kx. No global NUKE installation is needed.

For a quick check with Python and Git alone, run the validators directly. The first command exercises the full document suite. The next two inspect a PR selection and replay a push. The validators use the standard library.

```sh
python3 eng/ci/run.py --all
python3 eng/ci/run.py --event pull_request --base origin/sqlite --head HEAD --list --json
python3 eng/ci/run.py --event push --base HEAD^ --head HEAD
```

[registry.py](registry.py) associates paths with types and affected checks. [run.py](run.py) follows those dependencies and runs each selected command once in parallel. Unreferenced prose can select no content checks. Active documents select their consumers. Unknown added paths fail. Changes to the workflow, SDK pin, NUKE inputs or Python CI run the whole set including temporary Git, damage, concurrency and final-verdict tests. Stage new paths before `--all` to include them in the registration audit.

The contracts check validates the closed index schema, contract roster, feature ownership references, navigation and catalog hashes. The surface check validates every tuple and signed-off digest offline. It also selects contracts. Rebuild the census independently with the pinned artifacts as described in the [surface guide](../../docs/sqlite/surface/README.md).

The [workflow](../../.github/workflows/ci.yml) checks out the actual event head. PRs use the merge base. Pushes use the complete before/after range, including an empty tree on branch creation. NUL-separated Git paths with rename detection disabled preserve deleted and added names. Missing endpoints and shallow merge bases use bounded fetches. A separate final job always runs Python directly against the document job result, without another SDK setup or restore. It evaluates [verification.py](verification.py). Only one successful documents result passes. `CI / Verification` identifies PRs and `Branch verification` identifies pushes. The workflow publishes checks. No repository ruleset change is implied.

The workflow, dispatcher, verification and parts of the registry and self-tests adapt the MIT-licensed [Korda-Plan CI](https://github.com/IzuLoom/Korda-Plan/tree/f46dc25615da8278c73e3d9b2cf6c126688272d8/eng/ci) and [Korda-Design CI](https://github.com/IzuLoom/Korda-Design/tree/07c7798234b10a14c1d8bace16970843af16d057/eng/ci). See the [original license](LICENSE).
