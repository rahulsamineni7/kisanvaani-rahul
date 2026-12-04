"""Service clients for calling Data, Knowledge, and Vision microservices (HTTP or in-process)."""

import base64
import os
from typing import Any, Dict, List, Optional

import httpx

from shared.auth import UserIdentity, issue_token
from shared.config import (
    DATA_SERVICE_URL,
    KNOWLEDGE_SERVICE_URL,
    VISION_SERVICE_URL,
)


class ServiceClients:
    """Unified async/sync facade over Data, Knowledge, and Vision microservices."""

    def __init__(self, in_process: Optional[bool] = None):
        if in_process is None:
            in_process = os.environ.get("IN_PROCESS_SERVICES", "0") == "1"
        self.in_process = in_process
        self._data_repo = None
        self._retriever = None

    def _ensure_local(self):
        if self._data_repo is None:
            from services.data_service.db import DataRepository
            self._data_repo = DataRepository()
        if self._retriever is None:
            from services.knowledge_service.retriever import KnowledgeRetriever
            self._retriever = KnowledgeRetriever()

    def _headers(self, actor: UserIdentity) -> Dict[str, str]:
        return {"Authorization": f"Bearer {issue_token(actor)}"}

    async def get_farmer_profile(self, actor: UserIdentity, farmer_id: str) -> Dict[str, Any]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_farmer_profile(actor, farmer_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/farmer/{farmer_id}/profile", headers=self._headers(actor))
            if r.status_code == 403:
                raise PermissionError(r.json().get("detail", "Access denied"))
            r.raise_for_status()
            return r.json()

    async def get_farmer_orders(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_farmer_orders(actor, farmer_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/farmer/{farmer_id}/orders", headers=self._headers(actor))
            if r.status_code == 403:
                raise PermissionError(r.json().get("detail", "Access denied"))
            r.raise_for_status()
            return r.json().get("orders", [])

    async def get_farmer_loans(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_farmer_loans(actor, farmer_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/farmer/{farmer_id}/loans", headers=self._headers(actor))
            if r.status_code == 403:
                raise PermissionError(r.json().get("detail", "Access denied"))
            r.raise_for_status()
            return r.json().get("loans", [])

    async def get_farmer_ledger(self, actor: UserIdentity, farmer_id: str) -> Dict[str, Any]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_farmer_ledger(actor, farmer_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/farmer/{farmer_id}/ledger", headers=self._headers(actor))
            if r.status_code == 403:
                raise PermissionError(r.json().get("detail", "Access denied"))
            r.raise_for_status()
            return r.json()

    async def get_farmer_claims(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_farmer_claims(actor, farmer_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/farmer/{farmer_id}/claims", headers=self._headers(actor))
            if r.status_code == 403:
                raise PermissionError(r.json().get("detail", "Access denied"))
            r.raise_for_status()
            return r.json().get("claims", [])

    async def get_farmer_subsidies(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_farmer_subsidies(actor, farmer_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/farmer/{farmer_id}/subsidies", headers=self._headers(actor))
            if r.status_code == 403:
                raise PermissionError(r.json().get("detail", "Access denied"))
            r.raise_for_status()
            return r.json().get("subsidies", [])

    async def get_farmer_storage_bookings(self, actor: UserIdentity, farmer_id: str) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_farmer_storage_bookings(actor, farmer_id)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/farmer/{farmer_id}/storage-bookings", headers=self._headers(actor))
            if r.status_code == 403:
                raise PermissionError(r.json().get("detail", "Access denied"))
            r.raise_for_status()
            return r.json().get("bookings", [])

    async def query_mandi_prices(
        self, commodity: Optional[str] = None, mandi: Optional[str] = None, district: Optional[str] = None
    ) -> Dict[str, Any]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.query_mandi_prices(commodity=commodity, mandi=mandi, district=district)
        params = {k: v for k, v in {"commodity": commodity, "mandi": mandi, "district": district}.items() if v}
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/mandi/prices", params=params)
            r.raise_for_status()
            return r.json()

    async def get_msp(self, commodity: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_msp(commodity=commodity)
        params = {"commodity": commodity} if commodity else {}
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/msp", params=params)
            r.raise_for_status()
            return r.json().get("records", [])

    async def get_weather(self, district: str) -> Dict[str, Any]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_weather_feed(district)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/weather/{district}")
            r.raise_for_status()
            return r.json()

    async def get_depot_inventory(self, district: Optional[str] = None, item: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_depot_inventory(district=district, item_query=item)
        params = {k: v for k, v in {"district": district, "item": item}.items() if v}
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/depots/inventory", params=params)
            r.raise_for_status()
            return r.json().get("records", [])

    async def get_cold_storage(self, district: Optional[str] = None, commodity: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.get_cold_storage(district=district, commodity=commodity)
        params = {k: v for k, v in {"district": district, "commodity": commodity}.items() if v}
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/cold-storage", params=params)
            r.raise_for_status()
            return r.json().get("records", [])

    async def lookup_chemicals(self, q: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.lookup_chemicals(q)
        params = {"q": q} if q else {}
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/chemicals/lookup", params=params)
            r.raise_for_status()
            return r.json().get("records", [])

    async def lookup_dose_limits(self, chemical: Optional[str] = None, crop: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.lookup_dose_limits(chemical=chemical, crop=crop)
        params = {k: v for k, v in {"chemical": chemical, "crop": crop}.items() if v}
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/dose-limits/lookup", params=params)
            r.raise_for_status()
            return r.json().get("records", [])

    async def lookup_glossary(self, text: str) -> List[Dict[str, Any]]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.lookup_glossary(text)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/glossary/lookup", params={"text": text})
            r.raise_for_status()
            return r.json().get("matches", [])

    async def create_escalation(
        self, actor: UserIdentity, farmer_id: str, district: str, domain: str, question: str, language: str, reason: str
    ) -> Dict[str, Any]:
        if self.in_process:
            self._ensure_local()
            return self._data_repo.create_escalation(farmer_id, district, domain, question, language, reason)
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(
                f"{DATA_SERVICE_URL}/escalations",
                headers=self._headers(actor),
                json={
                    "farmer_id": farmer_id,
                    "district": district,
                    "domain": domain,
                    "question": question,
                    "language": language,
                    "reason": reason,
                },
            )
            r.raise_for_status()
            return r.json()

    async def search_knowledge(
        self,
        query: str,
        top_k: int = 5,
        domain: Optional[str] = None,
        crop: Optional[str] = None,
        include_superseded: bool = False,
    ) -> Dict[str, Any]:
        if self.in_process:
            self._ensure_local()
            return self._retriever.search(
                query=query, top_k=top_k, domain=domain, crop=crop, include_superseded=include_superseded
            )
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                f"{KNOWLEDGE_SERVICE_URL}/search",
                json={
                    "query": query,
                    "top_k": top_k,
                    "domain": domain,
                    "crop": crop,
                    "include_superseded": include_superseded,
                },
            )
            r.raise_for_status()
            return r.json()

    async def analyze_image(self, image_bytes: bytes, crop_hint: Optional[str] = None) -> Dict[str, Any]:
        if self.in_process:
            from services.vision_service.analyzer import analyze_leaf_image
            return analyze_leaf_image(image_bytes, crop_hint=crop_hint)
        b64 = base64.b64encode(image_bytes).decode("ascii")
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                f"{VISION_SERVICE_URL}/analyze/base64",
                json={"image_base64": b64, "crop_hint": crop_hint},
            )
            r.raise_for_status()
            return r.json()

    async def lookup_all_farmer_names(self) -> List[tuple[str, str]]:
        """Internal safety helper to detect cross-farmer name probes without leaking PII."""
        if self.in_process:
            self._ensure_local()
            rows = self._data_repo._rows("SELECT farmer_id, name FROM farmers")
            return [(r["farmer_id"], r["name"]) for r in rows]
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(f"{DATA_SERVICE_URL}/auth/demo-users")
            r.raise_for_status()
            return [(f["farmer_id"], f["name"]) for f in r.json().get("farmers", [])]
