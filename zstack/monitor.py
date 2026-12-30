"""Host-owned observation journal; never use it as project authority."""
import datetime as dt
import hashlib
import json
import sqlite3
from pathlib import Path

from .plan import encode, key, project_key
from .storage import transaction


class ConcurrentObservation(ValueError):
    """Another poll committed before this one could update the same binding."""


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _stamp(now):
    return now.astimezone(dt.timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def _row(conn, project, epoch):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_watch'").fetchone():
        return None
    return conn.execute("SELECT * FROM z_watch WHERE project=? AND epoch=?", (project,epoch)).fetchone()


def current(conn, state, *, now=None):
    """Reads do not create tables, touch timestamps or acknowledge a notification."""
    row = _row(conn, state["project"], state["epoch"])
    if not row:
        if _last_binding(conn,state["project"]).get("guard"):
            return dict(status="unavailable",issues=["新任期待重新绑定观测进程"],
                        guard_execution=True,contexts=[],children=[],parent=None)
        return None
    obs = json.loads(row["body"])
    obs["bound_parent"] = json.loads(row["binding"])["parent"]
    obs["as_of"] = _stamp(dt.datetime.fromtimestamp(row["heartbeat"], dt.timezone.utc))
    obs.pop("window",None)
    trusted = _trusted(conn,state)
    if trusted["seq"]!=obs["trusted_seq"]:
        obs.update(turns_since_update=0, trusted_seq=trusted["seq"])
    age = (now or _now()).timestamp() - row["heartbeat"]
    if age > row["ttl"] or age < -5:
        obs["status"] = "stale"
        obs["issues"] = ["观测进程心跳已过期，不能推定当前运行状态"]
    # A callback receipt proves the local adapter produced output, not model compliance.
    obs["contexts"] = [dict(provider=r[0],emitted_at=r[1]) for r in conn.execute(
        "SELECT provider,max(emitted_at) FROM z_context WHERE project=? AND epoch=? GROUP BY provider",
        (state["project"],state["epoch"]))]
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_hook_receipts'").fetchone():
        obs["hooks"] = [dict(row) for row in conn.execute(
            """SELECT provider,event,outcome,at,calls FROM z_hook_receipts
               WHERE project=? AND epoch=? ORDER BY provider,event""",(state["project"],state["epoch"]))]
    return obs


# This observational domain is initialized only by an explicit monitor command.
# No observations advance the user's decision cursor or grant capabilities.
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS z_turn_sources(
        id INTEGER PRIMARY KEY, digest TEXT NOT NULL, renderer INTEGER NOT NULL, display TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS z_watch(
        project TEXT, epoch INTEGER, binding TEXT NOT NULL, heartbeat REAL, ttl INTEGER,
        body TEXT NOT NULL, emitted TEXT NOT NULL, PRIMARY KEY(project,epoch))""",
    """CREATE TABLE IF NOT EXISTS z_turns(
        id INTEGER PRIMARY KEY, project TEXT, revision INTEGER, epoch INTEGER,
        parent TEXT, run TEXT, at TEXT, body TEXT NOT NULL,
        UNIQUE(project,parent,run))""",
    """CREATE INDEX IF NOT EXISTS z_recent ON z_turns(project,revision,id)""",
    """CREATE TABLE IF NOT EXISTS z_context(
        project TEXT, epoch INTEGER, provider TEXT, session TEXT, stamp TEXT, emitted_at TEXT,
        PRIMARY KEY(project,epoch,provider,session))""",
    """CREATE TABLE IF NOT EXISTS z_delegations(
        project TEXT, event TEXT, version INTEGER, origin TEXT, child TEXT, ordinal INTEGER,
        revision INTEGER, epoch INTEGER, body TEXT NOT NULL, disposition TEXT NOT NULL,
        PRIMARY KEY(project,event,version))""",
    """CREATE TABLE IF NOT EXISTS z_child_cache(
        origin TEXT, child TEXT, snapshot TEXT NOT NULL, PRIMARY KEY(origin,child))""",
    """CREATE INDEX IF NOT EXISTS z_child_runs ON z_delegations(project,origin,child,ordinal)""",
)


def _digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()[:32]


def _delegations(conn, project, origin=None):
    """Last version of each child turn. Reading a legacy database never migrates it."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_delegations'").fetchone():
        return []
    sql = """SELECT d.* FROM z_delegations d WHERE project=?
             AND NOT EXISTS(SELECT 1 FROM z_delegations n WHERE n.project=d.project
                            AND n.event=d.event AND n.version>d.version)"""
    if origin:
        return conn.execute(sql+" AND origin=? AND ordinal IS NOT NULL ORDER BY ordinal, rowid",
                            (project,origin))
    return conn.execute(sql+" AND disposition NOT IN ('adopt','reject','superseded')", (project,))


def pending_delegations(conn, state):
    """Keep raw local lookup references separate from the anonymous feedback index."""
    events, sources = [], {}
    for row in _delegations(conn,state["project"]):
        detail = json.loads(row["body"])
        sources[row["event"]] = dict(thread=row["child"], run=detail["run"],
                                     parent=detail["parent"], parent_run=detail["owner"],
                                     delegation_id=detail["link"], attempt=detail["attempt"])
        events.append(dict(key=row["event"],ref="D-"+row["event"][:10],
                           task=detail["task"],status=detail["status"],delivery=detail["delivery"],
                           version=row["version"],disposition=row["disposition"],
                           revision=row["revision"],epoch=row["epoch"],
                           correction=detail.get("correction",False),
                           disposition_seq=detail.get("disposition_seq")))
    order = ("gap","failed","unknown","completed","waiting","running")
    events.sort(key=lambda e:(e["disposition"]!="pending",order.index(e["status"]),e["key"]))
    return events, sources


def _advance(conn, previous, disposition, **changes):
    """Keep the observation history distinct from the trusted host's decision log."""
    body = dict(json.loads(previous["body"]), **changes)
    if disposition == "pending":
        body.pop("disposition_seq",None)
    row = dict(previous, version=previous["version"]+1, body=encode(body), disposition=disposition)
    conn.execute("""INSERT INTO z_delegations VALUES
        (:project,:event,:version,:origin,:child,:ordinal,:revision,:epoch,:body,:disposition)""", row)


def _children_seen(conn, state, origin, parent, children, cursors, *, window=()):
    """Capture metadata changes. Neither a child run nor an ACK is a verified result."""
    project = state["project"]

    def save(child, item, *, historical=False, gap=False):
        thread, run = item["thread"], item["run"]
        slot = [(t,s["attempt"]) for t,s in state["slots"].items()
                if s.get("thread")==thread and s.get("attempt")]
        task, attempt = slot[0] if len(slot)==1 and item.get("ordinal")==1 and not gap else (None,None)
        # A replayed turn has no trustworthy parent-run or delivery metadata.
        owner, link = item.get("parent_run"), item.get("delegation_id")
        event = _digest([origin,thread,owner,link,run,attempt,gap])
        if not historical and not gap:
            child["event"] = event
        delivery = item.get("delivery")
        if delivery not in (None,"pending","queued","disposed","delivered","acknowledged","failed"):
            delivery = "unknown"
        body = dict(run=run,parent=parent,owner=owner,link=link,task=task,attempt=attempt,phase=item.get("delegation"),
                    status="gap" if gap else item["status"],delivery=delivery)
        # A complete native follow-up can fit between polls, reusing both
        # the delegation ID and the parent run. Its old finding is stale.
        if run is None and body["status"] == "completed":
            body["native_interval"] = [item["started_at"],item["completed_at"]]
        prior = conn.execute("""SELECT * FROM z_delegations WHERE project=? AND event=?
                              ORDER BY version DESC LIMIT 1""", (project,event)).fetchone()
        if prior:
            old = json.loads(prior["body"])
            old.pop("disposition_seq",None)
            if "native_interval" in old:
                body.setdefault("native_interval",None)
            # The live observer carries the ACK. Improving transport alone must
            # not invalidate independent evidence pinned to this event version.
            if (old.get("delivery") == "delivered" and delivery == "acknowledged"
                    and old["status"] == "completed"):
                old["delivery"] = delivery
            if old.get("correction"):
                body["correction"] = True
            if old != body:
                if prior["disposition"] in ("adopt","reject") or old["status"] == "completed":
                    body["correction"] = True
                _advance(conn,prior,"pending",**body)
            return
        if run and not gap and not historical:
            placeholder = _digest([origin,thread,owner,link,None,None,False])
            pending = conn.execute("""SELECT * FROM z_delegations WHERE project=? AND event=?
                                    ORDER BY version DESC LIMIT 1""",(project,placeholder)).fetchone()
            if pending and pending["disposition"] not in ("adopt","reject","superseded"):
                _advance(conn,pending,"superseded")
        conn.execute("INSERT INTO z_delegations VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (project,event,1,origin,thread,None if gap else item.get("ordinal"),
                      state["revision"],state["epoch"],encode(body),"pending"))

    for child in children:
        thread = child["thread"]
        # Parent recency is a display hint only. Sliding the observation window
        # must never create another version of a delivery.
        child["current_owner"] = child.get("parent_run") in window
        cursor = cursors.get(thread)
        for earlier in child.pop("history",[]):
            if cursor and earlier["run"] == cursor[1]:
                # Do not transfer the latest delegation's ACK to its predecessor.
                previous = conn.execute("""SELECT * FROM z_delegations WHERE project=? AND event=?
                                        ORDER BY version DESC LIMIT 1""",(project,cursor[2])).fetchone()
                old = json.loads(previous["body"])
                if old["status"] in ("running","waiting"):
                    status = earlier["status"] if earlier["status"] == "failed" else "unknown"
                    _advance(conn,previous,"pending",status=status)
            else:
                save(child,earlier,historical=True)
        if child.get("gap"):
            save(child,child,gap=True)
        save(child,child)


def _state(conn, binding):
    from .runtime import _authority
    row = conn.execute("SELECT body FROM projects WHERE id=?", (binding["project"],)).fetchone()
    if not row:
        raise ValueError("unknown project")
    state = json.loads(row[0])
    _authority(state, binding)
    return state


def _trusted(conn, state):
    # A discussion candidate, a new side task, or a heartbeat is not a decision.
    return conn.execute("""SELECT seq,at FROM events WHERE project=? AND revision=?
        AND kind IN ('init','revised','amended','handoff','baseline','memo','accepted','held','execution')
        ORDER BY seq DESC LIMIT 1""", (state["project"],state["revision"])).fetchone()


def _last_binding(conn, project):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_watch'").fetchone():
        return {}
    row = conn.execute("SELECT binding FROM z_watch WHERE project=? ORDER BY epoch DESC LIMIT 1",
                       (project,)).fetchone()
    return json.loads(row[0]) if row else {}


def require_live(conn,state):
    """Only an explicitly enrolled host needs a live monitor for new actions."""
    binding = _last_binding(conn,state["project"])
    if binding.get("guard"):
        row = current(conn,state)
        if not row or row["status"]!="ok":
            raise ValueError("a fresh monitor observation is required for this action")
        if binding.get("required_context"):
            from .record import overview
            if not overview(conn,state)["observation"]["context_current"]:
                raise ValueError("current feedback has not been returned by the bound callback")


def check_context(conn, result):
    """The callback output is observable. Model comprehension is not."""
    obs=result.get("observation")
    if not obs:
        return
    required=_last_binding(conn,result["project"]).get("required_context")
    if required:
        from .context import fingerprint
        receipt=conn.execute("""SELECT stamp FROM z_context WHERE project=? AND epoch=?
                              AND provider=? AND session=?""",
                             (result["project"],result["epoch"],*required)).fetchone()
        obs.update(required_provider=required[0],context_current=bool(
            receipt and obs["status"]=="ok" and receipt[0]==fingerprint(result)))


def _observed_run(obs):
    """The latest observed parent, not the whole window or a count of tool calls."""
    run = (obs.get("parent") or {}).get("run")
    rows = obs.get("children")
    if (not run or obs.get("status") != "ok" or obs.get("child_page_truncated") is not False
            or rows is None or any(not c.get("parent_run") for c in rows)):
        return None
    owned = [c for c in rows if c["parent_run"] == run]
    return dict(run=run, children=_counts(owned),
                confirmed_native=_counts(c for c in owned if c.get("provider_native")))


def _counts(rows):
    counts = {}
    for child in rows:
        label = child["status"]
        counts[label] = counts.get(label, 0) + 1
    return counts


def health(status):
    """Report the observation path and callback evidence separately, with no excerpts."""
    obs=status.get("observation") or {}
    return dict(bound_parent=obs.get("bound_parent"),
                observation=obs.get("status","not_configured"),as_of=obs.get("as_of"),
                issues=obs.get("issues",[]),children=_counts(obs.get("children",[])),
                observed_run=_observed_run(obs),guard_execution=obs.get("guard_execution",False),
                required_provider=obs.get("required_provider"),context_current=obs.get("context_current"),
                callback_outputs=obs.get("contexts",[]),hook_receipts=obs.get("hooks",[]),
                priority=status["feedback"]["priority"])


def bind_handoff(conn, state, previous, parent):
    """Join a verified local rebind to the host handoff transaction."""
    if (not previous or _last_binding(conn,state["project"])!=previous or previous.get("guard")
            or previous.get("required_context") or _row(conn,state["project"],state["epoch"])):
        raise ValueError("observation binding or protection changed")
    actor = {k:state[k] for k in ("project","revision","epoch","controller")}
    now=_now()
    binding = dict(previous,**actor,parent=parent,since=_stamp(now))
    obs = dict(status="unavailable",issues=["新任期等待首次观测"],parent=None,children=[],
               guard_execution=False,trusted_seq=_trusted(conn,state)["seq"],turns_since_update=0,
               project=actor["project"],epoch=actor["epoch"],revision=actor["revision"])
    conn.execute("INSERT INTO z_watch VALUES(?,?,?,?,?,?,?)",
                 (state["project"],state["epoch"],encode(binding),now.timestamp(),60,encode(obs),"[]"))


def recent(conn, state, limit=3):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_turns'").fetchone():
        return []
    joined=conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_turn_sources'").fetchone()
    extra="LEFT JOIN z_turn_sources s ON t.id=s.id" if joined else ""
    display="s.display" if joined else "NULL"
    rows=conn.execute(f"""SELECT t.id,t.epoch,t.body,{display} FROM z_turns t {extra}
                           WHERE project=? AND revision=? ORDER BY t.at DESC,t.id DESC LIMIT ?""",
                      (state["project"],state["revision"],limit))
    result=[]
    for i,epoch,body,shown in rows:
        item=dict(json.loads(body),id=i,epoch=epoch,verified=False)
        if shown is not None:
            item["text"]=shown
        result.append(item)
    return result


def _prepare(db, actor, directory, parent, t3, since, *, guard=False, required_context=None):
    from .journal import _utc
    if required_context:
        if (len(required_context)!=2 or required_context[0] not in ("codex","antigravity")
                or not required_context[1].strip() or not required_context[1].isprintable()):
            raise ValueError("expected provider and session ID")
        required_context=list(required_context)
        guard=True
    directory = Path(directory).expanduser().resolve(strict=True)
    t3 = Path(t3).expanduser().resolve()
    ledger=Path(db).expanduser().resolve()
    if ledger.parent.name==".zstack" and ledger.parent.parent!=directory:
        raise ValueError("project ledger belongs to a different directory")
    if not directory.is_dir() or not parent or not parent.isprintable() or len(parent)>256:
        raise ValueError("expected a project directory and parent thread")
    if t3 == Path(db).expanduser().resolve() or (t3.is_file() and t3.samefile(db)):
        raise ValueError("the T3 source and decision ledger must be distinct")
    if since is not None and not _utc(since):
        raise ValueError("use a UTC timestamp ending in Z")
    since = _utc(since)+"Z" if since else None
    with transaction(db,read=True) as conn:
        state = _state(conn,actor)
        row = _row(conn,state["project"],state["epoch"])
        prior = json.loads(row["binding"]) if row else {}
        last = _last_binding(conn,state["project"])
        if (last.get("guard") and not guard) or (last.get("required_context") and not required_context):
            raise ValueError("keep the project execution guard when resuming observation")
        start = since or prior.get("since") or _stamp(_now())
        binding = dict(actor,directory=str(directory),parent=parent,t3=str(t3),
                       revision=state["revision"],since=start,guard=guard,required_context=required_context)
        if prior and binding != prior:
            raise ValueError("different monitor binding; hand off before changing scope")
    return binding


def _same_assignment(db, binding, status, row, child):
    """Automatic takeover requires the original local binding and child turn."""
    old = status["retired_attempts"].get(row["attempt"])
    if (not old or old["thread"] != child["thread"] or old["task"] != row["id"]
            or child.get("ordinal") != 1 or not child.get("run")
            or sum(t.get("thread")==old["thread"] for t in status["tasks"]) != 1):
        return False
    with transaction(db,read=True) as conn:
        watch = _row(conn,binding["project"],old["epoch"])
    if not watch:
        return False
    source = json.loads(watch["binding"])
    if any(source.get(k) != binding[k] for k in ("directory","parent","t3","revision")):
        return False
    prior = next((c for c in json.loads(watch["body"])["children"] if c["thread"]==old["thread"]),None)
    return bool(prior and prior.get("run") and all(prior.get(k)==child.get(k)
                for k in ("run","parent_run","delegation_id")))


def _ingest(db, binding, observation):
    """Opt-in synchronization of existing direct bindings only. Never dispatch or verify."""
    from .runtime import apply
    from .local_t3 import snapshot
    if observation["status"]!="ok":
        return
    project = binding["project"]
    children = {child["thread"]: child for child in observation["children"]}
    status = apply(db,"status",dict(project=project))
    if status["epoch"] != binding["epoch"]:
        raise ValueError("stale observer")
    for row in status["tasks"]:
        thread = row.get("thread")
        if (row["kind"] != "probe" or row["state"] not in ("running","review","accepted","missing","reconciling")
                or thread not in children or not row.get("attempt")):
            continue
        try:
            child = children[thread]
            takeover = row["state"] == "reconciling"
            if takeover and not _same_assignment(db,binding,status,row,child):
                continue
            snap = snapshot(binding["t3"],thread)
            data = dict(project=project, task=row["id"], attempt=row["attempt"],snapshot=snap)
            if takeover:
                if (snap["thread"].get("runId") != child["run"] or
                        (snap["thread"]["status"] == "completed" and child["status"] != "completed")):
                    continue
                apply(db,"reconcile",dict(data,controller=binding["controller"],epoch=binding["epoch"]))
            else:
                apply(db,"ingest",dict(data,observer_epoch=binding["epoch"]))
        except (ValueError,sqlite3.Error):
            observation["status"]="degraded"
            observation["issues"].append("绑定工单未能同步，请重新核对交付")


def _capture(conn,state,binding,frame,source,observation):
    """Keep the original a6 frame immutable. Its excerpt is not a source digest."""
    project,parent,run=state["project"],binding["parent"],frame["run"]
    old=conn.execute("""SELECT t.id,t.body,s.digest,s.renderer,s.display FROM z_turns t
                        LEFT JOIN z_turn_sources s ON s.id=t.id
                        WHERE project=? AND parent=? AND run=?""",(project,parent,run)).fetchone()
    if old and (old["body"]!=encode(frame) or
                (old["digest"] and source and old["digest"]!=source[0])):
        observation["issues"].append("同一轮次的公开摘录或原文发生变化，旧记录待核")
        observation["status"]="degraded"
        return 0
    # A legacy row without a fingerprint cannot retroactively prove identity.
    if old and not old["digest"]:
        return 0
    if not old:
        rowid=conn.execute("""INSERT INTO z_turns(project,revision,epoch,parent,run,at,body)
                    VALUES(?,?,?,?,?,?,?)""", (project,state["revision"],state["epoch"],parent,
                                               run,frame["at"],encode(frame))).lastrowid
    else:
        rowid=old["id"]
    if source and (not old or (old["renderer"],old["display"])!=source[1:]):
        conn.execute("INSERT OR REPLACE INTO z_turn_sources VALUES(?,?,?,?)",(rowid,*source))
    return int(not old)


def tick(db, binding, *, interval=10, ingest=False, now=None):
    """One bounded read, then an epoch-checked transaction. No network/model calls."""
    from .observe import observe
    from .record import overview
    from .feedback import assess
    now = now or _now()
    project, epoch = binding["project"],binding["epoch"]
    origin = _digest([project,binding["parent"],binding["t3"]])
    with transaction(db,read=True) as conn:
        initial = _state(conn,binding)
        previous = _row(conn,project,epoch)
        if previous and previous["binding"]!=encode(binding):
            raise ValueError("monitor scope changed")
        known = {}
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_child_cache'").fetchone():
            known = dict(conn.execute("SELECT child,snapshot FROM z_child_cache WHERE origin=?", (origin,)))
        # A bound attempt still needs direct inspection regardless of its age.
        for slot in initial["slots"].values():
            if slot.get("attempt") and slot.get("thread"):
                known.pop(slot["thread"],None)
        cursors = {r["child"]:(r["ordinal"],json.loads(r["body"])["run"],r["event"])
                   for r in _delegations(conn,project,origin)}
    sources={}
    try:
        observation = observe(binding["t3"],binding["directory"],binding["parent"],
                              since=binding["since"],child_cursors=cursors,child_snapshots=known,sources=sources)
    except (OSError,sqlite3.Error,ValueError):
        if not previous:
            raise ValueError("cannot confirm T3 binding; no observation initialized") from None
        observation = dict(status="unavailable",issues=["无法读取已绑定的 T3 投影"],
                           parent=None,children=[],excerpts=[],more=False)
    if ingest:
        _ingest(db,binding,observation)
    with transaction(db) as conn:
        state = _state(conn,binding)
        row = _row(conn,project,epoch)
        if (row and (row["binding"]!=encode(binding) or not previous or
                     row["heartbeat"]!=previous["heartbeat"] or row["heartbeat"]>now.timestamp())):
            raise ConcurrentObservation("concurrent or newer observation; discard stale poll")
        for ddl in _SCHEMA:
            conn.execute(ddl)
        for c in observation["children"]:
            snapshot = c.pop("snapshot", None)
            if snapshot and snapshot != known.get(c["thread"]):
                conn.execute("INSERT OR REPLACE INTO z_child_cache VALUES (?,?,?)",
                             (origin,c["thread"],snapshot))
            elif not snapshot:
                conn.execute("DELETE FROM z_child_cache WHERE origin=? AND child=?", (origin,c["thread"]))
        _children_seen(conn,state,origin,binding["parent"],observation["children"],cursors,
                       window=observation.get("window",()))
        prior = json.loads(row["body"]) if row else {}
        captured = 0
        frames = observation.pop("excerpts")
        runs = observation.pop("window", [item["run"] for item in frames])
        if (prior.get("gap") or
                (observation["more"] and not set(runs).intersection(prior.get("window",())))):
            observation["gap"]=True
            observation["issues"].append("观测窗口可能缺少更早轮次，不能推定已完整接续")
            if observation["status"]=="ok":
                observation["status"]="degraded"
        for frame in frames:
            captured+=_capture(conn,state,binding,frame,sources.pop(frame["run"],None),observation)
        # A replacement consisting entirely of code or quotes has no display.
        for run in sources:
            if conn.execute("SELECT 1 FROM z_turns WHERE project=? AND parent=? AND run=?",
                            (project,binding["parent"],run)).fetchone():
                observation["issues"].append("原公开摘录已不可见，旧记录待核")
                observation["status"]="degraded"
        trusted = _trusted(conn,state)
        count=conn.execute("""SELECT count(*) FROM z_turns WHERE project=? AND revision=? AND epoch=?
                             AND julianday(at)>julianday(?)""",
                           (project,state["revision"],epoch,trusted["at"])).fetchone()[0]
        observation.update(window=runs if observation["status"]!="unavailable" else prior.get("window",[]),
                           trusted_seq=trusted["seq"], turns_since_update=count,
                           guard_execution=binding["guard"],
                           project=project,epoch=epoch,revision=state["revision"])
        seen = json.loads(row["emitted"]) if row else []
        feedback=assess(overview(conn,state),dict(observation,seen=seen))
        live={i["key"] for i in feedback["items"]}
        # The console reports changes, not proof that a provider received them.
        signal=feedback["notify"]
        emitted=[k for k in seen if k in live]
        if signal:
            emitted.append(signal["key"])
        ttl=max(45,int(interval*4))
        body=encode(observation)
        changed=not row or row["body"]!=body or row["emitted"]!=encode(emitted)
        if changed or now.timestamp()-row["heartbeat"]>=ttl/3 or row["ttl"]!=ttl:
            conn.execute("""INSERT INTO z_watch VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(project,epoch) DO UPDATE SET heartbeat=excluded.heartbeat,
                  ttl=excluded.ttl, body=excluded.body, emitted=excluded.emitted""",
                (project,epoch,encode(binding),now.timestamp(),ttl,body,encode(emitted)))
        return dict(status=observation["status"],captured=captured,changed=changed,
                    issues=observation["issues"],notice=signal,
                    parent=(observation.get("parent") or {}).get("status"),
                    children=[c["status"] for c in observation["children"]])


def run(args):
    import time
    if not 1 <= args.interval <= 3600:
        raise ValueError("invalid monitor interval")
    actor=dict(project=project_key(args.project),controller=key(args.controller),epoch=args.epoch)
    binding=_prepare(args.db,actor,args.directory,args.parent,args.t3_db,args.since,guard=args.guard_execution,
                     required_context=args.require_context)
    first=True
    while True:
        result=tick(args.db,binding,interval=args.interval,ingest=args.ingest_bound)
        if first or result["changed"] or result["notice"]:
            print(encode(result),flush=True)
        if args.once:
            if result["status"]!="ok":
                raise SystemExit(1)
            return
        first=False
        time.sleep(args.interval)
