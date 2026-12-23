"""Small closed schemas and repository-local document links. No network."""
import json
from pathlib import Path
import re
from urllib.parse import unquote


def require(test, message):
    if not test:
        raise ValueError(message)


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), f"Duplicate JSON key in {list(result)}")
    return result


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def keys(row, names):
    require(isinstance(row, dict) and set(row) == set(names.split()),
            f"Expected exactly {names} in {str(row)[:120]}")


def distinct(values, where):
    require(isinstance(values, list) and all(isinstance(x, str) and x.strip() for x in values)
            and len(set(values)) == len(values), f"Invalid or duplicate values in {where}")
    return set(values)


def check_links(paths=None):
    root = Path.cwd()
    if paths is None:
        paths = [Path("README.md"), Path("CURRENT-PHASE.md"), Path("eng/ci/README.md"),
                 *Path("docs/sqlite").rglob("*.md"), *Path("ledger").rglob("*.md")]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        require(text.startswith("# "), f"{path} needs a title")
        prose = re.sub(r"^```.*?^```.*?$", "", text, flags=re.M | re.S)
        for url in re.findall(r"\]\(([^)\s]+)\)", prose):
            if url.startswith(("https://", "http://", "#", "mailto:")):
                continue
            link = (path.parent / unquote(url.split("#")[0])).resolve()
            require(link.is_relative_to(root) and link.exists(), f"{path} broken link {url}")
