"""Money helpers: Pakistani-office style amounts ("24,810/-") and amounts in words.

All arithmetic in the app goes through here so totals are never typed by hand.
"""
from __future__ import annotations

import math
import re

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
         "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
         "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def to_number(value) -> float:
    """Parse '1,654/-', 'Rs. 1654', '1654.50', 1654 -> float. Empty, NaN (blank table cell) -> 0."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else 0.0
    s = str(value).strip()
    s = re.sub(r"(?i)rs\.?", "", s).replace("/-", "").replace(",", "").strip()
    if not s:
        return 0.0
    try:
        x = float(s)
    except ValueError:
        return 0.0
    return x if math.isfinite(x) else 0.0


def _below_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(f"{_ONES[n // 100]} Hundred")
        n %= 100
    if n >= 20:
        t = _TENS[n // 10]
        parts.append(f"{t}-{_ONES[n % 10]}" if n % 10 else t)
    elif n > 0:
        parts.append(_ONES[n])
    return " ".join(parts)


def int_to_words(n: int) -> str:
    """International system, the style used in your samples:
    103480 -> 'One Hundred Three Thousand Four Hundred Eighty'."""
    if n == 0:
        return "Zero"
    words = []
    for value, name in ((1_000_000_000, "Billion"), (1_000_000, "Million"), (1_000, "Thousand")):
        if n >= value:
            words.append(f"{_below_thousand(n // value)} {name}")
            n %= value
    if n:
        words.append(_below_thousand(n))
    return " ".join(words)


def amount_in_words(amount) -> str:
    """24810 -> 'Rupees Twenty-Four Thousand Eight Hundred Ten Only'."""
    rupees, paisa = divmod(int(round(to_number(amount) * 100)), 100)
    text = f"Rupees {int_to_words(rupees)}"
    if paisa:
        text += f" and Paisa {int_to_words(paisa)}"
    return text + " Only"


def fmt(amount) -> str:
    """24810 -> '24,810/-'   1654.5 -> '1,654.50/-'"""
    amt = to_number(amount)
    if abs(amt - round(amt)) < 0.005:
        return f"{int(round(amt)):,}/-"
    return f"{amt:,.2f}/-"


def fmt_qty(n) -> str:
    """Zero-pads small whole numbers like the samples: 4 -> '04', 12 -> '12', 2.5 -> '2.5'."""
    x = to_number(n)
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):02d}"
    return f"{x:g}"
