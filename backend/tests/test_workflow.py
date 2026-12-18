import pytest

from app import workflow as w


@pytest.fixture
def claim():
    return {"id": "CS-X", "customer_id": "C1", "claimant": "Alex", "incident_type": "Collision",
            "location": "Fresno", "amount": 3500, "description": "Passenger door took a hit at a stop sign.",
            "injury": False, "vehicle": "VIN1", "phone": "(555) 111-2222", "address": "First St",
            "repair_shop": "Blue Repair", "status": "open"}


@pytest.fixture
def doc(tmp_path):
    p = tmp_path / "inspection.txt"
    p.write_text("The shop observed a dent in the front passenger door.")
    return {"id": "E1", "name": p.name, "mime": "text/plain", "path": str(p), "sha256": "test"}


@pytest.mark.parametrize("scenario,amount,expected_score,level,choice", [
    ("legitimate", 3500, 0, "Low", "Approve"), ("inflated", 28000, 36, "Medium", "Manual Review"),
    ("ring", 3500, 62, "High", "SIU Investigation"), ("reuse", 3500, 85, "Critical", "SIU Investigation"),
])
def test_four_scenarios(claim, doc, scenario, amount, expected_score, level, choice):
    claim["amount"] = amount
    prior = [{"id": str(i), "customer_id": f"other{i}", "phone": "5551112222", "repair_shop": "BLUE  REPAIR"}
             for i in range(2)] if scenario == "ring" else []
    context = {"previous_claims": prior, "duplicate_evidence": [doc["name"]] if scenario == "reuse" else [],
               "graph": {"edges": [{"source": "claim", "target": "shop"}]},
               "history": ["Created by customer"], "notes": ["Estimate requested"],
               "semantic_matches": [{"id": "source-note", "text": "Estimate requested"}]}
    progress_events = []
    result = w.analyze(claim, [doc], context,
                       lambda step, state: progress_events.append((step, state)))
    assert progress_events[0] == ("intake", "started")
    assert ("decision", "completed") in progress_events
    assert all(state in {"started", "completed"} for _, state in progress_events)
    assert (result["score"], result["level"], result["recommendation"]) == (expected_score, level, choice)
    assert result["iterations"] == 2
    assert result["reviews"][0]["issues"] and not result["reviews"][1]["issues"]
    assert "Nine" in result["reviews"][-1]["final_audit"]
    assert [agent["name"] for agent in result["agents"]] == w.ORDER
    for agent in result["agents"]:
        assert agent["evidence"] and agent["reasoning"] and agent["recommendation"]
        assert 0 <= agent["confidence"] <= 1
    assert "Created by customer" in result["summary"]
    assert any("source-note" in source for source in result["agents"][-2]["evidence"])


def test_unusable_evidence_does_not_imply_fraud(claim):
    result = w.analyze({**claim, "amount": 0, "claimant": ""}, [],
                       {"notes": ["Our repair estimate: $900"], "semantic_matches": [{"text": "No injuries"}]})
    assert (result["iterations"], result["score"], result["recommendation"]) == (3, 0, "Manual Review")
    assert "Missing intake field: amount" in result["reviews"][-1]["issues"]
    assert "Cross-check" in result["reviews"][-1]["action"]


def test_document_reconciliation_and_single_counting(claim, doc):
    from pathlib import Path
    Path(doc["path"]).write_text("Repair estimate: $900.00 for the passenger door")
    result = w.analyze({**claim, "amount": 24000}, [doc], {})
    assert result["score"] == 36
    assert result["signals"] == ["Amount above incident benchmark", "Amount exceeds submitted estimate"]


def test_repeat_and_shared_normalized_address(claim, doc):
    prior = [{**claim, "id": str(i)} for i in range(3)] + [
        {**claim, "id": "another", "customer_id": "C2", "address": " FIRST ST "}, claim]
    result = w.analyze(claim, [doc], {"previous_claims": prior})
    assert result["score"] == 24
    assert result["signals"] == ["Repeat claimant", "Contact detail shared across customers"]
    assert len(result["indicators"]) == 2


def test_injury_escalation_missing_voice_optional(claim, doc):
    assert w.analyze({**claim, "injury": True}, [doc], {})["recommendation"] == "Escalate"


def test_audio_mismatch_capped_and_artifact_not_redecoded(claim, doc, monkeypatch):
    import app.media as media
    calls = []
    def speech(path):
        calls.append(path)
        return "I was injured when I broke my arm."
    monkeypatch.setattr(media, "transcribe", speech)
    result = w.analyze(claim, [doc, {**doc, "id": "A", "mime": "audio/wav", "name": "statement.wav"}], {})
    assert len(calls) == 1
    assert result["score"] == 18 and result["iterations"] == 3
    assert "injured" in result["artifacts"][1]["text"]
    assert result["recommendation"] == "Manual Review"


@pytest.mark.parametrize("text,result", [("No one was hurt.", False), ("No injuries.", False),
                                        ("Were injured.", True), ("Door was damaged", None)])
def test_injury_patterns(text, result):
    assert w._injury(text) is result


def test_ambiguous_documents_or_shops_are_not_fraud(claim, doc, monkeypatch):
    monkeypatch.setattr(w, "inspect", lambda item, local_only: {
        "id": "img", "name": "dark.jpg", "kind": "image", "text": "Photograph too dim", "ready": False,
        "confidence": 0.0, "observations": [], "severity": "undetermined"})
    r = w.analyze(claim, [{**doc, "mime": "image/jpeg"}],
                  {"previous_claims": [{"customer_id": "C2", "id": "2", "repair_shop": "Blue Repair"}]})
    assert r["level"] == "Low"
    assert "Insufficient confidence" in " ".join(r["reviews"][-1]["issues"])


def test_final_audit_rejects_empty_source(claim):
    state = {"drafted": True, "agents": {name: {"evidence": [], "reasoning": "x", "recommendation": "y", "confidence": 1}
                                         for name in w.ORDER}}
    with pytest.raises(ValueError, match="Incomplete"):
        w.evaluate(state)


def test_default_and_property_benchmarks():
    assert w._benchmark("storm") == 6000
    assert w._benchmark("property water") == 8000


def test_extracted_facts_injury_discrepancy_and_graph_corroboration(claim, doc):
    c = {**claim, "description": "On 2026-07-02 I was injured. Repair estimate: $2,400."}
    prior = {**claim, "customer_id": "unrelated", "id": "prior"}
    ctx = {"previous_claims": [prior], "graph": {"edges": [
        {"source": c["id"], "target": "shop", "label": "REPAIRED_AT"},
        {"source": prior["id"], "target": "shop", "label": "REPAIRED_AT"}]}}
    result = w.analyze(c, [doc], ctx)
    assert result["intake_facts"] == {"reported_dates": ["2026-07-02"], "narrated_injury": True, "narrated_estimate": 2400}
    assert "Narrative injury conflicts with intake" in result["signals"]
    assert "Neo4j path" in " ".join(result["agents"][4]["evidence"])


def test_batched_agent_narration_runs_once_and_falls_back(claim, doc, monkeypatch):
    from app import providers
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    calls = []

    def fail_narration(self, agents, sources):
        calls.append([row["name"] for row in agents])
        raise providers.ProviderError("Provider unavailable")

    monkeypatch.setattr(providers.OllamaProvider, "narrate_agents", fail_narration)
    result = w.analyze(claim, [doc], {})
    assert calls == [w.ORDER]
    assert "narration unavailable" in result["agents"][-2]["method"]
    assert "deterministic explanations retained" in result["summary"]
    assert result["score"] == 0 and result["recommendation"] == "Approve"

    calls.clear()

    def narrate_once(self, agents, sources):
        calls.append([row["name"] for row in agents])
        return {
            "reasonings": {row["name"]: "LLM: " + row["reasoning"] for row in agents},
            "highlights": ["[S1] “Repair estimate requested.”"],
        }

    monkeypatch.setattr(providers.OllamaProvider, "narrate_agents", narrate_once)
    result = w.analyze(claim, [doc], {})
    assert calls == [w.ORDER]
    assert all(agent["reasoning"].startswith("LLM: ") for agent in result["agents"])
    assert all("batched narration" in agent["method"] for agent in result["agents"])
    assert "Handoff highlights: [S1]" in result["summary"]
    assert "one batched LLM narration applied" in result["reviews"][-1]["final_audit"]
    assert result["score"] == 0 and result["recommendation"] == "Approve"


def test_llm_loop_review_is_cited_bounded_and_cannot_change_score(claim, doc, monkeypatch):
    from app import providers
    monkeypatch.setenv("AI_PROVIDER", "ai_passport")
    calls = []

    def review_loop(self, facts, sources):
        calls.append(facts)
        if facts["iteration"] == 1:
            return [{
                "issue": "The estimate should be independently confirmed.",
                "source_ids": ["S1"],
                "follow_up": "Ask for an itemized estimate before closing the file.",
            }]
        return []

    def narrate_agents(self, agents, sources):
        return {
            "reasonings": {row["name"]: row["reasoning"] for row in agents},
            "highlights": [],
        }

    monkeypatch.setattr(providers.AIPassportProvider, "review_loop", review_loop)
    monkeypatch.setattr(providers.AIPassportProvider, "narrate_agents", narrate_agents)
    result = w.analyze(claim, [doc], {})

    assert [call["iteration"] for call in calls] == [1, 2, 3]
    assert "The estimate should be independently confirmed." in calls[1]["previous_llm_findings"][0]["issue"]
    assert result["iterations"] == 3
    assert result["score"] == 0
    assert result["recommendation"] == "Manual Review"
    assert result["reviews"][-1]["llm_review"]["status"] == "completed"
    assert len(result["reviews"][-1]["llm_review"]["findings"]) == 1
    assert "sources: S1" in " ".join(result["reviews"][-1]["issues"])
    assert "itemized estimate" in result["reviews"][-1]["action"]


def test_llm_loop_review_failure_preserves_deterministic_result(claim, doc, monkeypatch):
    from app import providers
    monkeypatch.setenv("AI_PROVIDER", "ai_passport")
    calls = []

    def fail_review(self, facts, sources):
        calls.append(facts["iteration"])
        raise providers.ProviderError("Gateway unavailable")

    monkeypatch.setattr(providers.AIPassportProvider, "review_loop", fail_review)
    monkeypatch.setattr(providers.AIPassportProvider, "narrate_agents", lambda self, agents, sources: {
        "reasonings": {row["name"]: row["reasoning"] for row in agents},
        "highlights": [],
    })
    result = w.analyze(claim, [doc], {})

    assert calls == [1, 2]
    assert [row["llm_review"]["status"] for row in result["reviews"]] == ["unavailable", "unavailable"]
    assert result["score"] == 0
    assert result["recommendation"] == "Approve"


@pytest.mark.parametrize("text", ["Repair estimate: $,", "Estimated cost $2,25", "Total estimate $23.0005"])
def test_malformed_estimate_is_not_evidence(text):
    assert w._estimate(text) is None


def test_injury_references_to_different_people_are_ambiguous():
    assert w._injury("I was not injured, but my passenger was injured.") is None
