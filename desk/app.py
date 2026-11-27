import base64
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

from . import demo, store
from .extract import extract

LABELS = dict(standard="Standard return", damage="Transit damage", wrong="Wrong item",
              shortage="Short quantity", fault="Warranty claim", compatibility="Part compatibility",
              exchange="Exchange", cancellation="Cancellation", international="International return")
STATES = dict(review="Needs review", waiting="Waiting for customer", assigned="With team",
              final="Final review", closed="Closed")

def proposed_note(case):
    decision = case["decision"]
    if case["status"] in {"assigned", "final"}:
        return ""
    if decision["target"] in {"Warehouse", "Technical"}:
        return f"Order {decision['order_ref']}: {decision['next_action']}. Please record your finding on this case."
    # Staff write the decision whenever a policy or identity exception is open.
    if decision.get("proposed_action") == "return_instructions":
        return store.RETURN_INSTRUCTIONS
    blocking_flags = [flag for flag in decision["flags"] if flag != "Routine evidence request already sent"]
    if blocking_flags or decision["missing"]:
        return ""
    reasons = decision["reasons"]
    if reasons == ["damage"]:
        return "Thank you for the photo. We have reviewed the damage and will contact you with collection instructions."
    if reasons == ["standard"]:
        return "We have reviewed your return request. Please include your order number and completed returns form with the parcel."
    return ""

def create_app(path=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=os.urandom(32), MAX_CONTENT_LENGTH=12*1024*1024)
    dbpath = path or os.environ.get("RETURNS_DESK_DB") or str(Path(app.instance_path)/"desk.sqlite")
    Path(dbpath).parent.mkdir(parents=True,exist_ok=True)
    db = store.connect(dbpath)
    try:
        store.init(db)
        demo.seed(db)
    finally:
        db.close()

    def db():
        if "db" not in g:
            g.db = store.connect(dbpath)
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        if "db" in g:
            g.db.close()

    @app.template_filter("age")
    def age(stamp):
        try:
            received = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            hours = max(0, int((datetime.now(timezone.utc) - received).total_seconds() // 3600))
        except (ValueError, TypeError):
            return "Time unknown"
        if hours < 1:
            return "Under 1 hour"
        if hours < 24:
            return f"{hours}h ago"
        return f"{hours // 24}d ago"

    @app.context_processor
    def context():
        return dict(labels=LABELS, states=STATES)

    def selected(cid):
        try:
            case = store.get_case(db(),cid)
        except (ValueError, KeyError):
            abort(404)
        if not case:
            abort(404)
        return case

    @app.route("/")
    def queue():
        items = sorted(store.cases(db()),key=lambda c:("cancellation" not in c["decision"]["reasons"], c["id"]))
        tab = request.args.get("tab","active")
        groups = dict(active=["review","assigned","final"],waiting=["waiting"],closed=["closed"],all=list(STATES))
        if tab not in groups:
            abort(404)
        selected_items = [c for c in items if c["status"] in groups[tab]]
        return render_template("queue.html",page="queue",items=selected_items,tab=tab,
                               counts={k:sum(c["status"] in v for c in items) for k,v in groups.items()})

    @app.route("/case/<int:cid>")
    def detail(cid):
        case = selected(cid)
        d=case["decision"]
        order=store.get_order(db(),d["order_ref"]) if d.get("order_ref") else None
        return render_template("case.html",page="queue",case=case,d=d,order=order,draft=proposed_note(case))

    @app.post("/case/<int:cid>/act")
    def action(cid):
        case=selected(cid)
        try:
            if request.form["action"] != "takeover" and not request.form.get("note","").strip():
                raise ValueError("Enter a finding or an approved message before continuing.")
            store.act(db(),cid,int(request.form["version"]),request.form["action"],request.form.get("actor",case["owner"]),
                      request.form.get("note","").strip())
        except ValueError as err:
            flash(str(err))
        return redirect(url_for("detail",cid=cid))

    @app.route("/outbox")
    def outgoing():
        return render_template("outbox.html",page="outbox",items=store.outbox(db()))

    @app.route("/inbox")
    def inbox():
        return render_template("inbox.html",page="inbox",live=bool(os.environ.get("OPENAI_API_KEY")))

    @app.post("/demo/reply")
    def reply():
        msg=demo.damage_reply()
        cid=store.ingest(db(),msg,extract(msg,"offline"))
        return redirect(url_for("detail",cid=cid))

    @app.post("/demo/packing")
    def packing():
        order=store.get_order(db(),"10485")
        order.update(packing="packing",updated_at=datetime.now(timezone.utc).isoformat())
        store.put_order(db(),order)
        flash("Order 10485 has moved to packing. Review the cancellation before approval.")
        return redirect(url_for("queue"))

    @app.post("/inbox/live")
    def live():
        if not os.environ.get("OPENAI_API_KEY"):
            abort(400,"Configure OPENAI_API_KEY before submitting a live example.")
        ref=request.form["order_ref"].strip()
        sender=request.form["sender"].strip()
        body=request.form["body"].strip()
        if not sender or not body:
            abort(400,"A sender and message are required.")
        mid=uuid.uuid4().hex
        msg=dict(id=mid,thread=request.form.get("thread","").strip() or mid,sender=sender,order_ref=ref,body=body,
                 subject=request.form.get("subject","").strip() or "New enquiry",received_at=datetime.now(timezone.utc).isoformat(),attachments=[])
        for file in request.files.getlist("photos"):
            if file.filename:
                msg["attachments"].append(dict(id=uuid.uuid4().hex,name=Path(file.filename).name,
                    mime=file.mimetype,data=base64.b64encode(file.read()).decode()))
        cid=store.ingest(db(),msg,extract(msg,"live"))
        return redirect(url_for("detail",cid=cid))

    return app
