"""Hero deal DT-10482 as catalog events (frontend docs/DATA.md; times are Oct 20, 2026 in UTC, PDT = UTC-7).

v1 price agreed: $28,000.00 over 60 months -> $566.40, total $33,984.00
v2 + GAP $900.00 + service contract $2,400.00 -> $31,300.00, 60 months -> $633.15, total $37,989.25
v3 term 60 -> 72 months -> $547.26, total $39,402.96
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

HERO_DEALER_ID = "0193a000-0000-7000-8000-0000000000d1"
SHA = "b019fb68f34898cb14399b60996c4fa938a8976bfd5f85806bb23f6d1fef61f4"


def _t(hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(2026, 10, 20, hh, mm, ss, tzinfo=UTC)


def hero_events(dealer_id: str = HERO_DEALER_ID) -> list[tuple[str, dict[str, Any], datetime]]:
    return [
        ("DEAL_CREATED", {"dealer_id": dealer_id, "deal_number": "DT-10482", "channel": "showroom",
                          "salesperson_ref": "SP-05"}, _t(16, 31, 12)),
        ("CUSTOMER_ATTACHED", {"customer_initials": "MA", "state_code": "CA"}, _t(16, 36, 40)),
        ("VEHICLE_SELECTED", {"vin": "SYNHR2KLMA0010482", "year": 2026, "make": "Toyota", "model": "RAV4",
                              "trim": "XLE", "condition": "new", "odometer": 12, "gvwr_lbs": 4400,
                              "msrp": "35900.00", "book_value": "34000.00",
                              "manufacturer_warranty": {"months": 36, "miles": 36000,
                                                        "in_service_date": "2026-10-20"}}, _t(16, 52, 5)),
        ("PRICE_QUOTED", {"vehicle_price": "34000.00", "fees": [], "total_price": "34000.00"}, _t(17, 2, 18)),
        ("PRICE_ACCEPTED", {"vehicle_price": "34000.00", "fees": [], "total_price": "34000.00",
                            "acceptance_method": "e_signature"}, _t(17, 5)),
        ("FINANCE_TERMS_PROPOSED", {"apr": "7.900", "term_months": 60, "down_payment": "6000.00",
                                    "lender_ref": "PCCU"}, _t(17, 7, 30)),
        ("CREDIT_APP_SUBMITTED", {"lender_refs": ["PCCU"]}, _t(17, 12, 10)),
        ("LENDER_DECISION", {"lender_ref": "PCCU", "decision": "approved", "buy_rate": "7.900",
                             "max_amount": "40000.00", "max_term": 84, "conditions": []}, _t(17, 20)),
        ("DISCLOSURE_PRESENTED", {"disclosure_type": "itemized_price", "version": "v1", "acknowledged": True},
         _t(17, 28, 20)),
        ("TERMS_ACCEPTED", {"total_price": "34000.00", "product_ids": [], "apr": "7.900", "term_months": 60,
                            "monthly_payment": "566.40", "acceptance_method": "e_signature"}, _t(17, 30)),
        ("PRODUCT_MENU_PRESENTED", {"options": [
            {"product_type": "VSC", "price": "2400.00", "term_months": 72},
            {"product_type": "GAP", "price": "900.00", "term_months": 72},
            {"product_type": "APPEARANCE", "price": "799.00", "term_months": 60},
            {"product_type": "MAINTENANCE", "price": "949.00", "term_months": 36},
            {"product_type": "TIRE_WHEEL", "price": "849.00", "term_months": 60},
            {"product_type": "THEFT", "price": "349.00", "term_months": 60}],
            "payment_options": []}, _t(17, 38, 45)),
        ("PRODUCT_ADDED", {"product_id": "P-900001", "product_type": "GAP", "provider": "ShieldPoint",
                           "price": "900.00", "dealer_cost": "297.00", "term_months": 72,
                           "coverage": {"max_benefit": "50000.00"},
                           "consent": {"method": "e_signature", "captured_at": "2026-10-20T17:40:00Z"}},
         _t(17, 40)),
        ("PRODUCT_ADDED", {"product_id": "P-900002", "product_type": "VSC", "provider": "DriveCare",
                           "price": "2400.00", "dealer_cost": "1320.00", "term_months": 72, "term_miles": 75000,
                           "consent": {"method": "e_signature", "captured_at": "2026-10-20T17:40:50Z"}},
         _t(17, 40, 50)),
        ("PRODUCT_DECLINED", {"product_type": "APPEARANCE"}, _t(17, 41, 30)),
        ("PRODUCT_DECLINED", {"product_type": "MAINTENANCE"}, _t(17, 42)),
        ("PRODUCT_DECLINED", {"product_type": "TIRE_WHEEL"}, _t(17, 42, 40)),
        ("PRODUCT_DECLINED", {"product_type": "THEFT"}, _t(17, 43, 10)),
        ("TERM_CHANGED", {"from": 60, "to": 72, "reason_code": None}, _t(17, 55)),
        ("DOCUMENT_ATTACHED", {"doc_type": "buyers_order", "doc_sha256": SHA, "signed": True}, _t(18, 0, 15)),
        ("DOCUMENT_ATTACHED", {"doc_type": "retail_installment_contract", "doc_sha256": SHA, "signed": True},
         _t(18, 2, 15)),
        ("DOCUMENT_ATTACHED", {"doc_type": "gap_contract", "doc_sha256": SHA, "signed": True}, _t(18, 4, 15)),
        ("DOCUMENT_ATTACHED", {"doc_type": "service_contract", "doc_sha256": SHA, "signed": True}, _t(18, 6, 15)),
        ("CONTRACT_SIGNED", {"contract_date": "2026-10-20", "final_terms": {
            "apr": "7.900", "term_months": 72, "amount_financed": "31300.00", "monthly_payment": "547.26",
            "products": ["P-900001", "P-900002"]}}, _t(18, 10)),
    ]  # fmt: skip
