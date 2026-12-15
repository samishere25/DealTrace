"""Net refund exposure: findings that point at the same dollars are counted once."""

from __future__ import annotations

from decimal import Decimal as D

from app.review.exposure import Claim, net_exposure, pool_of

# The hero deal DT-10482: five open findings, $27,324.88 as a plain sum.
HERO = [
    Claim("F-2292", "state.products_total", D("3300.00")),  # GAP + service contract added after the terms
    Claim("F-2293", "computed.total_of_payments_change_since_v1", D("5418.96")),  # term stretched
    Claim("F-2294", "computed.finance_charge", D("8102.96")),  # term changed without a reason
    Claim("F-2295", "products[VSC].price", D("2400.00")),  # service contract inside the warranty
    Claim("F-2584", "computed.finance_charge", D("8102.96")),  # lower payment without the warning
]


def test_the_hero_deal_counts_each_dollar_once() -> None:
    out = net_exposure(HERO)
    assert out.upper_bound == D("27324.88")
    assert out.net == D("11402.96")  # $3,300 of products + the $8,102.96 finance charge
    pools = {p.pool: p for p in out.pools}
    assert pools["products"].amount == D("3300.00") and pools["products"].findings == ["F-2292", "F-2295"]
    assert pools["finance_charge"].findings == ["F-2294", "F-2584"] and pools["finance_charge"].counted
    assert not pools["payment_change"].counted  # covered by products + finance charge


def test_products_are_a_union_and_the_total_covers_them() -> None:
    gap, vsc = Claim("F-1", "products[GAP].price", D("900")), Claim("F-2", "products[VSC].price", D("2400"))
    again = Claim("F-3", "products[VSC].price", D("2400"))
    assert net_exposure([gap, vsc, again]).net == D("3300.00")
    assert net_exposure([gap, Claim("F-4", "state.products_total", D("3300"))]).net == D("3300.00")


def test_a_larger_payment_change_replaces_products_and_finance() -> None:
    out = net_exposure([Claim("F-1", "computed.total_of_payments_change_since_v1", D("9000")),
                        Claim("F-2", "products[GAP].price", D("900"))])  # fmt: skip
    assert out.net == D("9000.00") and out.upper_bound == D("9900.00")


def test_other_pools_add_and_unknown_paths_are_never_dropped() -> None:
    out = net_exposure([
        Claim("F-1", "state.fees_total", D("85")), Claim("F-2", "state.fees_total", D("85")),
        Claim("F-3", "state.vehicle_price", D("18000")), Claim("F-4", "state.something_new", D("10")),
        Claim("F-5", None, D("5")), Claim("F-6", "computed.finance_charge", D("0")),
    ])  # fmt: skip
    assert out.net == D("18100.00")
    assert pool_of("state.something_new") == "other:state.something_new" and pool_of(None) == "other"


def test_no_findings_is_zero() -> None:
    out = net_exposure([])
    assert out.net == D("0.00") and out.upper_bound == D("0.00") and out.pools == []
