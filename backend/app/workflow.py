"""Auditable LangGraph investigation with bounded deterministic and LLM review."""
import logging
import re
from collections.abc import Iterable
from functools import lru_cache
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from app.media import inspect
from app.providers import ProviderError, provider

log = logging.getLogger(__name__)

INTAKE = "Claim Intake Agent"
EVIDENCE = "Evidence Analysis Agent"
VOICE = "Voice Analysis Agent"
FRAUD = "Fraud Intelligence Agent"
NETWORK = "Knowledge Graph Agent"
RISK = "Risk Scoring Agent"
LOOP = "Loop Evaluation Agent"
CONTINUITY = "Claim Continuity Copilot"
DECISION = "Decision Recommendation Agent"
ORDER = [INTAKE, EVIDENCE, VOICE, FRAUD, NETWORK, RISK, LOOP, CONTINUITY, DECISION]
LIMIT = 3
MAX_LLM_FINDINGS = 3


class State(TypedDict, total=False):
    claim: dict
    evidence: list[dict]
    context: dict
    agents: dict
    artifacts: dict
    missing: list[str]
    intake_facts: dict
    issues: list[str]
    signals: list[dict]
    links: list[dict]
    comparisons: list[dict]
    score: int
    level: str
    iterations: int
    review: list[dict]
    summary: str
    recommendation: str
    drafted: bool


def _output(s, name, evidence: Iterable[str], reasoning: str, confidence: float, recommendation: str):
    entry = {"name": name, "evidence": list(dict.fromkeys(str(x) for x in evidence)), "reasoning": reasoning,
             "confidence": round(max(0, min(1, confidence)), 2), "recommendation": recommendation}
    return {**s.get("agents", {}), name: entry}


def _ref(s):
    return f"Claim {s['claim']['id']}"


def intake(s: State):
    c = s["claim"]
    missing = [key for key in ("claimant", "incident_type", "location", "description") if not str(c.get(key) or "").strip()]
    if not float(c.get("amount") or 0) > 0:
        missing.append("amount")
    reason = f"{c.get('claimant') or 'Unidentified claimant'} reported {c.get('incident_type') or 'an incident'} in {c.get('location') or 'an unspecified location'} for ${float(c.get('amount') or 0):,.2f}. {str(c.get('description') or '')[:360]}"
    narrative = str(c.get("description") or "")
    dates = re.findall(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b", narrative)
    facts = {"reported_dates": dates, "narrated_injury": _injury(narrative), "narrated_estimate": _estimate(narrative)}
    return {"missing": missing, "intake_facts": facts, "agents": _output(s, INTAKE, [_ref(s)], reason, 1 - len(missing) * .15,
            "Request " + ", ".join(missing) if missing else "Review the submitted evidence.")}


def _process(s: State, audio: bool):
    artifacts = dict(s.get("artifacts", {}))
    selected = []
    for item in s["evidence"]:
        if item["mime"].startswith("audio/") != audio:
            continue
        key = str(item["id"])
        if key not in artifacts:
            cached = s["context"].get("cached_video_artifacts", {}).get(key)
            if (
                item["mime"].startswith("video/")
                and cached
                and cached.get("ready")
                and cached.get("sha256") == item.get("sha256")
            ):
                artifacts[key] = cached
            else:
                options = {"local_only": s["context"].get("local_only", False)}
                if item["mime"].startswith("video/"):
                    options["claim"] = s["claim"]
                artifacts[key] = inspect(item, **options)
                if item.get("sha256"):
                    artifacts[key]["sha256"] = item["sha256"]
        selected.append(artifacts[key])
    return artifacts, selected


def evidence(s: State):
    artifacts, selected = _process(s, False)
    lines = [f"{a['name']} [{a['id']}]: {a['text'][:220] or '; '.join(a['observations'])}. Severity: {a['severity']}." for a in selected]
    usable = [a for a in selected if a["ready"]]
    confidence = sum(a["confidence"] for a in selected) / len(selected) if selected else 0.35
    return {"artifacts": artifacts, "agents": _output(s, EVIDENCE, lines or [_ref(s)],
            f"Inspected {len(selected)} image/document uploads; {len(usable)} produced usable content.",
            confidence, "Verify the referenced observations." if usable else "Request a clear photograph or supporting estimate.")}


def _injury(text):
    negative = r"\b(no (?:one (?:was )?(?:injured|hurt)|injur(?:y|ies)|medical treatment)|(?:not|nobody was) injured|unhurt)\b"
    remaining, negatives = re.subn(negative, " ", text, flags=re.I)
    positive = re.search(r"\b((?:was|were|am) (?:injured|hospitalized)|suffered (?:an injury|injuries)|broke my (?:arm|leg))\b", remaining, re.I)
    if negatives:
        return None if positive else False
    return True if positive else None


def voice(s: State):
    artifacts, selected = _process(s, True)
    mismatch = []
    excerpts = []
    for a in selected:
        excerpts.append(f"{a['name']} [{a['id']}]: {a['text'][:220] or '; '.join(a['observations'])}")
        injury = _injury(a["text"])
        if injury is not None and isinstance(s["claim"].get("injury"), bool) and injury != s["claim"]["injury"]:
            mismatch.append({"label": "Injury statement conflicts with intake", "points": 18, "evidence": excerpts[-1]})
    reason = f"Compared {len(selected)} recorded statement(s) to the intake injury declaration."
    if not selected:
        reason = "No voice statement was submitted. A recording is optional."
    return {"artifacts": artifacts, "comparisons": mismatch, "agents": _output(s, VOICE, excerpts or [_ref(s)],
            reason, 0.55 if mismatch or any(not a["ready"] for a in selected) else 0.90,
            "Confirm the discrepancy with the claimant." if mismatch else "Retain available statements with the file.")}


def _signal(label, points, refs):
    return {"label": label, "points": points, "evidence": refs}


def _benchmark(incident):
    text = str(incident).lower()
    for terms, value in [(("water", "flood"), 8000), (("collision", "auto", "impact"), 7000),
                         (("glass", "windshield"), 1200), (("fire",), 18000), (("theft", "hail"), 5000)]:
        if any(term in text for term in terms):
            return value
    return 6000


def _estimate(text):
    found = re.search(r"\b(?:total estimate|repair estimate|estimated cost|repair total)\s*(?:is|of|:|=)?\s*\$\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)(?![\d,]|\.\d)", text, re.I)
    return float(found.group(1).replace(",", "")) if found else None


def fraud(s: State):
    c, ctx = s["claim"], s["context"]
    amount = float(c.get("amount") or 0)
    signals = []
    dupes = ctx.get("duplicate_evidence", [])
    if dupes:
        signals.append(_signal("Evidence reused across claims", 85, "Matching SHA-256: " + ", ".join(map(str, dupes))))
    previous = [p for p in ctx.get("previous_claims", []) if str(p.get("id")) != str(c["id"])]
    repeats = [str(p["id"]) for p in previous if c.get("customer_id") and p.get("customer_id") == c["customer_id"]]
    if len(set(repeats)) >= 3:
        signals.append(_signal("Repeat claimant", 12, "Related claims " + ", ".join(repeats[:8])))
    benchmark = _benchmark(c.get("incident_type", ""))
    if amount > 2.5 * benchmark:
        signals.append(_signal("Amount above incident benchmark", 36, f"Claimed ${amount:,.0f}; synthetic {c.get('incident_type')} comparison ${benchmark:,}."))
    # Document reconciliation is intentionally separate from the first triage pass.
    if s.get("iterations", 0) >= 1:
        for a in s["artifacts"].values():
            estimate = _estimate(a["text"]) if a["kind"] == "document" else None
            if estimate and amount > 1.5 * estimate:
                signals.append(_signal("Amount exceeds submitted estimate", 36, f"{a['name']} [{a['id']}] estimate ${estimate:,.2f}; claimed ${amount:,.2f}."))
                break
    stated = s["intake_facts"]["narrated_injury"]
    if s["comparisons"]:
        signals.append(s["comparisons"][0])
    elif stated is not None and isinstance(c.get("injury"), bool) and stated != c["injury"]:
        signals.append(_signal("Narrative injury conflicts with intake", 18, f"{_ref(s)} declaration and written description: {str(c.get('description', ''))[:180]}"))
    return {"signals": signals, "agents": _output(s, FRAUD, [v["evidence"] for v in signals] or [_ref(s)],
            f"Checked digest reuse, claim amount, claimant frequency, and recorded-statement consistency; {len(signals)} indicators.",
            0.86, "Verify each indicator against the source record." if signals else "Continue normal review.")}


def _normal(value):
    return " ".join(str(value or "").casefold().split())


def _matches(field, left, right):
    a, b = _normal(left.get(field)), _normal(right.get(field))
    if field == "phone":
        a, b = re.sub(r"\D", "", a), re.sub(r"\D", "", b)
    return bool(a and a == b)


def network(s: State):
    claim = s["claim"]
    links = []
    for prior in s["context"].get("previous_claims", []):
        if str(prior.get("id")) == str(claim["id"]) or prior.get("customer_id") == claim.get("customer_id"):
            continue
        fields = [k for k in ("phone", "address", "vehicle", "repair_shop") if _matches(k, claim, prior)]
        if fields:
            links.append({"claim": str(prior["id"]), "customer": prior.get("customer_id"), "fields": fields})
    contacts = [v for v in links if {"phone", "address"}.intersection(v["fields"])]
    cluster = [v for v in contacts if {"vehicle", "repair_shop"}.intersection(v["fields"])]
    signals = list(s["signals"])
    if len({v["customer"] for v in cluster if v["customer"]}) >= 2:
        signals.append(_signal("Potential coordinated claim ring", 62,
                               "; ".join(f"{v['claim']}: {', '.join(v['fields'])}" for v in cluster[:8])))
    elif contacts:
        signals.append(_signal("Contact detail shared across customers", 12,
                               "; ".join(f"{v['claim']}: {', '.join(v['fields'])}" for v in contacts[:8])))
    refs = [f"{v['claim']} via {', '.join(v['fields'])}" for v in links[:8]]
    graph = s["context"].get("graph") or {}
    edges = graph.get("edges", [])
    entities = {e.get("target"): e.get("label", "linked entity") for e in edges if e.get("source") == claim["id"]}
    peer_ids = {v["claim"] for v in links}
    paths = [f"{claim['id']} → {entities[e['target']]} → {e['source']}" for e in edges
             if e.get("source") in peer_ids and e.get("target") in entities]
    refs.extend("Neo4j path: " + path for path in paths[:8])
    return {"links": links, "signals": signals,
            "agents": _output(s, NETWORK, refs or [_ref(s)], f"Compared shared contacts, vehicles and repair shops across {len(links)} linked claims.",
            .92, "Inspect the relationship network and rule out household or supplier overlap." if links else "Retain the entities for future link analysis.")}


def risk(s: State):
    signals = s["signals"]
    # Benchmark and documented estimate are overlapping screens of the same amount.
    amount_scores = [v["points"] for v in signals if v["label"].startswith("Amount ")]
    score = min(100, sum(v["points"] for v in signals if not v["label"].startswith("Amount ")) + max(amount_scores, default=0))
    level = "Critical" if score >= 85 else "High" if score >= 60 else "Medium" if score >= 30 else "Low"
    evidence = [f"{v['label']} (+{v['points']}): {v['evidence']}" for v in signals]
    reason = f"Review priority {score}/100 ({level}); additive signals capped at 100, overlapping amount checks counted once."
    return {"score": score, "level": level, "agents": _output(s, RISK, evidence or [_ref(s)], reason, 0.98, "Use the score to prioritize human review.")}


def _narration_sources(s: State):
    claim = s["claim"]
    values = [str(claim.get("description") or "")]
    values.extend(str(value) for value in (s["context"].get("notes") or [])[-3:])
    values.extend(
        str(match["text"])
        for match in (s["context"].get("semantic_matches") or [])[:3]
        if isinstance(match, dict) and match.get("text")
    )
    for artifact in list(s["artifacts"].values())[:8]:
        text = str(artifact.get("text") or "")
        observations = "; ".join(str(value) for value in artifact.get("observations", []))
        values.append(f"{artifact.get('name', 'Evidence')}: {text or observations}")
    return {f"S{i + 1}": value[:500] for i, value in enumerate(values[:12]) if value.strip()}


def evaluate(s: State):
    if s.get("drafted"):
        for name in ORDER:
            row = s["agents"][name]
            if not all(row.get(k) for k in ("evidence", "reasoning", "recommendation")) or not 0 <= row["confidence"] <= 1:
                raise ValueError(f"Incomplete explanation from {name}")
        agents = {name: dict(s["agents"][name]) for name in ORDER}
        summary = s["summary"]
        model = provider("local" if s["context"].get("local_only") else None)
        try:
            narration = model.narrate_agents(
                [agents[name] for name in ORDER], _narration_sources(s)
            )
        except ProviderError as exc:
            log.warning("Batched agent narration unavailable (%s); retaining deterministic report", type(exc).__name__)
            for row in agents.values():
                row["method"] = "Deterministic analysis (LLM narration unavailable)"
            summary += " Batched LLM agent narration unavailable; deterministic explanations retained."
            audit = "Nine deterministic agent explanations verified; batched LLM narration unavailable."
        else:
            if narration is None:
                for row in agents.values():
                    row["method"] = "Deterministic analysis"
                audit = "Nine deterministic agent explanations verified."
            else:
                for name, reasoning in narration["reasonings"].items():
                    agents[name]["reasoning"] = reasoning
                    agents[name]["method"] = f"{model.name} batched narration"
                if narration["highlights"]:
                    agents[CONTINUITY]["evidence"] = list(dict.fromkeys(
                        [*agents[CONTINUITY]["evidence"], *narration["highlights"]]
                    ))
                    summary += " Handoff highlights: " + " ".join(narration["highlights"])
                audit = "Nine agent explanations verified; one batched LLM narration applied."
        return {
            "agents": agents,
            "summary": summary,
            "review": [*s["review"][:-1], {**s["review"][-1], "final_audit": audit}],
        }
    iteration = s.get("iterations", 0) + 1
    issues = [f"Missing intake field: {name}" for name in s["missing"]]
    usable = [a for a in s["artifacts"].values() if a["ready"] and a["kind"] != "audio"]
    if not usable:
        issues.append("No usable image or supporting document.")
    for a in s["artifacts"].values():
        if not a["ready"] or a["confidence"] < .45:
            issues.append(f"Insufficient confidence in {a['name']} [{a['id']}].")
        if iteration == 1 and a["kind"] == "document" and a["ready"]:
            issues.append(f"Reconcile estimate in {a['name']} [{a['id']}].")
    if s["comparisons"]:
        issues.append("Unresolved discrepancy between recording and intake.")
    elif any(v["label"] == "Narrative injury conflicts with intake" for v in s["signals"]):
        issues.append("Reconcile the written injury narrative and structured declaration.")

    previous_findings = [
        finding
        for prior in s.get("review", [])
        for finding in prior.get("llm_review", {}).get("findings", [])
    ]
    llm_findings = []
    finding_keys = set()
    for finding in previous_findings:
        key = (" ".join(finding["issue"].casefold().split()), tuple(sorted(finding["source_ids"])))
        if key not in finding_keys and len(llm_findings) < MAX_LLM_FINDINGS:
            llm_findings.append(finding)
            finding_keys.add(key)
    llm_status = "not_configured"
    try:
        model = provider("local" if s["context"].get("local_only") else None)
        review = model.review_loop(
            {
                "iteration": iteration,
                "maximum_iterations": LIMIT,
                "claim": {
                    key: s["claim"].get(key)
                    for key in ("id", "incident_type", "location", "amount", "description", "injury")
                },
                "deterministic_open_items": issues,
                "deterministic_signals": s["signals"],
                "statement_comparisons": s["comparisons"],
                "previous_llm_findings": llm_findings,
            },
            _narration_sources(s),
        )
        if review is not None:
            llm_status = "completed"
            for finding in review:
                key = (" ".join(finding["issue"].casefold().split()), tuple(sorted(finding["source_ids"])))
                if key not in finding_keys and len(llm_findings) < MAX_LLM_FINDINGS:
                    llm_findings.append(finding)
                    finding_keys.add(key)
            known = {" ".join(issue.casefold().split()) for issue in issues}
            for finding in llm_findings:
                issue = " ".join(finding["issue"].casefold().split())
                if issue not in known:
                    references = ", ".join(finding["source_ids"])
                    issues.append(f"LLM review: {finding['issue']} [sources: {references}]")
                    known.add(issue)
    except ProviderError as exc:
        llm_status = "unavailable"
        log.warning("LLM loop review unavailable (%s); continuing deterministic review", type(exc).__name__)

    if iteration == 3 and issues:
        # The final pass consults independent investigator notes and retrieved file passages.
        # Preserve the upload requirement even when another source supports the narrative.
        ctx = s["context"]
        sources = [str(v) for v in ctx.get("notes", [])]
        sources.extend(str(v.get("text", "")) for v in ctx.get("semantic_matches", []) if isinstance(v, dict))
        reconciled = [text[:170] for text in sources if _estimate(text) or _injury(text) is not None]
        action = "Hand unresolved items to an adjuster after the third pass."
        if reconciled:
            action += " Cross-check: " + " | ".join(reconciled[:2])
    elif issues:
        action = "Run a second-source comparison." if iteration == 1 else "Recheck remaining gaps and prepare human handoff."
    else:
        action = "Release the evidence-backed handoff."
    if llm_findings:
        action += " LLM follow-up: " + " | ".join(finding["follow_up"] for finding in llm_findings)
    review = {
        "iteration": iteration,
        "issues": issues,
        "action": action,
        "llm_review": {"status": llm_status, "findings": llm_findings},
    }
    return {"iterations": iteration, "issues": issues, "review": [*s.get("review", []), review],
            "agents": _output(s, LOOP, issues or [_ref(s)], f"Pass {iteration} checked intake, evidence quality and contradictions.",
                              .58 if issues else .94, action)}


def continuity(s: State):
    c, ctx = s["claim"], s["context"]
    refs = [_ref(s)]
    history, notes = ctx.get("history") or [], ctx.get("notes") or []
    facts = [f"{c.get('claimant') or 'Claimant'} reported {c.get('incident_type') or 'a loss'} at {c.get('location') or 'an unspecified location'} for ${float(c.get('amount') or 0):,.2f}.",
             f"Status: {c.get('status') or 'Open'}. {len(s['artifacts'])} evidence item(s); {s['level'].lower()} triage risk ({s['score']}/100)."]
    for caption, values in (("Latest file events", history), ("Investigation notes", notes)):
        if values:
            entries = [str(v)[:320] for v in values[-3:]]
            facts.append(caption + ": " + " | ".join(entries) + ".")
            refs.extend(entries)
    for match in (ctx.get("semantic_matches") or [])[:3]:
        if isinstance(match, dict) and match.get("text"):
            refs.append(f"Retrieved {match.get('id', 'file')}: {str(match['text'])[:240]}")
    if s["signals"]:
        facts.append("Review indicators: " + ", ".join(v["label"] for v in s["signals"]) + ".")
    if s["issues"]:
        facts.append("Open items: " + " ".join(s["issues"]))
    summary = " ".join(facts)
    agents = _output(s, CONTINUITY, refs, summary, .82, "Carry the open items and cited evidence into the next handoff.")
    agents[CONTINUITY]["method"] = "Deterministic source-linked summary"
    return {"summary": summary, "agents": agents}


def decision(s: State):
    if s["level"] in {"High", "Critical"}:
        choice = "SIU Investigation"
    elif s["claim"].get("injury"):
        choice = "Escalate"
    elif s["level"] == "Medium" or s["issues"]:
        choice = "Manual Review"
    else:
        choice = "Approve"
    reason = f"{choice} recommended for human disposition: {s['level'].lower()} priority ({s['score']}/100), {len(s['issues'])} outstanding quality item(s), injury flag {bool(s['claim'].get('injury'))}."
    return {"drafted": True, "recommendation": choice,
            "agents": _output(s, DECISION, [v["evidence"] for v in s["signals"]] + s["issues"] or [_ref(s)],
                              reason, .62 if s["issues"] else .87, choice)}


def _route(s):
    if s.get("drafted"):
        return END
    if s["issues"] and s["iterations"] < LIMIT:
        return "evidence"
    return "continuity"


@lru_cache(maxsize=1)
def graph():
    builder = StateGraph(State)
    steps = [intake, evidence, voice, fraud, network, risk, evaluate, continuity, decision]
    for step in steps:
        def tracked(state, config, *, operation=step):
            callback = config.get("configurable", {}).get("on_progress")
            if callback:
                callback(operation.__name__, "started")
            result = operation(state)
            if callback:
                callback(operation.__name__, "completed")
            return result

        builder.add_node(step.__name__, tracked)
    builder.add_edge(START, "intake")
    for first, second in zip(steps[:6], steps[1:7]):
        builder.add_edge(first.__name__, second.__name__)
    builder.add_conditional_edges("evaluate", _route, ["evidence", "continuity", END])
    builder.add_edge("continuity", "decision")
    builder.add_edge("decision", "evaluate")
    return builder.compile()


def analyze(
    claim: dict,
    evidence: list[dict],
    context: dict,
    progress_callback: Callable[[str, str], None] | None = None,
) -> dict:
    # A host-level tracing key must never forward unredacted claim or voice data.
    with tracing_context(enabled=False):
        state = graph().invoke(
            {"claim": claim, "evidence": evidence, "context": context},
            {
                "recursion_limit": 32,
                "configurable": {"on_progress": progress_callback},
            },
        )
    return {
        "score": state["score"], "level": state["level"], "recommendation": state["recommendation"],
        "iterations": state["iterations"], "agents": [state["agents"][name] for name in ORDER],
        "summary": state["summary"], "intake_facts": state["intake_facts"], "signals": [v["label"] for v in state["signals"]],
        "indicators": state["signals"], "artifacts": list(state["artifacts"].values()), "reviews": state["review"],
    }
