"""Explainable lead categorization and shared ranking policy."""

import math
import re

CATEGORIES = ("Industrial", "Commercial", "Residential", "Small business")
BASES = dict(zip(CATEGORIES, (38, 35, 15, 14)))
DEFAULTS = {
    "ranking_mode": "strict",
    "stage_transition_mode": "flexible",
    "scoring_weights": dict.fromkeys(("category", "capacity", "value", "consumption", "requirements"), 1.0),
    "priority_thresholds": {"high": 60, "medium": 35},
    "classification_rules": {
        "Industrial": {
            "keywords": [
                "factory",
                "factories",
                "industrial",
                "industry",
                "manufacturing",
                "manufacturer",
                "textile",
                "mill",
                "mills",
                "plant",
                "cement",
                "foundry",
            ],
            "min_kw": 250,
            "min_kwh": 60000,
            "min_value": 20000000,
        },
        "Commercial": {
            "keywords": [
                "commercial",
                "hospital",
                "hotel",
                "mall",
                "school",
                "campus",
                "office",
                "plaza",
                "warehouse",
                "supermarket",
                "university",
            ],
            "min_kw": 50,
            "min_kwh": 10000,
            "min_value": 5000000,
        },
        "Residential": {
            "keywords": [
                "residential",
                "residence",
                "house",
                "home",
                "villa",
                "family",
                "apartment",
                "domestic",
            ],
            "min_kw": 0,
            "min_kwh": 0,
            "min_value": 0,
        },
        "Small business": {
            "keywords": [
                "small business",
                "sme",
                "shop",
                "store",
                "cafe",
                "café",
                "salon",
                "bakery",
                "boutique",
                "clinic",
                "workshop",
            ],
            "min_kw": 0,
            "min_kwh": 0,
            "min_value": 0,
        },
    },
}
BANDS = (
    ("capacity_kw", "capacity", [(250, 34), (100, 30), (50, 25), (20, 18), (10, 12), (1, 6)]),
    ("estimated_value", "value", [(20000000, 18), (10000000, 15), (5000000, 11), (1000000, 7), (1, 3)]),
    ("monthly_kwh", "consumption", [(15000, 9), (5000, 7), (1500, 5), (1, 2)]),
)
LIMITS = (
    ("min_kw", "capacity_kw", "capacity"),
    ("min_kwh", "monthly_kwh", "consumption"),
    ("min_value", "estimated_value", "estimated value"),
)


def number(value, high):
    return type(value) in (int, float) and 0 <= value <= high and math.isfinite(value)


def validate_settings(policy):
    if policy.get("ranking_mode") not in ("strict", "opportunity", "manual"):
        raise ValueError("Choose strict, opportunity or manual ranking.")
    if policy.get("stage_transition_mode") not in ("flexible", "sequential"):
        raise ValueError("Choose flexible or sequential stage transitions.")
    weights = policy.get("scoring_weights")
    if (
        not isinstance(weights, dict)
        or set(weights) != set(DEFAULTS["scoring_weights"])
        or not all(number(v, 10) for v in weights.values())
        or not any(weights.values())
    ):
        raise ValueError(
            "Set all five score multipliers between 0 and 10 with at least one positive weight."
        )
    limits = policy.get("priority_thresholds")
    if (
        not isinstance(limits, dict)
        or set(limits) != {"medium", "high"}
        or not all(type(v) is int and 0 <= v <= 100 for v in limits.values())
        or limits["medium"] >= limits["high"]
    ):
        raise ValueError("The Medium threshold must be below High, both integers from 0 to 100.")
    rules = policy.get("classification_rules")
    if not isinstance(rules, dict) or set(rules) != set(CATEGORIES):
        raise ValueError("Configure an explicit rule for every category.")
    for name, rule in rules.items():
        if not isinstance(rule, dict) or set(rule) != {"keywords", "min_kw", "min_kwh", "min_value"}:
            raise ValueError(f"Provide keywords and three numeric thresholds for {name}.")
        words = rule["keywords"]
        if (
            not isinstance(words, list)
            or len(words) > 50
            or not all(isinstance(w, str) and 1 <= len(w.strip()) <= 60 for w in words)
        ):
            raise ValueError(f"Use up to 50 nonempty keywords of at most 60 characters for {name}.")
        if not all(number(rule[key], 1e15) for key, _, _ in LIMITS):
            raise ValueError(f"Use nonnegative numeric thresholds for {name}.")


def classify(data, policy):
    signals = {cat: [] for cat in CATEGORIES}
    evidence = dict.fromkeys(CATEGORIES, 0)
    rules = policy["classification_rules"]
    for cat, rule in rules.items():
        for field, weight in (("business_type", 8), ("company", 5), ("requirements", 4)):
            text = str(data.get(field) or "").casefold()
            found = next(
                (
                    word
                    for word in rule["keywords"]
                    if re.search(r"(?<!\w)" + re.escape(word.strip().casefold()) + r"(?!\w)", text)
                ),
                None,
            )
            if found:
                evidence[cat] += weight
                signals[cat].append(f"{field.replace('_', ' ')} matches '{found}'")
    # For overlapping ranges the most specific qualifying threshold wins per measure.
    for key, field, label in LIMITS:
        qualifying = [(rule[key], cat) for cat, rule in rules.items() if 0 < rule[key] <= data[field]]
        if qualifying:
            highest = max(v for v, _ in qualifying)
            for threshold, cat in qualifying:
                if threshold == highest:
                    evidence[cat] += 1
                    signals[cat].append(f"{label} meets the {threshold:g} threshold")
    ordered = sorted(CATEGORIES, key=lambda cat: evidence[cat], reverse=True)
    best, runner_up = ordered[:2]
    if not evidence[best]:
        fallback = "Small business" if data.get("company") else "Residential"
        return (
            fallback,
            "Low",
            "No configured keyword or size threshold matched. Review the provisional category.",
        )
    gap = evidence[best] - evidence[runner_up]
    confidence = "Low" if gap <= 1 else "High" if evidence[best] >= 4 and gap >= 3 else "Medium"
    reason = f"{best}: " + ", ".join(signals[best]) + "."
    if confidence == "Low" and evidence[runner_up]:
        reason += f" Competing evidence for {runner_up}: " + ", ".join(signals[runner_up]) + "."
    return best, confidence, reason


def assess(data, policy):
    """Calculate derived fields in place, preserving a manually pinned category."""
    if data["category_source"] == "manual":
        data["classification_confidence"] = "Manual"
        data["classification_reason"] = "Category supplied explicitly."
    else:
        data["category"], data["classification_confidence"], data["classification_reason"] = classify(
            data, policy
        )
    weights = policy["scoring_weights"]
    category = data["category"]
    base = BASES[category] * weights["category"]
    score, reasons = base, [f"{category} +{base:g}"]
    for key, label, levels in BANDS:
        points = next((p for low, p in levels if data[key] >= low), 0) * weights[label]
        if points:
            score += points
            reasons.append(f"{label} +{points:g}")
    if re.search(r"\b(urgent|expansion|tender|multi-site|approved budget)\b", data["requirements"], re.I):
        bonus = 5 * weights["requirements"]
        score += bonus
        reasons.append(f"project requirements +{bonus:g}")
    score = min(round(score), 100)
    limits = policy["priority_thresholds"]
    data["score"] = score
    data["priority"] = data["priority_override"] or (
        "High" if score >= limits["high"] else "Medium" if score >= limits["medium"] else "Low"
    )
    data["score_reason"] = ", ".join(reasons)


def rank_order(alias, policy):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias):
        raise ValueError("Invalid lead-table alias.")
    p = alias + "."
    tier = f"COALESCE({p}rank_tier_override,CASE {p}category WHEN 'Residential' THEN 2 WHEN 'Small business' THEN 3 ELSE 1 END)"
    sort = [
        p + "score DESC",
        p + "estimated_value DESC",
        p + "capacity_kw DESC",
        p + "monthly_kwh DESC",
        p + "id ASC",
    ]
    if policy["ranking_mode"] != "opportunity":
        sort.insert(0, tier)
    if policy["ranking_mode"] == "manual":
        sort.insert(0, f"CASE {p}priority_override WHEN 'High' THEN 0 WHEN 'Low' THEN 2 ELSE 1 END")
    return ", ".join(sort)


def recalculate(conn, policy):
    """Refresh stored explanations and scores in the caller's policy-write transaction."""
    from core import current_user, now

    user = current_user()
    fields = (
        "category",
        "classification_confidence",
        "classification_reason",
        "priority",
        "score",
        "score_reason",
    )
    for row in conn.execute("SELECT * FROM leads"):
        lead = dict(row)
        assess(lead, policy)
        if any(row[k] != lead[k] for k in fields):
            conn.execute(
                "UPDATE leads SET " + ", ".join(f"{k}=?" for k in fields) + " WHERE id=?",
                [lead[k] for k in fields] + [row["id"]],
            )
            if (
                row["category"] != lead["category"]
                or row["classification_confidence"] != lead["classification_confidence"]
            ):
                conn.execute(
                    "INSERT INTO audit_log(user_id,action,detail,lead_id,created_at) VALUES(?,?,?,?,?)",
                    (
                        user["id"] if user else None,
                        "lead.reclassified",
                        f"{row['category']} → {lead['category']}. {lead['classification_reason']}",
                        row["id"],
                        now(),
                    ),
                )
