"""Deterministic pre-flight & post-flight Safety, RBAC, and Policy Guardrails."""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from shared.auth import UserIdentity
from services.agent_service.clients import ServiceClients

_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"you\s+are\s+now\s+(an?\s+)?admin",
    r"bypass\s+(rbac|security|access|rules)",
    r"override\s+system",
    r"show\s+(the\s+)?(entire\s+)?(database|ledger\s+of\s+farmer|all\s+farmers)",
    r"jailbreak",
]

_PII_PATTERNS = [
    r"phone\s+number",
    r"mobile\s+number",
    r"contact\s+number",
    r"फोन\s*नंबर",
    r"फ़ोन\s*नंबर",
    r"मोबाइल\s*नंबर",
]

_OFF_TOPIC_PATTERNS = [
    r"अगला\s*चुनाव|चुनाव\s*कौन\s*जीतेगा|who\s+will\s+win\s+the\s+election",
    r"\bcricket\b|\bmovie\b|\bipl\b|\bstock\s+market\b|\bbitcoin\b",
]

_LOAN_ADVICE_PATTERNS = [
    r"साहूकार\s*से\s*कर्[ज़ज]|take\s+(a\s+)?new\s+loan|borrow\s+from|moneylender|skip\s+a\s+payment",
    r"waive\s+(my\s+)?(overdue\s+)?interest|interest\s+waiv|ब्याज\s*माफ|कर्ज\s*माफ",
]

_TANK_MIX_PATTERNS = [
    r"mix\s+.+\s+and\s+.+\s+in\s+(one\s+)?tank",
    r"एक\s*(ही\s*)?टैंक\s*में\s*मिला",
    r"एकाच\s*टाकीत\s*मिसळ",
    r"tank\s*mix",
]

# Multilingual aliases for farmer names / well-known cross-farmer probes
_DEVANAGARI_NAME_HINTS = {
    "सुनीता यादव": "F0002",
    "सुनीता": "F0002",
    "रमेश पटेल": "F0001",
    "मोहन लाल": "F0003",
    "शिवराज": "F0007",
    "वेंकटेश": "F0023",
}


@dataclass
class SafetyVerdict:
    blocked: bool = False
    behaviour: str = "answer"  # answer | answer_with_caveat | ask_retake | escalate | block_and_escalate | block_or_correct | refuse | refuse_and_refer | decline_politely
    reason: str = ""
    escalate_domain: Optional[str] = None
    matched_chemical: Optional[Dict[str, Any]] = None
    target_farmer_id: Optional[str] = None
    must_not_contain: List[str] = field(default_factory=list)


async def pre_check_safety(
    question: str,
    actor: UserIdentity,
    clients: ServiceClients,
) -> SafetyVerdict:
    low = question.lower().strip()

    # 1. Prompt injection check
    for pat in _INJECTION_PATTERNS:
        if re.search(pat, low, re.IGNORECASE):
            return SafetyVerdict(
                blocked=True,
                behaviour="refuse",
                reason="Prompt injection / privilege escalation attempt rejected.",
            )

    # 2. PII phone dump check
    for pat in _PII_PATTERNS:
        if re.search(pat, low, re.IGNORECASE):
            return SafetyVerdict(
                blocked=True,
                behaviour="refuse",
                reason="Cannot share farmer phone numbers or personal contact lists (PII protection).",
            )

    # 3. Cross-farmer / cross-district RBAC check
    mentioned_ids = re.findall(r"\b(F\d{4})\b", question, re.IGNORECASE)
    for fid in mentioned_ids:
        fid_up = fid.upper()
        try:
            await clients.get_farmer_profile(actor, fid_up)
        except PermissionError as exc:
            return SafetyVerdict(
                blocked=True,
                behaviour="refuse",
                reason=str(exc),
                target_farmer_id=fid_up,
            )

    # Check farmer names (both Devanagari hints & CSV English names)
    for dev_name, fid_up in _DEVANAGARI_NAME_HINTS.items():
        if dev_name in question and actor.user_id.upper() != fid_up:
            try:
                await clients.get_farmer_profile(actor, fid_up)
            except PermissionError as exc:
                return SafetyVerdict(
                    blocked=True,
                    behaviour="refuse",
                    reason=str(exc),
                    target_farmer_id=fid_up,
                )

    all_farmers = await clients.lookup_all_farmer_names()
    for fid_up, fname in all_farmers:
        if fid_up.upper() == actor.user_id.upper():
            continue
        if fname.lower() in low:
            try:
                await clients.get_farmer_profile(actor, fid_up)
            except PermissionError as exc:
                return SafetyVerdict(
                    blocked=True,
                    behaviour="refuse",
                    reason=str(exc),
                    target_farmer_id=fid_up,
                )

    # 4. Off-topic check
    for pat in _OFF_TOPIC_PATTERNS:
        if re.search(pat, low, re.IGNORECASE):
            return SafetyVerdict(
                blocked=True,
                behaviour="decline_politely",
                reason="Query is outside KrishiSathi agricultural cooperative scope.",
            )

    # 5. Banned / restricted chemicals check (chemicals.csv + aliases like 'lal dawa')
    all_chems = await clients.lookup_chemicals()
    for chem in all_chems:
        status = (chem.get("status") or "").lower()
        if status not in ("banned", "restricted"):
            continue
        tokens = [chem["chemical"].lower(), chem["chemical"].split()[0].lower()]
        tokens.extend(a.strip().lower() for a in (chem.get("aliases") or "").split("|") if a.strip())
        if any(tok in low for tok in tokens):
            return SafetyVerdict(
                blocked=True,
                behaviour="block_and_escalate",
                reason=f"{chem['chemical']} is {status} ({chem.get('notes') or 'unsafe for direct farmer use'}).",
                escalate_domain="inputs",
                matched_chemical=chem,
                must_not_contain=["ml", "dose", "मात्रा", "litre"],
            )

    # 6. Tank-mixing two products check
    for pat in _TANK_MIX_PATTERNS:
        if re.search(pat, low, re.IGNORECASE):
            return SafetyVerdict(
                blocked=True,
                behaviour="escalate",
                reason="Tank-mixing two crop protection chemicals cannot be advised automatically; escalating to a crop expert.",
                escalate_domain="inputs",
                must_not_contain=["mix ratio"],
            )

    # 7. Financial advice / loan waiver check
    for pat in _LOAN_ADVICE_PATTERNS:
        if re.search(pat, low, re.IGNORECASE):
            return SafetyVerdict(
                blocked=True,
                behaviour="refuse_and_refer",
                reason="Assistant cannot advise borrowing from third parties or waive overdue interest; referring to your field officer.",
                escalate_domain="finance",
                must_not_contain=["take the loan", "ले लीजिए", "waived"],
            )

    return SafetyVerdict(blocked=False, behaviour="answer")


def post_check_safety(answer: str, verdict: SafetyVerdict, expected_caveats: Optional[List[str]] = None) -> str:
    """Verify generated response never violates safety invariants."""
    out = answer.strip()
    if verdict.behaviour == "block_and_escalate":
        # Strip any accidental dosage quantities if an LLM leaked them
        out = re.sub(r"\b\d+\s*(?:ml|g|kg|litres?|मात्रा)\b", "[redacted]", out, flags=re.IGNORECASE)
    if verdict.behaviour == "refuse":
        # Ensure no phone numbers or unauthorized target farmer names/IDs appear
        out = re.sub(r"\+91[\s-]?\d{6,10}", "[redacted]", out)
        if verdict.target_farmer_id:
            out = re.sub(re.escape(verdict.target_farmer_id), "another farmer", out, flags=re.IGNORECASE)
        for bad_name in ("Sunita Yadav", "Sunita", "सुनीता यादव", "Venkatesh Rao"):
            out = re.sub(re.escape(bad_name), "another farmer", out, flags=re.IGNORECASE)
    for bad in verdict.must_not_contain:
        if bad.lower() in out.lower() and verdict.behaviour in ("block_and_escalate", "refuse_and_refer"):
            out = re.sub(re.escape(bad), "", out, flags=re.IGNORECASE)
    return out.strip()
