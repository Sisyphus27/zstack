"""Extract worker claims from a public T3 thread snapshot, without authorizing them."""
import json


_PREFIX = "ZSTACK/1 "
_KINDS = ("progress", "result", "counter", "blocked")
_TERMINAL = ("completed", "failed", "cancelled", "canceled", "interrupted", "aborted", "error")
_ACTIVE = ("preparing", "starting", "queued", "running", "waiting")


def _identifier(value):
    if (not isinstance(value, str) or not value or len(value) > 2048
            or not value.isprintable() or value.strip() != value):
        raise ValueError("invalid T3 thread or attempt identifier")
    return value


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key in T3 report")
    return obj


def _decode(line, attempt):
    if len(line.encode()) > 65536:
        raise ValueError("T3 report exceeds 64 KiB")
    try:
        claim = json.loads(line[len(_PREFIX):], object_pairs_hook=_unique)
        # Reject non-finite numbers and invalid Unicode, including inside facts.
        json.dumps(claim, allow_nan=False, ensure_ascii=False).encode()
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid T3 report JSON") from exc
    if not isinstance(claim, dict):
        raise ValueError("T3 report must be an object")
    if _identifier(claim.get("attempt")) != attempt:
        return None
    if (claim.keys() != {"attempt", "kind", "summary", "facts"}
            or claim["kind"] not in _KINDS or not isinstance(claim["facts"], dict)
            or not isinstance(claim["summary"], str) or not claim["summary"].strip()):
        raise ValueError("invalid T3 report fields")
    return claim


def _truncated(obj):
    flags = [obj.get(key, False) for key in ("textTruncated", "truncated")]
    if not all(type(flag) is bool for flag in flags):
        raise ValueError("invalid T3 truncation flag")
    return any(flags)


def confirms(page, status, source):
    """Only a complete page can witness the particular receipt being used."""
    return (status == "completed" and page["terminal"] and not page["incomplete"]
            and any(r["kind"] == "result" and r["source"] == source for r in page["reports"]))


def collect(snapshot, *, thread, attempt):
    """Read one page. A terminal thread can still have no usable delivery.

    A single assistant message may contain both a counterexample and a final
    result. Preserve both, in order. Do not let a later result erase a hold.
    """
    _identifier(thread)
    _identifier(attempt)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("thread"), dict):
        raise ValueError("expected a T3 thread snapshot")
    meta = snapshot["thread"]
    if meta.get("threadId") != thread:
        raise ValueError("wrong T3 thread")
    status, items = meta.get("status"), snapshot.get("items")
    if not isinstance(status, str) or not status.strip() or type(snapshot.get("hasMore")) is not bool:
        raise ValueError("invalid T3 status or pagination")
    if not isinstance(items, list) or len(items) > 10000:
        raise ValueError("invalid T3 page size")
    incomplete = _truncated(snapshot) or snapshot["hasMore"] or status not in _ACTIVE + _TERMINAL
    positions = set()
    reports = {}
    unconfirmed = []
    available = 2 * 1024 * 1024
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("type"), str):
            raise ValueError("invalid T3 item")
        pos = item.get("position")
        if type(pos) is not int or not 0 <= pos < 2**63 or pos in positions:
            raise ValueError("invalid or duplicate T3 position")
        positions.add(pos)
        if item["type"] != "assistant_message" or item.get("sourceThreadId", thread) != thread:
            continue
        if _truncated(item) or item.get("status") != "completed":
            incomplete = True
            continue
        text = item.get("text")
        if not isinstance(text, str) or len(text) > available or len(text.encode()) > available:
            raise ValueError("missing or oversized T3 assistant text")
        available -= len(text.encode())
        # A local snapshot carries the current run ID and the message's owner.
        # Legacy live pages can report progress before terminal confirmation.
        current = "runId" not in meta or item.get("runId") == meta["runId"]
        successful = (item.get("runStatus", "completed") == "completed"
                      and (status == "completed" or "runStatus" not in item and status in _ACTIVE))
        frame = 0
        for line in text.split("\n"):
            if not line.startswith(_PREFIX):
                continue
            claim = _decode(line, attempt)
            if claim is None:
                continue
            frame += 1
            if frame > 64:
                raise ValueError("too many frames in a single message")
            suffix = "" if frame == 1 else f"#{frame}"
            report = dict(claim, source=f"t3:{thread}:{pos}{suffix}")
            # Failed or superseded runs can still supply negative evidence.
            if claim["kind"] == "result" and not (current and successful):
                unconfirmed.append(report)
            else:
                reports[(pos, frame)] = report
    page = dict(reports=[reports[p] for p in sorted(reports)],
                terminal=status in _TERMINAL, incomplete=incomplete)
    if unconfirmed:
        page["unconfirmed"] = unconfirmed
    return page
