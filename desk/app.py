import base64
import csv
import hashlib
import io
import json
import os
import secrets
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import quote

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer

from . import demo, overview, returns as rt, staff, store, summary, worklist
from .extract import extract


def seed(db):
    if db.execute("SELECT count(*) FROM form_cases").fetchone()[0]:
        return
    for row in demo.SCENARIOS:
        ref,reason,_,_,body=row
        order,_=demo.example(row)
        order.update(store.get_order(db,ref) or {})
        order.update(access_code="DEMO-"+ref,invoice_no="INV-"+ref,invoice_date=str(date.today()-timedelta(days=30)),currency="GBP")
        order["lines"][0].update(net_pence=1000,vat_pence=200,price=12.0)
        order["stock"]["B208"].update(net_pence=750,vat_pence=150)
        store.put_order(db,order)
        details={"shortage":"1","exchange":"B208"}.get(reason,body)
        with db:
            cid,_=rt.submit(db,order,"A104",1,reason,details,[],"Customer · demo",contact_email=order["email"])
            if reason=="wrong":
                rt.add_event(db,cid,"Evidence added","Customer · demo","Product and packaging illustrations.",True,
                             [demo.attachment("valve.png","item"),demo.attachment("label.png","label")])
                rt.add_event(db,cid,"Saved AI example","Demo fixture","Packaging label B208 differs from ordered SKU A104. Verify the physical item.")
            if reason=="standard":
                rt.add_event(db,cid,"Inspection","Warehouse · demo","One unused valve received; packaging checked.")
                rt.approve(db,rt.case(db,cid),order,"Alex · demo","One returned valve accepted after inspection.")
                rt.add_event(db,cid,"Refund approved","Alex · demo","Refund approved for one unit.",True)
                db.execute("UPDATE form_cases SET status='Completed',version=2 WHERE id=?",(cid,))


def photos():
    result=[]
    for file in request.files.getlist("photos"):
        if not file.filename:
            continue
        data=file.read()
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            mime="image/png"
        elif data.startswith(b"\xff\xd8\xff"):
            mime="image/jpeg"
        else:
            raise ValueError("Please upload a PNG or JPEG image.")
        if len(result)>=4 or len(data)>2_000_000:
            raise ValueError("Use up to four photos, each under 2 MB.")
        result.append(dict(id=f"photo-{len(result)+1}",name=Path(file.filename).name,mime=mime,data=base64.b64encode(data).decode()))
    return result


def create_app(path=None):
    app=Flask(__name__)
    app.config.update(SECRET_KEY=os.urandom(32),MAX_CONTENT_LENGTH=9*1024*1024,SESSION_COOKIE_SAMESITE="Lax",PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
    dbpath=path or os.environ.get("RETURNS_DESK_DB") or str(Path(app.instance_path)/"desk.sqlite")
    Path(dbpath).parent.mkdir(parents=True,exist_ok=True)
    conn=store.connect(dbpath)
    try:
        store.init(conn)
        rt.init(conn)
        staff.init(conn)
        seed(conn)
    finally:
        conn.close()

    def db():
        if "db" not in g:
            g.db=store.connect(dbpath)
        return g.db

    staff.register(app,db)

    @app.cli.command("seed-return-history")
    def seed_return_history():
        """Add historical demo submissions across the overview's twelve weeks."""
        count = demo.seed_return_history(db(), datetime.now(overview.UK))
        print(f"Added {count} historical demo requests.")

    @app.teardown_appcontext
    def close(_):
        if "db" in g:
            g.db.close()

    @app.before_request
    def local_staff():
        g.staff_email=session.get("staff_email")
        if request.endpoint not in (None,"request_form","portal","static"):
            if request.remote_addr not in ("127.0.0.1","::1"):
                abort(403)
            if request.endpoint!="login" and not g.staff_email:
                return redirect(url_for("login"),303)
        if request.method=="POST":
            origin=request.headers.get("Origin")
            local_browser_post=origin=="null" and request.headers.get("Sec-Fetch-Site")=="same-origin"
            if origin and not local_browser_post and origin!=request.host_url.rstrip("/"):
                abort(403)

    @app.after_request
    def private(response):
        response.headers["Referrer-Policy"]="same-origin"
        response.headers["Cache-Control"]="no-store"
        return response

    @app.template_filter("uk_datetime")
    def uk_datetime(value):
        return datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/London")).strftime("%d %b %Y, %H:%M:%S %Z")

    @app.context_processor
    def context():
        return dict(labels=rt.REASONS,questions=rt.QUESTIONS,statuses=rt.STATUSES)

    def current(cid):
        try:
            return rt.case(db(),cid)
        except ValueError:
            abort(404)

    @app.route("/",methods=["GET","POST"])
    @app.route("/request",methods=["GET","POST"])
    def request_form():
        signer=URLSafeTimedSerializer(app.secret_key,salt="form-submission")
        ticket=signer.dumps(["",secrets.token_urlsafe(32)])
        order=None
        error=""
        f=request.form
        if request.method=="POST":
            try:
                order=rt.authorized_order(db(),f.get("order_ref","").strip(),f.get("code","").strip())
                ticket=signer.dumps([order["ref"],secrets.token_urlsafe(32)])
                if f.get("step")=="submit":
                    try:
                        ref,raw=signer.loads(f.get("ticket",""),max_age=3600)
                        if ref and ref!=order["ref"]:
                            raise BadSignature("Order mismatch")
                    except BadSignature:
                        raise ValueError("Review the form and submit again. Your previous form expired.") from None
                    token=hashlib.sha256((raw+"|"+order["ref"]).encode()).hexdigest()
                    sku=f.get("sku","").strip().upper()
                    if not sku and len(order["lines"])==1:
                        sku=order["lines"][0]["sku"]
                    if not sku:
                        raise ValueError("Choose the item from this order, then submit the form.")
                    with db():
                        db().execute("BEGIN IMMEDIATE")
                        cid,token=rt.submit(db(),order,sku,int(f.get("qty","0")),f.get("reason",""),f.get("details","").strip(),photos(),"Customer",token,contact_email=f.get("contact_email",""))
                    receipt={"reference":cid,"email":rt.case(db(),cid)["contact_email"]}
                    if request.accept_mimetypes.best=="application/json":
                        return receipt
                    return render_template("request.html",order=order,ticket=ticket,receipt=receipt,public=True)
            except ValueError as err:
                error=str(err)
                if request.accept_mimetypes.best=="application/json":
                    if order and len(order["lines"])>1:
                        error+=" Order item codes: "+", ".join(line["sku"] for line in order["lines"])+"."
                    return {"error":error,"ticket":ticket},400
        return render_template("request.html",order=order,error=error,ticket=ticket,public=True)

    @app.get("/r/<token>")
    def portal(token):
        if not rt.locate(db(),token):
            abort(404)
        return redirect(url_for("request_form"),303)

    @app.get("/staff")
    def queue():
        scope = {}
        ids = None
        if request.args.get("product") or request.args.get("customer"):
            scope = {k: request.args[k] for k in ("product","customer","from_day","to_day","cancellations") if k in request.args}
            try:
                ids = overview.matching_ids(db(), scope)
            except (ValueError, OverflowError):
                abort(400)
        return render_template("queue.html",page="queue",items=worklist.select_rows(db(),request.args,case_ids=ids),scope=scope,
                               query=request.args.get("q",""))

    @app.get("/staff/overview")
    def returns_overview():
        try:
            data = overview.report(db(), request.args, datetime.now(overview.UK).date())
        except ValueError:
            abort(400)
        return render_template("overview.html", page="overview", **data)

    @app.get("/staff/catalogue/<sku>")
    def catalogue_item(sku):
        # Demo SKUs use representative catalogue listings supplied by the retailer.
        urls={"A104":"https://www.bathroomspareparts.co.uk/sedal--35mm-monoblock--mixer-cartridge-08en35s0004-185636-p.asp",
              "B208":"https://www.bathroomspareparts.co.uk/35mm-single-hole-mixer-cartridge-with-flow-stop-08en35s4501-185497-p.asp"}
        if sku not in urls:
            abort(404)
        return redirect(urls[sku])

    def refunded(cid):
        return bool(db().execute("SELECT 1 FROM refund_journal WHERE case_id=? LIMIT 1",(cid,)).fetchone())

    def approve_cancellation(c, order, note="Cancellation approved before packing."):
        if c["assigned_action"] == "Resolve without refund":
            raise ValueError("Change the assigned action to Issue refund before approving this cancellation.")
        if order.get("packing") not in ("processing","unpacked"):
            raise ValueError("Check fulfilment before authorising cancellation. This order is already in packing or dispatch, or its state is unknown.")
        rt.approve(db(),c,order,g.staff_email,note)
        rt.add_event(db(),c["id"],"Cancellation refund approved",g.staff_email,
                     f"{c['qty']} × {c['sku']} on invoice {order['invoice_no']} sent to Accounts.")

    def warehouse_task(cid):
        return db().execute("SELECT * FROM warehouse_tasks WHERE case_id=?",(cid,)).fetchone()

    @app.get("/staff/warehouse")
    def warehouse():
        return redirect(url_for("queue",action="warehouse"))

    @app.get("/case/<int:cid>")
    def detail(cid):
        c=current(cid)
        order=store.get_order(db(),c["order_ref"])
        task=warehouse_task(cid)
        case = worklist.enrich(c, order, task)
        history = rt.events(db(), cid)
        record = summary.evidence(case, history)
        return render_template("case.html", page="queue", c=case, order=order,
            assignments=worklist.options(c["reason"]), has_refund=refunded(cid), warehouse_task=task,
            history=history, brief=summary.local_summary(case, record), live_summary=bool(os.getenv("OPENAI_API_KEY")))

    @app.post("/case/<int:cid>/summary")
    def case_summary(cid):
        c = current(cid)
        if not os.getenv("OPENAI_API_KEY"):
            abort(503)
        case = worklist.enrich(c, store.get_order(db(), c["order_ref"]), warehouse_task(cid))
        record = summary.evidence(case, rt.events(db(), cid))
        fingerprint = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
        cached = db().execute("SELECT result FROM return_summaries WHERE case_id=? AND fingerprint=?",
                              (cid, fingerprint)).fetchone()
        if cached:
            return json.loads(cached["result"])
        try:
            result = summary.ai_summary(record)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            abort(503)
        with db():
            db().execute("INSERT OR REPLACE INTO return_summaries VALUES (?,?,?)",
                         (cid, fingerprint, json.dumps(result)))
        return result

    @app.post("/case/<int:cid>/save")
    def save_case(cid):
        current(cid)
        try:
            with db():
                db().execute("BEGIN IMMEDIATE")
                order=store.get_order(db(),current(cid)["order_ref"])
                task=warehouse_task(cid)
                c=worklist.enrich(current(cid),order,task)
                f=request.form
                if int(f.get("version",0))!=c["version"]:
                    raise ValueError("The request changed. Review the latest record before saving.")
                status=f.get("status","")
                assigned=f.get("assigned_action","")
                if status not in rt.STATUSES or assigned not in worklist.options(c["reason"]):
                    raise ValueError("Select a valid status and assigned action.")
                day=date.fromisoformat(f.get("target_day","")).isoformat()
                finding=f.get("finding","").strip()
                if finding and not (task or assigned in worklist.WAREHOUSE_ACTIONS):
                    raise ValueError("Select a warehouse action to record a finding.")
                changes=[]
                replacement = c["replacement_sku"]
                if c["reason"] == "exchange" and "replacement_sku" in f:
                    selected = f["replacement_sku"].strip().upper() or None
                    if selected != replacement:
                        if refunded(cid):
                            raise ValueError("The replacement is fixed once its refund is approved.")
                        if selected and selected not in order.get("stock", {}):
                            raise ValueError("Choose a replacement item from the catalogue.")
                        changes.append(("Replacement SKU changed", f"{replacement or 'Unconfirmed'} to {selected or 'Unconfirmed'}"))
                        replacement = c["replacement_sku"] = selected
                if status!=c["status"]:
                    changes.append(("Status changed",f"{c['status']} → {status}"))
                if assigned!=c["assigned_action"]:
                    changes.append(("Action assigned",f"{c['assigned_action']} → {assigned}"))
                if day!=c["due_date"]:
                    changes.append(("Due date changed",f"{c['due_date']} → {day}"))
                if assigned in worklist.WAREHOUSE_ACTIONS and not task and (changes or finding):
                    db().execute("INSERT INTO warehouse_tasks(case_id,created) VALUES(?,?)",(cid,rt.now()))
                    changes.append(("Warehouse assignment",assigned))
                if finding and (not task or finding!=task["finding"]):
                    db().execute("UPDATE warehouse_tasks SET resolved_at=?,finding=? WHERE case_id=?",(rt.now(),finding,cid))
                    changes.append(("Warehouse finding recorded",finding))
                refund_requested = status == "Completed" and assigned == "Issue refund"
                if refund_requested and not refunded(cid):
                    if c["reason"]=="cancellation":
                        approve_cancellation({**c,"assigned_action":assigned},order)
                    else:
                        rt.approve(db(),c,order,g.staff_email,"Refund authorised on completion.",exchange=c["reason"]=="exchange")
                        changes.append(("Refund approved","Invoice adjustment sent to Accounts."))
                comment = f.get("comment", "").replace("\r\n", "\n").strip()
                if comment:
                    changes.append(("Staff comment", comment))
                for event,note in changes:
                    rt.add_event(db(),cid,event,g.staff_email,note)
                if changes:
                    db().execute("UPDATE form_cases SET status=?,assigned_action=?,target_day=?,replacement_sku=?,version=version+1 WHERE id=?",
                                 (status,assigned,day,replacement,cid))
            flash("Changes saved." if changes else "No changes to save.")
        except ValueError as err:
            flash(str(err))
        return redirect(url_for("detail",cid=cid),303)

    @app.post("/case/<int:cid>/act")
    def action(cid):
        current(cid)
        try:
            kind=request.form.get("action","")
            with db():
                db().execute("BEGIN IMMEDIATE")
                c=current(cid)
                status=c["status"]
                if c["version"]!=int(request.form.get("version",0)):
                    raise ValueError("This request has changed. Review its latest state.")
                if kind=="status":
                    status=request.form.get("status","")
                    if status not in rt.STATUSES or status==c["status"]:
                        raise ValueError("Choose a different request status.")
                    if status=="Completed" and c["reason"]=="cancellation" and c["assigned_action"] in (None,"Issue refund") and not refunded(cid):
                        approve_cancellation(c,store.get_order(db(),c["order_ref"]))
                elif kind=="cancel_refund" and c["reason"]=="cancellation" and not refunded(cid):
                    approve_cancellation(c,store.get_order(db(),c["order_ref"]))
                    status="Completed"
                elif kind=="contact_warehouse" and c["reason"] in ("wrong","shortage") and not warehouse_task(cid) and status!="Completed":
                    db().execute("INSERT INTO warehouse_tasks(case_id,created) VALUES(?,?)",(cid,rt.now()))
                    rt.add_event(db(),cid,"Warehouse check requested",g.staff_email,
                                 f"Verify order {c['order_ref']}, item {c['sku']}. Report: {c['original']}")
                    status="Progressing"
                elif kind=="warehouse_finding" and warehouse_task(cid) and not warehouse_task(cid)["resolved_at"]:
                    finding=request.form.get("finding","").strip()
                    if not finding:
                        raise ValueError("Enter the warehouse finding.")
                    db().execute("UPDATE warehouse_tasks SET resolved_at=?,finding=? WHERE case_id=?",(rt.now(),finding,cid))
                    rt.add_event(db(),cid,"Warehouse finding recorded",g.staff_email,finding)
                else:
                    raise ValueError("This action is unavailable for this request.")
                if status!=c["status"]:
                    rt.add_event(db(),cid,"Status changed",g.staff_email,f"{c['status']} → {status}.",True)
                db().execute("UPDATE form_cases SET version=version+1,status=? WHERE id=?",(status,cid))
        except ValueError as err:
            flash(str(err))
        return redirect(url_for("detail",cid=cid),303)

    @app.post("/case/<int:cid>/contact")
    def contact(cid):
        c=current(cid)
        email=c["contact_email"] or store.get_order(db(),c["order_ref"]).get("email")
        if not email:
            flash("No contact email is available.")
            return redirect(url_for("detail",cid=cid),303)
        with db():
            rt.add_event(db(),cid,"Customer email draft requested",g.staff_email,"Opened the mail composer for a request update.")
        return redirect(f"mailto:{quote(email,safe='@')}?subject=Return%20request%20R-{cid}",303)

    @app.post("/case/<int:cid>/analyse")
    def analyse(cid):
        c=current(cid)
        if not os.environ.get("OPENAI_API_KEY"):
            abort(400,"Live AI requires OPENAI_API_KEY.")
        evidence=rt.events(db(),cid)
        attachments=[{**a,"id":f"{e['id']}-{a['id']}"} for e in evidence for a in e["attachments"]]
        result=extract(dict(id="form-"+str(cid),subject=rt.REASONS[c["reason"]],body="\n".join(e["note"] for e in evidence if e["public"]),
                            order_ref=c["order_ref"],attachments=attachments),"live")
        summary="\n".join([f"{x['field']}: {x['value']} ({x['source_id']})" for x in result["observations"]]+result["issues"])
        with db():
            rt.add_event(db(),cid,"Live AI evidence review","AI",summary or "No observations.")
        return redirect(url_for("detail",cid=cid),303)

    @app.get("/accounts")
    def accounts():
        outstanding=db().execute("""SELECT c.id,c.order_ref FROM form_cases c WHERE c.reason='cancellation'
            AND c.status='Completed' AND COALESCE(c.assigned_action,'Issue refund')='Issue refund' AND NOT EXISTS
            (SELECT 1 FROM refund_journal j WHERE j.case_id=c.id) ORDER BY c.created DESC""").fetchall()
        return render_template("accounts.html",page="accounts",items=worklist.select_rows(db(),request.args,accounts=True),query=request.args.get("q",""),outstanding=outstanding)

    @app.get("/accounts/approve")
    def find_refund():
        ref=request.args.get("ref","").strip().upper().removeprefix("R-")
        if not ref.isascii() or not ref.isdigit() or len(ref)>18 or not db().execute("SELECT 1 FROM form_cases WHERE id=?",(int(ref),)).fetchone():
            flash("Enter an existing request number.")
            return redirect(url_for("accounts"))
        return redirect(url_for("approval",cid=int(ref)))

    @app.route("/accounts/approve/<int:cid>",methods=["GET","POST"])
    def approval(cid):
        c=current(cid)
        if refunded(cid):
            return redirect(url_for("financial",cid=cid))
        if request.method=="POST":
            try:
                with db():
                    db().execute("BEGIN IMMEDIATE")
                    c=current(cid)
                    if refunded(cid) or c["version"]!=int(request.form.get("version",0)):
                        raise ValueError("This request changed. Review the latest record.")
                    note=request.form.get("note","").strip()
                    if not note:
                        raise ValueError("Enter the accounting reason for approval.")
                    order=store.get_order(db(),c["order_ref"])
                    if c["reason"]=="cancellation":
                        approve_cancellation(c,order,note)
                        if c["status"]!="Completed":
                            rt.add_event(db(),cid,"Status changed",g.staff_email,f"{c['status']} → Completed.",True)
                            db().execute("UPDATE form_cases SET status='Completed' WHERE id=?",(cid,))
                    else:
                        rt.approve(db(),c,order,g.staff_email,note,exchange=c["reason"]=="exchange" and request.form.get("refund_type","exchange")=="exchange")
                        rt.add_event(db(),cid,"Refund approved",g.staff_email,note)
                    db().execute("UPDATE form_cases SET version=version+1 WHERE id=?",(cid,))
                return redirect(url_for("financial",cid=cid),303)
            except ValueError as err:
                flash(str(err))
        return render_template("accounts_approval.html",c=c,page="accounts")

    @app.route("/accounts/<int:cid>",methods=["GET","POST"])
    def financial(cid):
        c=current(cid)
        if request.method=="POST":
            f=request.form
            try:
                with db():
                    db().execute("BEGIN IMMEDIATE")
                    rt.reconcile(db(),cid,*[f.get(k,"").strip() for k in ("credit","payment","paid_date")],g.staff_email,f.get("reason","").strip(),int(f.get("version",0)))
                flash("Accounting record saved.")
            except ValueError as err:
                flash(str(err))
            return redirect(url_for("financial",cid=cid),303)
        journal=[{**dict(r),"data":json.loads(r["record"])} for r in db().execute("SELECT * FROM refund_journal WHERE case_id=? ORDER BY id DESC",(cid,))]
        if not journal:
            abort(404)
        record = journal[0]["data"]
        deadline = worklist.deadline(worklist.target_date(record["approved_at"]), record["status"] == "Reconciled")
        order = store.get_order(db(), c["order_ref"])
        return render_template("financial.html", page="accounts", c=c, journal=journal, d=record,
                               deadline=deadline, email=c["contact_email"] or order.get("email"), today=date.today().isoformat())

    @app.get("/accounts/export.csv")
    def export():
        fields="case_id order_ref invoice_no invoice_date sku replacement_sku qty reason currency net_pence vat_pence gross_pence status credit_ref payment_ref paid_date approved_by approved_at updated_by updated_at".split()
        stream=io.StringIO(newline="")
        writer=csv.DictWriter(stream,fields,extrasaction="ignore")
        writer.writeheader()
        for item in worklist.select_rows(db(),request.args,accounts=True):
            writer.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in item.items()})
        return Response(stream.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=returns-reconciliation.csv"})
    return app
