import pytest
from desk.app import create_app
from desk import store

@pytest.fixture
def desk(tmp_path):
    path=str(tmp_path/"desk.sqlite")
    return create_app(path).test_client(),store.connect(path)

def case(db,ref):
    return next(c for c in store.cases(db) if c["order_ref"]==ref)

def submit(client,c,action,note):
    return client.post(f"/case/{c['id']}/act",data=dict(version=c["version"],action=action,note=note,actor="Alex"),follow_redirects=True)

def test_queue_and_inbox(desk):
    client,db=desk
    page=client.get("/").data
    assert b"Needs review" in page and page.index(b"#10485")<page.index(b"#10482")
    assert b"Simulated outbox" in client.get("/outbox").data
    assert b"Load customer reply" in client.get("/inbox").data
    for c in store.cases(db):
        assert client.get(f"/case/{c['id']}").status_code==200

def test_wrong_item_handoff_and_close(desk):
    client,db=desk
    c=case(db,"10482")
    assert b"label.png" in client.get(f"/case/{c['id']}").data
    assert b"Return finding" in submit(client,c,"approve","Please check item and label.").data
    assert b"Final review" in submit(client,case(db,"10482"),"finding","Wrong item confirmed.").data
    assert b"This case is closed" in submit(client,case(db,"10482"),"close","Your replacement has been approved.").data
    assert b"Your replacement has been approved" in client.get("/outbox").data

def test_incoming_photo_updates_one_case_once(desk):
    client,db=desk
    original=case(db,"10483")
    assert original["status"]=="waiting"
    count=len(store.outbox(db))
    for _ in range(2):
        assert client.post("/demo/reply",follow_redirects=True).status_code==200
    after=case(db,"10483")
    assert (after["id"],after["status"],len(after["thread"]))==(original["id"],"review",2)
    assert len(store.outbox(db))==count

def test_policy_and_packing(desk):
    client,db=desk
    c=case(db,"10484")
    page=client.get(f"/case/{c['id']}").data
    assert b"28-day" in page and b"30-day" in page
    cancellation=case(db,"10485")
    client.post("/demo/packing")
    assert b"packing" in submit(client,cancellation,"approve","Cancel before dispatch.").data
    assert case(db,"10485")["status"]=="review"
