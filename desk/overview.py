"""Rank and trace submitted requests using UK calendar dates."""
import json
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
WEEK = timedelta(weeks=1)
DAY = timedelta(days=1)


def monday(day):
    return day - timedelta(days=day.weekday())


def submissions(db, start, end, cancellations):
    def midnight(day):
        return datetime.combine(day, time.min, UK).astimezone(timezone.utc).isoformat()

    return db.execute("""
        SELECT c.id, c.order_ref, c.sku, c.qty, c.reason, c.created, o.lines,
               coalesce(nullif(trim(c.contact_email), ''), o.email, '') AS email
        FROM form_cases c LEFT JOIN orders o ON o.ref = c.order_ref
        WHERE c.created >= ? AND c.created < ? AND (? OR c.reason <> 'cancellation')
        ORDER BY c.created DESC, c.id DESC
    """, (midnight(start), midnight(end + DAY), cancellations))


def report(db, params, today):
    weeks = int(params.get("weeks", 12))
    if weeks not in (4, 8, 12):
        raise ValueError("Invalid period")
    first = monday(today) - (weeks - 1) * WEEK
    trend = {first + i * WEEK: dict(total=0, damage=0) for i in range(weeks)}
    selected = date.fromisoformat(params["week"]) if params.get("week") else None
    if selected and selected not in trend:
        raise ValueError("Invalid week")
    start, end = (selected, min(selected + WEEK - DAY, today)) if selected else (first, today)
    cancellations = params.get("cancellations") == "1"
    sort = "units" if params.get("rank") == "units" else "reports"
    products, customers = {}, {}

    def tally(groups, key, row):
        entry = groups.setdefault(key, dict(key=key, reports=0, damage=0, units=0, orders=set()))
        entry["reports"] += 1
        entry["damage"] += int(row["reason"] == "damage")
        entry["units"] += row["qty"]
        entry["orders"].add(row["order_ref"])
        return entry

    for row in submissions(db, first, today, cancellations):
        bucket = monday(datetime.fromisoformat(row["created"]).astimezone(UK).date())
        damage = row["reason"] == "damage"
        trend[bucket]["total"] += 1
        trend[bucket]["damage"] += int(damage)
        if selected and selected != bucket:
            continue
        email = row["email"].strip().casefold()
        if email:
            tally(customers, email, row)
        if damage:
            entry = tally(products, row["sku"], row)
            if "name" not in entry:
                lines = json.loads(row["lines"] or "[]")
                entry["name"] = next((line.get("name") for line in lines if line["sku"] == row["sku"]), None)

    def ranked(groups, metric):
        return sorted(groups.values(), key=lambda entry: (-entry[metric], entry["key"]))

    return dict(products=ranked(products, sort), customers=ranked(customers, "reports"),
                trend=trend, peak=max(1, max(bucket["total"] for bucket in trend.values())),
                start=start, end=end, weeks=weeks, selected=selected, rank=sort,
                cancellations=int(cancellations))


def matching_ids(db, params):
    start, end = (date.fromisoformat(params.get(key, "")) for key in ("from_day", "to_day"))
    product, customer = params.get("product"), params.get("customer")
    return {row["id"] for row in submissions(db, start, end, params.get("cancellations") == "1")
            if (product and row["sku"] == product and row["reason"] == "damage")
            or (customer and row["email"].strip().casefold() == customer)}
