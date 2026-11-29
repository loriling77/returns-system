"""Local SQLite inbox, cases, and simulated outbox."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .rules import evaluate


RETURN_INSTRUCTIONS = (
    "Your order has reached packing or dispatch. Please contact us about returning it "
    "and include your order number so we can confirm the next steps."
)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _json(value):
    return json.dumps(value, ensure_ascii=False)


@contextmanager
def _transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.rollback()
        raise
    else:
        db.commit()


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init(db):
    with db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS orders (
                ref TEXT PRIMARY KEY, email TEXT NOT NULL, delivered_at TEXT,
                packing TEXT, updated_at TEXT, lines TEXT NOT NULL, data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cases (
                id INTEGER PRIMARY KEY, version INTEGER NOT NULL,
                status TEXT NOT NULL, owner TEXT, decision TEXT NOT NULL,
                thread TEXT NOT NULL, history TEXT NOT NULL,
                sender TEXT NOT NULL, thread_id TEXT, order_ref TEXT,
                request_sent INTEGER NOT NULL DEFAULT 0,
                packing_snapshot TEXT, packing_updated_at TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id)
            );
            CREATE TABLE IF NOT EXISTS outbox (
                id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id),
                kind TEXT NOT NULL, recipient TEXT, subject TEXT, body TEXT NOT NULL,
                payload TEXT NOT NULL, actor TEXT, created_at TEXT NOT NULL
            );
        """)


def order_values(order):
    return (order["ref"], order["email"], order.get("delivered_at"),
            order.get("packing"), order.get("updated_at"), _json(order.get("lines", [])), _json(order))


def put_order(db, order):
    with _transaction(db):
        db.execute("""INSERT INTO orders(ref,email,delivered_at,packing,updated_at,lines,data)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET
            email=excluded.email, delivered_at=excluded.delivered_at,
            packing=excluded.packing, updated_at=excluded.updated_at, lines=excluded.lines,
            data=excluded.data""",
            order_values(order))


def get_order(db, ref):
    row = db.execute("SELECT * FROM orders WHERE ref=?", (ref,)).fetchone()
    if row is None:
        return None
    return json.loads(row["data"])


def _case(row):
    if row is None:
        return None
    result = dict(row)
    for key in ("decision", "thread", "history"):
        result[key] = json.loads(result[key])
    result["request_sent"] = bool(result["request_sent"])
    return result


def get_case(db, case_id):
    return _case(db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone())


def cases(db):
    rows = db.execute("SELECT * FROM cases ORDER BY created_at, id").fetchall()
    result = [_case(row) for row in rows]
    def priority(case):
        reasons = case["decision"].get("reasons") or []
        urgent = case["status"] != "closed" and any("cancel" in str(reason).lower() for reason in reasons)
        rank = {"review": 0, "final": 0, "assigned": 1, "waiting": 2, "closed": 3}
        return (0 if urgent else 1, rank.get(case["status"], 4), case["created_at"], case["id"])
    return sorted(result, key=priority)


def _outbox_insert(db, case_id, kind, recipient, subject, body, payload, actor=None):
    db.execute("""INSERT INTO outbox(case_id,kind,recipient,subject,body,payload,actor,created_at)
        VALUES(?,?,?,?,?,?,?,?)""", (case_id, kind, recipient, subject, str(body),
                                      _json(payload), actor, _now()))


def outbox(db):
    rows = db.execute("SELECT * FROM outbox ORDER BY id").fetchall()
    return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]


def _matching_order(db, message):
    ref = (message.get("order_ref") or "").strip()
    order = get_order(db, ref) if ref else None
    sender = (message.get("sender") or "").strip().casefold()
    return order if order and sender and order["email"].strip().casefold() == sender else None


def _find_case(db, message, order):
    sender = (message.get("sender") or "").strip().casefold()
    if not sender:
        return None
    thread_id = message.get("thread")
    if thread_id:
        rows = db.execute("SELECT * FROM cases WHERE thread_id=? AND lower(sender)=? ORDER BY id DESC",
                          (thread_id, sender)).fetchall()
        if len(rows) == 1:
            case = _case(rows[0])
            supplied_ref = (message.get("order_ref") or "").strip()
            if (not supplied_ref or case["order_ref"] is None or supplied_ref == case["order_ref"]) and (
                    order is None or case["order_ref"] in (None, order["ref"])):
                return case
    if order:
        rows = db.execute("SELECT * FROM cases WHERE order_ref=? AND lower(sender)=? AND status!='closed'",
                          (order["ref"], sender)).fetchall()
        compatible = [row for row in rows if not (thread_id and row["thread_id"] and row["thread_id"] != thread_id)]
        if len(compatible) == 1:
            return _case(compatible[0])
    return None


def _packed(order):
    state = str(order.get("packing") or "").casefold() if order else ""
    return state.startswith(("packed", "packing")) or "dispatch" in state


def _packing_detail(decision, order):
    old = decision.get("detail") or ""
    return f"{old} Current packing: {order['packing']}; last updated {order['updated_at']}.".strip()


def ingest(db, message, extraction):
    if not message.get("id"):
        raise ValueError("message id is required")
    with _transaction(db):
        duplicate = db.execute("SELECT case_id FROM messages WHERE id=?", (message["id"],)).fetchone()
        if duplicate:
            return duplicate["case_id"]
        order = _matching_order(db, message)
        existing = _find_case(db, message, order)
        if existing and order is None and existing["order_ref"]:
            candidate = get_order(db, existing["order_ref"])
            if candidate and candidate["email"].strip().casefold() == message.get("sender", "").strip().casefold():
                order = candidate
        entry = {**message, "extraction": extraction}
        thread = (existing["thread"] if existing else []) + [entry]
        prior_request = existing["request_sent"] if existing else False
        decision = evaluate(thread, [order] if order else [], prior_request)
        if order and _packed(order) and any("cancel" in str(reason).casefold() for reason in decision.get("reasons", [])):
            decision = {**decision, "proposed_action": "return_instructions",
                        "next_action": "Review return instructions for packed or dispatched order",
                        "detail": _packing_detail(decision, order)}
        status = decision.get("status") or "review"
        request = decision.get("request")
        if status == "waiting" and (prior_request or not request):
            status = "review"
            decision = {**decision, "status": status, "request": None,
                        "next_action": "Review incomplete reply"}
        if existing and existing["status"] in ("assigned", "final", "closed"):
            status = existing["status"]
            decision = {**decision, "status": status, "request": None}
            if status == "assigned":
                decision["target"] = existing["decision"].get("target")
        timestamp = _now()
        history = (existing["history"] if existing else []) + [{
            "action": "ingest", "actor": "system", "note": message["id"], "at": timestamp}]
        snapshot = order["packing"] if order else (existing["packing_snapshot"] if existing else None)
        snapshot_at = order["updated_at"] if order else (existing["packing_updated_at"] if existing else None)
        if existing:
            case_id = existing["id"]
            db.execute("""UPDATE cases SET version=?,status=?,owner=?,decision=?,thread=?,history=?,
                request_sent=?,packing_snapshot=?,packing_updated_at=?,order_ref=?,updated_at=? WHERE id=?""",
                (existing["version"] + 1, status,
                 existing["owner"] if status in ("assigned", "final", "closed") else decision.get("owner"), _json(decision),
                 _json(thread), _json(history), int(prior_request or status == "waiting"),
                 snapshot, snapshot_at, order["ref"] if order else existing["order_ref"], timestamp, case_id))
        else:
            cursor = db.execute("""INSERT INTO cases(version,status,owner,decision,thread,history,
                sender,thread_id,order_ref,request_sent,packing_snapshot,packing_updated_at,
                created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (1, status, decision.get("owner"), _json(decision), _json(thread),
                 _json(history), message.get("sender", ""), message.get("thread"),
                 order["ref"] if order else None, int(status == "waiting"),
                 snapshot, snapshot_at, timestamp, timestamp))
            case_id = cursor.lastrowid
        db.execute("INSERT INTO messages(id,case_id) VALUES(?,?)", (message["id"], case_id))
        if status == "waiting" and not prior_request:
            body = request.get("body", "") if isinstance(request, dict) else request
            _outbox_insert(db, case_id, "request", message.get("sender"),
                           "Information needed for your return", body, {"request": request})
        return case_id


def _is_cancellation(case):
    if case["decision"].get("proposed_action") == "return_instructions":
        return False
    return any("cancel" in str(value).lower() for value in case["decision"].get("reasons", []))


def act(db, case_id, version, action, actor, note):
    stale_error = None
    with _transaction(db):
        case = get_case(db, case_id)
        if case is None:
            raise ValueError("case not found")
        if case["version"] != version:
            raise ValueError("case version changed; reload before acting")
        if not actor or not actor.strip():
            raise ValueError("actor is required")
        status = case["status"]
        decision = case["decision"]
        target = decision.get("target")
        outgoing = None
        if action == "takeover" and status == "waiting":
            next_status, owner = "review", "Customer service"
        elif action == "approve" and status in ("review", "final"):
            if _is_cancellation(case):
                order = get_order(db, case["order_ref"]) if case["order_ref"] else None
                if not order or (order["packing"], order["updated_at"]) != (
                        case["packing_snapshot"], case["packing_updated_at"]):
                    stale_error = "packing state changed; recheck cancellation before approval"
                    next_status, owner = "review", "Customer service"
            if stale_error:
                outgoing = None
            elif status == "review" and str(target).casefold() in ("warehouse", "technical"):
                next_status, owner = "assigned", target
                outgoing = ("handoff", target)
            else:
                next_status, owner = "closed", None
                outgoing = ("return_instructions" if decision.get("proposed_action") == "return_instructions"
                            else "remedy", case["sender"])
        elif action == "finding" and status == "assigned":
            next_status, owner = "final", "Customer service"
        elif action == "close" and status == "final":
            next_status, owner = "closed", None
            outgoing = ("remedy", case["sender"])
        else:
            raise ValueError(f"action {action!r} is invalid for {status} case")
        timestamp = _now()
        if stale_error:
            refreshed = evaluate(case["thread"], [order] if order else [], case["request_sent"])
            decision = {**refreshed, "status": "review", "owner": owner, "request": None,
                        "detail": _packing_detail(refreshed, order) if order else refreshed.get("detail", ""),
                        "flags": list(refreshed.get("flags") or []) + [stale_error]}
            if _packed(order):
                decision["proposed_action"] = "return_instructions"
                decision["next_action"] = "Review return instructions for packed or dispatched order"
            else:
                decision.pop("proposed_action", None)
                decision["next_action"] = "Review current packing and dispatch state before cancellation approval"
            history = case["history"] + [{"action": "packing_changed", "actor": "system",
                                           "note": stale_error, "at": timestamp}]
            db.execute("""UPDATE cases SET version=?,status=?,owner=?,decision=?,history=?,
                packing_snapshot=?,packing_updated_at=?,updated_at=? WHERE id=?""",
                (version + 1, "review", owner, _json(decision), _json(history),
                 order["packing"] if order else None, order["updated_at"] if order else None,
                 timestamp, case_id))
        else:
            history = case["history"] + [{"action": action, "actor": actor, "note": note, "at": timestamp}]
            db.execute("""UPDATE cases SET version=?,status=?,owner=?,history=?,updated_at=? WHERE id=?""",
                       (version + 1, next_status, owner, _json(history), timestamp, case_id))
        if outgoing:
            kind, recipient = outgoing
            body = RETURN_INSTRUCTIONS if kind == "return_instructions" else note or decision.get("next_action", "")
            _outbox_insert(db, case_id, kind, recipient, "Return case update", body,
                           {"decision": decision, "action": action}, actor)
        updated = get_case(db, case_id)
    if stale_error:
        raise ValueError(stale_error)
    return updated
