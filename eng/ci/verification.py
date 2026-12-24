#!/usr/bin/env python3
"""Accept only successful completion of the unconditional document-check job."""
import json
import os
import sys


def verify(needs: object) -> None:
    if not isinstance(needs, dict) or set(needs) != {"documents"}:
        raise ValueError("Expected exactly the documents job in NEEDS")
    documents = needs["documents"]
    if not isinstance(documents, dict) or documents.get("result") != "success":
        result = documents.get("result") if isinstance(documents, dict) else documents
        raise ValueError(f"Document checks must succeed; got {result!r}")


def main() -> int:
    try:
        verify(json.loads(os.environ["NEEDS"]))
    except (KeyError, ValueError, TypeError) as error:
        print(f"CI verification failed: {error}", file=sys.stderr)
        return 1
    print("Verified successful document check completion.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
