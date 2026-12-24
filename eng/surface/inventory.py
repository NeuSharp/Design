"""Rebuild the public jOOQ runtime census from pinned local Maven artifacts."""

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
from struct import Struct
from zipfile import ZipFile

VERSION = "3.21.10"
BINARY = "e02139e3f7538b969fccc0173650462b16bf60d909732a42b6f45f48f31a90cd"
SOURCES = "84d16943700b34bc0adde812d7c67ca46df0d49648d1db75b913e63ec1312420"
OUTPUT = Path(__file__).resolve().parents[2] / "docs/sqlite/surface/api.tsv"
HEADER = "id\tfamily\towner\tkind\tname\tdescriptor\tsupport\tflags\tcs"
PUBLIC, STATIC, BRIDGE, VARARGS, INTERFACE, SYNTHETIC = 1, 8, 64, 128, 512, 4096
SUPPORT = "Lorg/jooq/Support;"
U2 = Struct(">H")


def artifact(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit(f"{path}: SHA-256 mismatch")
    return ZipFile(BytesIO(data))


@dataclass
class Member:
    access: int
    name: str
    descriptor: str
    annotations: dict
    signature: str
    enclosing: str = ""


@dataclass
class Type:
    declaration: Member
    parents: list
    members: list


class Reader:
    """The JVMS §4 subset used by these two pinned artifacts. Never load classes."""

    def __init__(self, data):
        self.read = BytesIO(data).read

    def u2(self):
        return U2.unpack(self.read(2))[0]

    def constant_pool(self):
        self.pool = [None]
        count = self.u2()
        sizes = {3: 4, 4: 4, 5: 8, 6: 8, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4,
                 15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
        while len(self.pool) < count:
            tag = self.read(1)[0]
            if tag == 1:
                # Identifiers in this artifact are ASCII. String literals may use
                # modified UTF-8, including NUL and surrogate pairs.
                data = self.read(self.u2()).replace(b"\xc0\x80", b"\0")
                self.pool.append(data.decode("utf-8", "surrogatepass"))
            elif tag == 7:
                self.pool.append(self.u2())
            else:
                self.read(sizes[tag])
                self.pool.extend([None] * (2 if tag in (5, 6) else 1))

    def text(self):
        return self.pool[self.u2()]

    def class_name(self):
        index = self.text()
        return self.pool[index] if index else ""

    def annotation(self):
        name = self.text()
        return name, {self.text(): self.value() for _ in range(self.u2())}

    def value(self):
        tag = self.read(1)
        if tag == b"[":
            return [self.value() for _ in range(self.u2())]
        if tag == b"e":
            self.u2()  # enum type
            return self.text()
        if tag == b"@":
            return self.annotation()
        self.u2()  # Unused constant or class literal
        return None

    def attributes(self, access, name, descriptor):
        annotations = {}
        enclosing = ""
        signature = ""
        for _ in range(self.u2()):
            attribute = self.text()
            size = int.from_bytes(self.read(4), "big")
            if attribute in ("RuntimeVisibleAnnotations", "RuntimeInvisibleAnnotations"):
                annotations.update(self.annotation() for _ in range(self.u2()))
            elif attribute == "Signature":
                signature = self.text()
            elif attribute == "InnerClasses" and descriptor == "type":
                for _ in range(self.u2()):
                    inner = self.class_name()
                    outer = self.class_name()
                    self.u2()
                    inner_access = self.u2()
                    if inner == name:
                        access = inner_access
                        enclosing = outer
            else:
                self.read(size)
        return Member(access, name, descriptor, annotations, signature, enclosing)

    def parse(self):
        self.read(8)  # file magic and version
        self.constant_pool()
        access, name = self.u2(), self.class_name()
        parents = [self.class_name()]
        parents.extend(self.class_name() for _ in range(self.u2()))
        members = []
        for methods in (False, True):
            for _ in range(self.u2()):
                m = self.attributes(self.u2(), self.text(), self.text())
                if m.access & PUBLIC and not m.access & SYNTHETIC and not (methods and m.access & BRIDGE):
                    members.append(m)
        return Type(self.attributes(access, name, "type"), parents, members)


def read_types(directory, module_name="jooq", binary_hash=BINARY, source_hash=SOURCES):
    with artifact(directory / f"{module_name}-{VERSION}-sources.jar", source_hash) as sources:
        module = sources.read("module-info.java").decode()
        exports = {name.replace(".", "/") for name in re.findall(r"^\s*exports ([\w.]+);", module, re.M)}
    with artifact(directory / f"{module_name}-{VERSION}.jar", binary_hash) as jar:
        types = {p[:-6]: Reader(jar.read(p)).parse() for p in jar.namelist()
                 if p.startswith("org/jooq/") and p.endswith(".class")}

    def visible(name):
        access = types[name].declaration.access
        if not access & PUBLIC or access & SYNTHETIC:
            return False
        outer = types[name].declaration.enclosing
        if outer:
            return visible(outer)
        return name.rsplit("/", 1)[0] in exports

    public = {name for name in types if visible(name)}
    # Hidden bases can contribute public members, e.g. AbstractTable / TableImpl.
    owners = public.copy()
    queue = list(owners)
    while queue:
        for parent in types[queue.pop()].parents:
            if parent in types and parent not in owners:
                owners.add(parent)
                queue.append(parent)
    for name in sorted(owners):
        yield name, types[name], name not in public


def family(owner):
    if owner == "impl.DSL":
        return "dsl"
    if owner == "DSLContext":
        return "context"
    if owner.startswith("impl.QOM$") or owner == "impl.QOM":
        return "qom"
    if "." in owner:
        return owner.split(".")[0]
    for prefix, group in (
        (("Select", "With", "CommonTable", "DerivedColumn"), "select"),
        (("Insert", "Update", "Delete", "Merge", "Truncate"), "dml"),
        (("Alter", "Create", "Drop", "Constraint", "Grant", "Revoke", "CommentOn"), "ddl"),
        (("Table", "Join", "Divide"), "table"),
        (("Field", "Condition", "Row", "Between", "Case", "Compare", "Like"), "expression"),
        (("Window", "Aggregate", "GroupConcat", "OrderedAggregate", "OptionallyOrdered"), "aggregate"),
        (("Record", "Result", "Cursor", "Mapper", "Updatable", "Embeddable", "Store"), "records"),
        (("Transaction", "Batch", "Connection", "Execute", "Loader", "Query"), "execution"),
        (("DataType", "Converter", "Binding", "Param"), "types"),
    ):
        if owner.startswith(prefix):
            return group
    return "api"


def support(annotations):
    if SUPPORT not in annotations:
        return "none"
    dialects = annotations[SUPPORT].get("value", [])
    if not dialects:
        return "all"
    return "sqlite" if "SQLITE" in dialects else "other"


def flags(member, kind, hidden):
    values = []
    if hidden:
        values.append("base")
    if member.access & STATIC:
        values.append("static")
    if member.access & VARARGS and kind in ("ctor", "method"):
        values.append("varargs")
    if member.signature:
        values.append("signature")
    for annotation, label in (
        ("java/lang/Deprecated", "deprecated"),
        ("org/jooq/PlainSQL", "plain"),
        ("org/jooq/Internal", "internal"),
        ("org/jetbrains/annotations/ApiStatus$Internal", "internal"),
        ("org/jetbrains/annotations/ApiStatus$Experimental", "experimental"),
        ("org/jetbrains/annotations/Blocking", "blocking"),
        ("org/jetbrains/annotations/NotNull", "nonnull"),
        ("org/jetbrains/annotations/Nullable", "nullable"),
    ):
        if f"L{annotation};" in member.annotations:
            values.append(label)
    return ",".join(sorted(set(values))) or "-"


def spelling(name, kind, owner):
    if kind in ("type", "ctor"):
        name = owner.split(".")[-1].split("$")[-1]
        if name == "QueryPart":
            return "IQueryPart"
        name = re.sub(r"DSL|SQL(?!ite)|JSONB?|QOM|XML|DML|DDL|DAO", lambda m: m[0].title(), name)
    if kind == "method":
        name = name.removesuffix("_")
    if name.startswith("$"):
        return "Qom" + name[1:2].upper() + name[2:]
    return name[:1].upper() + name[1:]


def inventory(directory, *module):
    for path, declaration, hidden in read_types(directory, *module):
        owner = path.removeprefix("org/jooq/").replace("/", ".")
        for m in [declaration.declaration, *declaration.members]:
            name, descriptor = m.name, m.descriptor
            if descriptor == "type":
                kind, name, descriptor = "type", owner.split(".")[-1], f"L{path};"
            elif name == "<init>":
                if hidden:
                    continue
                kind = "ctor"
            elif descriptor.startswith("("):
                if hidden and declaration.declaration.access & INTERFACE and m.access & STATIC:
                    continue
                kind = "method"
            else:
                kind = "field"
            key = (owner, kind, name, descriptor)
            uid = hashlib.sha256("\t".join(key).encode()).hexdigest()[:16]
            row = (uid, family(owner), *key, support(m.annotations),
                   flags(m, kind, hidden), spelling(name, kind, owner))
            yield row, m, declaration.parents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory containing both pinned JARs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="replace the reviewed snapshot")
    mode.add_argument("--inspect", metavar="ID", help="print JVM signature and direct supertypes")
    mode.add_argument("--details", action="store_true", help="emit all entries as JSON Lines on stdout")
    parser.add_argument("--module", choices=["jooq", "jooq-meta", "jooq-codegen"], default="jooq",
                        help="select a module for --inspect or --details")
    args = parser.parse_args()
    module = ()
    if args.module != "jooq":
        if not (args.inspect or args.details):
            parser.error("use baselines.py to check the tooling snapshot")
        from baselines import MODULES
        module = next(m for m in MODULES if m[0] == args.module)
    rows = []
    for row, member, parents in inventory(args.directory, *module):
        if row[0] == args.inspect or args.details:
            detail = {
                "entry": dict(zip(HEADER.split("\t"), row)),
                "signature": member.signature or None,
                "access": member.access,
                "parents": parents,
                "annotationTypes": sorted(member.annotations),
                "dialects": member.annotations.get(SUPPORT, {}).get("value"),
            }
            print(json.dumps(detail, indent=2 if args.inspect else None))
            if args.inspect:
                return
            continue
        rows.append(row)
    if args.details:
        return
    if args.inspect:
        raise SystemExit(f"Unknown id {args.inspect}")
    if len({r[0] for r in rows}) != len(rows):
        raise SystemExit("Duplicate keys or id collision")
    rows.sort(key=lambda row: row[2:6])
    data = (HEADER + "\n" + "".join("\t".join(row) + "\n" for row in rows)).encode()
    print(len(rows), Counter(row[3] for row in rows), Counter(row[6] for row in rows))
    print(hashlib.sha256(data).hexdigest())
    if args.write:
        OUTPUT.write_bytes(data)
    elif OUTPUT.read_bytes() != data:
        raise SystemExit("Snapshot differs from the inventory")


if __name__ == "__main__":
    main()
