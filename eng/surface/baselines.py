"""Offline reproduction of jOOQ 3.21 guide metadata and 3.21.10 build-tool declarations."""
import argparse
from collections import Counter
from hashlib import sha256
from html import unescape
from pathlib import Path
import re

from inventory import HEADER, OUTPUT, inventory

MODULES = (
    ("jooq-meta", "a943adbcdb558a54a2cbed1882761db04a26e64ab0a55ede6cf7ee7c705bf830",
     "500286d5f1dedcfd71ce4072f3b9e16ab1573df3c9edd4486fdbd3598ff2100c"),
    ("jooq-codegen", "92689cb41113f56b5f872568776e5f270039f22bcb9d5af769a81cab5296520a",
     "88e79be8c82a4847b0d9068184ca36965ec89d2a3512dd92476e43b924aed363"),
)
MANUAL_HEADER = "section\tanchor\texample\tedition\tsqlite\tresult\tjava_sha256\tsql_sha256\tpacket"
SECTIONS = {
    3: "API API MODEL API MODEL SELECT DDL TX PARSER CORE SELECT EXPR EXPR CORE EXPR SELECT "
       "API PARSER SELECT PARSER SERVICES SERVICES SERVICES CORE CORE CORE API API API API",
    4: "CORE LOCAL API MAPPING CORE LOCAL LOCAL TX SERVICES SERVICES SERVICES SERVICES MAPPING "
       "MAPPING GEN TX CORE MODEL SERVICES LOCAL TX MODEL MODEL PARSER MODEL MODEL MODEL MODEL MODEL "
       "CORE MAPPING",
    5: "GEN GEN GEN GEN GEN GEN GEN GEN GEN SCHEMA GEN GEN GEN GEN GEN GEN GEN GEN GEN",
}


def section_owner(section, anchor):
    major, sub, child, *_ = [int(n) for n in section.split(".")] + [0, 0]
    owner = SECTIONS[major].split()[sub]
    if ((major, sub) == (3, 5) and child >= 4) or (major, sub, child) in {(3, 10, 19), (3, 6, 8)}:
        owner = "DML"
    if (major, sub) == (3, 11) and child in {34, 36, 38}:
        owner = "SELECT"
    if (major, sub, child) == (3, 6, 9):
        owner = "SERVICES"
    if (major, sub) == (3, 25):
        owner = {6: "PARSER", 8: "MODEL", 9: "MODEL", 10: "MODEL"}.get(child, owner)
    if anchor.startswith("data-type") and anchor.endswith("-binding"):
        owner = "MAPPING"
    return "SQ-" + owner


def applies(label):
    if label in ("All dialects", "SQLite"):
        return True
    m = re.fullmatch(r"SQLite 3\.(\d+)(\+| to 3\.(\d+))?", label)
    if not m:
        raise ValueError(f"Unknown SQLite label {label!r}")
    lo = int(m[1])
    hi = 999 if m[2] == "+" else int(m[3] or lo)
    return lo <= 45 <= hi


def fingerprint(text):
    return sha256(unescape(text).replace("\r\n", "\n").strip().encode()).hexdigest()


def guide(html):
    # Keep a stable anchor and ordinal. HTML counter IDs and page chrome change between builds.
    for section in html.split('<a class="manual-single-page-anchor"')[1:]:
        anchor = section.split('id="', 1)[1].split('"', 1)[0]
        number = re.search(r'<h2>\s*<a [^>]+>([345]\.[0-9.]*) ', section)
        if not number:
            continue
        key = number[1].rstrip(".")
        packet = section_owner(key, anchor)
        flag = re.search(r"(✅|❌)&nbsp;Open Source Edition", section)
        if not flag:
            raise ValueError(f"{anchor} missing edition")
        edition = "oss" if flag[1] == "✅" else "other"
        examples = section.split("<h3>Dialect support</h3>")[1:]
        if not examples:
            yield key, anchor, "0", edition, "-", "topic", "-", "-", packet
        for i, example in enumerate(examples, 1):
            body, marker, _ = example.partition("Generated with jOOQ 3.21.")
            java = re.findall(r"<pre[^>]+lang-java[^>]*>(.*?)</pre>", body, re.S)
            pairs = re.findall(r"<h4>([^<]+)</h4>\s*</div>\s*<pre[^>]+lang-sql[^>]*>(.*?)</pre>", body, re.S)
            choices = [(label, sql) for labels, sql in pairs for label in labels.split(", ")
                       if (label.startswith("SQLite") or label == "All dialects") and applies(label)]
            if not marker or len(java) != 1 or len(choices) != 1:
                raise ValueError(f"{anchor}#{i} ambiguous or missing dialect block")
            label, sql = choices[0]
            state = "unsupported" if sql.strip() == "/* UNSUPPORTED */" else "rendered"
            yield key, anchor, str(i), edition, label, state, fingerprint(java[0]), fingerprint(sql), packet


def tooling(directory):
    for module in MODULES:
        entries = []
        for row, member, parents in inventory(directory, *module):
            shape = "\t".join([str(member.access), member.signature, *parents])
            generic = sha256(shape.encode()).hexdigest()
            entries.append((*row, generic))
        yield from sorted(entries, key=lambda row: row[2:6])


def snapshot(path, header, items, write):
    rows = list(items)
    data = (header + "\n" + "".join("\t".join(row) + "\n" for row in rows)).encode()
    print(path.name, len(rows), sha256(data).hexdigest())
    if write:
        path.write_bytes(data)
    elif path.read_bytes() != data:
        raise SystemExit(f"{path} differs. Inspect upstream changes before updating the snapshot.")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="manual.html and pinned metadata and generator jars")
    parser.add_argument("--write", action="store_true", help="replace reviewed snapshots")
    args = parser.parse_args()
    manual = snapshot(OUTPUT.with_name("manual.tsv"), MANUAL_HEADER,
                      guide((args.directory / "manual.html").read_text(encoding="utf-8")), args.write)
    print(Counter((r[3], r[5]) for r in manual))
    extra = snapshot(OUTPUT.with_name("tooling.tsv"), HEADER + "\tshape_sha256",
                     tooling(args.directory), args.write)
    print(Counter((r[1], r[3]) for r in extra))
