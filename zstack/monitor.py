"""Host-owned observation journal; never use it as project authority."""
import datetime as dt
import json
import sqlite3
from pathlib import Path

from .plan import encode, key
from .storage import transaction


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
    return obs


# This observational domain is initialized only by an explicit monitor command.
# No observations advance the user's decision cursor or grant capabilities.
_SCHEMA = (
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
)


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
        AND kind IN ('init','revised','handoff','baseline','memo','accepted','held','execution')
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


def health(status):
    """Report the observation path and callback evidence separately, with no excerpts."""
    obs=status.get("observation") or {}
    counts={}
    for child in obs.get("children",[]):
        label=child["status"]
        counts[label]=counts.get(label,0)+1
    return dict(observation=obs.get("status","not_configured"),as_of=obs.get("as_of"),
                issues=obs.get("issues",[]),children=counts,guard_execution=obs.get("guard_execution",False),
                required_provider=obs.get("required_provider"),context_current=obs.get("context_current"),
                callback_outputs=obs.get("contexts",[]),priority=status["feedback"]["priority"])


def recent(conn, state, limit=3):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='z_turns'").fetchone():
        return []
    rows = conn.execute("""SELECT id,epoch,body FROM z_turns WHERE project=? AND revision=?
                         ORDER BY id DESC LIMIT ?""", (state["project"],state["revision"],limit))
    return [dict(json.loads(row["body"]), id=row["id"], epoch=row["epoch"], verified=False)
            for row in rows]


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
        if (row["kind"] != "probe" or row["state"] not in ("running","review","accepted","missing")
                or thread not in children or not row.get("attempt")):
            continue
        try:
            snap = snapshot(binding["t3"],thread)
            apply(db,"ingest",dict(project=project, task=row["id"], attempt=row["attempt"],
                  snapshot=snap, observer_epoch=binding["epoch"]))
        except (ValueError,sqlite3.Error):
            observation["status"]="degraded"
            observation["issues"].append("绑定工单未能同步，请重新核对交付")


def tick(db, binding, *, interval=10, ingest=False, now=None):
    """One bounded read, then an epoch-checked transaction. No network/model calls."""
    from .observe import observe
    from .record import overview
    from .feedback import assess
    now = now or _now()
    project, epoch = binding["project"],binding["epoch"]
    with transaction(db,read=True) as conn:
        _state(conn,binding)
        previous = _row(conn,project,epoch)
        if previous and previous["binding"]!=encode(binding):
            raise ValueError("monitor scope changed")
    try:
        observation = observe(binding["t3"],binding["directory"],binding["parent"],since=binding["since"])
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
            raise ValueError("concurrent or newer observation; discard stale poll")
        if not row:
            for ddl in _SCHEMA:
                conn.execute(ddl)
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
            old = conn.execute("SELECT body FROM z_turns WHERE project=? AND parent=? AND run=?",
                               (project,binding["parent"],frame["run"])).fetchone()
            if old:
                if old["body"]!=encode(frame):
                    observation["issues"].append("同一轮次的公开摘录发生变化，旧记录待核")
                    observation["status"]="degraded"
                continue
            conn.execute("""INSERT INTO z_turns(project,revision,epoch,parent,run,at,body)
                VALUES(?,?,?,?,?,?,?)""", (project,state["revision"],epoch,binding["parent"],
                                           frame["run"],frame["at"],encode(frame)))
            captured += 1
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
    actor=dict(project=key(args.project),controller=key(args.controller),epoch=args.epoch)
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
