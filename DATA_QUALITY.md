# Data Quality Report — KisanVaani (`kisanvaani-data-pack`)

**Evaluation Clock:** `2026-12-01T21:30:00+05:30` (1 Dec 2026, 21:30 IST)  
**Audit Generator:** `services/data_service/audit.py` (`GET /api/data/quality-report`) and `services/knowledge_service/ingest.py`

Every table, JSON feed, and document in `data/kisanvaani-data-pack/` was audited programmatically prior to agent wiring. Below is every anomaly discovered and how KisanVaani handles it defensively at runtime.

---

## 1. Structured Tables & Feeds (`structured/`, `feeds/`)

| ID | Table / Feed | Severity | Problem Observed | How KisanVaani Handles It |
| --- | --- | --- | --- | --- |
| **DQ-001** | `orders.csv` | High | **4 orders have future `delivered_on` dates** relative to `FIXED_NOW` (`2026-12-01`): `O00012` (`2026-12-04`), `O00046` (`2026-12-02`), `O00061` (`2026-12-03`), `O00065` (`2026-12-02`). | Ingestion flags `delivery_date_anomaly=1` on these rows (`services/data_service/db.py`) and surfaces the timestamp anomaly rather than blindly treating future dates as past deliveries. |
| **DQ-002** | `orders.csv` | Medium | **30 active orders** (`placed`, `packed`, `dispatched`) have `expected_delivery < 2026-12-01` with a blank `delay_reason` (`79/80` rows have null `delay_reason`). | Ingestion sets `is_delayed=1` automatically; `SupplyChainAgent` flags the overdue delivery and cites the 3-working-day field-officer escalation rule in `input_ordering_policy.docx`. |
| **DQ-003** | `ledger.csv` | Low | **238/239 rows have empty `reference`**, and pending disbursements (`T00005`, `F0001`, `Rs 23,940`) are encoded only inside free-text `description` (`"payment pending release"`). | Ingestion parses `payment_status='pending_release'` vs `'settled'` into a structured column so `FinanceAgent` reports both total running balance (`64,270`) and pending release (`23,940`) accurately. |
| **DQ-004** | `feeds/prices_latest.json` | High | **Stale feed record**: Erode `groundnut` is dated `2026-11-24` (7 days old vs `2026-12-01`) and tagged `"stale_test": true`, whereas `mandi_prices.csv` has a `2026-12-01` row (`5850`). | `get_prices_latest_feed()` computes `age_days` against `FIXED_NOW` and marks `is_stale=True` when `stale_test` is set or `age_days > 2`. `MarketAgent` returns `answer_with_caveat` explicitly disclosing the `2026-11-24` date. |
| **DQ-005** | `feeds/weather/*.json` | Medium | **48 of 56 forecast day objects** (`days 1..6` across all 8 districts) have `hourly_rain_probability_pct: null` (only day 0 `2026-12-02` has 3-hourly blocks). | `WeatherAgent` conservatively falls back to daily `rain_probability_pct >= 50` and `wind_kmph > 15` whenever the hourly array is `null`, preventing unsafe spray approvals. |
| **DQ-006** | `loans.csv` | Info | **8 of 40 farmers** (`F0005, F0010, F0015, F0020, F0025, F0030, F0035, F0040`) have no KCC loan row. | `FinanceAgent` handles empty query results gracefully (`"No active KCC loan record found"`), never fabricating interest or due dates. |
| **DQ-007** | `depot_inventory.csv` & `orders.csv` | Medium | **3 depot SKUs have `qty_available = 0`** (`D01:I02` Indore DAP restock `2026-12-06`, `D02:I05` Ujjain soybean seed `2026-12-12`, `D03:I02` Nashik DAP `2026-12-04`, `D05:I05` Warangal soybean seed `2026-12-09`). `O90001` (`F0001`) already debited `Rs 5,400` (`T00004`) via `member_credit` while awaiting restock. | `SupplyChainAgent` reports `qty_available=0` + `next_restock_date`, and `CrossDomainCoordinator` links `O90001` with ledger debit `T00004` (`5,400`). |
| **DQ-008** | `cold_storage.csv` | Info | **`C02` (Niphad Agri Storage) has `free_quintal = 0`**. | `SupplyChainAgent` checks capacity first and automatically suggests nearest in-district facilities with space (`C01` Lasalgaon: `820 q` free @ `Rs 125/q/mo`). |

---

## 2. Knowledge Documents & Multimodal Assets (`knowledge/`, `images/`, `eval/`)

| ID | Asset | Severity | Problem Observed | How KisanVaani Handles It |
| --- | --- | --- | --- | --- |
| **DQ-009** | `drip_subsidy_circular_2025_scanned.pdf` | High | **Image-only scanned PDF** (`0` extractable text characters) with slight tilt/speckle noise, **superseded** on `2026-10-01` by `drip_subsidy_circular_2026.pdf`. RapidOCR raw output also misreads `"55,000"` as `"55,ooo"` / `"55,oo0"` and `"marginal"` as `"marginai"`. | Automated ingestion renders at 250 DPI via PyMuPDF, runs `RapidOCR`, applies post-OCR numeric/token normalization (`(?<=\d,)[oO0]{3} -> 000`), and marks `is_current=False` (`superseded_by=KB-SCH-DRIP-2026`). Superseded chunks are excluded unless a user explicitly queries April 2025 history. |
| **DQ-010** | `soybean_guide_hi.pdf` & `onion_storage_guide_mr.pdf` | Medium | **Devanagari PDF extraction artifacts**: missing spaces (`सोयाबीनफसलमार्गदर्शिका`), duplicate trailing glyphs (`रोगग`, `भृंगग`), and orphaned section numbers separated by blank lines (`2.\n\nपीला मोज़ेक`). | `_clean_devanagari_pdf_text()` repairs duplicate trailing glyphs, rejoins numbered headings to their titles, and ensures section-level chunking + dense embeddings (`paraphrase-multilingual-MiniLM-L12-v2`) retrieve cleanly across languages. |
| **DQ-011** | `knowledge/crops/` | High | **Intentional coverage gap**: zero turmeric disease guide exists even though farmers in Erode/Thanjavur grow turmeric. | `KnowledgeRetriever` detects absent crop coverage (`no_source=True`), blocks speculative LLM remedies, and escalates to a crop expert (`S101`/`S102`). |
| **DQ-012** | `eval/eval_questions.csv` & `images/quality_tests/` | Medium | Machine-drafted Tamil/Telugu prompts (`Q004, Q005, Q015, Q021, Q022, Q028, Q033, Q035`) and two intentional bad-photo traps (`leaf_too_dark.jpg` brightness `19.2`; `leaf_blurry.jpg` Laplacian var `0.5`). | Vision quality gate rejects dark/blurry photos (`ask_retake`) before any diagnosis; `eval/eval_questions_extended.csv` extends all 6 language cohorts (`en, hi, mr, te, ta, hi-en`) to >=10 questions each and evaluates 30 real spoken audio queries via Sarvam STT/TTS. |
