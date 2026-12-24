"""Reviewed allow-list for direct references, independent of the proposed package table."""
from checks import require


# owner, artifact kind, then each project:exact-direct-inputs. No wildcard for sibling projects.
POLICY = """
ai bridge AI.Microsoft:AI,Core,Streaming AI.Cloudflare:AI,Core,Streaming,Cloudflare.Runtime AI.Usage:AI,Core,Usage AI.Retrieval.Cloudflare:AI.Retrieval,Core,Cloudflare.Runtime
ai portable AI:Core,Streaming AI.Retrieval:Core
analyzers compiler Analyzers:-
aop portable Aop:Core
batch bridge Batch.Execution:Core,Batch,Execution,Reliability
batch portable Batch:Core
boot portable Boot:Core
boot tool Boot.Tool:-
cache bridge Cloudflare.Cache:Core,Cache,Cloudflare.Runtime
cache portable Cache:Core Cache.Memory:Core,Cache
cloudflare host Cloudflare.Runtime.SharpFlare:Cloudflare.Runtime
cloudflare portable Cloudflare.Runtime:-
configuration bridge Cloudflare.Configuration:Core,Configuration,Cloudflare.Runtime
configuration portable Configuration:Core
core portable Core:-
data bridge Data.Cloudflare:Core,Data,Sqlite,Sqlite.Cloudflare,Cloudflare.Abstractions Data.Reliable:Core,Data,Sqlite,Reliability,Reliability.Sqlite
data portable Data:Core,Sqlite
diagnostics bridge Diagnostics.OpenTelemetry:Core,Diagnostics
diagnostics portable Diagnostics:Core Diagnostics.Health:Core
execution bridge Execution.Cloudflare:Core,Execution,Cloudflare.Runtime Execution.Streaming:Core,Execution,Streaming
execution portable Execution:Core,Messaging,Reliability,Resilience
generators compiler Generators:-
harness bridge Harness.Execution:Harness,Execution,Reliability,Core,Streaming,Messaging Harness.Approvals:Harness,Harness.Execution,Execution,Reliability,Core,Messaging
harness portable Harness:Core,AI,Streaming
http bridge Http.Sse:Core,Http,Streaming Cloudflare.Http:Core,Http,Cloudflare.Runtime
http portable Http:Core
integration bridge Integration.Reliable:Core,Integration,Messaging,Reliability,Resilience Integration.Groups:Core,Integration,Integration.Reliable,Messaging,Reliability,Execution,Scheduler,Scheduler.Execution
integration portable Integration:Core,Messaging
management service Cloudflare.Management:Core
mcp bridge AI.Mcp:AI,Core
messaging bridge Messaging.Cloudflare:Core,Messaging,Cloudflare.Runtime
messaging portable Messaging:Core
migrations tool Data.Migrations:-
projection portable Data.Projection:Core,Data,Sqlite
providers bridge Providers.Cloudflare:Providers,Cloudflare.Runtime,Core
providers portable Providers:Core
reliability bridge Reliability.Sqlite:Core,Reliability,Sqlite
reliability portable Reliability:Core,Messaging
repositories portable Repositories:Core,Data,Sqlite
resilience portable Resilience:Core
routing portable Data.Routing:Core,Data
rpc bridge Rpc.Http:Core,Rpc,Http Rpc.SignalR:Core,Rpc,SignalR Rpc.Http.Sse:Core,Rpc,Http,Rpc.Http,Http.Sse,Streaming Rpc.SignalR.Streaming:Core,Rpc,SignalR,Rpc.SignalR,Streaming
rpc portable Rpc:Core
scheduler bridge Scheduler.Execution:Core,Scheduler,Execution,Reliability
scheduler portable Scheduler:Core
security portable Security:Core
serialization portable Serialization:-
sharding portable Data.Sharding:Core,Data,Data.Routing
signalr bridge Cloudflare.SignalR:Core,SignalR,Cloudflare.Runtime
signalr portable SignalR:Core
sqlite bridge Sqlite.Local:Sqlite Sqlite.Cloudflare:Sqlite,Cloudflare.Abstractions
sqlite compiler Sqlite.Generator:-
sqlite host Cloudflare.SharpFlare:Cloudflare.Abstractions
sqlite portable Sqlite:- Cloudflare.Abstractions:-
sqlite tool Sqlite.Tool:-
streaming portable Streaming:Core
testing testing Testing:Core
usage portable Usage:Core Usage.Pricing:Core,Usage
credits portable Credits:Core
credits bridge Credits.Cloudflare:Core,Credits,Cloudflare.Runtime
governance portable Governance:Core
governance bridge Governance.Cloudflare:Core,Governance,Cloudflare.Runtime
parallel portable Parallel:Core
parallel bridge Parallel.Execution:Core,Parallel,Execution,Reliability,Messaging Parallel.Cloudflare:Core,Parallel,Parallel.Execution,Cloudflare.Runtime,Messaging,Messaging.Cloudflare,Providers,Providers.Cloudflare,Execution,Reliability
usage bridge Usage.Cloudflare:Core,Usage,Cloudflare.Runtime
validation portable Validation:Core
"""


def enforce(packages, refs):
    seen = set()
    for rule in POLICY.strip().splitlines():
        module, role, *definitions = rule.split()
        for item in definitions:
            name, raw = item.split(":")
            require(name not in seen and name in packages, "Missing or duplicate boundary " + name)
            seen.add(name)
            row = packages[name]
            require((row["module"], row["role"]) == (module, role), "Owner or role drift " + name)
            required = set() if raw == "-" else set(raw.split(","))
            require(required == refs[name], f"{name}: missing {sorted(required-refs[name])}, "
                                            f"unexpected {sorted(refs[name]-required)}")
    require(seen == packages.keys(), "Unclassified project")


def selection(roots, data):
    """Framework project closure. Does not infer external tools, analyzers or deployed files."""
    packages, refs, _ = data
    require(roots and roots <= packages.keys(), f"Unknown or empty project set {roots-packages.keys()}")
    pending = list(roots)
    resolved = set()
    while pending:
        name = pending.pop()
        if name not in resolved:
            resolved.add(name)
            pending.extend(refs[name])
    return {"requested": sorted(roots), "included": sorted(resolved),
            "projects": [{"name": key, "owner": packages[key]["module"],
                          "role": packages[key]["role"], "direct": sorted(refs[key])}
                         for key in sorted(resolved)]}
