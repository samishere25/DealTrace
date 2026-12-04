"""Suggested fixes for pre-sign warnings. Written by people, one per active rule card, with a fallback by category.
No model writes these: the guard must give the same advice every time for the same warning."""

from __future__ import annotations

BY_RULE: dict[str, str] = {
    "CA.CARS.LOWER_PAYMENT_WARNING": (
        "Give the written warning that lower monthly payments often increase the total paid, together with the payment "
        "comparison, or take the lower-payment comparison off the menu."
    ),
    "CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE": (
        "Disclose the total of payments in writing next to the monthly payment before the customer accepts the terms."
    ),
    "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE": (
        "Give the written disclosure that add-ons are not required and the vehicle can be bought without them."
    ),
    "CA.CARS.THREE_DAY_CANCEL_NOTICE": "Provide the separate '3-Day Right to Cancel' document before signing.",
    "CA.CARS.VSC_VOID_PREEXISTING": (
        "Remove the service contract, or offer one that does not exclude this vehicle's known conditions."
    ),
    "CA.CARS.CAT_MARKING_NO_CONVERTER": "Remove the catalytic-converter marking: this vehicle has no converter.",
    "CA.CARS.NITROGEN_LOW_PURITY": "Remove the nitrogen fill, or use a fill that meets the required purity.",
    "CA.CARS.PAINT_PROTECTION_VOIDS_WARRANTY": "Remove the surface protection: it would void the paint warranty.",
    "CA.CARS.EV_OIL_CHANGE": "Remove the oil-change plan: the vehicle is electric.",
    "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED": (
        "Add every product before the terms are accepted, each with written or electronic consent recorded."
    ),
    "DT.POLICY.DUPLICATE_COVERAGE": "Keep only one of the products that give the same coverage.",
    "DT.POLICY.FEE_AFTER_PRICE_ACCEPTED": "Remove the fee, or have the customer accept the price again with it.",
    "DT.POLICY.GAP_NO_POSSIBLE_PAYOUT": "Remove GAP: with these terms the loan never exceeds the vehicle's value.",
    "DT.POLICY.RATE_UP_AFTER_APPROVAL": (
        "Keep the approved APR, or record the reason and have the customer accept the new terms."
    ),
    "DT.POLICY.PAYMENT_MASKING": (
        "Keep the original term, or show the customer how much more the longer term costs in total."
    ),
    "DT.POLICY.RATE_CHANGE_NO_REASON": "Record a reason code for the APR or term change.",
    "DT.POLICY.VSC_WARRANTY_OVERLAP": (
        "Start the service contract when the factory warranty ends, or price it for the months it actually adds."
    ),
}

BY_CATEGORY: dict[str, str] = {
    "disclosure": "Present the missing disclosure in writing before the customer accepts the terms.",
    "add_on": "Remove the add-on or correct its terms before the customer accepts.",
    "financing": "Revert the financing change, or record why it was made and have the customer accept it.",
    "pricing": "Revert the price change, or have the customer accept the new price.",
    "records": "Record the missing reason code.",
    "cancellation": "Provide the cancellation notice before signing.",
}


def suggested_fix(rule_key: str, category: str) -> str:
    return (
        BY_RULE.get(rule_key)
        or BY_CATEGORY.get(category)
        or "Resolve this before the customer accepts the terms."
    )
