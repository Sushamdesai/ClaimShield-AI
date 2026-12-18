"""Write original, reproducible itemized repair estimates for six synthetic claim files."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.synthetic import ASSETS, ESTIMATE_CASES, EVIDENCE, synthetic_claims

WORK = {
    "Collision": ("Refinish the damaged panel", "Prepare and blend adjacent finish", "Paint and masking materials"),
    "Side impact": ("Repair side panel and door skin", "Align door and inspect latch", "Trim clips and paint"),
    "Windshield": ("Replace windshield glass", "Calibrate camera and sensors", "Urethane and molding"),
    "Rear impact": ("Repair bumper cover", "Inspect beam and mounting brackets", "Finish materials"),
}
# Independently itemized shop totals for supplemental demands above the original scope.
ORIGINAL_TOTALS = {154: 3910, 167: 4675, 246: 5280}


def estimate_text(i, claim):
    total = ORIGINAL_TOTALS.get(i, claim["amount"])
    charges = [round(total * .55), round(total * .32)]
    charges.append(total - sum(charges))
    items = zip(WORK[claim["incident_type"]], charges)
    return "\n".join([
        "SYNTHETIC REPAIR ESTIMATE", f"Work order {claim['id']}-Q1", f"Prepared by {claim['repair_shop']}",
        f"Customer  {claim['claimant']}", f"Location  {claim['location']}", f"Asset     {claim['vehicle']}",
        f"Loss      {claim['incident_type']}", "", "Itemized work (USD)",
        *(f"  {job:<42} ${cost:>9,.2f}" for job, cost in items), "", f"Total estimate: ${total:,.2f}",
        "Scope covers the listed work. Additional damage requires a separately documented supplement.", "",
    ])


def generate(destination=ASSETS / "estimates"):
    destination.mkdir(parents=True, exist_ok=True)
    for i, claim in enumerate(synthetic_claims()):
        if i in ESTIMATE_CASES:
            (destination / Path(EVIDENCE[i]).name).write_text(estimate_text(i, claim), encoding="utf-8")


if __name__ == "__main__":
    generate()
