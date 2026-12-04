"""FastAPI microservice for structured tables, feeds, RBAC enforcement, and escalations."""

import os
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from shared.auth import UserIdentity, issue_token, verify_token
from shared.config import get_data_pack_dir
from services.data_service.audit import run_data_quality_audit
from services.data_service.db import AccessDeniedError, DataRepository

app = FastAPI(title="KisanVaani Data Service", version="1.0.0")

_db_path = os.environ.get("SQLITE_PATH", str(get_data_pack_dir().parent.parent / ".local_state" / "kisanvaani.db"))
repo = DataRepository(data_pack_dir=get_data_pack_dir(), db_path=_db_path)


def require_actor(authorization: Optional[str] = Header(default=None)) -> UserIdentity:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    identity = verify_token(token)
    if not identity:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return identity


class LoginRequest(BaseModel):
    user_id: str


class EscalationRequest(BaseModel):
    farmer_id: str
    district: str = ""
    domain: str
    question: str
    language: str = "en"
    reason: str


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "service": "data-service"}


@app.post("/auth/login")
def login(req: LoginRequest) -> Dict[str, Any]:
    identity = repo.get_user_identity(req.user_id)
    if not identity:
        raise HTTPException(status_code=404, detail=f"Unknown user_id: {req.user_id}")
    token = issue_token(identity)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": identity.user_id,
            "role": identity.role,
            "name": identity.name,
            "district": identity.district,
            "state": identity.state,
            "preferred_language": identity.preferred_language,
            "domains": identity.domains,
        },
    }


@app.get("/auth/demo-users")
def demo_users() -> Dict[str, Any]:
    return repo.list_demo_users()


@app.get("/data/quality-report")
def data_quality_report() -> Dict[str, Any]:
    return run_data_quality_audit(repo.data_pack_dir)


@app.get("/mandi/prices")
def mandi_prices(commodity: Optional[str] = None, mandi: Optional[str] = None, district: Optional[str] = None) -> Dict[str, Any]:
    return repo.query_mandi_prices(commodity=commodity, mandi=mandi, district=district)


@app.get("/msp")
def msp(commodity: Optional[str] = None) -> Dict[str, Any]:
    return {"records": repo.get_msp(commodity=commodity), "source": "msp_procurement.csv"}


@app.get("/weather/{district}")
def weather(district: str) -> Dict[str, Any]:
    try:
        return repo.get_weather_feed(district)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/depots/inventory")
def depot_inventory(district: Optional[str] = None, item: Optional[str] = None) -> Dict[str, Any]:
    return {"records": repo.get_depot_inventory(district=district, item_query=item), "source": "depot_inventory.csv"}


@app.get("/cold-storage")
def cold_storage(district: Optional[str] = None, commodity: Optional[str] = None) -> Dict[str, Any]:
    return {"records": repo.get_cold_storage(district=district, commodity=commodity), "source": "cold_storage.csv"}


@app.get("/chemicals/lookup")
def chemicals(q: Optional[str] = None) -> Dict[str, Any]:
    return {"records": repo.lookup_chemicals(q), "source": "chemicals.csv"}


@app.get("/dose-limits/lookup")
def dose_limits(chemical: Optional[str] = None, crop: Optional[str] = None) -> Dict[str, Any]:
    return {"records": repo.lookup_dose_limits(chemical=chemical, crop=crop), "source": "dose_limits.csv"}


@app.get("/glossary/lookup")
def glossary(text: str) -> Dict[str, Any]:
    return {"matches": repo.lookup_glossary(text), "source": "glossary.csv"}


@app.get("/schemes")
def schemes() -> Dict[str, Any]:
    return {"records": repo.get_schemes(), "source": "schemes.csv"}


@app.get("/farmers")
def list_farmers(actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        return {"farmers": repo.list_district_farmers(actor)}
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/farmer/{farmer_id}/profile")
def farmer_profile(farmer_id: str, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        return repo.get_farmer_profile(actor, farmer_id)
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/farmer/{farmer_id}/orders")
def farmer_orders(farmer_id: str, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        return {"orders": repo.get_farmer_orders(actor, farmer_id), "source": "orders.csv"}
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/farmer/{farmer_id}/loans")
def farmer_loans(farmer_id: str, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        return {"loans": repo.get_farmer_loans(actor, farmer_id), "source": "loans.csv"}
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/farmer/{farmer_id}/ledger")
def farmer_ledger(farmer_id: str, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        res = repo.get_farmer_ledger(actor, farmer_id)
        res["source"] = "ledger.csv"
        return res
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/farmer/{farmer_id}/claims")
def farmer_claims(farmer_id: str, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        return {"claims": repo.get_farmer_claims(actor, farmer_id), "source": "insurance_claims.csv"}
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/farmer/{farmer_id}/subsidies")
def farmer_subsidies(farmer_id: str, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        return {"subsidies": repo.get_farmer_subsidies(actor, farmer_id), "source": "subsidy_applications.csv"}
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/farmer/{farmer_id}/storage-bookings")
def farmer_storage_bookings(farmer_id: str, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    try:
        return {"bookings": repo.get_farmer_storage_bookings(actor, farmer_id), "source": "storage_bookings.csv"}
    except AccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.post("/escalations")
def create_escalation(req: EscalationRequest, actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    return repo.create_escalation(
        farmer_id=req.farmer_id or actor.user_id,
        district=req.district or actor.district,
        domain=req.domain,
        question=req.question,
        language=req.language,
        reason=req.reason,
    )


@app.get("/escalations")
def list_escalations(actor: UserIdentity = Depends(require_actor)) -> Dict[str, Any]:
    return {"tickets": repo.list_escalations(actor)}
