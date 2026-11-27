"""Deterministic, staff-first routing for a returns review case.

Extraction is treated as evidence, not as an instruction.  This module has no
side effects; the caller persists a request and the case in one transaction.
"""

from __future__ import annotations

from datetime import datetime, timezone


REASONS = {
    "standard", "damage", "wrong", "shortage", "fault", "compatibility",
    "exchange", "cancellation", "international",
}
ALIASES = {
    "change of mind": "standard", "ordered in error": "standard",
    "return": "standard", "transit damage": "damage", "damaged": "damage",
    "wrong item": "wrong", "wrong quantity": "shortage", "missing item": "shortage",
    "warranty": "fault", "recommendation": "compatibility",
    "cancel": "cancellation", "international return": "international",
}
ROUTE = {
    "wrong": ("Warehouse", "Prepare warehouse verification of item and label"),
    "shortage": ("Warehouse", "Prepare warehouse verification of quantity and label"),
    "fault": ("Technical", "Prepare manufacturer and technical fault review"),
    "compatibility": ("Technical", "Prepare technical compatibility review"),
    "damage": ("Customer service", "Prepare collection review"),
    "standard": ("Customer service", "Prepare return authorisation review"),
    "exchange": ("Customer service", "Prepare exchange approval"),
    "cancellation": ("Customer service", "Recheck packing and dispatch state before cancellation approval"),
    "international": ("Customer service", "Prepare international authorisation and shipping review"),
}
CUSTOMER_SOURCES = {"customer", "email", "message", "photo", "image", "label", "attachment", "video"}
def _date(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except (TypeError, ValueError):
        return None


def _value(observation):
    value = observation.get("value")
    if value is False:
        return "no"
    if value is True:
        return "yes"
    return str(value).strip() if value is not None else ""


def evaluate(thread: list, orders: list, prior_request: bool) -> dict:
    """Prepare a decision or one routine evidence request for a whole thread."""
    result = {
        "status": "review", "owner": "Customer service", "reasons": [],
        "flags": [], "missing": [], "request": "", "next_action": "Review case",
        "lines": [], "order_ref": "", "detail": "", "target": "Customer service",
    }
    flags = result["flags"]
    details = []
    if not thread:
        flags.append("No messages in case")
        result["detail"] = "No messages in case"
        return result

    observations = []
    attachment_ids = set()
    for message in thread:
        extraction = message.get("extraction") or {}
        observations.extend(extraction.get("observations") or [])
        for issue in extraction.get("issues") or []:
            flags.append(f"Extraction issue: {issue}")
        for attachment in message.get("attachments") or []:
            if isinstance(attachment, str):
                attachment_ids.add(attachment)
            elif isinstance(attachment, dict):
                attachment_ids.update(str(attachment[key]) for key in ("id", "name", "filename", "path")
                                      if attachment.get(key))
            if isinstance(attachment, dict) and (attachment.get("issue") or attachment.get("unsupported") or attachment.get("unreadable")):
                flags.append("Unreadable or unsupported attachment")

    facts = {}
    for observation in observations:
        field = str(observation.get("field", "")).strip().lower()
        value = _value(observation)
        if field and value:
            facts.setdefault(field, []).append(observation)

    reasons = []
    for observation in facts.get("reason", []):
        name = _value(observation).lower()
        name = ALIASES.get(name, name)
        if name in REASONS and name not in reasons:
            reasons.append(name)
        elif name not in REASONS:
            flags.append(f"Unclear reason: {_value(observation)}")
    result["reasons"] = reasons
    if not reasons:
        flags.append("No clear reason")
    if len(reasons) > 1:
        flags.append("Mixed reasons require staff review")

    for field, values in facts.items():
        if field == "reason":
            continue
        customer_values = {_value(item).casefold() for item in values
                           if str(item.get("source_type", "")).lower() in CUSTOMER_SOURCES}
        if len(customer_values) > 1:
            flags.append(f"Conflicting evidence for {field}")

    refs = {str(message.get("order_ref", "")).strip() for message in thread if message.get("order_ref")}
    if len(refs) > 1:
        flags.append("Conflicting order references")
    requested_ref = next(iter(refs), "")
    matches = [item for item in orders if str(item.get("ref", "")).strip() == requested_ref] if requested_ref else []
    if len(matches) != 1:
        flags.append("Order reference has no unique match")
    else:
        order = matches[0]
        result["order_ref"] = requested_ref
        senders = {str(message.get("sender", "")).strip().casefold() for message in thread if message.get("sender")}
        if len(senders) != 1 or senders != {str(order.get("email", "")).strip().casefold()}:
            flags.append("Customer identity does not match uniquely")
        lines = order.get("lines") or []
        reported_skus = {_value(item).casefold() for item in facts.get("sku", [])
                         if str(item.get("source_type", "")).lower() in CUSTOMER_SOURCES}
        matched = [line for line in lines if str(line.get("sku", "")).casefold() in reported_skus]
        if reported_skus and len(matched) != len(reported_skus):
            flags.append("Reported item does not match an order line")
        if not reported_skus and len(lines) == 1:
            matched = lines
        elif not reported_skus and len(lines) != 1:
            flags.append("Affected item is unclear")
        if len(matched) != 1:
            flags.append("Multiple or unclear affected order lines")
        result["lines"] = [dict(line) for line in matched]

        delivered = _date(order.get("delivered_at"))
        received = [_date(message.get("received_at")) for message in thread]
        received = [stamp for stamp in received if stamp]
        first_received = min(received) if received else None
        if "cancellation" not in reasons and (not delivered or not first_received):
            flags.append("Delivery or report date needs verification")
        elif delivered and first_received:
            days = (first_received.date() - delivered.date()).days
            elapsed_hours = (first_received - delivered).total_seconds() / 3600
            details.append(f"Delivered {order['delivered_at']}; first reported {thread[0].get('received_at', '')} ({days} days after delivery).")
            if elapsed_hours < 0 and "cancellation" not in reasons:
                flags.append("Report predates delivery")
            if "standard" in reasons and days > 28:
                flags.append("Standard return timing review: 28-day and 30-day wording differs")
            if "damage" in reasons and elapsed_hours > 48:
                flags.append("Damage timing review: reported after 48 hours")
                if elapsed_hours > 72:
                    flags.append("Damage timing review: reported after 72 hours")
            if ("wrong" in reasons or "shortage" in reasons) and elapsed_hours > 48:
                flags.append("Wrong item or shortage timing review: reported after 48 hours")
        if "standard" in reasons:
            details.append("Returns Policy: most items may be returned within 28 days if unused, "
                           "in original packaging and original condition. FAQ: unused items in "
                           "original packaging may be returned within 30 days of delivery; "
                           "custom or special orders are excluded unless faulty. Staff must "
                           "reconcile these windows before deciding.")
            if any(line.get("special") for line in matched):
                flags.append("Special order exception needs review")
            if any(line.get("sealed") for line in matched):
                flags.append("Sealed item condition needs review")
        if "damage" in reasons:
            details.append("Returns Policy: report transit damage with order number and damage "
                           "photographs within 72 hours of delivery; it treats installed items "
                           "separately. FAQ: for transit damage reported within 48 hours, it "
                           "says the return cost is covered and a replacement is sent once the "
                           "item is received back. Reporting and return-cost windows differ; "
                           "staff decides the outcome.")
            installed = [item.get("value") for item in facts.get("installed", [])]
            if any(value is True or (isinstance(value, str) and value.strip().casefold() in
                                     {"true", "yes", "installed"}) for value in installed):
                flags.append("Installed item: transit damage exception needs review")
        if "cancellation" in reasons:
            packing = order.get("packing") or "unknown"
            details.append(f"Packing/dispatch state: {packing}; last updated {order.get('updated_at') or 'unknown'}. Recheck at approval.")
            if str(packing).lower() in {"packing", "packed", "dispatched", "shipped"}:
                flags.append("Packed or dispatched: return review required")
            if order.get("phone_contact"):
                flags.append("Phone contact recorded")
        if "exchange" in reasons:
            replacement = next((_value(item) for item in facts.get("replacement_sku", []) if _value(item)), "")
            stock = (order.get("stock") or {}).get(replacement, {})
            if replacement:
                details.append(f"Replacement {replacement}; demo stock {stock.get('qty', 'unknown')}; price {stock.get('price', 'unknown')}.")
                if matched and stock.get("price") is not None:
                    details.append(f"Price difference: {stock['price'] - matched[0].get('price', 0):+.2f}.")
            else:
                flags.append("Requested replacement needs review")
        if "international" in reasons or order.get("international"):
            details.append("International authorisation and shipping review required.")
            flags.append("International return needs staff review")
        if "compatibility" in reasons:
            details.append(f"Prior advice: {order.get('advice') or 'none recorded'}.")

    for field in ("received_code", "received_qty", "symptoms", "installed", "replacement_sku"):
        values = [_value(item) for item in facts.get(field, []) if _value(item)]
        if values:
            details.append(f"{field.replace('_', ' ').capitalize()}: {', '.join(dict.fromkeys(values))}.")

    reason = "cancellation" if "cancellation" in reasons else (reasons[0] if reasons else "")
    if reason in ROUTE:
        result["target"], result["next_action"] = ROUTE[reason]
    if reason == "standard":
        required = ["condition", "use", "packaging"]
    elif reason == "damage":
        required = ["damage_photo"]
    elif reason in {"wrong", "shortage"}:
        required = ["item_photo", "label_photo"] + (["received_qty"] if reason == "shortage" else [])
    elif reason == "fault":
        required = ["symptoms"]
    else:
        required = []
    photo_fields = {"damage_photo", "item_photo", "label_photo"}
    result["missing"] = [field for field in required if not any(
        str(item.get("source_type", "")).lower() in CUSTOMER_SOURCES
        and _value(item)
        and (field not in photo_fields or
             (item.get("value") is True and str(item.get("source_id", "")) in attachment_ids))
        for item in facts.get(field, []))]

    if prior_request:
        flags.append("Routine evidence request already sent")
    if "cancellation" in reasons:
        flags.append("Urgent cancellation requires immediate staff review")
    if reason in {"exchange", "compatibility"}:
        flags.append("Staff judgement required")
    result["detail"] = " ".join(details)
    if result["missing"] and not flags and not prior_request and reason in {"standard", "damage", "wrong", "shortage", "fault"}:
        result["status"] = "waiting"
        wording = {"condition": "the item's condition", "use": "whether it has been used",
                   "packaging": "its packaging condition", "damage_photo": "a photo of the damage",
                   "item_photo": "an item photo", "label_photo": "a label photo",
                   "received_qty": "the received count", "symptoms": "a description of the fault symptoms"}
        parts = [wording[field] for field in result["missing"]]
        joined = parts[0] if len(parts) == 1 else (", ".join(parts[:-1]) + " and " + parts[-1])
        result["request"] = "To help us review your return, please send " + joined + "."
        result["next_action"] = "Await customer evidence"
        result["target"] = "Customer service"
    return result
