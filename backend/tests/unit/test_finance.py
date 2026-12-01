"""Finance engine (spec 10.1): hero fixtures, properties, and a numpy-financial cross-check."""

from decimal import Decimal

import numpy_financial as npf
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.finance.calc import FinanceInputs, compute, unrounded_payment

D = Decimal


@pytest.mark.parametrize(
    ("products", "term", "amount", "payment", "total"),
    [
        ("0", 60, "28000.00", "566.40", "33984.00"),  # v1
        ("3300.00", 60, "31300.00", "633.15", "37989.25"),  # v2
        ("3300.00", 72, "31300.00", "547.26", "39402.96"),  # v3
    ],
)
def test_hero_deal_dt_10482(products: str, term: int, amount: str, payment: str, total: str) -> None:
    r = compute(
        FinanceInputs(
            vehicle_price=D("34000.00"), products_total=D(products), down_payment=D("6000.00"),
            apr=D("7.900"), term_months=term, book_value=D("34000.00"),
        )
    )  # fmt: skip
    assert r.amount_financed == D(amount)
    assert r.monthly_payment == D(payment)
    assert r.total_of_payments == D(total)
    assert r.finance_charge == D(total) - D(amount)


def test_hero_v3_ltv_and_strings() -> None:
    r = compute(FinanceInputs(D("34000.00"), products_total=D("3300.00"), down_payment=D("6000.00"),
                              apr=D("7.9"), term_months=72, book_value=D("34000.00")))  # fmt: skip
    assert r.ltv == D("0.9206")
    assert r.as_strings() == {
        "sales_tax": "0.00", "amount_financed": "31300.00", "monthly_payment": "547.26",
        "total_of_payments": "39402.96", "finance_charge": "8102.96", "ltv": "0.9206",
    }  # fmt: skip


def test_tax_fees_trade_and_zero_rate() -> None:
    r = compute(
        FinanceInputs(
            vehicle_price=D("30000.00"), fees_total=D("85.00"), tax_rate=D("10.000"), products_total=D("1000.00"),
            down_payment=D("2000.00"), trade_acv=D("5000.00"), trade_payoff=D("6000.00"), apr=D("0"), term_months=60,
        )
    )  # fmt: skip
    # 30000 + 85 + 3000 tax + 1000 - 2000 - (5000 - 6000) = 33085
    assert r.sales_tax == D("3000.00")
    assert r.amount_financed == D("33085.00")
    assert r.monthly_payment == D("551.42")
    assert r.total_of_payments == D("33085.00")
    assert r.finance_charge == D("0.00")


def test_no_terms_means_no_payment() -> None:
    r = compute(FinanceInputs(D("34000.00"), down_payment=D("6000.00")))
    assert r.amount_financed == D("28000.00")
    assert r.monthly_payment is None and r.total_of_payments is None


def test_invalid_terms() -> None:
    with pytest.raises(ValueError):
        unrounded_payment(D("1000"), D("5"), 0)
    with pytest.raises(ValueError):
        unrounded_payment(D("1000"), D("-1"), 12)


loans = st.tuples(
    st.decimals(min_value=D("1000"), max_value=D("150000"), places=2, allow_nan=False, allow_infinity=False),
    # Realistic retail APRs. Near 0% the cent rounding makes "longer term costs more" untrue by design.
    st.decimals(min_value=D("0.500"), max_value=D("29.990"), places=3, allow_nan=False, allow_infinity=False),
    st.integers(min_value=6, max_value=96),
)


@settings(max_examples=300)
@given(loans)
def test_matches_numpy_financial_within_one_cent(loan: tuple[Decimal, Decimal, int]) -> None:
    principal, apr, n = loan
    r = compute(FinanceInputs(principal, apr=apr, term_months=n))
    reference = -npf.pmt(float(apr) / 1200, n, float(principal))
    assert r.monthly_payment is not None
    assert abs(float(r.monthly_payment) - reference) <= 0.01


@settings(max_examples=300)
@given(loans)
def test_payment_properties(loan: tuple[Decimal, Decimal, int]) -> None:
    principal, apr, n = loan
    r = compute(FinanceInputs(principal, apr=apr, term_months=n))
    assert r.monthly_payment is not None and r.total_of_payments is not None and r.finance_charge is not None
    assert r.finance_charge > 0  # positive rate: you pay back more than you borrow
    assert r.total_of_payments >= r.amount_financed
    longer = compute(FinanceInputs(principal, apr=apr, term_months=n + 12))
    assert longer.monthly_payment is not None and longer.total_of_payments is not None
    assert longer.monthly_payment < r.monthly_payment  # a longer term lowers the payment
    assert longer.total_of_payments > r.total_of_payments  # but costs more in total
    pricier = compute(FinanceInputs(principal, apr=apr + D("1"), term_months=n))
    assert pricier.monthly_payment is not None and pricier.monthly_payment >= r.monthly_payment
