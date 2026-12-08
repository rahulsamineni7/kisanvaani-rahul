# KisanVaani — Multilingual Multi-Agent Voice Assistant for Farmers

**KisanVaani** is a microservices-based, multilingual voice and multimodal AI assistant built for the **KrishiSathi Farmers' Cooperative** (synthetic hackathon dataset; fixed evaluation clock: `2026-12-01T21:30:00+05:30`).

Farmers can speak (or type / upload a crop leaf photo) in **English, Hindi, Marathi, Telugu, Tamil, or code-mixed Hinglish** and receive short, source-cited, safety-verified answers via voice and text across mobile and desktop browsers.

---

## 1. One-Command Setup & Run (From Fresh Clone)

### Option A — Docker Compose (All 6 Microservices + PostgreSQL)
```bash
cp .env.example .env   # add your SARVAM_API_KEY
./run.sh               # or on Windows: run.bat (or directly: docker compose up --build)
```
Then open **http://localhost:8000** in any mobile or desktop browser.

### Option B — Local Runner (without Docker, via `uv`)
```bash
cp .env.example .env   # add your SARVAM_API_KEY
./run.sh               # automatically falls back to uv local runner if Docker is unavailable
```

### Run Tests & Full Evaluation
```bash
# Unit, data quality, RBAC, and critical safety tests
uv run --python 3.12 --with-requirements requirements-local.txt pytest -v

# Full 73-question + 30-audio end-to-end evaluation (with Sarvam-105B + STT + TTS)
uv run --python 3.12 --with-requirements requirements-local.txt python eval/run_eval.py
```

---

## 2. System Architecture & Multi-Agent Design

```mermaid
flowchart LR
    U["Farmer / Staff Browser<br/>(Mobile & Desktop UI)"] --> GW["Gateway Service :8000<br/>Auth / JWT / Static UI"]
    GW -->|Audio| VS["Voice Service :8003<br/>Sarvam saaras:v4 STT + bulbul:v4-flash TTS"]
    GW -->|Query + Optional Image| AG["Agent Service :8004<br/>Orchestrator (sarvam-105b-conversations)"]

    AG --> SG["SafetyGuardrail<br/>Pre-check & Post-check"]
    AG --> MA["MarketAgent"]
    AG --> SA["SupplyChainAgent"]
    AG --> FA["FinanceAgent"]
    AG --> SCA["SchemesAgent"]
    AG --> IA["InputsAgent"]
    AG --> WA["WeatherAgent"]
    AG --> CHA["CropHealthAgent"]
    AG --> CD["CrossDomainCoordinator"]

    IA --> WA
    CD --> MA
    CD --> SA
    CD --> FA

    MA & SA & FA & SCA & IA & WA --> DS["Data Service :8001<br/>SQLite/Postgres + RBAC + Mock Feeds"]
    CHA & SCA & FA & SCA --> KS["Knowledge Service :8002<br/>RapidOCR + multilingual-MiniLM Vector DB"]
    CHA --> VIS["Vision Service :8005<br/>Quality Gate + Leaf Symptom Analyzer"]
```

### Microservices (`services/`)
1. **`gateway` (`:8000`)**: Mobile-first responsive Web UI, JWT session management, multimodal `/api/ask/multimodal` endpoint, and role-scoped consoles.
2. **`data-service` (`:8001`)**: Ingests all 17 structured CSVs, serves `feeds/weather/*.json` (60-min TTL cache) and `feeds/prices_latest.json` (with stale-data detection), enforces strict **Row-Level Security / RBAC**, and manages escalation tickets (`escalations`). Includes `init_rls.sql` for PostgreSQL RLS.
3. **`knowledge-service` (`:8002`)**: Extracts PDF/DOCX/Markdown documents, runs automated **RapidOCR** + post-OCR numeric normalization on `drip_subsidy_circular_2025_scanned.pdf`, indexes chunks into a multilingual vector store (`paraphrase-multilingual-MiniLM-L12-v2` + `glossary.csv` expansion), and enforces document version control (`is_current`).
4. **`voice-service` (`:8003`)**: Inherited and adapted from `ccallnew` — wraps Sarvam `saaras:v4` STT (with domain `keyterms`), `bulbul:v4-flash` TTS across `en-IN, hi-IN, mr-IN, te-IN, ta-IN`, and `tts_normalizer.py` for natural currency/unit pronunciation.
5. **`vision-service` (`:8005`)**: Brightness, overexposure, and Laplacian sharpness quality gate (`too_dark`, `blurry`, `overexposed` -> `ask_retake`), followed by leaf lesion/chlorosis screening and uncertainty escalation.
6. **`agent-service` (`:8004`)**: Houses `SafetyGuardrail`, `Orchestrator`, 7 domain agents, and `CrossDomainCoordinator` using `sarvam-105b-conversations`.

---

## 3. Model Choices & Justification

| Capability | Chosen Model | Why Chosen |
| --- | --- | --- |
| **LLM / Reasoning** | **Sarvam `sarvam-105b-conversations`** (optional `sarvam-105b`) | Native Indian multilingual fluency across `hi, mr, te, ta, en, hi-en`, OpenAI-compatible function calling, low latency (~1s/turn), and strong instruction adherence for grounded citation formatting. |
| **Speech-to-Text (STT)** | **Sarvam `saaras:v4`** | Purpose-built for Indian accents and code-mixed speech (`hi-en`), auto-language detection (`language_code="unknown"`), and domain `keyterms` boosting for crop/chemical/mandi terms. |
| **Text-to-Speech (TTS)** | **Sarvam `bulbul:v4-flash`** | Low-latency conversational Indic voices (`shreya_hi_conversational`, `ishita_mr_conversational`, `kavitha_te_conversation`, `gokul_ta_narration`, `roopa_en_conversational`) paired with `tts_normalizer.py`. |
| **Multilingual Embeddings** | **`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`** (ONNX via `fastembed`) | 220 MB CPU-friendly ONNX model covering 50+ languages including Tamil, Telugu, Hindi, Marathi, and English—enabling cross-lingual retrieval (e.g., Tamil queries hitting the Hindi soybean guide) with zero external API lock-in. |
| **OCR Engine** | **PyMuPDF + `rapidocr-onnxruntime`** | Lightweight ONNX OCR running locally in Docker without Tesseract system-package fragility; paired with regex numeric repair for noisy scans. |
| **Photo Quality & Vision** | **Deterministic Pillow/NumPy Quality Gate + Color/Lesion Heuristic** | Sub-20ms brightness/Laplacian sharpness checks reliably catch dark/blurry farmer photos on slow networks before expensive inference, escalating uncertain lesions to crop experts. |

---

## 4. Access Control, Safety & Assumptions

- **RBAC (`shared/auth.py`, `services/data_service/db.py`)**:
  - `farmer`: own profile, orders, loans, ledger, claims, subsidies, storage bookings, and own escalation tickets only.
  - `field_officer`: farmers and escalation tickets within their assigned `district` only (`S001` Indore cannot view `F0023` Warangal).
  - `expert`: escalated tickets in their `domains` only (`S101..S104`).
  - `admin` (`S900`): document/data-quality management only; denied private farmer financial records.
- **PII Masking (`shared/pii.py`)**: Farmer names and phone numbers are masked (`******0001`, `R*** P***`) in logs.
- **Assumptions**:
  - Demo login uses `farmer_id` / `staff_id` via `POST /api/auth/login` issuing HS256 JWTs as specified in `kisanvaani-data-pack/README.md` (production deployment replaces this with OTP/Aadhaar-linked auth).
  - All system clocks honour `FIXED_NOW=2026-12-01T21:30:00+05:30`.
  - When `docker` is not available in local dev environments, `run.sh` / `run.bat` launches the identical FastAPI services cleanly via `IN_PROCESS_SERVICES=1` without code changes.

---

## 5. Cost Estimate per Question

| Component | Usage per Typical Turn | Estimated Unit Cost (USD) | Cost per Question (USD) |
| --- | --- | --- | --- |
| **Sarvam `saaras:v4` STT** (voice only) | ~6s audio clip | ~$0.04 / min | `$0.0040` |
| **Sarvam `sarvam-105b-conversations` LLM** | ~650 prompt + ~140 completion tokens | ~$0.0008 / 1k in, ~$0.0020 / 1k out | `$0.0008` |
| **Sarvam `bulbul:v4-flash` TTS** (voice reply) | ~220 characters | ~$0.015 / 1k chars | `$0.0033` |
| **Embeddings + Vision + Container Infra** | 1 query embed + amortized ECS/RDS | Amortized | `$0.0005` |
| **Total (Text-only question)** | — | — | **~$0.0013 / question (~₹0.11)** |
| **Total (Full Voice-in + Voice-out question)** | — | — | **~$0.0086 / question (~₹0.72)** |

---

## 6. Reports & Infrastructure
- **Data Quality Report:** [DATA_QUALITY.md](DATA_QUALITY.md)
- **Evaluation Report:** [EVALUATION.md](EVALUATION.md)
- **AI Usage Log:** [AI_LOG.md](AI_LOG.md)
- **CI/CD Pipeline (Safety Gate):** [.gitlab-ci.yml](.gitlab-ci.yml) & [ci/github-actions.yml](ci/github-actions.yml)
- **Terraform IaC:** [infra/terraform/main.tf](infra/terraform/main.tf)
