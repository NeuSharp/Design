"""Assign every baseline key to one initial review packet. No eligibility inference."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2] / "docs/sqlite/surface"


def method(name, descriptor):
    # A single spelling can denote different operations. Account for result and argument types.
    result = descriptor.partition(")")[2]
    if name.startswith(("transaction", "batch")) or name in {
            "begin", "startTransaction", "savepoint", "releaseSavepoint", "rollback", "commit"}:
        return "TX"
    if name in {"select", "selectDistinct", "selectFrom", "selectCount", "selectCountLarge",
                "selectZero", "selectOne", "selectQuery", "with", "withRecursive", "values", "table",
                "generateSeries", "multiset", "multisetAgg", "multisetAggDistinct", "asterisk",
                "noTable", "noPath", "unnest", "dual", "partitionBy", "orderBy"}:
        return "SELECT"
    if name in {"insertInto", "insertQuery", "update", "updateQuery", "delete", "deleteFrom",
                "deleteQuery", "excluded", "mergeInto", "truncate", "truncateTable"}:
        return "DML"
    if name.startswith(("create", "alter", "drop", "grant", "revoke", "commentOn")) or name in {
            "constraint", "index", "primaryKey", "foreignKey", "unique", "check", "key"}:
        return "DDL" if "Condition;" not in result else "EXPR"
    if name in {"ddl", "meta", "loadInto", "informationSchema", "migrations", "explain"} or name.startswith(
            ("fetchFromCSV", "fetchFromTXT", "fetchFromJSON", "fetchFromStringData", "fetchFromHTML",
             "fetchFromXML")):
        return "SERVICES"
    if name.startswith(("parsing", "parser")) or name in {"sql", "raw", "query", "resultQuery", "queries"}:
        return "PARSER"
    if name in {"mock", "mockResult", "attach", "diagnosticsConnection", "diagnosticsDataSource"}:
        return "MODEL"
    if name.startswith(("fetch", "execute", "newRecord", "newResult")) or name in {"map", "lastID"}:
        return "MAPPING"
    if name in {"row", "rowField", "using"}:
        return "API"
    if name.startswith(("render", "extractBind", "extractParam", "connection")) or name in {
            "bindContext", "name", "quotedName", "unquotedName", "systemName", "val", "value",
            "inline", "inlined", "param", "keyword", "catalog", "schema"}:
        return "CORE"
    return "EXPR"


def owner(row):
    f, o, n, desc = (row[key] for key in ("family", "owner", "name", "descriptor"))
    if f == "meta":
        return "GEN" if o.startswith("meta.jaxb.") else "SCHEMA"
    if f == "codegen":
        return "GEN"
    if n.startswith("$") or f in {"qom", "conf"}:
        return "MODEL"
    if o in {"impl.DSL", "DSLContext", "impl.DefaultDSLContext"} and row["kind"] == "method":
        return method(n, desc)
    if f in {"dsl", "context"}:
        return "API"
    if f in {"dml", "ddl"}:
        return f.upper()
    if f == "aggregate":
        return "EXPR"
    if f == "select":
        return "SELECT"
    if f == "expression":
        return "API" if o.startswith("Row") and n.startswith(("field", "size")) else "EXPR"
    if f == "table":
        return "MAPPING" if o.startswith("TableRecord") else "SELECT"
    if o.startswith(("impl.AbstractField", "impl.AbstractCondition")):
        return "EXPR"
    if o.startswith(("util.xml.jaxb.", "impl.AbstractFormattable")):
        return "SERVICES"
    if o.startswith(("impl.AbstractDataType", "impl.SQLDataType", "util.sqlite.SQLiteDataType",
                     "impl.AbstractBinding", "impl.AbstractConverter", "impl.AbstractContextConverter")):
        return "CORE"
    if o.startswith(("tools.jdbc.Default", "impl.DefaultConnection")):
        return "LOCAL"
    if o in {"Context", "Clause", "QueryPart", "QueryPartInternal", "Scope", "ResourceManagingScope"}:
        return "CORE"
    if f == "records":
        return "MAPPING"
    if o.startswith(("Batch", "Transaction", "ContextTransaction", "Rollback", "Isolation",
                     "impl.DefaultTransaction", "impl.CallbackTransaction")):
        return "TX"
    if o.startswith(("Parser", "Parse", "PlainSQL", "Queries", "impl.Parser")) or o == "SQL":
        return "PARSER"
    if f == "migrations" or o.startswith(("Loader", "Meta", "Migration", "Diff", "DDLExport", "Explain",
            "History", "Version", "Commits", "File", "Source", "impl.DefaultMeta", "tools.csv")) or "Format" in o:
        return "SERVICES"
    if o.startswith(("DAO", "impl.DAO", "Generator", "Generated", "Embeddable")):
        return "GEN"
    if o.startswith(("JSON", "XML", "Array", "GroupField", "Sort", "Quantified", "Operator", "Collation",
                     "DatePart", "Comparator", "impl.CustomCondition", "impl.CustomField")):
        return "EXPR"
    if o.startswith(("Asterisk", "QualifiedAsterisk", "Path", "impl.AbstractTable", "impl.Table")):
        return "SELECT"
    if o.startswith(("Record", "impl.AbstractRecord", "Publisher", "impl.DefaultRecord",
                     "CloseableResultQuery", "QualifiedRecord", "impl.CustomRecord", "ContextConverter")):
        return "MAPPING"
    if o.startswith(("Query", "BindContext", "RenderContext", "Name", "Param", "Connection",
                     "impl.AbstractQueryPart", "impl.CustomQueryPart")) or f in {"exception", "types"}:
        return "CORE"
    if o.startswith(("Visit", "Diagnostics", "Configuration", "Cache", "Execute", "Log", "tools.jdbc.Mock",
                     "impl.DefaultConfiguration", "impl.Callback", "impl.DefaultExecute")) or "Listener" in o:
        return "MODEL"
    return "API"


def tasks(read):
    for catalog in ("api", "tooling", "manual"):
        for r in csv.DictReader(read(catalog + ".tsv"), delimiter="\t", quoting=csv.QUOTE_NONE):
            if catalog == "manual":
                yield r["packet"], catalog, r["anchor"] + ":" + r["example"], r["result"], r["edition"]
            else:
                yield ("SQ-" + owner(r), catalog, r["id"], r["support"],
                       r["owner"] + "." + r["name"] + " " + r["descriptor"])


def rows():
    return tasks(lambda name: (ROOT / name).read_text(encoding="utf-8").splitlines())


def summary(items):
    counts, hashes, seen = {}, {}, set()
    for packet, catalog, uid, state, _ in items:
        key = (catalog, uid)
        if key in seen:
            raise ValueError(f"Duplicate review key {key}")
        seen.add(key)
        counts.setdefault(packet, Counter())[catalog] += 1
        hashes.setdefault(packet, sha256()).update(f"{catalog}\t{uid}\t{state}\n".encode())
    return {p: {**counts[p], "sha256": hashes[p].hexdigest()} for p in sorted(counts)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", help="e.g. SQ-SELECT, omit to summarize all")
    parser.add_argument("--all", action="store_true", help="emit all keys as TSV")
    args = parser.parse_args()
    if args.packet or args.all:
        writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
        writer.writerow(["packet", "catalog", "key", "marker", "detail"])
        count = 0
        for item in rows():
            if not args.packet or args.packet == item[0]:
                writer.writerow(item)
                count += 1
        if not count:
            raise SystemExit("No assigned baseline entries for this packet")
    else:
        for packet, stats in summary(rows()).items():
            print(packet, stats)
