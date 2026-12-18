"""Live Compose acceptance with real stores and CPU models.

Set CLAIMSHIELD_LIVE_URL to an isolated running demo installation to enable.
"""
import os
import uuid

import httpx
import pytest

from app.synthetic import ASSETS

URL = os.getenv("CLAIMSHIELD_LIVE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set CLAIMSHIELD_LIVE_URL to exercise the isolated Compose deployment")


def test_claim_lifecycle_with_real_media_and_stores():
    with httpx.Client(base_url=f"{URL}/api", timeout=240) as client:
        login = client.post("/auth/demo")
        login.raise_for_status()
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        assert client.get("/dashboard/overview").json()["total_claims"] >= 1104
        for i, level in enumerate(("Low", "Medium", "High", "Critical"), 1001):
            result = client.post(f"/claims/CS-{i}/analyze")
            result.raise_for_status()
            analysis = result.json()
            assert analysis["level"] == level, analysis
            assert len(analysis["agents"]) == 9 and 1 <= analysis["iterations"] <= 3
        graph = client.get("/graph/CS-1003").raise_for_status().json()
        assert {"CS-1003", "CS-1006", "CS-1007"} <= {node["id"] for node in graph["nodes"]}
        assert any(edge["label"] == "CONTACT_PHONE" for edge in graph["edges"])
        owner = f"Acceptance {uuid.uuid4().hex[:8]}"
        c = client.post("/claims", json={"claimant": owner, "incident_type": "Collision",
            "description": "I was parked on Cedar Street. Nobody was injured. A window was damaged.",
            "location": "Portland", "amount": 3400}).raise_for_status().json()
        cid = c["id"]
        for path, mime in [(ASSETS/"images"/"windshield-damage.jpg", "image/jpeg"),
                           (ASSETS/"audio"/"statement-01.wav", "audio/wav")]:
            with path.open("rb") as f:
                ev = client.post(f"/claims/{cid}/evidence", files={"file": (path.name, f, mime)}).raise_for_status().json()
            content = client.get(f"/evidence/{ev['id']}/content").raise_for_status()
            assert content.content == path.read_bytes()
        doc = client.post(f"/claims/{cid}/evidence", files={"file": ("inspection.txt",
           b"An independent glazier recommended windshield replacement because the glass is fractured.", "text/plain")})
        doc.raise_for_status()
        check = client.post(f"/claims/{cid}/analyze").raise_for_status().json()
        media = {a["kind"]: a for a in check["artifacts"]}
        assert all(a["ready"] for a in media.values()), media
        assert "cedar" in media["audio"]["text"].lower(), media["audio"]
        assert "windshield" in media["image"]["text"].lower(), media["image"]
        result = client.get(f"/copilot/{cid}/search", params={"q": "glazier fractured glass"}).raise_for_status().json()
        assert any(r["kind"] == "document" and "glazier" in r["text"] for r in result), result
        client.post(f"/claims/{cid}/notes", json={"body": "Adjuster requested review of the original estimate."}).raise_for_status()
        client.post(f"/claims/{cid}/assign", json={"investigator_id": "demo-investigator"}).raise_for_status()
        client.post(f"/claims/{cid}/decision", json={"decision": "Manual Review", "reason": "Verify supporting estimate"}).raise_for_status()
        final = client.get(f"/copilot/{cid}/report").raise_for_status().json()
        assert final["notes"] and final["status"] == "manual_review" and final["assigned_to"] == "demo-investigator"
        assert "decision" in {entry["action"] for entry in final["history"]}
