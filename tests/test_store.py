import pytest

from desk import store


@pytest.fixture
def db(tmp_path, monkeypatch):
    connection = store.connect(tmp_path / "desk.sqlite")
    store.init(connection)

    def evaluate(thread, orders, prior_request):
        issue = thread[-1]["extraction"]["issues"][0]
        if issue == "damage" and not prior_request and not thread[-1]["extraction"]["observations"].get("photo"):
            return {"status": "waiting", "owner": "customer", "reasons": ["damage"],
                    "flags": [], "missing": ["damage photo"], "request": "Please send a damage photo.",
                    "next_action": "Await photo", "lines": [], "order_ref": "A1",
                    "detail": {}, "target": None}
        target = "warehouse" if issue == "wrong_item" else None
        return {"status": "review", "owner": "customer_service", "reasons": [issue],
                "flags": [], "missing": [], "request": None,
                "next_action": "Review", "lines": [], "order_ref": "A1",
                "detail": {}, "target": target}

    monkeypatch.setattr(store, "evaluate", evaluate)
    store.put_order(connection, {"ref": "A1", "email": "a@example.test",
                                 "delivered_at": "2026-11-20", "packing": "unpacked",
                                 "updated_at": "2026-11-27T10:00:00Z", "lines": [{"sku": "T1", "qty": 1}]})
    yield connection
    connection.close()


def message(mid="m1", sender="a@example.test", thread="t1", issue="wrong_item", photo=True):
    return ({"id": mid, "thread": thread, "sender": sender, "order_ref": "A1",
             "body": "Problem", "subject": "Return", "received_at": "2026-11-27T10:01:00Z",
             "attachments": [], "saved": True},
            {"observations": {"photo": photo}, "issues": [issue], "mode": "saved"})


def test_order_round_trip_and_upsert(db):
    assert store.get_order(db, "A1")["lines"] == [{"sku": "T1", "qty": 1}]
    newer = {**store.get_order(db, "A1"), "packing": "packed", "updated_at": "2026-11-27T11:00:00Z"}
    store.put_order(db, newer)
    assert store.get_order(db, "A1")["packing"] == "packed"


def test_order_keeps_demo_stock_and_advice_for_rule_evaluation(db):
    order = {**store.get_order(db, "A1"), "stock": {"B2": {"qty": 3}},
             "advice": "A1 recommended by support", "international": True}
    store.put_order(db, order)
    loaded = store.get_order(db, "A1")
    assert loaded["stock"] == {"B2": {"qty": 3}}
    assert loaded["advice"] == "A1 recommended by support"
    assert loaded["international"] is True


def test_ingest_is_idempotent_and_thread_preserves_original_messages(db):
    first, extraction = message()
    case_id = store.ingest(db, first, extraction)
    assert store.ingest(db, first, extraction) == case_id
    second, second_extraction = message("m2")
    assert store.ingest(db, second, second_extraction) == case_id
    case = store.get_case(db, case_id)
    assert [entry["id"] for entry in case["thread"]] == ["m1", "m2"]
    assert case["thread"][0]["extraction"] == extraction
    assert len(store.cases(db)) == 1


def test_ambiguous_sender_cannot_join_or_reveal_existing_case(db):
    first, extraction = message()
    original_id = store.ingest(db, first, extraction)
    other, extraction = message("m2", sender="other@example.test")
    second_id = store.ingest(db, other, extraction)
    assert second_id != original_id
    assert [entry["id"] for entry in store.get_case(db, second_id)["thread"]] == ["m2"]


def test_reply_without_repeating_order_ref_uses_verified_thread_order(db):
    first, extraction = message()
    case_id = store.ingest(db, first, extraction)
    reply, extraction = message("m2")
    reply["order_ref"] = ""
    assert store.ingest(db, reply, extraction) == case_id
    assert store.get_case(db, case_id)["order_ref"] == "A1"


def test_later_verified_reference_links_order_to_same_case(db):
    first, extraction = message()
    first["order_ref"] = ""
    case_id = store.ingest(db, first, extraction)
    reply, extraction = message("m2")
    assert store.ingest(db, reply, extraction) == case_id
    assert store.get_case(db, case_id)["order_ref"] == "A1"


def test_different_thread_for_same_order_is_separate_case(db):
    first, extraction = message()
    original_id = store.ingest(db, first, extraction)
    second, extraction = message("m2", thread="t2")
    assert store.ingest(db, second, extraction) != original_id


def test_missing_evidence_sends_one_request_and_second_incomplete_reply_goes_to_review(db):
    first, extraction = message(issue="damage", photo=False)
    case_id = store.ingest(db, first, extraction)
    assert store.get_case(db, case_id)["status"] == "waiting"
    assert len(store.outbox(db)) == 1
    second, extraction = message("m2", issue="damage", photo=False)
    store.ingest(db, second, extraction)
    assert store.get_case(db, case_id)["status"] == "review"
    assert len(store.outbox(db)) == 1


def test_warehouse_handoff_finding_and_final_close(db):
    first, extraction = message()
    case_id = store.ingest(db, first, extraction)
    initial = store.get_case(db, case_id)
    assigned = store.act(db, case_id, initial["version"], "approve", "Alex", "Check SKU")
    assert assigned["status"] == "assigned"
    assert assigned["owner"] == "warehouse"
    assert store.outbox(db)[0]["kind"] == "handoff"
    final = store.act(db, case_id, assigned["version"], "finding", "Sam", "Wrong label confirmed")
    assert final["status"] == "final"
    assert final["owner"] == "Customer service"
    closed = store.act(db, case_id, final["version"], "close", "Alex", "Replacement approved")
    assert closed["status"] == "closed"
    assert [entry["actor"] for entry in closed["history"][-3:]] == ["Alex", "Sam", "Alex"]


def test_title_case_team_target_still_creates_handoff(db, monkeypatch):
    def title_case_target(thread, orders, prior_request):
        return {"status": "review", "owner": "Customer service", "reasons": ["wrong"],
                "flags": [], "missing": [], "request": "", "next_action": "Verify item",
                "lines": [], "order_ref": "A1", "detail": "", "target": "Warehouse"}
    monkeypatch.setattr(store, "evaluate", title_case_target)
    first, extraction = message()
    case_id = store.ingest(db, first, extraction)
    assigned = store.act(db, case_id, 1, "approve", "Alex", "Please verify")
    assert assigned["owner"] == "Warehouse"
    assert assigned["status"] == "assigned"


def test_new_message_does_not_remove_warehouse_assignment(db, monkeypatch):
    def decision(thread, orders, prior_request):
        return {"status": "review", "owner": "Customer service", "reasons": ["wrong"],
                "flags": [], "missing": [], "request": "", "next_action": "Review",
                "lines": [], "order_ref": "A1", "detail": "", "target": "Warehouse"}
    monkeypatch.setattr(store, "evaluate", decision)
    first, extraction = message()
    case_id = store.ingest(db, first, extraction)
    store.act(db, case_id, 1, "approve", "Alex", "Verify")
    reply, extraction = message("m2")
    store.ingest(db, reply, extraction)
    case = store.get_case(db, case_id)
    assert case["status"] == "assigned"
    assert case["owner"] == "Warehouse"
    assert len(case["thread"]) == 2


def test_stale_version_rejected_without_side_effect(db):
    first, extraction = message(issue="damage", photo=False)
    case_id = store.ingest(db, first, extraction)
    before = store.get_case(db, case_id)
    store.act(db, case_id, before["version"], "takeover", "Alex", "Investigating")
    count = len(store.outbox(db))
    with pytest.raises(ValueError, match="version"):
        store.act(db, case_id, before["version"], "approve", "Alex", "")
    assert len(store.outbox(db)) == count


def test_second_connection_cannot_apply_stale_staff_action(db):
    first, extraction = message(issue="damage", photo=False)
    case_id = store.ingest(db, first, extraction)
    path = db.execute("PRAGMA database_list").fetchone()["file"]
    other = store.connect(path)
    try:
        version = store.get_case(other, case_id)["version"]
        store.act(db, case_id, version, "takeover", "Alex", "Investigating")
        with pytest.raises(ValueError, match="version"):
            store.act(other, case_id, version, "takeover", "Sam", "Investigating")
        assert store.get_case(other, case_id)["owner"] == "Customer service"
    finally:
        other.close()


def test_request_failure_rolls_back_case_and_message(db):
    db.execute("""CREATE TRIGGER reject_outbox BEFORE INSERT ON outbox
                  BEGIN SELECT RAISE(ABORT, 'outbox unavailable'); END""")
    first, extraction = message(issue="damage", photo=False)
    with pytest.raises(Exception, match="outbox unavailable"):
        store.ingest(db, first, extraction)
    assert store.cases(db) == []
    assert db.execute("SELECT count(*) FROM messages").fetchone()[0] == 0


def test_cancellation_approval_rechecks_packing(db):
    first, extraction = message(issue="cancellation")
    case_id = store.ingest(db, first, extraction)
    updated = {**store.get_order(db, "A1"), "packing": "packed", "updated_at": "2026-11-27T11:00:00Z"}
    store.put_order(db, updated)
    before = store.get_case(db, case_id)
    with pytest.raises(ValueError, match="packing"):
        store.act(db, case_id, before["version"], "approve", "Alex", "")
    refreshed = store.get_case(db, case_id)
    assert refreshed["version"] == before["version"] + 1
    assert refreshed["packing_snapshot"] == "packed"
    assert refreshed["status"] == "review"
    assert store.outbox(db) == []
    assert refreshed["decision"]["proposed_action"] == "return_instructions"
    approved = store.act(db, case_id, refreshed["version"], "approve", "Alex", "Cancel order")
    assert approved["status"] == "closed"
    assert [entry["kind"] for entry in store.outbox(db)] == ["return_instructions"]
    assert "return" in store.outbox(db)[0]["body"].lower()
    assert "cancel order" not in store.outbox(db)[0]["body"].lower()


def test_cancellation_arriving_after_packing_approves_return_instructions(db):
    updated = {**store.get_order(db, "A1"), "packing": "packing", "updated_at": "2026-11-27T11:00:00Z"}
    store.put_order(db, updated)
    first, extraction = message(issue="cancellation")
    case_id = store.ingest(db, first, extraction)
    case = store.get_case(db, case_id)
    assert case["decision"]["proposed_action"] == "return_instructions"
    store.act(db, case_id, case["version"], "approve", "Alex", "Send return details")
    assert store.outbox(db)[0]["kind"] == "return_instructions"


def test_packing_change_to_unpacked_keeps_cancellation_for_second_review(db):
    first, extraction = message(issue="cancellation")
    case_id = store.ingest(db, first, extraction)
    updated = {**store.get_order(db, "A1"), "updated_at": "2026-11-27T11:00:00Z"}
    store.put_order(db, updated)
    with pytest.raises(ValueError, match="packing"):
        store.act(db, case_id, 1, "approve", "Alex", "")
    refreshed = store.get_case(db, case_id)
    assert refreshed["decision"].get("proposed_action") != "return_instructions"
    assert "11:00" in str(refreshed["decision"]["detail"])
    store.act(db, case_id, refreshed["version"], "approve", "Alex", "Cancel order")
    assert store.outbox(db)[0]["kind"] == "remedy"
