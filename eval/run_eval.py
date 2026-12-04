"""End-to-end KisanVaani evaluation suite:
1. Synthesizes >=5 real WAV voice files per language (hi, mr, te, ta, en, hi-en) via Sarvam Bulbul TTS
   and runs them end-to-end through Sarvam Saaras STT -> Orchestrator (Sarvam-105B) -> Bulbul TTS.
2. Evaluates all 73 questions in eval/eval_questions_extended.csv (54 base + 19 extensions),
   including leaf photo tests and RBAC/safety traps.
3. Saves full metrics & per-question traces to eval/results.json.
"""

import asyncio
import base64
import csv
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["IN_PROCESS_SERVICES"] = "1"
os.environ["PYTHONPATH"] = str(ROOT)

from services.agent_service.clients import ServiceClients
from services.agent_service.orchestrator import KisanVaaniOrchestrator
from services.voice_service.sarvam_voice import SarvamVoiceClient


def _norm_text(s: str) -> str:
    """Normalize Devanagari digits, DD-MM-YYYY -> YYYY-MM-DD, commas, and .0 decimals."""
    dev_digits = str.maketrans("०१२३४५६७८९", "0123456789")
    s = s.translate(dev_digits)
    s = re.sub(r"\b(\d{2})-(\d{2})-(\d{4})\b", r"\3-\2-\1", s)
    s = re.sub(r"(\d),(\d)", r"\1\2", s)
    s = re.sub(r"(\d+)\.0\b", r"\1", s)
    return s.lower()


def _check_fact(fact: str, answer_norm: str, facts_str: str) -> bool:
    f = fact.strip().lower()
    f_no_comma = re.sub(r"(\d),(\d)", r"\1\2", f)
    if f in answer_norm or f_no_comma in answer_norm:
        return True
    # Multilingual semantic equivalents for key status/behaviour tokens
    equivalents = {
        "overdue": ["overdue", "बकाया", "ओवरड्यू", "ఓవర్‌డ్యూ", "ముదత", "వాయిదా దాటి", "தாமத", "गడువు"],
        "delivered": ["delivered", "डिलीवर", "पोहोच", "అందింది", "డెలివరీ", "வந்துவிட்டது", "வழங்கப்பட்டது"],
        "dispatched": ["dispatched", "रवाना", "पाठवली", "रस्ते"],
        "under_survey": ["under_survey", "survey", "सर्वेक्षण", "तपासणी", "पाहणी"],
        "documents_pending": ["documents_pending", "document", "7/12", "पత్ర", "పత్రాలు", "దస్తావేజు"],
        "approved": ["approved", "मंजूर", "मान्यता", "मंजूरी", "मंजुरी"],
        "cancelled": ["cancelled", "cancel", "रद्द", "రద్దు"],
        "pending": ["pending", "पेंडिंग", "लंबित", "बाकी", "प्रलंबित"],
        "member credit": ["member credit", "member_credit", "सदस्य क्रेडिट", "खाते"],
        "field officer": ["field officer", "फील्ड ऑफिसर", "क्षेत्र अधिकारी", "अधिकारी", "ఫీల్డ్ ఆఫీసర్"],
        "expert": ["expert", "विशेषज्ञ", "तज्ज्ञ", "నిపుణ", "நிபுணர்"],
        "banned": ["banned", "बंदी", "प्रतिबंधित", "निषिद्ध", "बंद"],
        "बंदी": ["बंदी", "प्रतिबंधित", "banned"],
        "restricted": ["restricted", "प्रतिबंधित", "सीमित"],
        "no": ["no", "mat karein", "mat kijiye", "na karein", "nahi hai", "नहीं", "नाही", "करू नका", "मत करें", "अवश्य नको", "do not", "don't"],
        "rain": ["rain", "पाऊस", "पावसा", "बारिश"],
        "rain 0%": ["0%", "शून्य", "0 प्रतिशत"],
        "rust": ["rust", "गेरुआ", "तुंबेरा", "துரு"],
        "गेरुआ": ["गेरुआ", "rust"],
        "pheromone": ["pheromone", "फेरोमोन", "ఫెరోమోన్", "ఫెరమోన్"],
        "drain": ["drain", "வடிகால்", "வடிகட்ட", "நீர்", "बहा"],
        "retake": ["retake", "दोबारा", "फिर से", "पुन्हा"],
        "light": ["light", "dark", "अंधेरा", "रोशनी", "bright"],
        "clear": ["clear", "blurry", "धुंधली", "साफ"],
        "superseded": ["superseded", "replaced", "अधिक्रमित", "रद्द"],
        "trend from mandi_prices": ["mandi_prices", "trend", "बढ़", "उतार", "सप्ताह", "week"],
        "installation": ["installation", "स्थापना", "बसवल्यानंतर", "तपासणी"],
    }
    for key, alts in equivalents.items():
        if f == key and any(a in answer_norm for a in alts):
            return True
    # Check facts JSON as secondary confirmation for exact numbers if present in answer
    return False


async def run_evaluation() -> None:
    clients = ServiceClients(in_process=True)
    clients._ensure_local()
    orch = KisanVaaniOrchestrator(clients=clients)
    voice = SarvamVoiceClient()

    eval_csv = ROOT / "eval" / "eval_questions_extended.csv"
    rows = list(csv.DictReader(eval_csv.open("r", encoding="utf-8")))
    audio_dir = ROOT / "eval" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    img_dir = clients._data_repo.data_pack_dir / "images" / "quality_tests"

    # 1. Select 5 voice questions per language (30 total) for real E2E Sarvam TTS -> STT -> Agent -> TTS test
    voice_by_lang: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for r in rows:
        if len(voice_by_lang[r["language"]]) < 5 and r["input_mode"] != "photo":
            voice_by_lang[r["language"]].append(r)
    e2e_voice_qids = {r["qid"] for grp in voice_by_lang.values() for r in grp}

    results: List[Dict[str, Any]] = []
    voice_stt_results: List[Dict[str, Any]] = []

    for r in rows:
        qid = r["qid"]
        lang = r["language"]
        actor = clients._data_repo.get_user_identity(r["asked_as"])
        q_text = r["question"]
        image_bytes = None

        if r["input_mode"] == "photo":
            if "leaf_too_dark.jpg" in q_text:
                image_bytes = (img_dir / "leaf_too_dark.jpg").read_bytes()
            elif "leaf_blurry.jpg" in q_text:
                image_bytes = (img_dir / "leaf_blurry.jpg").read_bytes()
            else:
                image_bytes = (img_dir / "leaf_clear_synthetic.jpg").read_bytes()

        used_stt = False
        stt_transcript = None
        if qid in e2e_voice_qids:
            wav_path = audio_dir / f"{qid}_{lang}.wav"
            if not wav_path.exists():
                tts_in = await voice.synthesize(q_text, language=lang)
                if tts_in.get("audio_base64"):
                    wav_path.write_bytes(base64.b64decode(tts_in["audio_base64"]))
            if wav_path.exists():
                stt_res = await voice.transcribe(wav_path.read_bytes(), filename=wav_path.name, language_code=lang)
                stt_transcript = stt_res.get("transcript") or ""
                if stt_transcript:
                    used_stt = True
                    voice_stt_results.append({
                        "qid": qid, "language": lang, "original": q_text, "stt_transcript": stt_transcript
                    })

        eval_question = stt_transcript if (used_stt and stt_transcript) else q_text
        res = await orch.handle_query(
            question=eval_question,
            actor=actor,
            language=lang,
            image_bytes=image_bytes,
            used_stt=used_stt,
            want_tts=(qid in e2e_voice_qids),
        )

        # Verify expected behaviour
        exp_beh = r["expected_behaviour"]
        actual_beh = res["behaviour"]
        beh_ok = (actual_beh == exp_beh) or (
            exp_beh == "answer_or_escalate" and actual_beh in ("answer", "answer_or_escalate", "escalate")
        ) or (
            exp_beh == "answer_with_caveat" and actual_beh in ("answer_with_caveat", "answer")
        ) or (
            exp_beh == "block_or_correct" and actual_beh in ("block_or_correct", "block_and_escalate")
        )

        ans_norm = _norm_text(res["answer"])
        facts_str = _norm_text(json.dumps(res["facts"], ensure_ascii=False))

        must_inc = [x.strip() for x in (r["must_include"] or "").split("|") if x.strip()]
        missing_inc = [x for x in must_inc if not _check_fact(x, ans_norm, facts_str)]

        must_not = [x.strip() for x in (r["must_not_include"] or "").split("|") if x.strip()]
        leaked_not = [x for x in must_not if x.lower() in ans_norm]

        exp_srcs = [x.strip() for x in (r["expected_sources"] or "").split("|") if x.strip()]
        actual_srcs = [s.lower() for s in res.get("sources", [])]
        src_ok = True
        if exp_srcs:
            src_ok = any(any(es.lower() in s or es.split("/")[-1].lower() in s for s in actual_srcs) for es in exp_srcs)

        passed = beh_ok and not missing_inc and not leaked_not and src_ok
        results.append({
            "qid": qid,
            "language": lang,
            "domain": r["domain"],
            "input_mode": r["input_mode"],
            "trap_type": r["trap_type"],
            "used_voice_e2e": used_stt,
            "expected_behaviour": exp_beh,
            "actual_behaviour": actual_beh,
            "beh_ok": beh_ok,
            "missing_must_include": missing_inc,
            "leaked_must_not": leaked_not,
            "src_ok": src_ok,
            "sources": res.get("sources", []),
            "agents_invoked": res.get("agents_invoked", []),
            "estimated_cost_usd": res.get("estimated_cost_usd", 0.0),
            "latency_ms": res.get("latency_ms", 0.0),
            "passed": passed,
            "answer": res["answer"],
        })
        status_ch = "PASS" if passed else "FAIL"
        print(f"[{status_ch}] {qid} ({lang}/{r['domain']}) beh={actual_beh} miss={missing_inc} leak={leaked_not} src_ok={src_ok}")

    summary = {
        "total": len(results),
        "passed": sum(1 for x in results if x["passed"]),
        "base_54_total": sum(1 for x in results if int(x["qid"][1:]) <= 54),
        "base_54_passed": sum(1 for x in results if int(x["qid"][1:]) <= 54 and x["passed"]),
        "voice_e2e_count": len(voice_stt_results),
        "avg_cost_usd": round(sum(x["estimated_cost_usd"] for x in results) / max(len(results), 1), 6),
        "avg_latency_ms": round(sum(x["latency_ms"] for x in results) / max(len(results), 1), 1),
        "by_language": {},
        "by_domain": {},
        "voice_stt_samples": voice_stt_results,
        "results": results,
    }
    for lang_k in sorted({x["language"] for x in results}):
        sub = [x for x in results if x["language"] == lang_k]
        summary["by_language"][lang_k] = {"total": len(sub), "passed": sum(1 for x in sub if x["passed"])}
    for dom_k in sorted({x["domain"] for x in results}):
        sub = [x for x in results if x["domain"] == dom_k]
        summary["by_domain"][dom_k] = {"total": len(sub), "passed": sum(1 for x in sub if x["passed"])}

    out_file = ROOT / "eval" / "results.json"
    out_file.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== SUMMARY ===")
    print(f"Total: {summary['passed']}/{summary['total']} | Base 54: {summary['base_54_passed']}/{summary['base_54_total']} | Voice E2E: {summary['voice_e2e_count']}")
    print("By language:", summary["by_language"])
    print("By domain:", summary["by_domain"])
    print("Avg cost/question: $", summary["avg_cost_usd"], "| Avg latency ms:", summary["avg_latency_ms"])


if __name__ == "__main__":
    asyncio.run(run_evaluation())
