"""Finance engine used by every amount in the dataset (Decimal, ROUND_HALF_UP, unrounded payment x term)."""
from decimal import Decimal, ROUND_HALF_UP, getcontext

getcontext().prec = 40
CENT = Decimal("0.01")


def D(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def money(x) -> Decimal:
    return D(x).quantize(CENT, rounding=ROUND_HALF_UP)


def payment_exact(principal, apr_pct, n_months: int) -> Decimal:
    """Unrounded level monthly payment. APR in percent (7.25 = 7.25%)."""
    p = D(principal)
    r = D(apr_pct) / Decimal(1200)
    if r == 0:
        return p / Decimal(n_months)
    return p * r / (1 - (1 + r) ** (-n_months))


def loan(principal, apr_pct, n_months: int) -> dict:
    """monthly_payment, total_of_payments (unrounded payment x term, rounded once), finance_charge."""
    pay = payment_exact(principal, apr_pct, n_months)
    total = money(pay * n_months)
    return {
        "monthly_payment": money(pay),
        "total_of_payments": total,
        "finance_charge": total - money(principal),
    }


def amount_financed(price, fees_total, sales_tax, products_total, down_payment, trade_acv=0, trade_payoff=0) -> Decimal:
    """price + fees + tax + products - down + negative equity (positive equity reduces the amount financed)."""
    net_trade = D(trade_acv) - D(trade_payoff)
    return money(D(price) + D(fees_total) + D(sales_tax) + D(products_total) - D(down_payment) - net_trade)


def balance_after(principal, apr_pct, n_months: int, m: int) -> float:
    """Remaining balance after m payments (float; used only by the GAP simulator)."""
    P = float(principal)
    r = float(apr_pct) / 1200.0
    pay = float(payment_exact(principal, apr_pct, n_months))
    if r == 0:
        return max(0.0, P - pay * m)
    g = (1 + r) ** m
    return max(0.0, P * g - pay * (g - 1) / r)


def vehicle_value(book, d1: float, dl: float, m: int) -> float:
    """Value m months after sale: first-year depreciation d1, later years dl."""
    b = float(book)
    return b * (1 - d1) ** (min(m, 12) / 12.0) * (1 - dl) ** (max(m - 12, 0) / 12.0)


def gap_max_payout(principal, apr_pct, n_months: int, book, d1: float, dl: float, cap_ltv: float = 1.5) -> Decimal:
    """GAP simulator: largest shortfall over the first 48 months, covered up to cap_ltv x value."""
    if book is None:
        return None
    best = 0.0
    for m in range(1, min(n_months, 48) + 1):
        v = vehicle_value(book, d1, dl, m)
        bal = balance_after(principal, apr_pct, n_months, m)
        best = max(best, min(bal, cap_ltv * v) - v)
    return money(max(best, 0.0))
