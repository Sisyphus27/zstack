"""Reconcile a fixed list of required IDs with receipts. No scheduling or scope decisions."""
import json
import sys


def ids(values):
    if not isinstance(values, (list, tuple)) or not all(
        isinstance(x, str) and x.strip() for x in values
    ):
        raise ValueError("use a list of nonempty work IDs")
    return values


def select_work(*, required, done=(), active=(), issues=()):
    """Partition required IDs once, in input order. Conflicting receipts need inspection."""
    done, active, issues = (set(ids(items)) for items in (done, active, issues))
    issues |= done & active
    result = {"ready": [], "reuse": [], "wait": [], "inspect": []}
    for key in dict.fromkeys(ids(required)):
        if key in issues:
            result["inspect"].append(key)
        elif key in active:
            result["wait"].append(key)
        elif key in done:
            result["reuse"].append(key)
        else:
            result["ready"].append(key)
    return result


if __name__ == "__main__":
    try:
        work = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        output = json.dumps(select_work(**work), ensure_ascii=False)
        sys.stdout.buffer.write((output + "\n").encode("utf-8"))
    except (TypeError, ValueError) as error:
        sys.exit(f"next_work: {error}")
