"""Synthetic claim and evidence inputs shared by the seeder and report generator."""
import hashlib
import random
from collections import defaultdict
from itertools import accumulate
from datetime import datetime, timedelta, timezone
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[2] / "datasets"
CLAIM_COUNT, CUSTOMER_COUNT = 1104, 600
FIRST = ("Amara Ben Chloe Daniel Elena Farah Gabriel Hannah Imani Jonah Kiran Lena Linh Mateo Nora Omar "
         "Priya Quinn Rosa Samira Theo Uma Vera Wesley Yasmin Zoe Aria Caleb Elise Felix Nadia Rowan").split()
LAST = ("Alvarez Brooks Chen Davis Evans Flores Garcia Harris Ito Jones Kim Lewis Ahmed Bennett Costa Diaz Ellis "
        "Finch Gupta Huang Ibrahim Jensen Kaur Laurent Mendes Navarro Ortega Park Quinn Reyes Santos Tran "
        "Usman Vasquez Wong Xu Young Zhao Shah Reed").split()
CITIES = ["Portland", "Sacramento", "Austin", "Denver", "Phoenix", "Oakland", "Fresno", "Seattle"]
CARS = ["Honda Accord", "Toyota RAV4", "Ford Escape", "Hyundai Tucson", "Subaru Outback", "Kia Sportage"]
LOSSES = {
    "Collision": ("A cart struck the passenger door in a grocery lot.", "A turning vehicle clipped the front fender.",
                  "The driver returned from a shift to find fresh scrapes along the parked car."),
    "Windshield": ("Gravel from a passing truck chipped the windshield near its edge.",
                   "A rock struck the passenger side of the windshield on the approach road.",
                   "A small chip spread into a long crack after a temperature change."),
    "Water damage": ("A failed dishwasher hose soaked the kitchen cabinets.", "An upstairs supply line leaked into the ceiling.",
                     "The washing machine overflowed and water reached the hallway flooring."),
    "Hail": ("Hail left dents along the roof and hood of a parked vehicle.",
             "A hailstorm damaged the exposed roof panel and windshield trim.",
             "The owner found shallow dents on the car after sheltering through the storm."),
    "Rear impact": ("A following driver struck the rear bumper at a red light.",
                    "A vehicle rolled into the liftgate while both drivers waited at a crossing.",
                    "A delivery van hit the rear quarter panel while reversing from a bay."),
    "Side impact": ("A vehicle leaving a driveway hit the passenger side.",
                    "A neighboring driver clipped the side mirror and front door in a car park.",
                    "The driver's side doors were dented during a low-speed sideswipe."),
}
TYPES = tuple(LOSSES)
STREETS = ("Juniper Lane", "Mill Creek Road", "Aspen Way", "Fern Court", "Harbor View Drive",
           "Orchard Lane", "Holly Street", "Meadow Circle", "Sycamore Terrace", "Pine Ridge Road")
SHOPS = ("Cedarline", "Northgate", "Bridgeview", "Westfield", "Parkway", "Summit", "Evergreen", "Bluebird",
         "Cornerstone", "Oakridge", "Stonebridge", "Riverside", "Highland", "Lakeside", "Redwood")
AUDIO_LOSSES = (
    ("Collision", "A parked car sustained door damage on Cedar Street. The caller reported no injuries."),
    ("Water damage", "The customer stopped an upstairs plumbing leak after seeing water on the kitchen ceiling."),
    ("Rear impact", "A rear-end collision at a signal damaged the bumper. The car can still be driven."),
    ("Windshield", "The customer reports a passenger-side windshield crack after a highway stone strike."),
    ("Side impact", "The shop's $25,000 preliminary figure covers a dent on the right side. Itemization is pending."),
    ("Collision", "The owner noticed a driver-door scratch after the sedan was parked overnight."),
    ("Collision", "Two drivers exchanged details following a parking-lot collision."),
    ("Water damage", "A wind-damaged roof allowed water into an upstairs bedroom."),
    ("Rear impact", "The claimant took the car to Harbor Auto for an inspection of the bumper."),
    ("Side impact", "A side panel made contact with a gate as the driver reversed into the driveway."),
    ("Collision", "The claimant reports a cracked front bumper and says an invoice and picture were sent. Confirm their receipt."),
    ("Collision", "The customer called to correct the incident day from Thursday to Tuesday."),
)
# Days before first demo entry. Each surge affects one city and a reported peril.
STORMS = ((8, "Denver", "Hail"), (26, "Austin", "Hail"), (71, "Seattle", "Water damage"))
ESTIMATE_CASES = (12, 17, 25, 154, 167, 246)
FEATURED = [
    ("Maya Patel", "Collision", 2450, "My parked sedan was scraped on the driver door in Portland. No one was injured. The shop quoted $2,450 to refinish the damaged panel."),
    ("Isaac Morgan", "Collision", 28750, "A low-speed parking impact left a dent in the door. The repair shop submitted an estimate of $28,750. An itemized breakdown is pending."),
    ("Denise Carter", "Side impact", 4580, "A vehicle struck the passenger side at a junction. Harbor Collision Partners submitted the repair estimate and supplied the callback number."),
    ("Oliver Reed", "Rear impact", 6100, "I was stopped when another car hit the rear bumper. I am submitting my own photograph of the damage for review."),
]
EVIDENCE = {0: "images/scratch.jpg", 1: "images/dent.jpg", 2: "images/side-impact.jpg",
            3: "images/rear-impact.jpg", 4: "images/rear-impact.jpg", 7: "images/windshield-damage.jpg",
            8: "images/water-damage.jpg", 9: "images/broken-bumper.jpg",
            **{100+i: f"audio/statement-{i+1:02}.wav" for i in range(12)},
            **{i: f"estimates/CS-{1001+i}-estimate.txt" for i in ESTIMATE_CASES}}

INFLATED = range(150, 260)
RING_MEMBERS = range(30, 120)
REPEAT_FILINGS = range(900, 940)


def scenario_labels():
    """Authored scenario labels for evaluation, independent of model predictions."""
    groups = {
        "legitimate_featured": [0],
        "inflated_request": [1, *INFLATED],
        "shared_phone_and_repair_shop": [2, 5, 6, *RING_MEMBERS],
        "duplicate_evidence_pair": [3, 4],
        "repeat_filing": REPEAT_FILINGS,
    }
    return {name: [f"CS-{1001+i}" for i in rows] for name, rows in groups.items()}


def person(i):
    if i < len(FEATURED):
        return FEATURED[i][0]
    n = (i * 73) % (len(FIRST) * len(LAST))
    return f"{FIRST[n % len(FIRST)]} {LAST[n // len(FIRST)]}"


def synthetic_claims(as_of=None):
    now = (as_of or datetime.now(timezone.utc)).replace(microsecond=0)
    calendar = random.Random(80110)
    ages = range(1, 151)
    weights = list(accumulate((1.35, 1.15, 1.15, 1.1, 1, .53, .4)[(now - timedelta(days=d)).weekday()]
                              for d in ages))
    for i in range(CLAIM_COUNT):
        detail = random.Random(9904 + i)
        customer = i if i < CUSTOMER_COUNT else 10 + (i - CUSTOMER_COUNT) % (CUSTOMER_COUNT - 10)
        if i in REPEAT_FILINGS:
            customer = 200 + (i - 900) // 4
        place = CITIES[i % len(CITIES)]
        incident = TYPES[i % len(TYPES)]
        amount = 980 + (i * 127) % 5400
        age = calendar.choices(ages, cum_weights=weights)[0]
        storm = i >= 270 and i % 8 == 0
        if storm:
            peak, place, incident = STORMS[(i // 8) % len(STORMS)]
            age = peak + calendar.choices((-1, 0, 1), weights=(2, 7, 3))[0]
        if i == 9:
            incident = "Rear impact"
        desc = detail.choice(LOSSES[incident])
        if storm and incident == "Water damage":
            desc = detail.choice(("Wind-driven rain entered below the eaves during the storm.",
                                  "Storm runoff reached the lower-level floor after the drain backed up.",
                                  "The owner found water around an upstairs window after heavy rain."))
        if 100 <= i < 112:
            incident, desc = AUDIO_LOSSES[i-100]
            if i == 104:
                amount = 25000
        if i < 4:
            _, incident, amount, desc = FEATURED[i]
        elif i in INFLATED:
            amount = 49500 + i * 11
            desc += " A supplemental request includes replacement of additional components."
        phone = f"+1 202 555 {customer:04}"
        address = f"{30 + customer} {STREETS[customer % len(STREETS)]}, {CITIES[customer % len(CITIES)]}"
        trade = {"Water damage": "Restoration", "Windshield": "Auto Glass"}.get(incident, "Collision Repair")
        shop = f"{SHOPS[i % len(SHOPS)]} {trade}, {place}"
        if i in (2, 5, 6) or i in RING_MEMBERS:
            group = 0 if i in (2, 5, 6) else 1 + (i - 30) // 3
            phone, shop = f"+1 202 555 9{group:03}", f"Harbor Collision Partners {group or ''}".strip()
        if i == 108:
            desc += f" {shop} is listed for the subsequent repair."
        if i >= 4:
            desc += detail.choice((f" The loss was reported in {place}.", f" The initial request is for ${amount:,.0f}.",
                                   f" The notice lists {place} as the loss location."))
        if i < 4:
            timestamp = now - timedelta(minutes=5 + 25*i)
        else:
            filed = now - timedelta(days=age)
            timestamp = filed.replace(hour=calendar.randrange(7, 20), minute=calendar.randrange(60),
                                      second=calendar.randrange(60))
        status = "in_review" if i in (1, 2, 3) or i % 7 == 1 else ("closed" if i > 9 and i % 4 == 0 else "submitted")
        if i < 4:
            updated = timestamp + timedelta(minutes=2)
        else:
            # Preserve chronology and keep the four demonstrations at the top of the first queue.
            max_minutes = int((now - timedelta(hours=2) - timestamp).total_seconds() // 60)
            typical = {"closed": 16*24*60, "in_review": 4*24*60, "submitted": 5*60}[status]
            updated = timestamp + timedelta(minutes=calendar.randint(2, max(2, min(max_minutes, typical))))
        yield dict(id=f"CS-{1001+i:04}", customer_id=f"demo-client-{customer:04}",
                   claimant=person(customer), phone=phone, address=address,
                   vehicle=f"{CARS[customer % len(CARS)]} · CS{customer+10000}", repair_shop=shop,
                   incident_type=incident, location=place, amount=amount, description=desc,
                   injury=i > 9 and i % 57 == 0, status=status, demo=True,
                   assigned_to="demo-investigator" if status == "in_review" else None,
                   created_at=timestamp, updated_at=updated)


def case_note(claim):
    kind, place, amount = claim["incident_type"].lower(), claim["location"], f"${claim['amount']:,.0f}"
    shop, claimant = claim["repair_shop"], claim["claimant"]
    if claim["status"] == "closed":
        choices = (f"Closed the {place} {kind} file after reconciling the request of {amount}.",
                   f"Recorded {claimant}'s acknowledgement and closed the {kind} review.",
                   f"Completed reconciliation of the {amount} demand and issued the closing notice to {claimant}.")
    elif claim["amount"] > 20000:
        choices = (f"Requested an itemized supplement to support the {amount} demand in {place}.",
                   f"Compare {shop}'s itemization against an independent {kind} estimate before disposition.",
                   f"Separate original damage from supplements before authorizing any of the {amount} request.")
    elif shop.startswith("Harbor Collision"):
        choices = (f"Verify repair authorization with {claimant} independently of the shared shop callback.",
                   f"Check the callback number on the {place} submission against the work order from {shop}.")
    elif claim["injury"]:
        choices = (f"Arrange an injury follow-up with {claimant} and record the outstanding documentation.",)
    else:
        choices = (f"Confirm the {place} incident location with {claimant} and request the original itemization.",
                   f"Review the {amount} request against an independent estimate for {kind}.",
                   f"Obtain the repair scope from {shop} and reconcile it with the {place} loss notice.",
                   f"Intake recorded {claimant}'s statement. Follow up on the {kind} documentation.")
    return choices[int(claim["id"].split("-")[-1]) % len(choices)]


def evidence_record(i, claim_id):
    relative = EVIDENCE.get(i)
    if not relative:
        return None
    path = ASSETS / relative
    return dict(id=f"{claim_id}-E1", claim_id=claim_id, name=path.name, path=str(path),
                mime={".wav": "audio/wav", ".jpg": "image/jpeg", ".txt": "text/plain"}[path.suffix],
                size=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def scenario_context(claims, evidence_by_id):
    by_key = defaultdict(set)
    hashes = defaultdict(set)
    by_id = {c["id"]: c for c in claims}
    for c in claims:
        for field in ("customer_id", "vehicle", "phone", "address", "repair_shop"):
            by_key[(field, c[field])].add(c["id"])
    for key, ev in evidence_by_id.items():
        hashes[ev["sha256"]].add(key)
    def context(c):
        links = set().union(*(by_key[(k, c[k])] for k in ("customer_id", "vehicle", "phone", "address", "repair_shop")))
        links.discard(c["id"])
        duplicates = hashes[evidence_by_id[c["id"]]["sha256"]] - {c["id"]} if c["id"] in evidence_by_id else set()
        return {"local_only": True, "previous_claims": [by_id[k] for k in sorted(links)], "duplicate_evidence": sorted(duplicates),
                "notes": [case_note(c)], "history": ["Claim submitted", "Adjuster reviewed intake"]}
    return context


