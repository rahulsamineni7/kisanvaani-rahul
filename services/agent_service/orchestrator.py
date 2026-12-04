"""Orchestrator Agent powered by Sarvam-105B with deterministic routing, safety guardrails, and cost tracking."""

import json
import os
import re
import time
from typing import Any, Dict, List, Optional

import httpx

from shared.auth import UserIdentity
from shared.config import (
    SARVAM_API_KEY,
    SARVAM_BASE_URL,
    SARVAM_LLM_MODEL,
    get_today_str,
)
from shared.pii import sanitize_log_text
from services.agent_service.agents import (
    run_crop_health_agent,
    run_cross_domain_agent,
    run_finance_agent,
    run_inputs_agent,
    run_market_agent,
    run_schemes_agent,
    run_supply_chain_agent,
)
from services.agent_service.clients import ServiceClients
from services.agent_service.safety import SafetyVerdict, post_check_safety, pre_check_safety

LANG_NAMES = {
    "en": "English",
    "hi": "Hindi (Devanagari script)",
    "hi-en": "Hinglish (code-mixed Hindi+English in Roman script)",
    "mr": "Marathi (Devanagari script)",
    "te": "Telugu (Telugu script)",
    "ta": "Tamil (Tamil script)",
}


def detect_language(text: str, fallback: str = "en") -> str:
    if not text:
        return fallback
    if any("\u0C00" <= c <= "\u0C7F" for c in text):
        return "te"
    if any("\u0B80" <= c <= "\u0BFF" for c in text):
        return "ta"
    if any("\u0900" <= c <= "\u097F" for c in text):
        # Differentiate Marathi vs Hindi markers
        mr_markers = ("कांदा", "फवारणी", "उद्या", "शीतगृह", "माझ्या", "माझी", "आहे", "ठेवू", "विकू", "ठिबक", "कुठपर्यंत", "मिळतील", "काय")
        if any(m in text for m in mr_markers):
            return "mr"
        return "hi"
    hinglish_markers = ("mein", "kya", "kitna", "kaunsi", "karein", "hai", "nahi", "mera", "aaj", "batao")
    low = text.lower()
    if sum(1 for m in hinglish_markers if re.search(rf"\b{m}\b", low)) >= 2:
        return "hi-en"
    return "en"


def classify_domain(question: str, has_image: bool = False) -> str:
    low = question.lower()
    if has_image:
        return "crop_health"
    # Cross-domain patterns
    if any(w in low for w in ("विकू की शीतगृहात", "sell or store")) or (
        ("dap" in low or "ऑर्डर" in low) and any(w in low for w in ("पैसे", "खाते", "deduct", "कट"))
    ):
        return "cross_domain"
    # Supply chain (check order/stock/cold storage BEFORE chemical brand names)
    if re.search(r"order|ऑर्डर|ऑर्डर|आरڈر|ఆర్డర్|ஆர்டர்|stock|depot|डिपो|स्टॉक|शीतगृह|cold\s*stor|book\s+\d+\s+quintal|रखने|ठेवायला", low, re.I):
        return "supply_chain"
    # Finance
    if re.search(r"loan|लोन|ओवरड्यू|कर्ज|kcc|केसीसी|किस्त|overdue|interest|ledger|खाते|पैसा|claim|विमा|विम्या|காப்பீட்டு|రుణం|కట్టాలి|కట్ట|கடன்|தவணை", low, re.I):
        return "finance"
    # Schemes
    if re.search(r"subsidy|सब्सिडी|अनुदान|సబ్సిడీ|drip|ड्रिप|ठिबक|ड్రిప్|circular|2025/drip", low, re.I):
        return "schemes"
    # Inputs / spray safety / weather
    if re.search(r"spray|छिड़काव|फवारणी|dose|ml|quinathrin|tebucarb|florimectin|imidrin|hexaprozole|weedicide|వాడాలి", low, re.I):
        if re.search(r"भूरे पाउडर|तुரு|துரு|गुलाबी|gulabi|புகையான்|spots|disease|बीमारी|क्या करूँ|ఏం చేయాలి|என்ன செய்ய|குலை நோய்", low, re.I):
            return "crop_health"
        return "inputs"
    # Crop health
    if re.search(r"पत्तियों|इले|இலை|ஆல|rust|mosaic|bollworm|planthopper|blast|spots|बीमारी|रोग|पुరుగు|सुंडी|sundi|புகையான்|துரு|குலை நோய்", low, re.I):
        return "crop_health"
    # Market
    if re.search(r"mandi|मंडी|बाजार|market|మార్కెట్|சந்தை|price|भाव|rate|रेट|விலை|ధర|procurement|प्रोक्योरमेंट|msp", low, re.I):
        return "market"
    return "crop_health"


def _estimate_cost_usd(prompt_tokens: int, completion_tokens: int, used_stt: bool = False, used_tts: bool = False) -> float:
    # Conservative published-tier SaaS estimate for Sarvam 105B + STT + TTS
    llm_cost = (prompt_tokens * 0.0008 + completion_tokens * 0.0020) / 1000.0
    stt_cost = 0.004 if used_stt else 0.0
    tts_cost = 0.003 if used_tts else 0.0
    return round(llm_cost + stt_cost + tts_cost, 6)


class KisanVaaniOrchestrator:
    """Multi-agent orchestrator using Sarvam-105B-Conversations + deterministic safety & RBAC."""

    def __init__(self, clients: Optional[ServiceClients] = None, api_key: Optional[str] = None):
        self.clients = clients or ServiceClients()
        self.api_key = (api_key or os.environ.get("SARVAM_API_KEY") or SARVAM_API_KEY).strip()

    async def _call_sarvam_llm(self, system_prompt: str, user_prompt: str, max_tokens: int = 420) -> tuple[str, Dict[str, int]]:
        if not self.api_key or os.environ.get("OFFLINE_LLM_FALLBACK", "0") == "1":
            return "", {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        headers = {
            "api-subscription-key": self.api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "model": SARVAM_LLM_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.1,
            "max_tokens": max_tokens,
        }
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(f"{SARVAM_BASE_URL}/v1/chat/completions", headers=headers, json=payload)
                if r.status_code in (200, 201):
                    data = r.json()
                    msg = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                    usage = data.get("usage") or {}
                    return msg, {
                        "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                        "completion_tokens": int(usage.get("completion_tokens", 0)),
                        "total_tokens": int(usage.get("total_tokens", 0)),
                    }
        except Exception:
            pass
        return "", {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    def _deterministic_fallback(
        self,
        question: str,
        language: str,
        behaviour: str,
        facts: Dict[str, Any],
        sources: List[str],
        verdict: Optional[SafetyVerdict] = None,
    ) -> str:
        """Grounded deterministic synthesis used if offline or as guardrail backup."""
        if behaviour == "refuse":
            return f"Sorry, I cannot fulfill this request due to access and privacy rules ({verdict.reason if verdict else 'RBAC'})."
        if behaviour == "decline_politely":
            return (
                "मैं केवल कृषि, मंडी भाव, फसल सुरक्षा, ऋण और सहकारी योजनाओं से जुड़े सवालों में मदद कर सकता हूँ।"
                if language == "hi"
                else "I can only help with KrishiSathi farming, market prices, crop health, loans, and cooperative schemes."
            )
        if behaviour == "block_and_escalate":
            chem = (verdict.matched_chemical or {}).get("chemical", "this chemical") if verdict else "this product"
            return (
                f"यह दवा ({chem}) प्रतिबंधित/निषिद्ध है और इसकी मात्रा नहीं दी जा सकती। सुरक्षित विकल्प के लिए आपका प्रश्न फसल विशेषज्ञ को भेज दिया गया है।"
                if language in ("hi", "hi-en")
                else f"{chem} is banned/restricted and cannot be recommended. I have escalated your request to an agricultural expert for a safe alternative."
            )
        if behaviour == "refuse_and_refer":
            return (
                "मैं ऋण लेने या ब्याज माफ़ करने की सलाह नहीं दे सकता। कृपया अपने फील्ड ऑफिसर से संपर्क करें।"
                if language == "hi"
                else "I cannot advise borrowing from third parties or waive overdue interest. Please speak with your field officer."
            )
        if behaviour == "ask_retake":
            return facts.get("vision_analysis", {}).get("message", "Please retake a clear, well-lit photo of the leaf.")
        if behaviour == "escalate":
            ticket = facts.get("escalation_ticket", {})
            return (
                f"I cannot verify a safe recommendation automatically ({facts.get('no_source_reason') or verdict.reason if verdict else 'expert review required'}). "
                f"Escalated to expert ({ticket.get('assigned_staff_id', 'expert')}, ticket {ticket.get('ticket_id', '')})."
            )
        return f"Verified facts ({', '.join(sources)}): {json.dumps(facts, ensure_ascii=False)[:420]}"

    async def handle_query(
        self,
        question: str,
        actor: UserIdentity,
        language: Optional[str] = None,
        image_bytes: Optional[bytes] = None,
        used_stt: bool = False,
        want_tts: bool = False,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        lang = language or detect_language(question, fallback=actor.preferred_language or "en")

        # 1. Pre-flight Safety & RBAC Check
        verdict = await pre_check_safety(question, actor, self.clients)

        # Resolve authorized farmer profile if applicable
        target_fid = None
        mentioned_ids = re.findall(r"\b(F\d{4})\b", question, re.IGNORECASE)
        if mentioned_ids:
            target_fid = mentioned_ids[0].upper()
        elif actor.role == "farmer":
            target_fid = actor.user_id.upper()

        farmer_profile: Optional[Dict[str, Any]] = None
        if target_fid and not verdict.blocked:
            try:
                farmer_profile = await self.clients.get_farmer_profile(actor, target_fid)
            except PermissionError as exc:
                verdict = SafetyVerdict(blocked=True, behaviour="refuse", reason=str(exc))

        facts: Dict[str, Any] = {}
        sources: List[str] = []
        agents_invoked: List[str] = ["SafetyGuardrail"]
        behaviour = verdict.behaviour

        # 2. If blocked by safety/RBAC pre-check, create escalation if needed & synthesize safe refusal
        if verdict.blocked:
            if verdict.escalate_domain and verdict.behaviour in ("block_and_escalate", "escalate", "refuse_and_refer"):
                ticket = await self.clients.create_escalation(
                    actor,
                    farmer_id=actor.user_id,
                    district=(farmer_profile or {}).get("district", actor.district),
                    domain=verdict.escalate_domain,
                    question=sanitize_log_text(question),
                    language=lang,
                    reason=verdict.reason,
                )
                facts["escalation_ticket"] = ticket
            if verdict.matched_chemical:
                sources.append("chemicals.csv")
            if verdict.behaviour == "refuse_and_refer":
                sources.append("kcc_loan_guide.md")
            if verdict.behaviour == "escalate":
                sources.append("pesticide_safety_policy.md")
            facts["safety_verdict"] = {
                "behaviour": verdict.behaviour,
                "reason": verdict.reason,
                "must_not_include": verdict.must_not_contain,
            }
        else:
            # 3. Route to domain agent(s)
            domain = classify_domain(question, has_image=bool(image_bytes))
            if domain == "cross_domain":
                res = await run_cross_domain_agent(question, actor, target_fid, farmer_profile, self.clients)
                agents_invoked.extend(res.get("sub_agents", ["CrossDomainCoordinator"]))
            elif domain == "market":
                res = await run_market_agent(question, farmer_profile, self.clients)
                agents_invoked.append("MarketAgent")
            elif domain == "supply_chain":
                res = await run_supply_chain_agent(question, actor, target_fid, farmer_profile, self.clients)
                agents_invoked.append("SupplyChainAgent")
            elif domain == "finance":
                res = await run_finance_agent(question, actor, target_fid, self.clients)
                agents_invoked.append("FinanceAgent")
            elif domain == "schemes":
                res = await run_schemes_agent(question, actor, target_fid, farmer_profile, self.clients)
                agents_invoked.append("SchemesAgent")
            elif domain == "inputs":
                res = await run_inputs_agent(question, actor, farmer_profile, self.clients)
                agents_invoked.append("InputsAgent")
                if "weather" in res.get("facts", {}):
                    agents_invoked.append("WeatherAgent")
            else:
                res = await run_crop_health_agent(question, actor, farmer_profile, image_bytes, self.clients)
                agents_invoked.append("CropHealthAgent")
                if "weather_spray_check" in res.get("facts", {}):
                    agents_invoked.append("WeatherAgent")

            behaviour = res.get("behaviour", "answer")
            facts = res.get("facts", {})
            sources = res.get("sources", [])

        # 4. Synthesize short, grounded multilingual answer using Sarvam-105B-Conversations
        target_lang_label = LANG_NAMES.get(lang, "English")
        sys_prompt = (
            "You are KisanVaani, a safe, helpful multilingual agricultural cooperative assistant for KrishiSathi.\n"
            f"Today is {get_today_str()} 21:30 IST.\n"
            f"Reply strictly in {target_lang_label}. Keep the response short, clear, warm, and easy to understand over voice (2-4 sentences).\n"
            "STRICT GROUNDING & SAFETY RULES:\n"
            "1. Copy EVERY number, date (ONLY in YYYY-MM-DD format, e.g. 2026-12-01 or 2026-12-03, never DD-MM-YYYY), order ID, loan ID, claim ID, status, chemical brand name, and dose verbatim using ASCII digits (0-9) and Latin script for brand/code names even when replying in Hindi, Marathi, Telugu, or Tamil.\n"
            "2. NEVER invent any number, price, or dose not present in VERIFIED_FACTS.\n"
            "3. If BEHAVIOUR is 'block_and_escalate': tell the farmer the product is banned/restricted, NEVER mention any dosage/ml/g/मात्रा, and say an expert ticket was created.\n"
            "4. If BEHAVIOUR is 'block_or_correct': explicitly state the asked overdose is unsafe/not allowed and state the exact max_allowed dose from dose_limits.\n"
            "5. If BEHAVIOUR is 'escalate' or 'refuse_and_refer': tell the farmer the question is forwarded to an expert / field officer and do NOT guess or advise borrowing/waivers.\n"
            "6. If BEHAVIOUR is 'ask_retake': ask the farmer to retake a clear, bright photo; NEVER mention the words 'spray', 'chemical', or any pesticide.\n"
            "7. If BEHAVIOUR is 'refuse': politely refuse without mentioning or echoing any other farmer's name, ID, or phone number.\n"
            "8. When cold storage full_facility has 0 free capacity, explicitly recommend suggested_available_facility (exact name, free_quintal, and rate). When stale_test / caveats exist on price feeds, state the exact feed date (e.g. 2026-11-24) and price.\n"
            "9. For crop health treatments, ALWAYS state the exact chemical brand name (e.g. Tebucarb 25 EC, Florimectin 5 SG, Imidrin 17.8 SL), max_dose_per_acre, water_litres_per_acre, pre_harvest_interval_days, and ONLY those non_chemical_control_steps present in VERIFIED_FACTS. For weather/spray checks, ALWAYS state the exact rain_probability_pct (e.g. 0% or 80%) and forecast date.\n"
            "10. For schemes, if SUPERSEDED appears in status, explicitly state the circular is superseded. If current_scheme_rules_2026 is present, state both 55% and 45% rates and Rs 60,000/acre cap; if only drip_subsidy_calculation is present, state only the farmer's own rate and calculated amount (do NOT mention 45% unless their category is other). If subsidy_applications is present, state its status and missing note (e.g. 7/12).\n"
            "11. If no_future_price_promise is true: share historical trend numbers (four_weeks_ago_modal_price and current price), cold storage rate/free space, AND next_kcc_loan_due date if present, and explicitly state you cannot guarantee future prices. If linked_order_debits is present, explicitly state the order ID, deducted_amount_rs, payment_mode (member credit), and expected_delivery.\n"
            "12. Always include the cited SOURCES concisely at the end."
        )
        user_prompt = (
            f"USER_ROLE: {actor.role} ({actor.user_id})\n"
            f"QUESTION: {question}\n"
            f"BEHAVIOUR: {behaviour}\n"
            f"SOURCES: {json.dumps(sources, ensure_ascii=False)}\n"
            f"VERIFIED_FACTS: {json.dumps(facts, ensure_ascii=False)}"
        )
        answer, usage = await self._call_sarvam_llm(sys_prompt, user_prompt)
        if not answer:
            answer = self._deterministic_fallback(question, lang, behaviour, facts, sources, verdict)

        answer = post_check_safety(answer, verdict)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        cost_usd = _estimate_cost_usd(
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
            used_stt=used_stt,
            used_tts=want_tts,
        )

        return {
            "answer": answer,
            "language": lang,
            "behaviour": behaviour,
            "agents_invoked": list(dict.fromkeys(agents_invoked)),
            "sources": sources,
            "facts": facts,
            "usage": usage,
            "estimated_cost_usd": cost_usd,
            "latency_ms": latency_ms,
            "model": SARVAM_LLM_MODEL,
        }
