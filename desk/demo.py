"""Fictitious messages and order records for the interview walkthrough."""
import base64
from datetime import datetime, time, timedelta, timezone
from random import Random
from pathlib import Path

from .extract import extract
from . import overview, returns, store

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "demo" / "images"
SCENARIOS = [
    ("10482", "wrong", "Nora Evans", "The label is for a different valve", "I ordered A104. The parcel has B208 printed on its label. I've attached the part and its label."),
    ("10483", "damage", "Sam Patel", "Handle arrived cracked", "My new handle is cracked. It hasn't been installed. Could you arrange a collection?"),
    ("10484", "standard", "Fran Lane", "Returning an unused cartridge", "I ordered the wrong cartridge. It's unused and in its original sealed box."),
    ("10485", "cancellation", "Alex Cole", "Please cancel before dispatch", "Please cancel this order before it is sent."),
    ("10486", "fault", "Bea Wells", "Valve sticks after fitting", "The valve sticks in the open position after fitting. Can you contact the manufacturer?"),
    ("10487", "compatibility", "Omar Dean", "The recommended part does not fit", "The recommended valve won't fit my existing tap. Please check the previous advice."),
    ("10488", "exchange", "Jo Flynn", "Exchange for another finish", "I'd like to exchange A104 for B208. The box is sealed."),
    ("10489", "international", "Eva Berg", "International return authorisation", "I'm returning my unused order from France. Can I have return instructions?"),
    ("10490", "shortage", "Fin Bell", "Only one of two arrived", "Only one A104 arrived. I ordered two. What evidence do you need?"),
]

def attachment(name, key):
    data = (FIXTURE_DIR / name).read_bytes()
    return dict(id=key, name=name, mime="image/png", data=base64.b64encode(data).decode())

def example(row):
    ref, reason, name, subject, body = row
    email = name.lower().replace(" ", ".") + "@example.test"
    order = dict(ref=ref, email=email, name=name, delivered_at="2026-10-29T09:00:00Z" if reason=="standard" else "2026-11-27T09:00:00Z",
                 packing="processing" if reason=="cancellation" else "dispatched", updated_at="2026-11-27T08:40:00Z",
                 lines=[dict(sku="A104",name="Ceramic valve insert",qty=2,price=12.50)],
                 international=reason=="international",stock={"B208":{"qty":6,"price":16.50}},
                 advice="A104 suggested after photo review." if reason=="compatibility" else "")
    if reason=="cancellation":
        order["delivered_at"] = ""
    msg = dict(id=ref+"-1", thread="thread-"+ref,sender=email,order_ref=ref,body=body,subject=subject,
               received_at="2026-11-27T12:00:00Z",attachments=[])
    obs = []
    def add(field,value,source=None):
        obs.append(dict(field=field,value=value,source_id=source or msg["id"],source_type="attachment" if source else "email"))
    add("reason",reason)
    if reason=="wrong":
        msg["attachments"]=[attachment("valve.png","item-"+ref),attachment("label.png","label-"+ref)]
        add("item_photo",True,"item-"+ref)
        add("label_photo",True,"label-"+ref)
        add("received_code","B208","label-"+ref)
    if reason=="damage":
        add("installed",False)
    if reason=="standard":
        for k,v in [("condition","unused"),("use","unused"),("packaging","sealed original packaging")]:
            add(k,v)
    if reason=="fault":
        add("symptoms","Valve sticks in the open position")
    if reason=="shortage":
        add("received_qty",1)
    if reason=="exchange":
        add("replacement_sku","B208")
    msg["saved"]=dict(observations=obs,issues=[])
    return order,msg

def damage_reply():
    _,msg=example(SCENARIOS[1])
    msg.update(id="10483-2",body="Here is the photo of the crack.",received_at="2026-11-27T13:00:00Z",attachments=[attachment("damage.png","damage-10483")])
    msg["saved"]=dict(observations=[dict(field="damage_photo",value=True,source_id="damage-10483",source_type="attachment")],issues=[])
    return msg


def seed_return_history(db, as_of):
    """Insert repeatable fictitious orders and their requests as one batch."""
    reasons = {
        "damage": "The part arrived cracked in its packaging.",
        "standard": "The unused part is no longer needed.",
        "wrong": "The parcel contains a different part from the invoice.",
        "fault": "The part sticks after installation.",
        "cancellation": "Please cancel before dispatch.",
    }
    first = overview.monday(as_of.astimezone(overview.UK).date()) - 11 * overview.WEEK
    added = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        for week in range(12):
            monday = first + week * overview.WEEK
            rng = Random(monday.toordinal())
            count = rng.randint(7, 19)
            for index in range(count):
                day = monday + timedelta(days=index * 7 // count)
                # Include the opening of each week, even on a Monday morning.
                hour = 0 if index == 0 else rng.randrange(8, 18)
                submitted = datetime.combine(day, time(hour), overview.UK)
                if submitted > as_of:
                    continue
                ref = f"DEMO-H-{monday:%Y%m%d}-{index+1:02d}"
                reason = rng.choices(list(reasons), weights=(6,3,2,2,2))[0]
                if index == 0:
                    reason = "damage"
                name = rng.choices([row[2] for row in SCENARIOS], weights=(5,4,3,2,2,1,1,1,1))[0]
                email = name.lower().replace(" ", ".") + "@example.test"
                sku, product = rng.choice([("A104","Ceramic valve insert"), ("A104","Ceramic valve insert"),
                                           ("B208","Flow-stop mixer cartridge")])
                qty = rng.randint(1, 3)
                stamp = submitted.astimezone(timezone.utc).isoformat(timespec="seconds")
                invoice_day = day - timedelta(days=4)
                line = dict(sku=sku, name=product, qty=qty, price=12.0, net_pence=1000, vat_pence=200)
                order = dict(ref=ref, name=name, email=email, lines=[line], access_code="DEMO-"+ref,
                             currency="GBP", invoice_no="INV-"+ref, invoice_date=invoice_day.isoformat(),
                             packing="processing" if reason=="cancellation" else "dispatched",
                             delivered_at=None if reason=="cancellation" else (submitted-timedelta(days=1)).isoformat(),
                             updated_at=stamp, stock={})
                inserted = db.execute("""INSERT INTO orders(ref,email,delivered_at,packing,updated_at,lines,data)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(ref) DO NOTHING""", store.order_values(order))
                if inserted.rowcount:
                    returns.submit(db, order, sku, qty, reason, reasons[reason], [], "Customer · demo",
                                   contact_email=email, created=stamp)
                    added += 1
    return added

def seed(db):
    if store.cases(db):
        return
    for row in SCENARIOS:
        order,msg=example(row)
        store.put_order(db,order)
        store.ingest(db,msg,extract(msg,"offline"))
