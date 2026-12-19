"""One additive path -> document type -> check registry for SQLite documents."""
from dataclasses import dataclass


@dataclass(frozen=True)
class DocumentType:
    checks: tuple[str, ...] = ()
    affects: tuple[str, ...] = ()


@dataclass(frozen=True)
class Registration:
    paths: tuple[str, ...]
    types: tuple[str, ...]


@dataclass(frozen=True)
class Check:
    command: tuple[str, ...]
    requirements: tuple[str, ...] = ()


CHECKS = {
    "ci-self-test": Check(("python3", "-m", "unittest", "discover", "-s", "eng/ci/tests", "-v")),
    "contracts": Check(("python3", "eng/ci/contracts.py")),
    "surface": Check(("python3", "eng/ci/surface.py")),
}
TYPES = {
    "prose": DocumentType(),
    "contracts": DocumentType(("contracts",)),
    "surface": DocumentType(("surface",), ("contracts",)),
    "infrastructure": DocumentType(("ci-self-test",), ("surface",)),
}
REGISTRATIONS = (
    Registration(("LICENSE", ".gitignore", ".gitattributes", "eng/ci/LICENSE", "docs/*.md"), ("prose",)),
    Registration(("eng/ci/README.md", "README.md", "CURRENT-PHASE.md", "docs/sqlite/*.md"), ("contracts",)),
    Registration(("eng/ci/*.py", ".github/workflows/*.yml", "global.json", ".nuke/parameters.json",
                  "eng/Docs.Build/*.cs", "eng/Docs.Build/Docs.Build.csproj",
                  "eng/Docs.Build/Directory.Packages.props", "eng/Docs.Build/packages.lock.json"),
                 ("infrastructure",)),
    Registration(("docs/sqlite/contracts/features.tsv",), ("contracts",)),
    Registration(("docs/sqlite/contracts/index.json", "docs/sqlite/surface/README.md",
                  "docs/sqlite/surface/api.tsv", "docs/sqlite/surface/tooling.tsv",
                  "docs/sqlite/surface/manual.tsv", "eng/surface/*.py"), ("surface",)),
)
