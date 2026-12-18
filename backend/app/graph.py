"""SQLite-backed relationship graph and shared-contact ring detection."""
import hashlib
import math
from collections import defaultdict

from .db import normalized_text, phone_digits
from .models import Claim, User


def _indicator(kind, value):
    if kind == "phone":
        normalized = phone_digits(value)
    else:
        normalized = normalized_text(value)
    return normalized, str(value or "").strip()


def _shared_groups(claims):
    groups = defaultdict(dict)
    for claim in claims:
        customer_id = claim.customer_id
        for kind, value in (("phone", claim.phone), ("address", claim.address)):
            normalized, label = _indicator(kind, value)
            if normalized:
                groups[(kind, normalized)].setdefault(customer_id, label)
    return {key: members for key, members in groups.items() if len(members) > 1}


def _score(claim):
    analysis = claim.analysis if isinstance(claim.analysis, dict) else {}
    value = analysis.get("score")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            score = float(value)
        except (OverflowError, ValueError):
            return None
        if math.isfinite(score) and 0 <= score <= 100:
            return score
    return None


def _severity(score):
    if score is None:
        return "Unscored"
    if score >= 85:
        return "Critical"
    if score >= 60:
        return "High"
    if score >= 30:
        return "Medium"
    return "Low"


def detect_fraud_rings(claims, users, scope):
    """Find connected customer groups sharing a normalized phone number or address."""
    groups = _shared_groups(claims)
    parent = {}

    def find(customer_id):
        parent.setdefault(customer_id, customer_id)
        if parent[customer_id] != customer_id:
            parent[customer_id] = find(parent[customer_id])
        return parent[customer_id]

    def union(first, second):
        left, right = find(first), find(second)
        if left != right:
            parent[max(left, right)] = min(left, right)

    for members in groups.values():
        customer_ids = sorted(members)
        for customer_id in customer_ids[1:]:
            union(customer_ids[0], customer_id)

    components = defaultdict(set)
    for customer_id in parent:
        components[find(customer_id)].add(customer_id)

    claims_by_customer = defaultdict(list)
    for claim in claims:
        claims_by_customer[claim.customer_id].append(claim)

    rings = []
    for customer_ids in components.values():
        ring_claims = [claim for customer_id in customer_ids for claim in claims_by_customer[customer_id]]
        scores = [value for claim in ring_claims if (value := _score(claim)) is not None]
        average_score = round(sum(scores) / len(scores), 1) if scores else None
        indicators = [
            {"type": kind, "value": members[sorted(members)[0]]}
            for (kind, _), members in groups.items()
            if set(members).issubset(customer_ids)
        ]
        shops_by_normalized = defaultdict(lambda: {"customers": set(), "labels": set()})
        for claim in ring_claims:
            normalized, label = _indicator("shop", claim.repair_shop)
            if normalized:
                shops_by_normalized[normalized]["customers"].add(claim.customer_id)
                shops_by_normalized[normalized]["labels"].add(label)
        shared_shops = sorted(
            {
                sorted(shop["labels"], key=str.casefold)[0]
                for shop in shops_by_normalized.values()
                if len(shop["customers"]) > 1
            },
            key=str.casefold,
        )
        customer_rows = []
        for customer_id in sorted(customer_ids):
            user = users.get(customer_id)
            customer_claims = claims_by_customer[customer_id]
            customer_rows.append({
                "id": customer_id,
                "name": user.name if user else customer_claims[0].claimant,
            })
        digest = hashlib.sha256(
            (scope + "|" + "|".join(sorted(customer_ids))).encode()
        ).hexdigest()[:12]
        rings.append({
            "id": "ring-" + digest,
            "member_count": len(customer_ids),
            "claim_count": len(ring_claims),
            "total_exposure": round(sum(claim.amount for claim in ring_claims), 2),
            "avg_fraud_score": average_score,
            "severity": _severity(average_score),
            "customers": customer_rows,
            "claims": sorted(claim.id for claim in ring_claims),
            "shared_indicators": sorted(
                indicators, key=lambda item: (item["type"], item["value"].casefold())
            ),
            "related_repair_shops": shared_shops,
        })
    rings.sort(key=lambda ring: (
        -(ring["avg_fraud_score"] if ring["avg_fraud_score"] is not None else -1),
        ring["id"],
    ))
    return rings


def _entity_id(scope, kind, value):
    digest = hashlib.sha256(
        f"{scope}|{kind}|{value}".encode()
    ).hexdigest()[:24]
    return "entity:" + digest


def _add_edge(edges, source, target, label):
    edges[(source, target, label)] = {"source": source, "target": target, "label": label}


def build_graph(claims, users, scope, *, fraud_only=False, limit=None, ring_id=None):
    claims = list(claims)
    users = users if isinstance(users, dict) else {user.id: user for user in users}
    rings = detect_fraud_rings(claims, users, scope)
    if ring_id is not None:
        selected_rings = [ring for ring in rings if ring["id"] == ring_id]
        if not selected_rings:
            return None
        allowed_claims = set(selected_rings[0]["claims"])
    elif fraud_only:
        allowed_claims = {claim_id for ring in rings for claim_id in ring["claims"]}
        selected_rings = rings
    else:
        allowed_claims = None
        selected_rings = rings

    filtered = [claim for claim in claims if allowed_claims is None or claim.id in allowed_claims]
    filtered.sort(key=lambda claim: (claim.created_at, claim.id), reverse=True)
    truncated = limit is not None and len(filtered) > limit
    visible = filtered[:limit] if limit is not None else filtered
    visible_customer_ids = {claim.customer_id for claim in visible}
    rings_by_customer = defaultdict(list)
    for ring in rings:
        for customer in ring["customers"]:
            rings_by_customer[customer["id"]].append(ring["id"])
    claims_by_customer = defaultdict(list)
    for claim in claims:
        claims_by_customer[claim.customer_id].append(claim)

    nodes = {}
    edges = {}
    customer_node_ids = {}
    shared_groups = _shared_groups(claims)

    def add_entity(kind, value, label, relation, claim, metadata=None):
        normalized, display = _indicator(kind.casefold(), value)
        if not normalized:
            return
        entity_id = _entity_id(scope, kind, normalized)
        nodes.setdefault(entity_id, {
            "id": entity_id,
            "label": label or display,
            "type": kind,
            "metadata": metadata or {},
        })
        _add_edge(edges, claim.id, entity_id, relation)

    for claim in visible:
        analysis = claim.analysis if isinstance(claim.analysis, dict) else {}
        score = _score(claim)
        ring_ids = rings_by_customer.get(claim.customer_id, [])
        nodes[claim.id] = {
            "id": claim.id,
            "label": claim.id,
            "type": "Claim",
            "metadata": {
                "claimant": claim.claimant,
                "amount": claim.amount,
                "score": score,
                "level": analysis.get("level"),
                "status": claim.status,
                "incident_type": claim.incident_type,
                "ring_ids": ring_ids,
                "flagged": bool(ring_ids),
            },
        }
        customer = users.get(claim.customer_id)
        customer_id = "customer:" + hashlib.sha256(
            f"{scope}|{claim.customer_id}".encode()
        ).hexdigest()[:24]
        customer_node_ids[claim.customer_id] = customer_id
        nodes.setdefault(customer_id, {
            "id": customer_id,
            "label": customer.name if customer else claim.claimant,
            "type": "Customer",
            "metadata": {
                "claim_count": len(claims_by_customer[claim.customer_id]),
                "ring_ids": ring_ids,
                "flagged": bool(ring_ids),
            },
        })
        _add_edge(edges, customer_id, claim.id, "FILED_CLAIM")
        add_entity("Vehicle", claim.vehicle, claim.vehicle, "INVOLVES", claim)
        add_entity("RepairShop", claim.repair_shop, claim.repair_shop, "REPAIRED_AT", claim)
        add_entity("Phone", claim.phone, claim.phone, "CONTACT_PHONE", claim)
        add_entity("Address", claim.address, claim.address, "CONTACT_ADDRESS", claim)
        if claim.assigned_to:
            investigator = users.get(claim.assigned_to)
            add_entity(
                "Investigator",
                claim.assigned_to,
                investigator.name if investigator else claim.assigned_to,
                "ASSIGNED_TO",
                claim,
            )

    for (kind, _), members in shared_groups.items():
        visible_members = sorted(set(members).intersection(visible_customer_ids))
        if len(visible_members) < 2:
            continue
        relation = "SHARED_PHONE" if kind == "phone" else "SHARED_ADDRESS"
        anchor = customer_node_ids.get(visible_members[0])
        if not anchor:
            continue
        for customer_id in visible_members[1:]:
            target = customer_node_ids.get(customer_id)
            if target:
                _add_edge(edges, anchor, target, relation)

    stats = {
        "claim_count": len(claims),
        "displayed_claim_count": len(visible),
        "customer_count": len({claim.customer_id for claim in claims}),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "ring_count": len(rings),
    }
    return {
        "engine": "sqlite",
        "stats": stats,
        "truncated": truncated,
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "fraud_rings": selected_rings,
    }


def graph_for_claim(claims, users, scope, claim_id):
    graph = build_graph(claims, users, scope)
    if graph is None or claim_id not in {node["id"] for node in graph["nodes"]}:
        return None
    node_map = {node["id"]: node for node in graph["nodes"]}
    direct_edges = [
        edge for edge in graph["edges"]
        if edge["source"] == claim_id or edge["target"] == claim_id
    ]
    included_nodes = {claim_id}
    included_edges = {}
    entity_ids = set()
    for edge in direct_edges:
        entity_id = edge["target"] if edge["source"] == claim_id else edge["source"]
        if entity_id in node_map:
            entity_ids.add(entity_id)
            included_nodes.add(entity_id)
            included_edges[(edge["source"], edge["target"], edge["label"])] = edge
    for entity_id in sorted(entity_ids):
        peers = [
            edge for edge in graph["edges"]
            if (edge["source"] == entity_id and node_map.get(edge["target"], {}).get("type") == "Claim")
            or (edge["target"] == entity_id and node_map.get(edge["source"], {}).get("type") == "Claim")
        ]
        peers.sort(key=lambda edge: edge["source"] + edge["target"])
        added = 0
        for edge in peers:
            peer_id = edge["target"] if edge["source"] == entity_id else edge["source"]
            if peer_id == claim_id:
                continue
            if added >= 8:
                break
            included_nodes.add(peer_id)
            included_edges[(edge["source"], edge["target"], edge["label"])] = edge
            added += 1
    customer_ids = {
        node_id for node_id in included_nodes
        if node_map[node_id]["type"] == "Customer"
    }
    for edge in graph["edges"]:
        if edge["source"] in customer_ids and edge["target"] in customer_ids:
            included_edges[(edge["source"], edge["target"], edge["label"])] = edge
    result = dict(graph)
    result["nodes"] = [node_map[claim_id]] + [
        node_map[node_id] for node_id in sorted(included_nodes - {claim_id})
    ]
    result["edges"] = list(included_edges.values())
    result["stats"] = {
        **graph["stats"],
        "displayed_claim_count": sum(
            1 for node in result["nodes"] if node["type"] == "Claim"
        ),
        "node_count": len(result["nodes"]),
        "edge_count": len(result["edges"]),
    }
    result["truncated"] = True
    return result
