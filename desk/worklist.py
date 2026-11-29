"""Display fields and staff search for requests and their accounting records."""
from datetime import date, datetime, timedelta
import json
from zoneinfo import ZoneInfo

from . import returns as rt, store

UK = ZoneInfo("Europe/London")
WAREHOUSE_ACTIONS = ("Warehouse: check parcel", "Warehouse: send replacement")
DEFAULT_ACTION = {
    "cancellation": "Issue refund", "wrong": WAREHOUSE_ACTIONS[0], "shortage": WAREHOUSE_ACTIONS[0],
    "damage": "Assess damage", "fault": "Review warranty", "compatibility": "Check compatibility",
    "standard": "Review return eligibility", "exchange": "Arrange exchange",
    "international": "Confirm return instructions",
}

def target_date(timestamp, urgent=False):
    day = datetime.fromisoformat(timestamp).astimezone(UK).date()
    if urgent:
        return day
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day

def deadline(day, done):
    today = datetime.now(UK).date()
    label = ("Closed" if done else "Overdue" if day < today else
             "Due today" if day == today else "Upcoming")
    return dict(due_date=day.isoformat(), due_label=label,
                due_class={"Closed":"completed","Overdue":"overdue","Due today":"due-soon","Upcoming":"upcoming"}[label])

def options(reason):
    return list(dict.fromkeys([DEFAULT_ACTION.get(reason,"Review request"), "Contact customer",
                               *WAREHOUSE_ACTIONS, "Issue refund", "Resolve without refund"]))

def enrich(c, order, task=None):
    action = c.get("assigned_action") or (WAREHOUSE_ACTIONS[0] if task else DEFAULT_ACTION.get(c["reason"],"Review request"))
    day = date.fromisoformat(c["target_day"]) if c.get("target_day") else target_date(c["created"],c["reason"]=="cancellation")
    line = next((line for line in order.get("lines",[]) if line["sku"]==c["sku"]),{})
    return {**c, "assigned_action":action, "item_name":line.get("name",c["sku"]),
            **deadline(day,c["status"]=="Completed")}

def searchable(values):
    if isinstance(values, dict):
        return " ".join(searchable(v) for k,v in values.items() if k not in ("data","access_code","token_hash"))
    if isinstance(values,(list,tuple)):
        return " ".join(searchable(v) for v in values)
    return "" if values is None else str(values)

def queue_match(db, item, order, reason, task, journal, amounts, terms, stamp):
    """Return excerpts for off-row matches, or None when the row doesn't match."""
    cid = item["id"]
    if len(terms) == 1:
        term = terms[0]
        if len(term) == 1 and term.isdecimal():
            return [] if term == str(cid) or term in item["order_ref"] else None
        if term.startswith("r-") and term[2:].isdecimal():
            return [] if term == f"r-{cid}" else None

    visible = searchable([f"R-{cid}", item["order_ref"], item["status"], stamp,
                          item["due_label"], item["due_date"], reason, item["item_name"],
                          item["sku"], item["qty"], item["assigned_action"]]).casefold()
    missing = [term for term in dict.fromkeys(terms) if term not in visible]
    if not missing:
        return []

    fields = [("Request details", item["original"]), ("Contact email", item["contact_email"]),
              ("Replacement SKU", item["replacement_sku"]), ("Order", searchable(order))]
    for event in rt.events(db, cid):
        fields.extend((event["event"], value) for value in
                      (event["note"], event["actor"], event["created"], event["event"]))
        fields.extend(("Attachment", photo.get("name")) for photo in event["attachments"])
    fields.extend([("Warehouse", searchable(task)), ("Accounts", searchable(journal)),
                   ("Refund amount", searchable(amounts))])
    excerpts = []
    for term in missing:
        for label, value in fields:
            if not value:
                continue
            start = value.casefold().find(term)
            if start >= 0:
                left, right = max(0, start - 30), start + len(term) + 45
                snippet = ("..." if left else "") + value[left:right] + ("..." if right < len(value) else "")
                if (label, snippet) not in excerpts:
                    excerpts.append((label, snippet))
                break
        else:
            return None
    return excerpts


def select_rows(db, params, *, accounts=False, case_ids=None):
    financial = {r["case_id"]:r for r in rt.register(db)}
    journals = {}
    for r in db.execute("SELECT case_id,event,record,actor,created FROM refund_journal ORDER BY id"):
        journals.setdefault(r["case_id"],[]).append([r["event"],r["actor"],r["created"],json.loads(r["record"])])
    tasks = {r["case_id"]:dict(r) for r in db.execute("SELECT * FROM warehouse_tasks")}
    rows = db.execute("""SELECT id,order_ref,sku,qty,reason,original,status,version,created,contact_email,assigned_action,target_day,replacement_sku
        FROM form_cases ORDER BY CASE WHEN status='Needs review' THEN 0 ELSE 1 END, created, id""")
    results = []
    terms = params.get("q","").casefold().split()
    for row in rows:
        cid = row["id"]
        if case_ids is not None and cid not in case_ids:
            continue
        adjustment = financial.get(cid)
        if accounts and not adjustment:
            continue
        order = store.get_order(db,row["order_ref"]) or {}
        item = enrich(dict(row),order,tasks.get(cid))
        if accounts:
            item.update(adjustment)
            item.update(deadline(target_date(item["approved_at"]),item["status"]=="Reconciled"))
        reason = rt.REASONS.get(item["reason"],item["reason"])
        filters = dict(status=item["status"], reason=f"{item['reason']} {reason}", action=item["assigned_action"],
                       sku=f"{item['sku']} {item['item_name']}",order_ref=item["order_ref"],
                       due=f"{item['due_date']} {item['due_label']} {item['due_class']}", invoice=order.get("invoice_no",""))
        if any(params.get(k,"").strip().casefold() not in str(v).casefold() for k,v in filters.items()):
            continue
        if terms:
            amounts = [f"{adjustment[k]/100:.2f}" for k in ("net_pence","vat_pence","gross_pence")] if adjustment else []
            stamp = datetime.fromisoformat(item["created"]).astimezone(UK).strftime("%d %b %Y %H:%M:%S %Z")
            if accounts:
                haystack = searchable([f"R-{cid}",item,reason,order,rt.events(db,cid),tasks.get(cid),
                                       journals.get(cid),amounts,stamp]).casefold()
                if not all(term in haystack for term in terms):
                    continue
            else:
                excerpts = queue_match(db, item, order, reason, tasks.get(cid), journals.get(cid),
                                       amounts, terms, stamp)
                if excerpts is None:
                    continue
                item["search_matches"] = excerpts
        results.append(item)
    if params.get("sort") in ("oldest", "newest"):
        return sorted(results, key=lambda row: (row["created"], row["id"]), reverse=params["sort"] == "newest")
    return sorted(results,key=lambda r:r["updated_at"],reverse=True) if accounts else results
