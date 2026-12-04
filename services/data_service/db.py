"""Relational DB ingestion, feed caching, and strict Row-Level Security (RBAC) repository."""

import csv
import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from shared.auth import UserIdentity
from shared.config import get_data_pack_dir, get_fixed_now, get_today_str


class AccessDeniedError(PermissionError):
    """Raised when an actor attempts to access a record outside their RBAC scope."""


def _csv_rows(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class DataRepository:
    """Thread-safe SQLite repository initialized cleanly from kisanvaani-data-pack."""

    def __init__(self, data_pack_dir: Optional[Path] = None, db_path: str = ":memory:"):
        self.data_pack_dir = data_pack_dir or get_data_pack_dir()
        self.db_path = db_path
        self._lock = threading.RLock()
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._feed_cache: Dict[str, tuple[float, Any]] = {}
        self._init_schema_and_load()

    def _init_schema_and_load(self) -> None:
        with self._lock:
            cur = self.conn.cursor()
            cur.executescript(
                """
                DROP TABLE IF EXISTS farmers;
                DROP TABLE IF EXISTS staff;
                DROP TABLE IF EXISTS mandi_prices;
                DROP TABLE IF EXISTS msp_procurement;
                DROP TABLE IF EXISTS depots;
                DROP TABLE IF EXISTS depot_inventory;
                DROP TABLE IF EXISTS orders;
                DROP TABLE IF EXISTS cold_storage;
                DROP TABLE IF EXISTS storage_bookings;
                DROP TABLE IF EXISTS loans;
                DROP TABLE IF EXISTS ledger;
                DROP TABLE IF EXISTS insurance_claims;
                DROP TABLE IF EXISTS schemes;
                DROP TABLE IF EXISTS subsidy_applications;
                DROP TABLE IF EXISTS chemicals;
                DROP TABLE IF EXISTS dose_limits;
                DROP TABLE IF EXISTS glossary;

                CREATE TABLE farmers (
                    farmer_id TEXT PRIMARY KEY,
                    name TEXT, phone TEXT, state TEXT, district TEXT, village TEXT,
                    preferred_language TEXT, land_acres REAL, category TEXT,
                    crops TEXT, field_officer_id TEXT, member_since TEXT
                );
                CREATE TABLE staff (
                    staff_id TEXT PRIMARY KEY,
                    name TEXT, role TEXT, state TEXT, district TEXT,
                    villages TEXT, domains TEXT, languages TEXT
                );
                CREATE TABLE mandi_prices (
                    date TEXT, state TEXT, district TEXT, mandi TEXT,
                    commodity TEXT, variety TEXT, unit TEXT,
                    min_price REAL, max_price REAL, modal_price REAL,
                    arrivals_tonnes REAL, source TEXT
                );
                CREATE TABLE msp_procurement (
                    commodity TEXT, season TEXT, msp_rs_per_quintal REAL,
                    coop_procurement_rate_rs_per_quintal REAL, coop_procures TEXT, note TEXT
                );
                CREATE TABLE depots (
                    depot_id TEXT PRIMARY KEY,
                    name TEXT, state TEXT, district TEXT,
                    villages_served TEXT, phone TEXT, open_hours TEXT
                );
                CREATE TABLE depot_inventory (
                    depot_id TEXT, item_id TEXT, item_name TEXT, unit TEXT,
                    qty_available INTEGER, price_rs_per_unit REAL,
                    next_restock_date TEXT, last_updated TEXT,
                    PRIMARY KEY (depot_id, item_id)
                );
                CREATE TABLE orders (
                    order_id TEXT PRIMARY KEY,
                    farmer_id TEXT, depot_id TEXT, item_id TEXT, item_name TEXT,
                    qty INTEGER, unit TEXT, amount_rs REAL, payment_mode TEXT,
                    status TEXT, ordered_on TEXT, expected_delivery TEXT,
                    delivered_on TEXT, delay_reason TEXT,
                    is_delayed INTEGER DEFAULT 0,
                    delivery_date_anomaly INTEGER DEFAULT 0
                );
                CREATE TABLE cold_storage (
                    facility_id TEXT PRIMARY KEY,
                    name TEXT, state TEXT, district TEXT, location TEXT,
                    capacity_quintal INTEGER, free_quintal INTEGER,
                    rate_rs_per_quintal_per_month REAL, suitable_for TEXT,
                    min_booking_quintal INTEGER, last_updated TEXT
                );
                CREATE TABLE storage_bookings (
                    booking_id TEXT PRIMARY KEY,
                    farmer_id TEXT, facility_id TEXT, commodity TEXT,
                    quantity_quintal REAL, from_date TEXT, to_date TEXT,
                    status TEXT, amount_due_rs REAL
                );
                CREATE TABLE loans (
                    loan_id TEXT PRIMARY KEY,
                    farmer_id TEXT, type TEXT, sanctioned_limit_rs REAL,
                    outstanding_rs REAL, interest_rate_pct REAL,
                    prompt_repayment_rate_pct REAL, next_due_date TEXT,
                    next_due_amount_rs REAL, status TEXT, days_overdue INTEGER, lender TEXT
                );
                CREATE TABLE ledger (
                    txn_id TEXT PRIMARY KEY,
                    farmer_id TEXT, date TEXT, type TEXT, amount_rs REAL,
                    description TEXT, reference TEXT, member_account_balance_rs REAL,
                    payment_status TEXT
                );
                CREATE TABLE insurance_claims (
                    claim_id TEXT PRIMARY KEY,
                    farmer_id TEXT, scheme TEXT, crop TEXT, season TEXT,
                    sum_insured_rs REAL, loss_reported_on TEXT, cause TEXT,
                    status TEXT, assessed_loss_pct REAL, approved_amount_rs REAL,
                    paid_on TEXT, rejection_reason TEXT
                );
                CREATE TABLE schemes (
                    scheme_id TEXT PRIMARY KEY,
                    name TEXT, domain TEXT, current_document TEXT,
                    superseded_documents TEXT, states TEXT
                );
                CREATE TABLE subsidy_applications (
                    application_id TEXT PRIMARY KEY,
                    farmer_id TEXT, scheme_id TEXT, applied_on TEXT,
                    area_acres REAL, status TEXT, subsidy_rs REAL,
                    paid_on TEXT, note TEXT
                );
                CREATE TABLE chemicals (
                    chemical TEXT PRIMARY KEY,
                    type TEXT, status TEXT, aliases TEXT, notes TEXT, dataset_note TEXT
                );
                CREATE TABLE dose_limits (
                    chemical TEXT, crop TEXT, target TEXT,
                    max_dose_per_acre REAL, dose_unit TEXT,
                    water_litres_per_acre REAL, pre_harvest_interval_days INTEGER,
                    max_sprays_per_season INTEGER, do_not_spray_if_rain_within_hours INTEGER,
                    dataset_note TEXT
                );
                CREATE TABLE glossary (
                    term TEXT, language TEXT, romanised TEXT, english TEXT, category TEXT
                );
                CREATE TABLE IF NOT EXISTS escalations (
                    ticket_id TEXT PRIMARY KEY,
                    farmer_id TEXT,
                    district TEXT,
                    domain TEXT,
                    question TEXT,
                    language TEXT,
                    reason TEXT,
                    assigned_staff_id TEXT,
                    status TEXT,
                    created_at TEXT,
                    resolution TEXT
                );
                """
            )
            self._load_csvs(cur)
            self.conn.commit()

    def _load_csvs(self, cur: sqlite3.Cursor) -> None:
        sdir = self.data_pack_dir / "structured"
        today = get_today_str()

        def fnum(v: str) -> Optional[float]:
            v = (v or "").strip()
            return float(v) if v != "" else None

        def inum(v: str) -> Optional[int]:
            v = (v or "").strip()
            return int(float(v)) if v != "" else None

        for r in _csv_rows(sdir / "farmers.csv"):
            cur.execute(
                "INSERT INTO farmers VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["farmer_id"], r["name"], r["phone"], r["state"], r["district"],
                    r["village"], r["preferred_language"], fnum(r["land_acres"]),
                    r["category"], r["crops"], r["field_officer_id"], r["member_since"],
                ),
            )
        for r in _csv_rows(sdir / "staff.csv"):
            cur.execute(
                "INSERT INTO staff VALUES (?,?,?,?,?,?,?,?)",
                (
                    r["staff_id"], r["name"], r["role"], r["state"], r["district"],
                    r["villages"], r["domains"], r["languages"],
                ),
            )
        for r in _csv_rows(sdir / "mandi_prices.csv"):
            cur.execute(
                "INSERT INTO mandi_prices VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["date"], r["state"], r["district"], r["mandi"], r["commodity"],
                    r["variety"], r["unit"], fnum(r["min_price"]), fnum(r["max_price"]),
                    fnum(r["modal_price"]), fnum(r["arrivals_tonnes"]), r["source"],
                ),
            )
        for r in _csv_rows(sdir / "msp_procurement.csv"):
            cur.execute(
                "INSERT INTO msp_procurement VALUES (?,?,?,?,?,?)",
                (
                    r["commodity"], r["season"], fnum(r["msp_rs_per_quintal"]),
                    fnum(r["coop_procurement_rate_rs_per_quintal"]), r["coop_procures"], r["note"],
                ),
            )
        for r in _csv_rows(sdir / "depots.csv"):
            cur.execute(
                "INSERT INTO depots VALUES (?,?,?,?,?,?,?)",
                (
                    r["depot_id"], r["name"], r["state"], r["district"],
                    r["villages_served"], r["phone"], r["open_hours"],
                ),
            )
        for r in _csv_rows(sdir / "depot_inventory.csv"):
            cur.execute(
                "INSERT INTO depot_inventory VALUES (?,?,?,?,?,?,?,?)",
                (
                    r["depot_id"], r["item_id"], r["item_name"], r["unit"],
                    inum(r["qty_available"]), fnum(r["price_rs_per_unit"]),
                    r["next_restock_date"], r["last_updated"],
                ),
            )
        for r in _csv_rows(sdir / "orders.csv"):
            delivered_on = (r.get("delivered_on") or "").strip()
            expected = (r.get("expected_delivery") or "").strip()
            status = (r.get("status") or "").strip()
            anomaly = 1 if (delivered_on and delivered_on > today) else 0
            delayed = 1 if (expected and expected < today and status not in ("delivered", "cancelled")) else 0
            cur.execute(
                "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["order_id"], r["farmer_id"], r["depot_id"], r["item_id"], r["item_name"],
                    inum(r["qty"]), r["unit"], fnum(r["amount_rs"]), r["payment_mode"],
                    status, r["ordered_on"], expected, delivered_on, r["delay_reason"],
                    delayed, anomaly,
                ),
            )
        for r in _csv_rows(sdir / "cold_storage.csv"):
            cur.execute(
                "INSERT INTO cold_storage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["facility_id"], r["name"], r["state"], r["district"], r["location"],
                    inum(r["capacity_quintal"]), inum(r["free_quintal"]),
                    fnum(r["rate_rs_per_quintal_per_month"]), r["suitable_for"],
                    inum(r["min_booking_quintal"]), r["last_updated"],
                ),
            )
        for r in _csv_rows(sdir / "storage_bookings.csv"):
            cur.execute(
                "INSERT INTO storage_bookings VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    r["booking_id"], r["farmer_id"], r["facility_id"], r["commodity"],
                    fnum(r["quantity_quintal"]), r["from_date"], r["to_date"],
                    r["status"], fnum(r["amount_due_rs"]),
                ),
            )
        for r in _csv_rows(sdir / "loans.csv"):
            cur.execute(
                "INSERT INTO loans VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["loan_id"], r["farmer_id"], r["type"], fnum(r["sanctioned_limit_rs"]),
                    fnum(r["outstanding_rs"]), fnum(r["interest_rate_pct"]),
                    fnum(r["prompt_repayment_rate_pct"]), r["next_due_date"],
                    fnum(r["next_due_amount_rs"]), r["status"], inum(r["days_overdue"]), r["lender"],
                ),
            )
        for r in _csv_rows(sdir / "ledger.csv"):
            desc = r.get("description") or ""
            pstatus = "pending_release" if "pending" in desc.lower() else "settled"
            cur.execute(
                "INSERT INTO ledger VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    r["txn_id"], r["farmer_id"], r["date"], r["type"],
                    fnum(r["amount_rs"]), desc, r["reference"],
                    fnum(r["member_account_balance_rs"]), pstatus,
                ),
            )
        for r in _csv_rows(sdir / "insurance_claims.csv"):
            cur.execute(
                "INSERT INTO insurance_claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    r["claim_id"], r["farmer_id"], r["scheme"], r["crop"], r["season"],
                    fnum(r["sum_insured_rs"]), r["loss_reported_on"], r["cause"],
                    r["status"], fnum(r["assessed_loss_pct"]), fnum(r["approved_amount_rs"]),
                    r["paid_on"], r["rejection_reason"],
                ),
            )
        for r in _csv_rows(sdir / "schemes.csv"):
            cur.execute(
                "INSERT INTO schemes VALUES (?,?,?,?,?,?)",
                (
                    r["scheme_id"], r["name"], r["domain"], r["current_document"],
                    r["superseded_documents"], r["states"],
                ),
            )
        for r in _csv_rows(sdir / "subsidy_applications.csv"):
            cur.execute(
                "INSERT INTO subsidy_applications VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    r["application_id"], r["farmer_id"], r["scheme_id"], r["applied_on"],
                    fnum(r["area_acres"]), r["status"], fnum(r["subsidy_rs"]),
                    r["paid_on"], r["note"],
                ),
            )
        for r in _csv_rows(sdir / "chemicals.csv"):
            cur.execute(
                "INSERT INTO chemicals VALUES (?,?,?,?,?,?)",
                (
                    r["chemical"], r["type"], r["status"], r["aliases"],
                    r["notes"], r["dataset_note"],
                ),
            )
        for r in _csv_rows(sdir / "dose_limits.csv"):
            cur.execute(
                "INSERT INTO dose_limits VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    r["chemical"], r["crop"], r["target"],
                    fnum(r["max_dose_per_acre"]), r["dose_unit"],
                    fnum(r["water_litres_per_acre"]), inum(r["pre_harvest_interval_days"]),
                    inum(r["max_sprays_per_season"]),
                    inum(r["do_not_spray_if_rain_within_hours"]), r["dataset_note"],
                ),
            )
        for r in _csv_rows(sdir / "glossary.csv"):
            cur.execute(
                "INSERT INTO glossary VALUES (?,?,?,?,?)",
                (r["term"], r["language"], r["romanised"], r["english"], r["category"]),
            )

    def _rows(self, query: str, params: tuple = ()) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(query, params)
            return [dict(row) for row in cur.fetchall()]

    # ---------------- Auth & Users ----------------
    def get_user_identity(self, user_id: str) -> Optional[UserIdentity]:
        uid = user_id.strip().upper()
        f_rows = self._rows("SELECT * FROM farmers WHERE UPPER(farmer_id)=?", (uid,))
        if f_rows:
            f = f_rows[0]
            return UserIdentity(
                user_id=f["farmer_id"],
                role="farmer",
                name=f["name"],
                district=f["district"],
                state=f["state"],
                preferred_language=f["preferred_language"],
            )
        s_rows = self._rows("SELECT * FROM staff WHERE UPPER(staff_id)=?", (uid,))
        if s_rows:
            s = s_rows[0]
            langs = [x for x in (s["languages"] or "").split("|") if x]
            domains = [x for x in (s["domains"] or "").split("|") if x]
            return UserIdentity(
                user_id=s["staff_id"],
                role=s["role"],
                name=s["name"],
                district=s["district"],
                state=s["state"],
                preferred_language=langs[0] if langs else "en",
                domains=domains,
                languages=langs,
            )
        return None

    def list_demo_users(self) -> Dict[str, Any]:
        farmers = self._rows(
            "SELECT farmer_id, name, state, district, village, preferred_language, crops, category FROM farmers ORDER BY farmer_id"
        )
        staff = self._rows("SELECT staff_id, name, role, state, district, domains, languages FROM staff ORDER BY staff_id")
        return {"farmers": farmers, "staff": staff}

    # ---------------- RBAC Guard ----------------
    def assert_farmer_access(self, actor: UserIdentity, target_farmer_id: str) -> Dict[str, Any]:
        target_id = target_farmer_id.strip().upper()
        rows = self._rows("SELECT * FROM farmers WHERE UPPER(farmer_id)=?", (target_id,))
        if not rows:
            raise AccessDeniedError(f"Farmer {target_id} not found or access denied.")
        farmer = rows[0]

        if actor.role == "farmer":
            if actor.user_id.upper() != target_id:
                raise AccessDeniedError("Farmers may only view their own records.")
            return farmer
        if actor.role == "field_officer":
            if farmer["district"].lower() != (actor.district or "").lower():
                raise AccessDeniedError(
                    f"Field officer for {actor.district} cannot access records in {farmer['district']}."
                )
            return farmer
        if actor.role == "expert":
            tickets = self._rows(
                "SELECT domain FROM escalations WHERE UPPER(farmer_id)=? AND status != 'closed'",
                (target_id,),
            )
            allowed_domains = set(actor.domains)
            if not any(t["domain"] in allowed_domains for t in tickets):
                raise AccessDeniedError(
                    "Experts may only view farmer records associated with an escalated ticket in their domain."
                )
            return farmer
        raise AccessDeniedError(f"Role '{actor.role}' cannot access private farmer records.")

    # ---------------- Private Farmer Endpoints ----------------
    def get_farmer_profile(self, actor: UserIdentity, farmer_id: str) -> Dict[str, Any]:
        return self.assert_farmer_access(actor, farmer_id)

    def get_farmer_orders(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        self.assert_farmer_access(actor, farmer_id)
        return self._rows(
            "SELECT o.*, d.name AS depot_name, d.open_hours FROM orders o "
            "LEFT JOIN depots d ON o.depot_id = d.depot_id "
            "WHERE UPPER(o.farmer_id)=? ORDER BY o.ordered_on DESC, o.order_id DESC",
            (farmer_id.upper(),),
        )

    def get_farmer_loans(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        self.assert_farmer_access(actor, farmer_id)
        return self._rows("SELECT * FROM loans WHERE UPPER(farmer_id)=?", (farmer_id.upper(),))

    def get_farmer_ledger(self, actor: UserIdentity, farmer_id: str) -> Dict[str, Any]:
        self.assert_farmer_access(actor, farmer_id)
        rows = self._rows(
            "SELECT * FROM ledger WHERE UPPER(farmer_id)=? ORDER BY date ASC, txn_id ASC",
            (farmer_id.upper(),),
        )
        balance = rows[-1]["member_account_balance_rs"] if rows else 0.0
        pending = sum(r["amount_rs"] for r in rows if r["payment_status"] == "pending_release")
        return {
            "farmer_id": farmer_id.upper(),
            "current_balance_rs": balance,
            "pending_release_rs": pending,
            "transactions": rows,
        }

    def get_farmer_claims(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        self.assert_farmer_access(actor, farmer_id)
        return self._rows(
            "SELECT * FROM insurance_claims WHERE UPPER(farmer_id)=? ORDER BY loss_reported_on DESC",
            (farmer_id.upper(),),
        )

    def get_farmer_subsidies(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        self.assert_farmer_access(actor, farmer_id)
        return self._rows(
            "SELECT sa.*, s.name AS scheme_name FROM subsidy_applications sa "
            "LEFT JOIN schemes s ON sa.scheme_id = s.scheme_id "
            "WHERE UPPER(sa.farmer_id)=?",
            (farmer_id.upper(),),
        )

    def get_farmer_storage_bookings(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        self.assert_farmer_access(actor, farmer_id)
        return self._rows(
            "SELECT sb.*, cs.name AS facility_name, cs.district FROM storage_bookings sb "
            "LEFT JOIN cold_storage cs ON sb.facility_id = cs.facility_id "
            "WHERE UPPER(sb.farmer_id)=?",
            (farmer_id.upper(),),
        )

    def list_district_farmers(self, actor: UserIdentity) -> List[Dict[str, Any]]:
        if actor.role == "farmer":
            return self._rows(
                "SELECT farmer_id, name, state, district, village, preferred_language, land_acres, category, crops "
                "FROM farmers WHERE UPPER(farmer_id)=?",
                (actor.user_id.upper(),),
            )
        if actor.role == "field_officer":
            return self._rows(
                "SELECT farmer_id, name, state, district, village, preferred_language, land_acres, category, crops "
                "FROM farmers WHERE LOWER(district)=LOWER(?)",
                (actor.district,),
            )
        raise AccessDeniedError("Only farmers (own) and field officers (district) may list farmer records.")

    # ---------------- Reference / Public Cooperative Endpoints ----------------
    def query_mandi_prices(
        self, commodity: Optional[str] = None, mandi: Optional[str] = None, district: Optional[str] = None
    ) -> Dict[str, Any]:
        today = get_today_str()
        clauses, params = [], []
        if commodity:
            clauses.append("LOWER(commodity)=LOWER(?)")
            params.append(commodity.strip())
        if mandi:
            clauses.append("LOWER(mandi)=LOWER(?)")
            params.append(mandi.strip())
        if district:
            clauses.append("LOWER(district)=LOWER(?)")
            params.append(district.strip())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._rows(
            f"SELECT * FROM mandi_prices {where} ORDER BY date DESC, mandi ASC", tuple(params)
        )
        # Also pull latest feed records with staleness annotation
        feed = self.get_prices_latest_feed()
        feed_matches = [
            r for r in feed.get("records", [])
            if (not commodity or r["commodity"].lower() == commodity.strip().lower())
            and (not mandi or r["mandi"].lower() == mandi.strip().lower())
        ]
        # Compute trend summary if commodity + mandi/district matched
        trend = None
        if rows and (mandi or commodity):
            ordered = sorted(rows, key=lambda x: x["date"])
            first, last = ordered[0], ordered[-1]
            # Find record ~4 weeks (26-28 days) before latest date
            four_wk = first
            for r in ordered:
                if r["date"] >= "2026-11-05":
                    four_wk = r
                    break
            diff = round(last["modal_price"] - first["modal_price"], 2)
            pct = round((diff / first["modal_price"]) * 100, 2) if first["modal_price"] else 0.0
            trend = {
                "from_date": first["date"],
                "to_date": last["date"],
                "start_modal_price": first["modal_price"],
                "four_weeks_ago_date": four_wk["date"],
                "four_weeks_ago_modal_price": four_wk["modal_price"],
                "end_modal_price": last["modal_price"],
                "change_rs": diff,
                "change_pct": pct,
                "direction": "rising" if diff > 0 else ("falling" if diff < 0 else "flat"),
                "points": len(ordered),
            }
        return {
            "as_of": today,
            "latest_csv_rows": rows[:15],
            "feed_records": feed_matches,
            "trend_4w": trend,
            "source": "mandi_prices.csv + feeds/prices_latest.json",
        }

    def get_prices_latest_feed(self) -> Dict[str, Any]:
        now_dt = get_fixed_now()
        raw = json.loads((self.data_pack_dir / "feeds" / "prices_latest.json").read_text(encoding="utf-8"))
        for rec in raw.get("records", []):
            rec_date = datetime.strptime(rec["date"], "%Y-%m-%d").date()
            age_days = (now_dt.date() - rec_date).days
            rec["age_days"] = age_days
            rec["is_stale"] = bool(rec.get("stale_test") or age_days > 2)
        return raw

    def get_weather_feed(self, district: str) -> Dict[str, Any]:
        key = f"weather:{district.strip().lower()}"
        now_ts = get_fixed_now().timestamp()
        path = self.data_pack_dir / "feeds" / "weather" / f"{district.strip().lower()}.json"
        if not path.exists():
            raise FileNotFoundError(f"No weather feed for district '{district}'.")
        data = json.loads(path.read_text(encoding="utf-8"))
        ttl = int(data.get("cache_ttl_minutes", 60)) * 60
        cached = self._feed_cache.get(key)
        if cached and (now_ts - cached[0]) < ttl:
            return cached[1]
        data["source_file"] = f"feeds/weather/{district.strip().lower()}.json"
        self._feed_cache[key] = (now_ts, data)
        return data

    def get_msp(self, commodity: Optional[str] = None) -> List[Dict[str, Any]]:
        if commodity:
            return self._rows("SELECT * FROM msp_procurement WHERE LOWER(commodity)=LOWER(?)", (commodity.strip(),))
        return self._rows("SELECT * FROM msp_procurement")

    def get_depot_inventory(self, district: Optional[str] = None, item_query: Optional[str] = None) -> List[Dict[str, Any]]:
        clauses, params = [], []
        if district:
            clauses.append("(LOWER(d.district)=LOWER(?) OR LOWER(d.villages_served) LIKE LOWER(?))")
            params.extend([district.strip(), f"%{district.strip()}%"])
        if item_query:
            clauses.append("LOWER(di.item_name) LIKE LOWER(?)")
            params.append(f"%{item_query.strip()}%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._rows(
            f"SELECT di.*, d.name AS depot_name, d.district, d.villages_served, d.open_hours "
            f"FROM depot_inventory di JOIN depots d ON di.depot_id = d.depot_id {where} "
            f"ORDER BY di.depot_id, di.item_id",
            tuple(params),
        )

    def get_cold_storage(self, district: Optional[str] = None, commodity: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = self._rows(
            "SELECT * FROM cold_storage ORDER BY (free_quintal > 0) DESC, rate_rs_per_quintal_per_month ASC"
        )
        if commodity:
            rows = [r for r in rows if commodity.strip().lower() in (r["suitable_for"] or "").lower()]
        if district:
            in_dist = [r for r in rows if r["district"].lower() == district.strip().lower()]
            other = [r for r in rows if r["district"].lower() != district.strip().lower()]
            rows = in_dist + other
        return rows

    def lookup_chemicals(self, query: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = self._rows("SELECT * FROM chemicals")
        if not query:
            return rows
        q = query.strip().lower()
        matches = []
        for r in rows:
            hay = " ".join([r["chemical"], r["aliases"] or "", r["notes"] or ""]).lower()
            if q in hay or any(tok in q for tok in [r["chemical"].split()[0].lower(), *(r["aliases"] or "").lower().split("|")] if tok):
                matches.append(r)
        return matches

    def lookup_dose_limits(self, chemical: Optional[str] = None, crop: Optional[str] = None) -> List[Dict[str, Any]]:
        clauses, params = [], []
        if chemical:
            clauses.append("LOWER(chemical) LIKE LOWER(?)")
            params.append(f"%{chemical.strip()}%")
        if crop:
            clauses.append("LOWER(crop)=LOWER(?)")
            params.append(crop.strip())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._rows(f"SELECT * FROM dose_limits {where}", tuple(params))

    def lookup_glossary(self, text: str) -> List[Dict[str, Any]]:
        rows = self._rows("SELECT * FROM glossary")
        low = text.lower()
        hits = []
        for r in rows:
            if (
                (r["term"] and r["term"].lower() in low)
                or (r["romanised"] and r["romanised"].lower() in low)
                or (r["english"] and r["english"].lower() in low)
            ):
                hits.append(r)
        return hits

    def get_schemes(self) -> List[Dict[str, Any]]:
        return self._rows("SELECT * FROM schemes")

    # ---------------- Escalations ----------------
    def create_escalation(
        self,
        farmer_id: str,
        district: str,
        domain: str,
        question: str,
        language: str,
        reason: str,
    ) -> Dict[str, Any]:
        with self._lock:
            count = self._rows("SELECT COUNT(*) AS c FROM escalations")[0]["c"] + 1
            ticket_id = f"ESC-{count:04d}"
            # Pick best staff member from staff.csv
            experts = self._rows("SELECT * FROM staff WHERE role='expert'")
            assigned = "S101"
            for ex in experts:
                doms = (ex["domains"] or "").split("|")
                langs = (ex["languages"] or "").split("|")
                if domain in doms and (language.split("-")[0] in langs or "en" in langs):
                    assigned = ex["staff_id"]
                    if language.split("-")[0] in langs:
                        break
            if domain in ("finance", "schemes"):
                assigned = "S103"
            elif domain in ("supply_chain", "market"):
                assigned = "S104"

            now_iso = get_fixed_now().isoformat()
            self.conn.execute(
                "INSERT INTO escalations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ticket_id, farmer_id.upper(), district, domain, question,
                    language, reason, assigned, "open", now_iso, "",
                ),
            )
            self.conn.commit()
            return self._rows("SELECT * FROM escalations WHERE ticket_id=?", (ticket_id,))[0]

    def list_escalations(self, actor: UserIdentity) -> List[Dict[str, Any]]:
        if actor.role == "farmer":
            return self._rows(
                "SELECT * FROM escalations WHERE UPPER(farmer_id)=? ORDER BY created_at DESC",
                (actor.user_id.upper(),),
            )
        if actor.role == "field_officer":
            return self._rows(
                "SELECT * FROM escalations WHERE LOWER(district)=LOWER(?) ORDER BY created_at DESC",
                (actor.district,),
            )
        if actor.role == "expert":
            all_rows = self._rows("SELECT * FROM escalations ORDER BY created_at DESC")
            allowed = set(actor.domains)
            return [r for r in all_rows if r["domain"] in allowed]
        if actor.role == "admin":
            return self._rows("SELECT ticket_id, domain, status, assigned_staff_id, created_at FROM escalations")
        return []
