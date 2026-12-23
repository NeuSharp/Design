# Document CI

Run from the repository root with Python 3.11+ and Git. All checks use the standard library. The optional compatibility flag `--install-dependencies` currently installs nothing.

```sh
python3 eng/ci/run.py --all
python3 eng/ci/run.py --event pull_request --base origin/main --head HEAD --list --json
python3 eng/ci/run.py --event push --base HEAD^ --head HEAD
```

[Framework checks](../../docs/framework/ci.md) follow the proposed project graph, route joint cases and validate module documents. Inspect one impact set with `python3 eng/ci/framework.py --impact ai`. The event plan reports `framework_modules`, `framework_gates` and `framework_flows` when applicable. The framework and the older SQL catalogs have separate checks.

[registry.py](registry.py) associates paths with types and affected checks. [run.py](run.py) follows those dependencies and runs each selected command once in parallel. Unreferenced prose can select no content checks. Active documents select their consumers. Unknown added paths fail. Changes to the workflow or Python CI run the whole set including temporary Git, damage, concurrency and final-verdict tests. Stage new paths before `--all` to include them in the registration audit.

The contracts check validates the closed index schema, contract roster, feature ownership references, navigation and catalog hashes. It joins each of the 351 policies to its owner and validates the complete [comparison](../../docs/sqlite/contracts/experiments.tsv) and [qualification](../../docs/sqlite/contracts/qualifications.tsv) sets. It checks the assignment and evidence columns of the [host upgrade checks](../../docs/sqlite/contracts/upgrades.tsv). The surface check validates every tuple and signed-off digest offline. It also selects contracts. Rebuild the census independently with the pinned artifacts as described in the [surface guide](../../docs/sqlite/surface/README.md).

The [workflow](../../.github/workflows/ci.yml) checks out the actual event head. PRs use the merge base. Pushes use the complete before/after range, including an empty tree on branch creation. NUL-separated Git paths with rename detection disabled preserve deleted and added names. Missing endpoints and shallow merge bases use bounded fetches. A final job always evaluates [verification.py](verification.py). Only one successful documents result passes. `CI / Verification` identifies PRs and `Branch verification` identifies pushes. The workflow publishes checks. No repository ruleset change is implied.

The workflow, dispatcher, verification and parts of the registry and self-tests adapt the MIT-licensed [Korda-Plan CI](https://github.com/IzuLoom/Korda-Plan/tree/f46dc25615da8278c73e3d9b2cf6c126688272d8/eng/ci) and [Korda-Design CI](https://github.com/IzuLoom/Korda-Design/tree/07c7798234b10a14c1d8bace16970843af16d057/eng/ci). See the [original license](LICENSE).

## 单项目检查

`python3 eng/ci/framework.py --package Rpc.Http` 输出手工选择的框架项目及传递依赖。多个项目用空格分隔。`python3 eng/ci/framework.py --impact rpc` 检查工作单元、相关消费者和联合验收。前者只查询引用表，后者运行文档校验。改变项目归属、角色、增加同层引用或删去直接边都须独立审核 [允许的直接引用](boundaries.py)。
