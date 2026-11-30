"""Form requests and a separate, append-only financial journal."""
import hashlib
import json
import re
import secrets
from datetime import datetime, timezone

from . import store

REASONS = {"standard":"Changed mind or ordered in error","damage":"Damaged on arrival","wrong":"Wrong item",
           "shortage":"Wrong quantity","fault":"Fault or warranty","compatibility":"Recommended part does not fit",
           "exchange":"Exchange","cancellation":"Cancel an order","international":"International return"}
QUESTIONS = {"standard":("Condition and packaging","For example, unused with the original packaging."),
             "damage":("What is damaged?","Describe the damage and whether the part has been fitted."),
             "wrong":("What did you receive?","Include the product code on the packaging if visible."),
             "shortage":("Quantity received","Enter the number of units in the parcel, including zero."),
             "fault":("What fault have you noticed?","Describe the symptoms and when they started."),
             "compatibility":("What does not fit?","Include the original recommendation or model if known."),
             "exchange":("Requested replacement","Enter the replacement part code or describe the finish."),
             "cancellation":("Additional details (optional)","Your request goes straight to staff for a packing check."),
             "international":("Country of return","Tell us where the parcel will be sent from.")}
STATUSES = ("Needs review", "Progressing", "Completed")

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS form_cases(id INTEGER PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
      order_ref TEXT NOT NULL, sku TEXT NOT NULL, qty INTEGER NOT NULL, reason TEXT NOT NULL,
      original TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL, created TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS return_events(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES form_cases(id),
      event TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL,
      public INTEGER NOT NULL, attachments TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS return_summaries(case_id INTEGER PRIMARY KEY REFERENCES form_cases(id),
      fingerprint TEXT NOT NULL, result TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS warehouse_tasks(case_id INTEGER PRIMARY KEY REFERENCES form_cases(id),
      created TEXT NOT NULL, resolved_at TEXT, finding TEXT);
    CREATE TABLE IF NOT EXISTS refund_journal(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES form_cases(id),
      event TEXT NOT NULL, record TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL);
    CREATE UNIQUE INDEX IF NOT EXISTS one_refund ON refund_journal(case_id) WHERE event='approved';
    CREATE UNIQUE INDEX IF NOT EXISTS one_settlement ON refund_journal(case_id) WHERE event='reconciled';
    """)
    if "contact_email" not in {column["name"] for column in db.execute("PRAGMA table_info(form_cases)")}:
        db.execute("ALTER TABLE form_cases ADD COLUMN contact_email TEXT")
    for field in ("assigned_action","target_day","replacement_sku"):
        if field not in {column["name"] for column in db.execute("PRAGMA table_info(form_cases)")}:
            db.execute(f"ALTER TABLE form_cases ADD COLUMN {field} TEXT")
    for table in ("refund_journal","return_events"):
        for op in ("UPDATE","DELETE"):
            db.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{op} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'Append-only history'); END")
    for old, new in (("Review","Needs review"), ("Waiting for information","Progressing"),
                     ("With warehouse","Progressing"), ("With technical","Progressing"),
                     ("Closed","Completed"), ("Refund approved","Completed")):
        db.execute("UPDATE form_cases SET status=? WHERE status=?", (new,old))
    db.commit()

def add_event(db,cid,event,actor,note,public=False,photos=(),*,created=None):
    db.execute("INSERT INTO return_events(case_id,event,actor,note,created,public,attachments) VALUES(?,?,?,?,?,?,?)",
               (cid,event,actor,note,created or now(),public,json.dumps(photos)))

def case(db,cid):
    row=db.execute("SELECT id,order_ref,sku,qty,reason,original,status,version,created,contact_email,assigned_action,target_day,replacement_sku FROM form_cases WHERE id=?",(cid,)).fetchone()
    if not row:
        raise ValueError("Request not found.")
    return dict(row)

def events(db,cid,public=False):
    query="SELECT * FROM return_events WHERE case_id=?"
    if public:
        query+=" AND public=1"
    return [{**dict(r),"attachments":json.loads(r["attachments"])} for r in db.execute(query+" ORDER BY id",(cid,))]

def authorized_order(db,ref,code):
    order=store.get_order(db,ref)
    if not order or not code or not secrets.compare_digest(code.encode(),str(order.get("access_code","")).encode()):
        raise ValueError("Check the order number and access code.")
    return order

def validate_shortage(ordered, affected, received):
    if not received.isdecimal() or len(received)>5 or int(received)>=ordered:
        raise ValueError("Enter a received quantity below the quantity ordered.")
    if affected > ordered - int(received):
        raise ValueError("Quantity affected exceeds the number of missing units.")

def submit(db,order,sku,qty,reason,details,photos,actor,token=None,*,contact_email,created=None):
    contact_email=contact_email.strip()
    if len(contact_email)>254 or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+",contact_email):
        raise ValueError("Enter a valid contact email address.")
    line=next((x for x in order["lines"] if x["sku"]==sku),None)
    if not line or not 1<=qty<=line["qty"] or reason not in REASONS:
        raise ValueError("Select a valid order item, quantity and return reason.")
    if not details.strip() and reason!="cancellation":
        raise ValueError("Complete the question for this return reason.")
    if reason=="shortage":
        validate_shortage(line["qty"], qty, details)
    token=token or secrets.token_urlsafe(32)
    existing=locate(db,token)
    if existing:
        return existing,token
    created = created or now()
    cid=db.execute("INSERT INTO form_cases(token_hash,order_ref,sku,qty,reason,original,status,version,created,contact_email) VALUES(?,?,?,?,?,?,'Needs review',1,?,?)",
        (hashlib.sha256(token.encode()).hexdigest(),order["ref"],sku,qty,reason,details,created,contact_email)).lastrowid
    add_event(db,cid,"Submitted",actor,details or "Cancellation requested.",True,photos,created=created)
    return cid,token

def locate(db,token):
    row=db.execute("SELECT id FROM form_cases WHERE token_hash=?",(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
    return row["id"] if row else None

def register(db):
    latest={}
    for row in db.execute("SELECT * FROM refund_journal ORDER BY id"):
        item=json.loads(row["record"])
        item.update(case_id=row["case_id"],updated_at=row["created"],updated_by=row["actor"])
        latest[row["case_id"]]=item
    return list(reversed(latest.values()))

def journal(db,cid,event,item,actor):
    db.execute("INSERT INTO refund_journal(case_id,event,record,actor,created) VALUES(?,?,?,?,?)",
               (cid,event,json.dumps(item),actor,now()))

def approve(db,c,order,actor,note,exchange=False):
    line=next(x for x in order["lines"] if x["sku"]==c["sku"])
    if c["reason"]=="shortage":
        validate_shortage(line["qty"], c["qty"], c["original"])
    used=sum(x["qty"] for x in register(db) if x["order_ref"]==order["ref"] and x["sku"]==line["sku"])
    if used+c["qty"]>line["qty"]:
        raise ValueError("This refund exceeds the remaining invoiced quantity.")
    if not order.get("invoice_no") or not order.get("invoice_date") or not all(isinstance(line.get(k),int) for k in ("net_pence","vat_pence")):
        raise ValueError("Accounts must verify the original invoice and tax amounts.")
    net,vat=[line[k]*c["qty"] for k in ("net_pence","vat_pence")]
    replacement=""
    if exchange:
        replacement=c.get("replacement_sku") or c["original"].strip().upper()
        replacement_line=order.get("stock",{}).get(replacement,{})
        if not all(isinstance(replacement_line.get(k),int) for k in ("net_pence","vat_pence")):
            raise ValueError("Verify the replacement code and its recorded price and VAT first.")
        net-=replacement_line["net_pence"]*c["qty"]
        vat-=replacement_line["vat_pence"]*c["qty"]
        if net+vat<=0:
            raise ValueError("There is no refund difference due. Use the staff decision to record an equal-value exchange or a balance to collect.")
    item=dict(replacement_sku=replacement,order_ref=order["ref"],invoice_no=order["invoice_no"],invoice_date=order["invoice_date"],
              sku=c["sku"],qty=c["qty"],currency=order["currency"],net_pence=net,vat_pence=vat,gross_pence=net+vat,
              reason=c["reason"],approval_note=note,approved_by=actor,approved_at=now(),status="Awaiting reconciliation",
              credit_ref="",payment_ref="",paid_date="")
    journal(db,c["id"],"approved",item,actor)

def reconcile(db,cid,credit,payment,paid_date,actor,reason,expected):
    from datetime import date
    rows=db.execute("SELECT * FROM refund_journal WHERE case_id=? ORDER BY id DESC",(cid,)).fetchall()
    if not rows or rows[0]["id"]!=expected:
        raise ValueError("The record has changed. Refresh and review it again.")
    data=json.loads(rows[0]["record"])
    correction=data["status"]=="Reconciled"
    if not credit or not payment or not actor or (correction and not reason):
        raise ValueError("Enter both external references, the reviewer and a reason for any correction.")
    try:
        paid=date.fromisoformat(paid_date)
        if paid>date.today() or paid<date.fromisoformat(data["invoice_date"]):
            raise ValueError()
    except ValueError:
        raise ValueError("Payment date must fall between the invoice date and today.") from None
    data.update(credit_ref=credit,payment_ref=payment,paid_date=paid_date,status="Reconciled",correction_reason=reason if correction else "")
    if not correction:
        add_event(db,cid,"Refund payment recorded","Accounts",f"Payment recorded for {paid_date}.",True)
    event="corrected" if correction else "reconciled"
    journal(db,cid,event,data,actor)
    add_event(db,cid,event.capitalize(),actor,reason or "External credit note and payment matched.")
