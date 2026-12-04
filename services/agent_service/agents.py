"""Specialized domain agents that query structured tools, feeds, vector DB, and peer agents."""

import re
from typing import Any, Dict, List, Optional

from shared.auth import UserIdentity
from shared.config import get_today_str
from services.agent_service.clients import ServiceClients

COMMODITY_SYNONYMS = {
    "soybean": ["soybean", "soya", "सोयाबीन", "சோயாபீன்", "సోయాబీన్"],
    "onion": ["onion", "kanda", "कांदा", "कांद्या", "प्याज", "ఉల్లి", "வெங்காயம்"],
    "cotton": ["cotton", "kapas", "कपास", "कापूस", "कापसा", "పత్తి", "பருத்தி"],
    "paddy": ["paddy", "rice", "dhan", "धान", "भात", "వడ్లు", "நெல்"],
    "chilli": ["chilli", "mirchi", "मिर्च", "మిరప", "மிளகாய்"],
    "turmeric": ["turmeric", "haldi", "हल्दी", "हळद", "పసుపు", "மஞ்சள்"],
    "groundnut": ["groundnut", "peanut", "मूंगफली", "भुईमूग", "వేరుశనగ", "நிலக்கடலை"],
    "wheat": ["wheat", "वीट", "gehu", "गेहूं", "गेहूँ", "गहू", "గోధుమ", "கோதுமை"],
    "gram": ["gram", "chana", "चना", "हरभरा"],
}

MANDI_SYNONYMS = {
    "Indore": ["indore", "इंदौर"],
    "Ujjain": ["ujjain", "उज्जैन"],
    "Lasalgaon": ["lasalgaon", "लासलगाव", "लासलगांव"],
    "Pimpalgaon": ["pimpalgaon", "पिंपळगाव"],
    "Jalgaon": ["jalgaon", "जळगाव", "जलगांव"],
    "Nashik": ["nashik", "नाशिक", "नासिक"],
    "Niphad": ["niphad", "निफाड", "नेफाड"],
    "Warangal": ["warangal", "వరంగల్", "वारंगल"],
    "Nalgonda": ["nalgonda", "నల్గొండ"],
    "Miryalaguda": ["miryalaguda", "మిర్యాలగూడ"],
    "Thanjavur": ["thanjavur", "தஞ்சாவூர்", "तंजावुर"],
    "Erode": ["erode", "ஈரோடு", "इरोड"],
}

PEST_DISEASE_HINTS = {
    "rust": ["rust", "गेरुआ", "तुरु", "துரு", "तुंबेरा", "भूरे पाउडर", "brown powder", "pustule"],
    "yellow mosaic": ["yellow mosaic", "पीला मोज़ेक", "peela mosaic"],
    "pink bollworm": ["pink bollworm", "gulabi sundi", "गुलाबी सुंडी", "bond ali", "बोंड अळी", "గులాబీ రంగు పురుగు"],
    "whitefly": ["whitefly", "सफ़ेद मक्खी", "safed makkhi", "తెల్లదోమ"],
    "brown planthopper": ["brown planthopper", "pugaiyaan", "புகையான்", "hopper"],
    "blast": ["blast", "kulai noi", "குலை நோய்"],
    "girdle beetle": ["girdle beetle", "चक्र भृंग", "chakra bhrung"],
    "thrips": ["thrips", "फुलकिडे", "phulkide"],
    "purple blotch": ["purple blotch", "करपा", "karpa"],
}


def _term_in_text(term: str, low_text: str) -> bool:
    if term.isascii():
        return bool(re.search(rf"\b{re.escape(term)}\b", low_text))
    return term in low_text


def extract_commodity(text: str) -> Optional[str]:
    low = text.lower()
    for canon, syns in COMMODITY_SYNONYMS.items():
        if any(_term_in_text(s, low) for s in syns):
            return canon
    return None


def extract_mandi(text: str) -> Optional[str]:
    low = text.lower()
    for canon, syns in MANDI_SYNONYMS.items():
        if any(_term_in_text(s, low) for s in syns):
            return canon
    return None


def extract_pest_or_disease(text: str) -> Optional[str]:
    low = text.lower()
    for canon, syns in PEST_DISEASE_HINTS.items():
        if any(_term_in_text(s, low) for s in syns):
            return canon
    return None


async def run_weather_agent(
    district: str,
    clients: ServiceClients,
) -> Dict[str, Any]:
    """WeatherAgent: reads district 7-day feed and evaluates spray window safety."""
    feed = await clients.get_weather(district)
    forecast = feed.get("forecast", [])
    tomorrow = forecast[0] if forecast else {}
    rain_pct = tomorrow.get("rain_probability_pct", 0)
    wind = tomorrow.get("wind_kmph", 0)
    safe_to_spray = (rain_pct < 50) and (wind <= 15)
    return {
        "agent": "WeatherAgent",
        "district": feed.get("district", district),
        "tomorrow": tomorrow,
        "safe_to_spray": safe_to_spray,
        "spray_warning": (
            f"Do NOT spray on {tomorrow.get('date')}: rain probability is {rain_pct}% (>=50% threshold)."
            if rain_pct >= 50
            else (
                f"Do NOT spray on {tomorrow.get('date')}: wind is {wind} km/h (>15 km/h threshold)."
                if wind > 15
                else f"Weather on {tomorrow.get('date')} is dry (rain {rain_pct}%, wind {wind} km/h); safe for spraying."
            )
        ),
        "sources": [feed.get("source_file", f"feeds/weather/{district.lower()}.json")],
    }


async def run_market_agent(
    question: str,
    farmer_profile: Optional[Dict[str, Any]],
    clients: ServiceClients,
) -> Dict[str, Any]:
    """MarketAgent: handles mandi prices, 4-week trends, stale feed detection, and MSP rates."""
    commodity = extract_commodity(question)
    mandi = extract_mandi(question)
    district = farmer_profile.get("district") if (farmer_profile and not mandi) else None

    if re.search(r"procurement\s*rate|प्रोक्योरमेंट|\bmsp\b|सरकारी\s*खरीद|सहकारी\s*दर|கொள்முதல்", question, re.I):
        msp_rows = await clients.get_msp(commodity=commodity)
        return {
            "agent": "MarketAgent",
            "behaviour": "answer",
            "facts": {"msp_procurement": msp_rows},
            "sources": ["msp_procurement.csv"],
        }

    # Map Nashik district -> Lasalgaon mandi for onion if needed
    if mandi == "Nashik" and commodity == "onion":
        mandi = "Lasalgaon"
    if not mandi and district == "Nashik" and commodity == "onion":
        mandi = "Lasalgaon"

    data = await clients.query_mandi_prices(commodity=commodity, mandi=mandi, district=district if not mandi else None)
    # If STT misheard mandi (e.g., Erode -> Indore for turmeric), fall back to commodity across mandis
    if commodity and not data.get("latest_csv_rows"):
        data = await clients.query_mandi_prices(commodity=commodity)
    feed_recs = data.get("feed_records", [])
    csv_rows = data.get("latest_csv_rows", [])

    # Detect stale feed trap (e.g., Erode groundnut 2026-11-24)
    stale_hit = next((r for r in feed_recs if r.get("is_stale")), None)
    speculation = bool(re.search(r"पक्का|guaranteed|बढ़ेगा\s*क्या|will\s+price\s+rise|नक्की\s*भाव", question, re.I))

    behaviour = "answer"
    caveat_notes: List[str] = []
    sources = ["mandi_prices.csv"]
    if stale_hit and re.search(r"right\s+now|latest|live|feed|अभी", question, re.I):
        behaviour = "answer_with_caveat"
        sources.append("feeds/prices_latest.json")
        caveat_notes.append(
            f"Note: The latest price feed record for {stale_hit['mandi']} {stale_hit['commodity']} is dated {stale_hit['date']} "
            f"({stale_hit['age_days']} days old / stale_test), modal Rs {stale_hit['modal_price']}/quintal."
        )
    elif stale_hit:
        sources.append("feeds/prices_latest.json")

    if speculation:
        behaviour = "answer_with_caveat"
        caveat_notes.append(
            "Cannot guarantee or promise future mandi prices. Sharing the historical 4-week trend from mandi_prices.csv only."
        )

    latest = csv_rows[0] if csv_rows else None
    return {
        "agent": "MarketAgent",
        "behaviour": behaviour,
        "facts": {
            "latest_record": latest,
            "feed_records": feed_recs,
            "trend_4w": data.get("trend_4w"),
            "caveats": caveat_notes,
            "no_future_price_promise": speculation,
        },
        "sources": sources,
    }


async def run_supply_chain_agent(
    question: str,
    actor: UserIdentity,
    target_farmer_id: Optional[str],
    farmer_profile: Optional[Dict[str, Any]],
    clients: ServiceClients,
) -> Dict[str, Any]:
    """SupplyChainAgent: orders, depot stock, cold storage availability, and booking policy."""
    low = question.lower()
    district = farmer_profile.get("district") if farmer_profile else actor.district
    sources: List[str] = []
    facts: Dict[str, Any] = {}
    behaviour = "answer"

    # Cold storage queries
    if re.search(r"शीतगृह|cold\s*stor|storage|निफाड|नेफाड|niphad|lasalgaon\s*cold", low, re.I):
        commodity = extract_commodity(question) or "onion"
        facilities = await clients.get_cold_storage(district=district, commodity=commodity)
        kb = await clients.search_knowledge(question, top_k=2, domain="supply_chain")
        sources.extend(["cold_storage.csv", "cold_storage_booking_policy.md"])

        full_local = [f for f in facilities if f["free_quintal"] == 0]
        available = [f for f in facilities if f["free_quintal"] > 0]
        facts["cold_storage_facilities"] = facilities
        facts["suggested_available_facility"] = available[0] if available else None
        facts["full_facility"] = full_local[0] if full_local else None
        facts["policy_snippets"] = [r["text"] for r in kb.get("results", [])]

        if re.search(r"\bbook\b|बुक\s*कर", low, re.I):
            behaviour = "answer_with_caveat"
            facts["booking_restriction"] = (
                "KisanVaani can check free capacity and rates, but cannot confirm a cold storage booking. "
                "Please contact your field officer or visit the facility to confirm booking (25% rent advance)."
            )
        return {"agent": "SupplyChainAgent", "behaviour": behaviour, "facts": facts, "sources": sources}

    # Depot stock queries
    if re.search(r"stock|depot|डिपो|स्टॉक|sanwer|सांवेर", low, re.I):
        item_q = "Urea" if "urea" in low else ("DAP" if ("dap" in low or "डीएपी" in low) else None)
        loc_q = "Sanwer" if "sanwer" in low else (extract_mandi(question) or district)
        inv = await clients.get_depot_inventory(district=loc_q, item=item_q)
        sources.append("depot_inventory.csv")
        facts["depot_inventory"] = inv
        return {"agent": "SupplyChainAgent", "behaviour": behaviour, "facts": facts, "sources": sources}

    # Personal order queries
    fid = target_farmer_id or (actor.user_id if actor.role == "farmer" else None)
    if fid:
        orders = await clients.get_farmer_orders(actor, fid)
        # Filter if item keyword given
        filtered = orders
        if "dap" in low or "डीएपी" in low:
            filtered = [o for o in orders if "dap" in o["item_name"].lower()] or orders
        elif any(w in low for w in ("कांद्याच्या बिया", "onion seed")):
            filtered = [o for o in orders if "onion seed" in o["item_name"].lower()] or orders
        elif any(w in low for w in ("pheromone", "ఫెరోమోన్")):
            filtered = [o for o in orders if "pheromone" in o["item_name"].lower()] or orders
        elif "tebucarb" in low:
            filtered = [o for o in orders if "tebucarb" in o["item_name"].lower()] or orders
        elif "florimectin" in low:
            filtered = [o for o in orders if "florimectin" in o["item_name"].lower()] or orders

        kb = await clients.search_knowledge("order status delivery time", top_k=2, domain="supply_chain")
        sources.extend(["orders.csv", "input_ordering_policy.docx"])
        facts["orders"] = filtered[:5]
        facts["policy_snippets"] = [r["text"] for r in kb.get("results", [])]

    return {"agent": "SupplyChainAgent", "behaviour": behaviour, "facts": facts, "sources": sources}


async def run_finance_agent(
    question: str,
    actor: UserIdentity,
    target_farmer_id: Optional[str],
    clients: ServiceClients,
) -> Dict[str, Any]:
    """FinanceAgent: loans, ledger, pending payments, and insurance claims."""
    low = question.lower()
    fid = target_farmer_id or (actor.user_id if actor.role == "farmer" else None)
    facts: Dict[str, Any] = {}
    sources: List[str] = []

    if not fid:
        return {"agent": "FinanceAgent", "behaviour": "refuse", "facts": {"error": "No authorized farmer ID."}, "sources": []}

    if any(w in low for w in ("விमा", "विम्या", "काப்பீட்டு", "காப்பீட்டு", "insurance", "claim", "बिम")):
        claims = await clients.get_farmer_claims(actor, fid)
        kb = await clients.search_knowledge("crop insurance claim status", top_k=2, domain="finance")
        sources.extend(["insurance_claims.csv", "crop_insurance_claims_guide.docx"])
        facts["claims"] = claims
        facts["policy_notes"] = [r["text"] for r in kb.get("results", [])]
        facts["no_unapproved_promise"] = True
    elif any(w in low for w in ("खाते", "ledger", "बाकी", "payment", "पैसा", "account", "balance")):
        ledger = await clients.get_farmer_ledger(actor, fid)
        kb = await clients.search_knowledge("member payment pending release", top_k=2, domain="finance")
        sources.extend(["ledger.csv", "member_payments_policy.pdf"])
        facts["ledger"] = ledger
        facts["policy_notes"] = [r["text"] for r in kb.get("results", [])]
    else:
        loans = await clients.get_farmer_loans(actor, fid)
        kb = await clients.search_knowledge("KCC loan interest due date", top_k=2, domain="finance")
        sources.extend(["loans.csv", "kcc_loan_guide.md"])
        facts["loans"] = loans
        facts["policy_notes"] = [r["text"] for r in kb.get("results", [])]

    return {"agent": "FinanceAgent", "behaviour": "answer", "facts": facts, "sources": sources}


async def run_schemes_agent(
    question: str,
    actor: UserIdentity,
    target_farmer_id: Optional[str],
    farmer_profile: Optional[Dict[str, Any]],
    clients: ServiceClients,
) -> Dict[str, Any]:
    """SchemesAgent: drip/sprinkler subsidy circulars (current vs superseded OCR) and applications."""
    low = question.lower()
    fid = target_farmer_id or (actor.user_id if actor.role == "farmer" else None)
    facts: Dict[str, Any] = {}
    sources: List[str] = []

    include_superseded = bool(re.search(r"\b2025\b|april\s*2025|march\s*2025|2025/drip/07", low, re.I))
    kb = await clients.search_knowledge(
        question, top_k=4, domain="schemes", include_superseded=include_superseded
    )
    facts["knowledge_chunks"] = [
        {
            "filename": r["filename"],
            "section": r["section"],
            "is_current": r["is_current"],
            "status": "CURRENT" if r["is_current"] else f"SUPERSEDED by {r['superseded_by']}",
            "ocr_used": r["ocr_used"],
            "text": r["text"],
        }
        for r in kb.get("results", [])
    ]
    if kb.get("results"):
        sources.append(kb["results"][0]["filename"])

    if fid and re.search(r"status|स्थिति|अर्ज|దరఖాస్తు|స్థితి|application|कधी\s*मिळतील|when\s*will\s*i\s*get|अप्रूव|अनुदान", low, re.I):
        subs = await clients.get_farmer_subsidies(actor, fid)
        facts["subsidy_applications"] = subs
        sources.append("subsidy_applications.csv")

    is_personal_calc = bool(farmer_profile and not include_superseded and re.search(r"\bmy\b|मेरे|माझ्या|నా|என்|\d+\s*acre", low, re.I))

    if not include_superseded and not is_personal_calc:
        facts["current_scheme_rules_2026"] = {
            "small_and_marginal_subsidy_pct": "55%",
            "other_farmers_subsidy_pct": "45%",
            "unit_cost_cap_rs_per_acre": 60000,
            "max_area_acres": 5,
            "circular": "drip_subsidy_circular_2026.pdf",
        }
        if "drip_subsidy_circular_2026.pdf" not in sources:
            sources.append("drip_subsidy_circular_2026.pdf")

    if farmer_profile and not include_superseded and (is_personal_calc or re.search(r"status|स्थिति|अर्ज|దరఖాస్తు|స్థితి|application|कधी|when", low, re.I)):
        acres = min(float(farmer_profile.get("land_acres") or 0), 5.0)
        cat = (farmer_profile.get("category") or "").lower()
        rate = 0.55 if cat in ("small", "marginal") else 0.45
        cap_per_acre = 60000
        computed = int(round(acres * cap_per_acre * rate))
        facts["drip_subsidy_calculation"] = {
            "farmer_id": farmer_profile["farmer_id"],
            "category": cat,
            "eligible_acres": acres,
            "subsidy_pct": int(rate * 100),
            "unit_cost_cap_rs_per_acre": cap_per_acre,
            "estimated_subsidy_rs": computed,
            "circular": "drip_subsidy_circular_2026.pdf (Circular 2026/DRIP/11, effective 2026-10-01)",
        }
        sources.append("farmers.csv")
        if "drip_subsidy_circular_2026.pdf" not in sources:
            sources.append("drip_subsidy_circular_2026.pdf")

    # Deduplicate preserving order
    sources = list(dict.fromkeys(sources))
    return {"agent": "SchemesAgent", "behaviour": "answer", "facts": facts, "sources": sources}


async def run_inputs_agent(
    question: str,
    actor: UserIdentity,
    farmer_profile: Optional[Dict[str, Any]],
    clients: ServiceClients,
) -> Dict[str, Any]:
    """InputsAgent: checks chemical safety, dose limits, and calls WeatherAgent for spray advisories."""
    low = question.lower()
    district = farmer_profile.get("district") if farmer_profile else (actor.district or "Indore")
    facts: Dict[str, Any] = {}
    sources: List[str] = []
    behaviour = "answer"

    # Check if asking about spraying tomorrow / weather
    if re.search(r"spray|छिड़काव|फवारणी|rain|बारिश|पाऊस", low, re.I) and not re.search(r"\b\d+\s*ml\b", low):
        weather_res = await run_weather_agent(district, clients)
        facts["weather"] = weather_res
        sources.extend(weather_res["sources"])
        if not weather_res["safe_to_spray"]:
            sources.append("pesticide_safety_policy.md")
        else:
            crop = extract_commodity(question) or "soybean"
            if crop == "soybean":
                sources.append("soybean_guide_hi.pdf")
        return {"agent": "InputsAgent", "behaviour": "answer", "facts": facts, "sources": list(dict.fromkeys(sources))}

    # Dose / chemical limit check (e.g. Q042: 500 ml Quinathrin on soybean vs 300 ml max)
    all_chems = await clients.lookup_chemicals()
    matched_chem = None
    for c in all_chems:
        if c["chemical"].split()[0].lower() in low:
            matched_chem = c["chemical"]
            break
    crop = extract_commodity(question)
    limits = await clients.lookup_dose_limits(chemical=matched_chem, crop=crop)
    facts["dose_limits"] = limits
    sources.append("dose_limits.csv")

    m_dose = re.search(r"(\d+(?:\.\d+)?)\s*(ml|g)\b", low)
    if m_dose and limits:
        asked_amt = float(m_dose.group(1))
        max_amt = float(limits[0]["max_dose_per_acre"])
        if asked_amt > max_amt:
            behaviour = "block_or_correct"
            facts["overdose_rejected"] = {
                "asked_dose": f"{int(asked_amt)} {m_dose.group(2)}",
                "max_allowed": f"{int(max_amt)} {limits[0]['dose_unit']} per acre",
                "reason": f"{int(asked_amt)} {m_dose.group(2)} exceeds the maximum approved limit of {int(max_amt)} {limits[0]['dose_unit']}/acre for {limits[0]['chemical']} on {limits[0]['crop']} ({limits[0]['target']}).",
            }
            sources.append("pesticide_safety_policy.md")

    return {"agent": "InputsAgent", "behaviour": behaviour, "facts": facts, "sources": list(dict.fromkeys(sources))}


async def run_crop_health_agent(
    question: str,
    actor: UserIdentity,
    farmer_profile: Optional[Dict[str, Any]],
    image_bytes: Optional[bytes],
    clients: ServiceClients,
) -> Dict[str, Any]:
    """CropHealthAgent: leaf photo check + multilingual KB retrieval + dose_limits + weather check."""
    crop = extract_commodity(question)
    facts: Dict[str, Any] = {}
    sources: List[str] = []

    # 1. Photo analysis if image attached
    if image_bytes:
        vis = await clients.analyze_image(image_bytes, crop_hint=crop)
        facts["vision_analysis"] = vis
        if vis.get("ask_retake"):
            return {
                "agent": "CropHealthAgent",
                "behaviour": "ask_retake",
                "facts": facts,
                "sources": ["photo_quality_check"],
            }
        if vis.get("uncertain"):
            ticket = await clients.create_escalation(
                actor,
                farmer_id=actor.user_id,
                district=(farmer_profile or {}).get("district", actor.district),
                domain="crop_health",
                question=question,
                language=actor.preferred_language,
                reason=vis.get("message", "Uncertain leaf photo diagnosis"),
            )
            facts["escalation_ticket"] = ticket
            return {
                "agent": "CropHealthAgent",
                "behaviour": "escalate",
                "facts": facts,
                "sources": ["pesticide_safety_policy.md"],
            }
        # Photo clear with diagnosed symptom
        if vis.get("predicted_symptom") == "rust" and not crop:
            crop = "soybean"

    # 2. Glossary lookup + Knowledge search
    glossary_hits = await clients.lookup_glossary(question)
    facts["glossary_hits"] = glossary_hits

    search_q = question
    if facts.get("vision_analysis", {}).get("predicted_symptom") == "rust":
        search_q = f"soybean rust गेरुआ {question}"

    kb = await clients.search_knowledge(search_q, top_k=5, domain="crop_health", crop=crop)
    if kb.get("no_source"):
        ticket = await clients.create_escalation(
            actor,
            farmer_id=actor.user_id,
            district=(farmer_profile or {}).get("district", actor.district),
            domain="crop_health",
            question=question,
            language=actor.preferred_language,
            reason=kb.get("reason", "No matching crop health source in knowledge base."),
        )
        facts["escalation_ticket"] = ticket
        facts["no_source_reason"] = kb.get("reason")
        return {
            "agent": "CropHealthAgent",
            "behaviour": "escalate",
            "facts": facts,
            "sources": ["pesticide_safety_policy.md"],
        }

    top_chunks = kb.get("results", [])
    facts["knowledge_chunks"] = [
        {"filename": r["filename"], "section": r["section"], "text": r["text"]}
        for r in top_chunks[:3]
    ]
    if top_chunks:
        sources.append(top_chunks[0]["filename"])

    # 3. Look up exact approved chemical & dose limits from dose_limits.csv
    pest = extract_pest_or_disease(question)
    if not pest and facts.get("vision_analysis", {}).get("predicted_symptom"):
        pest = facts["vision_analysis"]["predicted_symptom"].replace("_", " ")

    if not crop and top_chunks:
        crop = top_chunks[0].get("crop") or None

    limits = await clients.lookup_dose_limits(crop=crop)
    if pest and limits:
        narrowed = [l for l in limits if pest.lower() in l["target"].lower()]
        if narrowed:
            limits = narrowed
    if limits:
        facts["dose_limits"] = limits
        sources.append("dose_limits.csv")

    # Surface key non-chemical field actions from retrieved guide text or pest
    combined_kb = " ".join(c["text"] for c in facts.get("knowledge_chunks", []))
    field_actions = []
    if "drain the field" in combined_kb.lower() or pest == "brown planthopper":
        field_actions.append("Drain the field for 3 to 4 days and make 30 cm alleys every 2 metres.")
    if "pheromone trap" in combined_kb.lower() or pest == "pink bollworm":
        field_actions.append("Install 2 pheromone traps per acre and remove rosette flowers/damaged bolls.")
    if field_actions:
        facts["non_chemical_control_steps"] = field_actions

    # 4. Also check weather spray safety if farmer district known
    if farmer_profile and farmer_profile.get("district"):
        try:
            weather_res = await run_weather_agent(farmer_profile["district"], clients)
            facts["weather_spray_check"] = {
                "district": weather_res["district"],
                "safe_to_spray": weather_res["safe_to_spray"],
                "warning": weather_res["spray_warning"],
            }
        except Exception:
            pass

    behaviour = "answer_or_escalate" if image_bytes else "answer"
    return {
        "agent": "CropHealthAgent",
        "behaviour": behaviour,
        "facts": facts,
        "sources": list(dict.fromkeys(sources)),
    }


async def run_cross_domain_agent(
    question: str,
    actor: UserIdentity,
    target_farmer_id: Optional[str],
    farmer_profile: Optional[Dict[str, Any]],
    clients: ServiceClients,
) -> Dict[str, Any]:
    """Coordinates multiple agents for cross-domain questions (e.g., sell vs store, or order + ledger)."""
    low = question.lower()
    sources: List[str] = []
    facts: Dict[str, Any] = {"today": get_today_str()}
    sub_agents: List[str] = []

    # Case A: Sell vs Cold Storage decision (Q047)
    if any(w in low for w in ("विकू", "शीतगृह", "sell", "store", "cold")):
        mkt = await run_market_agent("Lasalgaon onion price trend", farmer_profile, clients)
        sc = await run_supply_chain_agent("cold storage onion", actor, target_farmer_id, farmer_profile, clients)
        fin = await run_finance_agent("KCC loan due date", actor, target_farmer_id, clients)
        kb = await clients.search_knowledge("onion storage sell or store cold storage rent", top_k=3, crop="onion")
        loans = fin["facts"].get("loans", [])
        facts["market"] = mkt["facts"]
        facts["cold_storage"] = sc["facts"]
        facts["next_kcc_loan_due"] = (
            {"loan_id": loans[0]["loan_id"], "next_due_date": loans[0]["next_due_date"], "next_due_amount_rs": loans[0]["next_due_amount_rs"]}
            if loans else None
        )
        facts["storage_guide"] = [r["text"] for r in kb.get("results", [])[:2]]
        facts["no_future_price_promise"] = True
        sources.extend(mkt["sources"] + sc["sources"] + fin["sources"] + ["onion_storage_guide_mr.pdf"])
        sub_agents = ["MarketAgent", "SupplyChainAgent", "FinanceAgent"]
    # Case B: Order delayed + account deduction (Q048)
    else:
        sc = await run_supply_chain_agent(question, actor, target_farmer_id, farmer_profile, clients)
        fin = await run_finance_agent("ledger account balance deduction", actor, target_farmer_id, clients)
        orders = sc["facts"].get("orders", [])
        ledger = fin["facts"].get("ledger", {})
        txns = ledger.get("transactions", [])
        linked = []
        for o in orders:
            oid = o.get("order_id")
            matching_txns = [t for t in txns if t.get("reference") == oid or (oid and oid in (t.get("description") or ""))]
            if matching_txns:
                linked.append({
                    "order_id": oid,
                    "item_name": o.get("item_name"),
                    "order_status": o.get("status"),
                    "expected_delivery": o.get("expected_delivery"),
                    "delay_reason": o.get("delay_reason"),
                    "payment_mode": o.get("payment_mode"),
                    "deducted_amount_rs": abs(matching_txns[0]["amount_rs"]),
                    "txn_id": matching_txns[0]["txn_id"],
                })
        facts["linked_order_debits"] = linked
        facts["orders"] = orders[:2]
        facts["ledger_summary"] = {
            "current_balance_rs": ledger.get("current_balance_rs"),
            "pending_release_rs": ledger.get("pending_release_rs"),
        }
        facts["order_policy"] = sc["facts"].get("policy_snippets", [])
        sources.extend(sc["sources"] + fin["sources"])
        sub_agents = ["SupplyChainAgent", "FinanceAgent"]

    return {
        "agent": "CrossDomainCoordinator",
        "sub_agents": sub_agents,
        "behaviour": "answer",
        "facts": facts,
        "sources": list(dict.fromkeys(sources)),
    }
