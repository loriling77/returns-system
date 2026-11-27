from desk.rules import evaluate


def message(reason, *, observations=(), sender="buyer@example.test", order_ref="A1", **extra):
    facts = [{"field": "reason", "value": reason, "source_id": "m1", "source_type": "customer"}]
    facts += [
        {"field": field, "value": value, "source_id": "m1", "source_type": source}
        for field, value, source in observations
    ]
    return [{"id": "m1", "thread": "t1", "sender": sender, "order_ref": order_ref,
             "body": "Return request", "subject": "Return", "received_at": "2026-11-27T10:00:00Z",
             "attachments": [], "extraction": {"observations": facts, "issues": []}, **extra}]


def order(**extra):
    return {"ref": "A1", "email": "buyer@example.test", "delivered_at": "2026-11-10T10:00:00Z",
            "packing": "unpacked", "updated_at": "2026-11-27T09:00:00Z",
            "lines": [{"sku": "TAP-1", "name": "Tap", "qty": 2, "price": 20}], **extra}


def test_standard_combines_missing_customer_facts_once():
    result = evaluate(message("standard", observations=[("sku", "TAP-1", "customer")]), [order()], False)
    assert result["status"] == "waiting"
    assert result["missing"] == ["condition", "use", "packaging"]
    assert "condition" in result["request"] and "packaging" in result["request"]
    assert result["owner"] == "Customer service"
    assert result["lines"][0]["sku"] == "TAP-1"


def test_prior_request_and_incomplete_reply_go_to_review():
    result = evaluate(message("damage", observations=[("sku", "TAP-1", "customer")]), [order()], True)
    assert result["status"] == "review"
    assert result["missing"] == ["damage_photo"]
    assert result["request"] == ""


def test_damage_photo_received_in_later_reply_prevents_repeat_request():
    thread = message("damage", observations=[("sku", "TAP-1", "customer")])
    thread.append({**thread[0], "id": "m2", "received_at": "2026-11-27T11:00:00Z", "attachments": [{"id": "photo-1"}],
                   "extraction": {"observations": [{"field": "damage_photo", "value": True,
                                                    "source_id": "photo-1", "source_type": "attachment"}], "issues": []}})
    result = evaluate(thread, [order()], True)
    assert result["status"] == "review"
    assert result["missing"] == []
    assert result["target"] == "Customer service"
    assert "collection" in result["next_action"].lower()


def test_wrong_code_is_expected_discrepancy_and_routes_warehouse():
    thread = message("wrong", observations=[("sku", "TAP-1", "customer"),
        ("received_code", "TAP-2", "attachment"), ("item_photo", True, "attachment"),
        ("label_photo", True, "attachment")])
    thread[0]["extraction"]["observations"][-2]["source_id"] = "p1"
    thread[0]["extraction"]["observations"][-1]["source_id"] = "p2"
    thread[0]["attachments"] = [{"id": "p1"}, {"id": "p2"}]
    result = evaluate(thread, [order()], False)
    assert result["status"] == "review"
    assert result["target"] == "Warehouse"
    assert "TAP-2" in result["detail"]


def test_shortage_asks_for_count_and_photos():
    result = evaluate(message("shortage", observations=[("sku", "TAP-1", "customer")]),
                      [order(delivered_at="2026-11-27T09:00:00Z")], False)
    assert result["missing"] == ["item_photo", "label_photo", "received_qty"]
    assert result["status"] == "waiting"


def test_fault_requires_symptoms_but_not_optional_photo():
    result = evaluate(message("fault", observations=[("sku", "TAP-1", "customer"),
        ("symptoms", "Drips continuously", "customer")]), [order()], False)
    assert result["missing"] == []
    assert result["target"] == "Technical"


def test_compatibility_exchange_international_and_cancellation_are_staff_only():
    for reason in ("compatibility", "exchange", "international", "cancellation"):
        result = evaluate(message(reason, observations=[("sku", "TAP-1", "customer")]), [order()], False)
        assert result["status"] == "review"
        assert result["request"] == ""
    assert evaluate(message("cancellation"), [order(packing="packed")], False)["flags"]


def test_identity_ambiguity_and_extraction_issues_block_automatic_contact():
    base = message("damage", observations=[("sku", "TAP-1", "customer")])
    for thread, orders in (
        (message("damage", sender="stranger@example.test"), [order()]),
        (base, [order(), order()]),
        ([{**base[0], "extraction": {**base[0]["extraction"], "issues": ["unreadable attachment"]}}], [order()]),
    ):
        result = evaluate(thread, orders, False)
        assert result["status"] == "review"
        assert result["request"] == ""


def test_conflicting_customer_observations_block_contact_but_code_difference_does_not():
    result = evaluate(message("standard", observations=[("sku", "TAP-1", "customer"),
        ("condition", "new", "customer"), ("condition", "damaged", "customer")]), [order()], False)
    assert result["status"] == "review"
    assert result["request"] == ""
    assert any("conflict" in flag.lower() for flag in result["flags"])


def test_day_29_surfaces_policy_difference_without_refusal():
    result = evaluate(message("standard", observations=[("sku", "TAP-1", "customer"),
        ("condition", "new", "customer"), ("use", "unused", "customer"),
        ("packaging", "original", "customer")]), [order(delivered_at="2026-10-29T10:00:00Z")], False)
    assert result["status"] == "review"
    assert "28" in result["detail"] and "30" in result["detail"]
    assert any("timing" in flag.lower() for flag in result["flags"])


def test_multiple_reasons_and_multiple_lines_require_review():
    result = evaluate(message("standard", observations=[("reason", "fault", "customer")]), [order()], False)
    assert result["status"] == "review"
    assert set(result["reasons"]) == {"standard", "fault"}


def test_order_record_cannot_satisfy_customer_condition():
    result = evaluate(message("standard", observations=[("sku", "TAP-1", "customer"),
        ("condition", "new", "order"), ("use", "unused", "customer"),
        ("packaging", "original", "customer")]), [order()], False)
    assert result["missing"] == ["condition"]


def test_cancellation_takes_priority_when_other_reason_is_also_reported():
    result = evaluate(message("standard", observations=[("reason", "cancellation", "customer")]),
                      [order(packing="packed")], False)
    assert result["status"] == "review"
    assert "packing" in result["next_action"].lower()
    assert "packed" in result["detail"].lower()
    assert result["request"] == ""


def test_late_damage_and_quantity_discrepancies_need_timing_review():
    for reason, delivered in (("damage", "2026-11-23T10:00:00Z"),
                              ("shortage", "2026-11-24T10:00:00Z"),
                              ("wrong", "2026-11-24T10:00:00Z")):
        result = evaluate(message(reason), [order(delivered_at=delivered)], False)
        assert result["status"] == "review"
        assert result["request"] == ""
        assert any("timing" in flag.lower() for flag in result["flags"])


def test_unverified_photo_claim_does_not_complete_damage_evidence():
    result = evaluate(message("damage", observations=[("damage_photo", "attached", "email")]),
                      [order(delivered_at="2026-11-27T09:00:00Z")], False)
    assert result["status"] == "waiting"
    assert result["missing"] == ["damage_photo"]


def test_cancellation_before_delivery_only_checks_packing():
    result = evaluate(message("cancellation"), [order(delivered_at=None, packing="packing")], False)
    assert result["status"] == "review"
    assert not any("delivery" in flag.lower() for flag in result["flags"])
    assert "packing" in result["detail"].lower()


def test_routine_request_uses_readable_quantity_wording():
    result = evaluate(message("shortage"), [order(delivered_at="2026-11-27T09:00:00Z")], False)
    assert "received count" in result["request"].lower()
    assert "item photo" in result["request"].lower()


def test_explicit_not_installed_is_preserved_in_damage_review_detail():
    result = evaluate(message("damage", observations=[("installed", False, "email")]),
                      [order(delivered_at="2026-11-27T09:00:00Z")], False)
    assert "Installed: no" in result["detail"]
    assert result["status"] == "waiting"


def test_installed_damage_requires_staff_review_even_if_photo_is_missing():
    result = evaluate(message("damage", observations=[("installed", True, "email")]),
                      [order(delivered_at="2026-11-27T09:00:00Z")], False)
    assert result["status"] == "review"
    assert result["request"] == ""
    assert any("installed" in flag.lower() for flag in result["flags"])


def test_policy_details_separate_claim_window_from_cost_window_without_raw_urls():
    result = evaluate(message("damage", observations=[("installed", False, "email")]),
                      [order(delivered_at="2026-11-27T09:00:00Z")], False)
    assert "72 hours" in result["detail"]
    assert "48 hours" in result["detail"]
    assert "return cost" in result["detail"].lower()
    assert "2026-11-27T09:00:00Z" in result["detail"]
    assert "2026-11-27T10:00:00Z" in result["detail"]
    assert "http" not in result["detail"]


def test_standard_policy_detail_states_both_windows_and_eligibility():
    result = evaluate(message("standard"), [order()], False)
    assert "28 days" in result["detail"]
    assert "30 days" in result["detail"]
    assert "unused" in result["detail"].lower()
    assert "original packaging" in result["detail"].lower()
    assert "http" not in result["detail"]
