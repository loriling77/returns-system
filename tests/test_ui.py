import csv
import io
import json
import sqlite3
from html import unescape
from datetime import date, datetime
import re

import pytest
from desk.app import create_app
from desk import store, returns as rt
from desk import demo, overview

@pytest.fixture
def desk(tmp_path):
    path=str(tmp_path/"desk.sqlite")
    app=create_app(path)
    app.testing=True
    db=store.connect(path)
    from desk.staff import create_account
    create_account(db,"reviewer@bathroomspareparts.co.uk","Fictional-demo-123")
    client=app.test_client()
    client.post("/staff/login",data=dict(email="reviewer@bathroomspareparts.co.uk",password="Fictional-demo-123"))
    yield client,db
    db.close()

def post_form(client,reason="wrong",details="Label B208",headers=None,**kw):
    fields=dict(contact_email="contact@example.test",step="submit",order_ref="10482",code="DEMO-10482",sku="A104",qty="1",reason=reason,details=details)
    from html.parser import HTMLParser
    class Ticket(HTMLParser):
        def handle_starttag(self,tag,attrs):
            attrs=dict(attrs)
            if tag=="input" and attrs.get("name")=="ticket":
                fields["ticket"]=attrs["value"]
    Ticket().feed(client.get("/request").data.decode())
    return client.post("/request",data={**fields,**kw},headers={"Accept":"application/json",**(headers or {})})

def act(client,db,cid,action,note,**kw):
    url=f"/accounts/approve/{cid}" if action=="refund" else f"/case/{cid}/act"
    return client.post(url,data=dict(version=rt.case(db,cid)["version"],actor="Demo reviewer",action=action,note=note,**kw))

def test_old_mail_routes_removed_and_staff_local(desk):
    client,_=desk
    assert client.get("/inbox").status_code==client.get("/outbox").status_code==404
    assert client.get("/counter").status_code == client.post("/counter").status_code == 404
    assert b"/counter" not in client.get("/staff").data
    assert b"Accounts" in client.get("/staff").data
    assert client.get("/accounts",environ_base={"REMOTE_ADDR":"192.0.2.10"}).status_code==403


def test_overview_rankings_open_exact_cases(desk):
    client, db = desk
    with db:
        db.execute("UPDATE form_cases SET created='2000-01-01T12:00:00+00:00'")
    for reason, email in [('damage','buyer@example.test'), ('wrong','BUYER@example.test'),
                          ('cancellation','buyer@example.test'), ('wrong','other@example.test')]:
        assert post_form(client, reason, contact_email=email).status_code == 200
    page = client.get('/staff/overview')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    for label, count in [('A104', 1), ('buyer@example.test', 2)]:
        link = next(unescape(href) for href in re.findall(r'href="([^"]+)"', html)
                    if href.startswith('/staff?') and label in href)
        assert f'{count} requests' in client.get(link).get_data(as_text=True)
    assert html.count('class="trend-week') == 12
    assert client.get('/staff/overview', environ_base={'REMOTE_ADDR':'192.0.2.10'}).status_code == 403


def test_overview_week_boundary_units_and_legacy_contacts(desk):
    _, db = desk
    today = date(2026, 7, 7)
    with db:
        db.execute("UPDATE form_cases SET created='2000-01-01T12:00:00+00:00'")
        for i, (stamp, sku, qty, reason) in enumerate([
                ('2026-07-05T22:59:59+00:00', 'A104', 1, 'damage'),
                ('2026-07-05T23:00:00+00:00', 'A104', 1, 'damage'),
                ('2026-07-06T12:00:00+00:00', 'B208', 8, 'damage'),
                ('2026-07-07T12:00:00+00:00', 'B208', 2, 'cancellation')]):
            db.execute("""INSERT INTO form_cases
                (token_hash,order_ref,sku,qty,reason,original,status,version,created)
                VALUES (?, '10482', ?, ?, ?, '', 'Completed', 1, ?)""",
                (f'overview-{i}', sku, qty, reason, stamp))
    full = overview.report(db, {}, today)
    assert [p['key'] for p in full['products']] == ['A104','B208']
    customer, = full['customers']
    assert (customer['reports'], customer['units'], customer['orders']) == (3, 10, {'10482'})
    selected = overview.report(db, dict(week='2026-07-06', rank='units', cancellations='1'), today)
    assert selected['trend'][date(2026, 7, 6)] == dict(total=3, damage=2)
    assert selected['trend'][date(2026, 6, 29)] == dict(total=1, damage=1)
    assert [(p['key'], p['units']) for p in selected['products']] == [('B208',8), ('A104',1)]
    assert selected['customers'][0]['reports'] == 3


def test_history_seed_covers_all_weeks_and_can_be_repeated(desk):
    _, db = desk
    as_of = datetime(2026, 11, 29, 20, tzinfo=overview.UK)
    added = demo.seed_return_history(db, as_of)
    assert added > 80
    assert demo.seed_return_history(db, as_of) == 0
    rows = db.execute("""SELECT c.created, e.created AS event_stamp FROM form_cases c
        JOIN return_events e ON c.id=e.case_id WHERE c.order_ref LIKE 'DEMO-H-%'""").fetchall()
    assert len(rows) == added
    assert all(row['created'] == row['event_stamp'] for row in rows)
    weekly = overview.report(db, {}, as_of.date())['trend'].values()
    assert all(week['damage'] and week['total'] for week in weekly)
    assert len({week['total'] for week in weekly}) > 1

def test_customer_tracking_and_internal_visibility(desk):
    client,db=desk
    assert b"Check the order number" in client.post("/request",data=dict(order_ref="10482",code="bad")).data
    page=client.post("/request",data=dict(order_ref="10482",code="DEMO-10482")).data
    assert b"Ceramic valve insert" in page
    response=post_form(client)
    assert response.status_code==200
    cid=response.json["reference"]
    act(client,db,cid,"finding","Internal warehouse finding")
    act(client,db,cid,"status","Please add a label photo.",status="Progressing")
    page=client.get("/").data
    assert b"Progressing" not in page and b"Please add a label photo." not in page and b"Internal warehouse finding" not in page
    assert "Location" not in response.headers
    assert rt.case(db,cid)["status"]=="Progressing"
    assert client.get("/r/not-a-valid-token").status_code==404

@pytest.mark.parametrize("reason",list(rt.REASONS))
def test_all_reasons(desk,reason):
    client,_=desk
    assert post_form(client,reason,{"shortage":"0","cancellation":""}.get(reason,"Sample information")).status_code==200

def test_refund_journal_and_export(desk):
    client,db=desk
    cid=post_form(client).json["reference"]
    act(client,db,cid,"refund","Accepted one returned unit.")
    rec=next(r for r in rt.register(db) if r["case_id"]==cid)
    assert (rec["net_pence"],rec["vat_pence"],rec["gross_pence"])==(1000,200,1200)
    assert rec["status"]=="Awaiting reconciliation"
    def reconcile(credit,reason=""):
        version=db.execute("SELECT MAX(id) FROM refund_journal WHERE case_id=?",(cid,)).fetchone()[0]
        from datetime import date
        return client.post(f"/accounts/{cid}",data=dict(credit=credit,payment="PAY-1",paid_date=date.today().isoformat(),actor="Pat",reason=reason,version=version))
    reconcile("CN-1")
    reconcile("CN-2")
    reconcile("CN-2","Correct reference typo")
    history=db.execute("SELECT record FROM refund_journal WHERE case_id=? ORDER BY id",(cid,)).fetchall()
    assert [json.loads(r[0])["credit_ref"] for r in history]==["","CN-1","CN-2"]
    assert b"Correct reference typo" in client.get(f"/accounts/{cid}").data
    export=list(csv.DictReader(io.StringIO(client.get("/accounts/export.csv").data.decode())))
    assert any(x["case_id"]==str(cid) and x["status"]=="Reconciled" for x in export)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM refund_journal WHERE case_id=?",(cid,))

def test_exchange_credits_only_difference(desk):
    client,db=desk
    cid=post_form(client,"exchange","B208").json["reference"]
    act(client,db,cid,"refund","Lower-priced replacement",refund_type="exchange")
    record=next(r for r in rt.register(db) if r["case_id"]==cid)
    assert (record["net_pence"],record["vat_pence"],record["gross_pence"])==(250,50,300)

def test_home_form_photo_submission_and_review(desk):
    from pathlib import Path
    client,db=desk
    assert client.get("/shop").status_code == 404
    assert b"/shop" not in client.get("/staff").data
    form=client.get("/").data
    assert all(field in form for field in (b'name="reason"',b'name="order_ref"',b'name="photos"'))
    image=(Path(__file__).parents[1]/"demo/images/damage.png").read_bytes()
    result=post_form(client,"damage","Cracked on arrival",sku="",photos=(io.BytesIO(image),"proof.png"))
    assert result.status_code==200
    cid=result.json["reference"]
    assert b"proof.png" in client.get(f"/case/{cid}").data
    act(client,db,cid,"status","",status="Progressing")
    assert b"Progressing" not in client.get("/").data
    assert rt.events(db,cid)[-1]["actor"]=="reviewer@bathroomspareparts.co.uk"

def test_browser_form_receipt(desk):
    client,db=desk
    headers={"Origin":"null","Sec-Fetch-Site":"same-origin"}
    response=post_form(client,headers=headers)
    assert response.status_code==200
    cid=response.json["reference"]
    assert response.json=={"reference":cid,"email":"contact@example.test"}
    assert "Location" not in response.headers
    assert client.get("/request").headers["Referrer-Policy"]=="same-origin"
    for origin in ("https://other.example","null"):
        assert post_form(client,headers={"Origin":origin,"Sec-Fetch-Site":"cross-site"}).status_code==403

def test_submission_popup_once_after_queue_entry(desk):
    client,db=desk
    cid=post_form(client).json["reference"]
    assert f'href="/case/{cid}"'.encode() in client.get("/staff").data
    receipt=client.get("/").data
    assert b'id="submission-receipt"' in receipt and b"Request sent successfully" in receipt
    assert b'aria-labelledby="confirmation-title" open' not in client.get("/").data

def test_staff_login_and_public_home(desk):
    staff,db=desk
    guest=staff.application.test_client()
    home=guest.get("/")
    assert b'name="reason"' in home.data and b"Staff login" in home.data
    assert b"Returns review desk" not in home.data
    for route in ("/staff","/case/1","/accounts","/accounts/export.csv"):
        assert guest.get(route).headers["Location"].endswith("/staff/login")
    assert guest.post("/staff/login",data=dict(email="reviewer@bathroomspareparts.co.uk",password="incorrect")).status_code==401
    response=guest.post("/staff/login",data=dict(email=" REVIEWER@BATHROOMSPAREPARTS.CO.UK ",password="Fictional-demo-123"),follow_redirects=True)
    assert b"Review queue" in response.data
    assert b'10482' in guest.get("/staff?q=10482").data
    assert b'href="/case/2"' not in guest.get("/staff?q=10482").data
    guest.post("/staff/logout")
    assert guest.get("/staff").headers["Location"].endswith("/staff/login")

def test_status_changes_move_queue_row_and_leave_accounts_alone(desk):
    client,db=desk
    cid=post_form(client).json["reference"]
    for target, tab in (("Progressing","waiting"),("Completed","closed"),("Needs review","active")):
        act(client,db,cid,"status","",status=target)
        assert rt.case(db,cid)["status"]==target
        queue=client.get("/staff?tab="+tab).data
        assert b"Status" in queue and b"Open" in queue
        assert f'href="/case/{cid}"'.encode() in queue
        assert target.encode() not in client.get("/").data
    assert not any(item["case_id"]==cid for item in rt.register(db))

def test_customer_contact_and_simplified_case(desk):
    client,db=desk
    response=post_form(client)
    cid=response.json["reference"]
    page=client.get(f"/case/{cid}").data
    assert b"AI evidence review" not in page
    assert b"Contact customer" in page and b"contact@example.test" in page
    assert all(x not in page for x in (b"Customer-visible note",b"Case notes",b"Refund approval",b'name="note"'))
    assert b"mailto:" not in client.get("/").data
    assert client.get(f"/accounts/approve?ref=R-{cid}").headers["Location"].endswith(f"/accounts/approve/{cid}")

def test_queue_oldest_needs_review_first_in_uk_time(desk):
    client,db=desk
    with db:
        db.execute("UPDATE form_cases SET created='2026-01-01T09:00:00+00:00'")
        db.execute("UPDATE form_cases SET created='2026-07-01T09:00:00+00:00' WHERE id=1")
    page=client.get("/staff").data
    assert b"Submitted (UK time)" in page
    assert b"01 Jul 2026, 10:00:00 BST" in page
    assert b"01 Jan 2026, 09:00:00 GMT" in page
    assert page.index(b'/case/4"') < page.index(b'/case/9"') < page.index(b'/case/1"') < page.index(b'/case/3"')

@pytest.mark.parametrize("email",["", "invalid"])
def test_contact_email_required(desk,email):
    client,db=desk
    count=db.execute("SELECT COUNT(*) FROM form_cases").fetchone()[0]
    assert b"Enter a valid contact email" in post_form(client,contact_email=email).data
    assert db.execute("SELECT COUNT(*) FROM form_cases").fetchone()[0]==count

@pytest.mark.parametrize("action", ["status","cancel_refund"])
def test_cancellation_completion_posts_invoice_once(desk,action):
    client,db=desk
    cid=db.execute("SELECT id FROM form_cases WHERE reason='cancellation'").fetchone()[0]
    for _ in range(2):
        act(client,db,cid,action,"",status="Completed")
    assert rt.case(db,cid)["status"]=="Completed"
    record,=[r for r in rt.register(db) if r["case_id"]==cid]
    assert (record["net_pence"],record["vat_pence"],record["gross_pence"])==(1000,200,1200)
    assert record["status"]=="Awaiting reconciliation"
    events=[e for e in rt.events(db,cid) if e["event"]=="Cancellation refund approved"]
    assert len(events)==1 and events[0]["actor"]=="reviewer@bathroomspareparts.co.uk"
    assert record["invoice_no"].encode() in client.get("/accounts").data

def test_dispatched_cancellation_returns_to_staff_without_accounts_entry(desk):
    client,db=desk
    cid=post_form(client,"cancellation","").json["reference"]
    act(client,db,cid,"status","",status="Completed")
    assert rt.case(db,cid)["status"]=="Needs review"
    assert not any(r["case_id"]==cid for r in rt.register(db))

def test_warehouse_task_and_audit(desk):
    client,db=desk
    cid=post_form(client,"shortage","0").json["reference"]
    for _ in range(2):
        act(client,db,cid,"contact_warehouse","")
    assert rt.case(db,cid)["status"]=="Progressing"
    assert f"R-{cid}".encode() in client.get("/staff/warehouse",follow_redirects=True).data
    act(client,db,cid,"warehouse_finding","",finding="One unit missing from parcel")
    assert f'href="/case/{cid}"'.encode() in client.get("/staff?q=One+unit+missing+from+parcel").data
    events=rt.events(db,cid)
    assert sum(e["event"]=="Warehouse check requested" for e in events)==1
    assert events[-1]["actor"]=="reviewer@bathroomspareparts.co.uk"
    assert not any(r["case_id"]==cid for r in rt.register(db))
    response=client.post(f"/case/{cid}/contact")
    assert response.headers["Location"].startswith("mailto:contact@example.test")
    assert rt.events(db,cid)[-1]["event"]=="Customer email draft requested"

def test_partial_order_and_request_search(desk):
    client,_=desk
    assert b'10482' in client.get("/staff?q=1048").data
    assert b'href="/case/1"' in client.get("/staff?q=r-1").data

def test_queue_shows_assigned_work_and_one_editor(desk):
    client,_=desk
    assert b"Issue refund" in client.get("/staff").data
    case=client.get("/case/4").data
    assert b'id="case-editor"' in case and b'form="case-editor"' in case
    assert b'cancel_refund' not in case
    assert client.get("/staff/catalogue/A104").location.startswith("https://www.bathroomspareparts.co.uk/")

def test_save_changes_together_and_roll_back_on_stale_version(desk):
    client,db=desk
    cid=post_form(client,"shortage","0").json["reference"]
    data=dict(version=1,status="Progressing",assigned_action="Warehouse: send replacement",
              target_day="2026-12-02",finding="One missing insert verified")
    client.post(f"/case/{cid}/save",data=data)
    c=rt.case(db,cid)
    assert (c["status"],c["assigned_action"],c["target_day"],c["version"])==("Progressing","Warehouse: send replacement","2026-12-02",2)
    before=rt.events(db,cid)
    client.post(f"/case/{cid}/save",data={**data,"status":"Completed"})
    assert rt.case(db,cid)==c and rt.events(db,cid)==before
    assert f'href="/case/{cid}"'.encode() in client.get("/staff?q=missing+insert+verified&status=Progressing").data
    assert f'href="/case/{cid}"'.encode() not in client.get("/staff?q=missing+insert+verified&status=Completed").data

def test_refund_guard_rolls_back_editor(desk):
    client,db=desk
    cid=post_form(client,"cancellation","").json["reference"]
    before=rt.case(db,cid)
    client.post(f"/case/{cid}/save",data=dict(version=before["version"],status="Completed",
        assigned_action="Issue refund",target_day="2026-12-03"))
    assert rt.case(db,cid)==before
    assert not any(r["case_id"]==cid for r in rt.register(db))

def test_accounts_searches_audit_and_filters_export(desk):
    client,db=desk
    rec=rt.register(db)[0]
    page=client.get("/accounts?q=unused+valve").data
    assert rec["invoice_no"].encode() in page
    assert rec["invoice_no"].encode() not in client.get("/accounts?invoice=absent").data
    assert rec["invoice_no"].encode() in client.get("/accounts/export.csv?q=unused+valve").data
    assert rec["invoice_no"].encode() not in client.get("/accounts/export.csv?sku=absent").data


def save_request(client, db, cid, status, action, **fields):
    return client.post(f"/case/{cid}/save", data=dict(
        version=rt.case(db, cid)["version"], status=status,
        assigned_action=action, target_day="2026-12-03", **fields))


@pytest.mark.parametrize("ref", ["10482", "10485"])
def test_close_cancellation_without_credit(desk, ref):
    client, db = desk
    cid = post_form(client, "cancellation", "", order_ref=ref, code="DEMO-"+ref).json["reference"]
    save_request(client, db, cid, "Completed", "Resolve without refund")
    assert rt.case(db, cid)["status"] == "Completed"
    assert not any(r["case_id"] == cid for r in rt.register(db))
    assert f'/accounts/approve/{cid}"'.encode() not in client.get("/accounts").data
    act(client, db, cid, "refund", "Check previous decision")
    assert not any(r["case_id"] == cid for r in rt.register(db))
    if ref == "10485":
        save_request(client, db, cid, "Completed", "Issue refund")
        record, = [r for r in rt.register(db) if r["case_id"] == cid]
        assert record["gross_pence"] == 1200


def test_missing_units_limit_at_intake_and_approval(desk):
    client, db = desk
    assert post_form(client, "shortage", "1", qty="2").status_code == 400
    cid = post_form(client, "shortage", "1").json["reference"]
    with db:
        db.execute("UPDATE form_cases SET qty=2 WHERE id=?", (cid,))
    save_request(client, db, cid, "Completed", "Issue refund")
    assert rt.case(db, cid)["status"] == "Needs review"
    assert not any(r["case_id"] == cid for r in rt.register(db))


def test_valid_partial_shortage_refund(desk):
    client, db = desk
    cid = post_form(client, "shortage", "1").json["reference"]
    save_request(client, db, cid, "Completed", "Issue refund")
    record, = [r for r in rt.register(db) if r["case_id"] == cid]
    assert (record["qty"], record["gross_pence"]) == (1, 1200)


def test_confirm_exchange_sku_before_refund(desk):
    client, db = desk
    original = "Chrome B208 please"
    cid = post_form(client, "exchange", original).json["reference"]
    assert b'name="replacement_sku"' in client.get(f"/case/{cid}").data
    save_request(client, db, cid, "Progressing", "Arrange exchange", replacement_sku="B208")
    assert rt.case(db, cid)["replacement_sku"] == "B208"
    assert any("B208" in e["note"] and e["actor"].startswith("reviewer@") for e in rt.events(db, cid))
    save_request(client, db, cid, "Completed", "Issue refund")
    record, = [r for r in rt.register(db) if r["case_id"] == cid]
    assert (record["replacement_sku"], record["gross_pence"]) == ("B208", 300)
    assert rt.case(db, cid)["original"] == original


def test_queue_explains_hidden_matches_and_finds_single_digit(desk):
    client, db = desk
    with db:
        rt.add_event(db,9,"Warehouse check requested","Staff","Verify order 10490, item A104.")
    item = client.get("/staff?q=item").get_data(as_text=True)
    assert "Verify order 10490, item A104." in item
    assert "Warehouse check requested" in item
    digit = client.get("/staff?q=5").get_data(as_text=True)
    for cid in (4, 5):
        assert f'href="/case/{cid}"' in digit
    assert 'href="/case/9"' not in digit
    assert 'href="/case/5"' not in client.get("/staff?q=5&status=Completed").get_data(as_text=True)


def test_staff_comment_saved_once_and_searchable(desk):
    client, db = desk
    cid = post_form(client).json["reference"]
    page = client.get(f"/case/{cid}").get_data(as_text=True)
    assert page.index('name="target_day"') < page.index('name="comment"')
    version = rt.case(db, cid)["version"]
    fields = dict(version=version, status="Progressing", assigned_action="Contact customer",
                  target_day="2026-12-03", comment="Parcel checked.\r\nAwaiting callback.")
    for _ in range(2):
        client.post(f"/case/{cid}/save", data=fields)
    event, = [e for e in rt.events(db, cid) if e["event"] == "Staff comment"]
    assert (event["note"],event["public"],event["actor"]) == (fields["comment"].replace("\r\n","\n"),0,"reviewer@bathroomspareparts.co.uk")
    assert "Awaiting callback." in client.get("/staff?q=callback").get_data(as_text=True)
    assert event["note"] in client.get(f"/case/{cid}").get_data(as_text=True)
    assert not any(e["note"] == event["note"] for e in rt.events(db, cid, public=True))


def test_staff_return_summary(desk, monkeypatch):
    client, db = desk
    cid = post_form(client, "damage", "Ceramic insert cracked on arrival").json["reference"]
    url = f"/case/{cid}"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    page = client.get(url).get_data(as_text=True)
    panel = page.split('id="return-summary"', 1)[1].split("</section>", 1)[0]
    assert page.index("AI-assisted summary") < page.index("Request handling")
    assert "Ceramic insert cracked" in panel and "photo showing the damage" in panel
    assert client.post(url + "/summary").status_code == 503

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    calls = []
    def generate(messages):
        calls.append(json.loads(messages[-1]["content"]))
        return {"issue": "The customer reports a cracked insert.", "follow_up": ["Ask for a damage photo."]}
    monkeypatch.setattr("desk.summary.request_json", generate)
    assert client.post(url + "/summary").json["follow_up"] == ["Ask for a damage photo."]
    assert client.post(url + "/summary").status_code == 200 and len(calls) == 1
    with db:
        rt.add_event(db, cid, "Evidence added", "Customer", "Photo supplied.", True, [{"id": "photo-1"}])
    assert client.post(url + "/summary").status_code == 200 and len(calls) == 2
    assert calls[-1]["activity"][-1]["photo_count"] == 1
    with db:
        db.execute("UPDATE form_cases SET status='Completed' WHERE id=?", (cid,))
    assert client.post(url + "/summary").json["follow_up"] == []
