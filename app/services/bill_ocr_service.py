from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any, Dict, List, Optional

import requests
from pydantic import BaseModel, Field, ValidationError

from config import Config
from app.services.llm_orchestrator import run_with_timeout
from app.services.product_matching import ProductMatchingEngine
from app.utils.decimal_math import to_money, to_qty

logger = logging.getLogger(__name__)


class OCRLineSchema(BaseModel):
    product_hint: str = Field(min_length=1)
    quantity: float = Field(gt=0)
    unit: Optional[str] = "pc"
    unit_cost_price: Optional[float] = Field(default=None, gt=0)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)


class OCRBillSchema(BaseModel):
    supplier_name: Optional[str] = None
    lines: List[OCRLineSchema] = Field(default_factory=list)


def _infer_doc_mime(filename: Optional[str]) -> str:
    fn = (filename or "").lower()
    if fn.endswith(".pdf"):
        return "application/pdf"
    if fn.endswith(".png"):
        return "image/png"
    if fn.endswith(".webp"):
        return "image/webp"
    return "image/jpeg"


class BillOCRProvider(ABC):
    name: str = "base"

    @abstractmethod
    def extract(self, file_bytes: bytes, filename: Optional[str] = None) -> Dict[str, Any]:
        raise NotImplementedError


class GeminiMultimodalOCRProvider(BillOCRProvider):
    name = "gemini"

    def extract(self, file_bytes: bytes, filename: Optional[str] = None) -> Dict[str, Any]:
        gemini_key = getattr(Config, "GEMINI_API_KEY", None)
        if not gemini_key or gemini_key.startswith("mock") or gemini_key == "mock_key_for_dev":
            raise RuntimeError("GEMINI_API_KEY not configured")

        from google import genai
        from google.genai import types

        mime = _infer_doc_mime(filename)
        model_chain = Config.get_model_chain(
            getattr(Config, "GEMINI_EXTRACTION_MODEL", None),
            getattr(Config, "GEMINI_EXTRACTION_FALLBACK_MODELS", None),
        )
        prompt = (
            "Extract distributor purchase bill line items (product_hint, quantity, unit, unit_cost_price, confidence) "
            "and supplier_name into structured JSON matching OCRBillSchema. Never invent missing numbers."
        )
        timeout_sec = min(8.0, float(getattr(Config, "STT_TIMEOUT_SECONDS", 8.0)))
        client = genai.Client(api_key=gemini_key)
        doc_part = types.Part.from_bytes(data=file_bytes, mime_type=mime)

        last_err = None
        for m in model_chain:
            try:
                resp = run_with_timeout(
                    lambda mdl=m: client.models.generate_content(
                        model=mdl,
                        contents=[doc_part, prompt],
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=OCRBillSchema,
                        ),
                    ),
                    timeout_seconds=timeout_sec,
                )
                if getattr(resp, "text", None):
                    parsed = json.loads(resp.text.strip())
                    validated = OCRBillSchema.model_validate(parsed)
                    return validated.model_dump()
            except (json.JSONDecodeError, ValidationError, Exception) as err:
                last_err = err
                logger.warning("Gemini OCR (%s) notice: %s", m, err)
        raise RuntimeError(f"Gemini OCR failed: {last_err}")


class SarvamDocumentOCRProvider(BillOCRProvider):
    name = "sarvam"
    API_URL = "https://api.sarvam.ai/parse/document-extract"

    def extract(self, file_bytes: bytes, filename: Optional[str] = None) -> Dict[str, Any]:
        sarvam_key = getattr(Config, "SARVAM_API_KEY", None)
        if not sarvam_key or sarvam_key.startswith("mock"):
            raise RuntimeError("SARVAM_API_KEY not configured")

        mime = _infer_doc_mime(filename)
        timeout_sec = min(8.0, float(getattr(Config, "STT_TIMEOUT_SECONDS", 8.0)))
        resp = requests.post(
            self.API_URL,
            headers={"api-subscription-key": sarvam_key},
            files={"file": (filename or "bill.jpg", file_bytes, mime)},
            timeout=timeout_sec,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Sarvam OCR HTTP {resp.status_code}")
        body = resp.json() or {}
        validated = OCRBillSchema.model_validate(body)
        return validated.model_dump()


class BillOCRService:
    """
    X4 Bill-Photo Extraction Service (Phase 2 / P2-2):
    Always emits a non-mutating DRAFT stock-in payload for explicit OWNER confirmation (R-2),
    with timeouts and graceful manual-entry fallback on provider outage (R-9).
    """

    @staticmethod
    def get_provider(name: Optional[str] = None) -> BillOCRProvider:
        prov = (name or getattr(Config, "BILL_OCR_PROVIDER", "gemini") or "gemini").lower()
        if prov == "sarvam":
            return SarvamDocumentOCRProvider()
        return GeminiMultimodalOCRProvider()

    @staticmethod
    def extract_draft_lines(
        store_id: int,
        file_bytes: bytes,
        filename: Optional[str] = None,
        provider: Optional[BillOCRProvider] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        if not file_bytes or len(file_bytes) < 10:
            return {
                "status": "DRAFT",
                "requires_owner_confirmation": True,
                "manual_entry_required": True,
                "error": "EMPTY_FILE",
                "provider": "none",
                "latency_ms": 0,
                "supplier_name": None,
                "draft_lines": [],
            }

        prov = provider or BillOCRService.get_provider()
        try:
            raw_doc = prov.extract(file_bytes, filename=filename)
        except Exception as err:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            logger.warning("BillOCRService fallback triggered (%s): %s", prov.name, err)
            return {
                "status": "DRAFT",
                "requires_owner_confirmation": True,
                "manual_entry_required": True,
                "error": "OCR_UNAVAILABLE",
                "provider": prov.name,
                "latency_ms": latency_ms,
                "supplier_name": None,
                "draft_lines": [],
            }

        draft_lines = []
        for idx, line in enumerate(raw_doc.get("lines") or []):
            hint = line.get("product_hint", "")
            qty_dec = to_qty(line.get("quantity", 1))
            cost_raw = line.get("unit_cost_price")
            cost_dec = to_money(cost_raw) if cost_raw is not None else None
            match = ProductMatchingEngine.match_product(store_id=store_id, raw_text=hint)
            matched_prod = match.get("product") if match.get("matched") else None
            draft_lines.append(
                {
                    "line_no": idx + 1,
                    "product_hint": hint,
                    "matched_product_id": matched_prod.product_id if matched_prod else None,
                    "matched_product_name": matched_prod.name if matched_prod else None,
                    "quantity": qty_dec,
                    "unit": line.get("unit") or (matched_prod.unit if matched_prod else "pc"),
                    "unit_cost_price": cost_dec,
                    "confidence": Decimal(str(line.get("confidence", 0.8))).quantize(Decimal("0.01")),
                }
            )

        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "status": "DRAFT",
            "requires_owner_confirmation": True,
            "manual_entry_required": len(draft_lines) == 0,
            "error": None,
            "provider": prov.name,
            "latency_ms": latency_ms,
            "supplier_name": raw_doc.get("supplier_name"),
            "draft_lines": draft_lines,
        }
