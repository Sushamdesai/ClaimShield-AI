from datetime import datetime, timezone
from types import SimpleNamespace

from app.graph import build_graph, detect_fraud_rings, graph_for_claim


def claim(identifier, customer_id, *, phone="", address="", score=None, amount=100, shop="",
          assigned_to=None):
    analysis = {"score": score} if score is not None else None
    return SimpleNamespace(
        id=identifier,
        customer_id=customer_id,
        claimant=customer_id,
        phone=phone,
        address=address,
        vehicle="Sedan",
        repair_shop=shop,
        assigned_to=assigned_to,
        analysis=analysis,
        amount=amount,
        status="submitted",
        incident_type="Collision",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def test_shared_contact_components_and_graph_filters():
    rows = [
        claim("CS-1", "C1", phone="+1 (202) 555-0199", address="9 Elm Street",
              score=90, shop="Harbor Collision", assigned_to="I1"),
        claim("CS-2", "C2", phone="1-202-555-0199", address="12 Oak Street",
              score=60, shop="Harbor Collision"),
        claim("CS-3", "C3", address=" 9 elm street ", shop="Harbor Collision"),
        claim("CS-4", "C4", phone="555-0100", address="No shared address"),
    ]
    users = {
        "C1": SimpleNamespace(id="C1", name="Customer One"),
        "C2": SimpleNamespace(id="C2", name="Customer Two"),
        "C3": SimpleNamespace(id="C3", name="Customer Three"),
        "C4": SimpleNamespace(id="C4", name="Customer Four"),
        "I1": SimpleNamespace(id="I1", name="Investigator One"),
    }

    rings = detect_fraud_rings(rows, users, "operations")
    assert len(rings) == 1
    ring = rings[0]
    assert ring["member_count"] == 3
    assert ring["claim_count"] == 3
    assert ring["avg_fraud_score"] == 75
    assert ring["severity"] == "High"
    assert ring["total_exposure"] == 300
    assert ring["related_repair_shops"] == ["Harbor Collision"]
    assert {item["type"] for item in ring["shared_indicators"]} == {"phone", "address"}

    graph = build_graph(rows, users, "operations", fraud_only=True, limit=1)
    assert graph["truncated"]
    assert graph["stats"]["displayed_claim_count"] == 1
    assert graph["stats"]["ring_count"] == 1
    complete_graph = build_graph(rows, users, "operations", fraud_only=True)
    assert any(edge["label"] == "SHARED_PHONE" for edge in complete_graph["edges"])
    assert any(node["type"] == "Investigator" for node in complete_graph["nodes"])
    assert build_graph(rows, users, "operations", ring_id="missing") is None

    ring_graph = build_graph(rows, users, "operations", ring_id=ring["id"])
    assert {node["id"] for node in ring_graph["nodes"]} >= {"CS-1", "CS-2", "CS-3"}
    assert "CS-4" not in {node["id"] for node in ring_graph["nodes"]}
    operations_graph = build_graph(rows, users, "operations")
    demo_graph = build_graph(rows, users, "demo")
    operations_vehicle = next(node for node in operations_graph["nodes"] if node["type"] == "Vehicle")
    demo_vehicle = next(node for node in demo_graph["nodes"] if node["type"] == "Vehicle")
    assert demo_vehicle["id"] != operations_vehicle["id"]

    neighborhood = graph_for_claim(rows, users, "operations", "CS-1")
    assert neighborhood["nodes"][0]["id"] == "CS-1"
    assert {"CONTACT_PHONE", "FILED_CLAIM"} <= {edge["label"] for edge in neighborhood["edges"]}
    assert graph_for_claim(rows, users, "operations", "missing") is None


def test_rings_require_shared_normalized_contact_and_score_severity():
    rows = []
    expected = {"Critical": 90, "High": 60, "Medium": 30, "Low": 29, "Unscored": None}
    for index, (severity, score) in enumerate(expected.items()):
        phone = f"555-01{index:02}"
        rows.extend([
            claim(f"{index}-a", f"{index}-a", phone=phone, score=score),
            claim(f"{index}-b", f"{index}-b", phone=phone, score=score),
        ])
    rings = detect_fraud_rings(rows, {}, "demo")
    assert {ring["severity"]: ring["avg_fraud_score"] for ring in rings} == expected

    isolated = [claim("solo", "solo", phone="")]
    assert detect_fraud_rings(isolated, {}, "demo") == []
    graph = build_graph(isolated, {}, "demo", fraud_only=True)
    assert graph["nodes"] == [] and graph["edges"] == []
