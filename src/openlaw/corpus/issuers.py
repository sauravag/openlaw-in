"""The body that issued a regulator instrument, named in full.

Regulator instruments in `acts_india_v1` carry their issuer only as a code
(`department`, e.g. `trib-cat`); their titles often do not say it ("211
Procedure Rules 1987" is the Central Administrative Tribunal's). Shown that
rule for a question about the Debts Recovery Tribunal, a model presented it
as the DRT's own. The full name travels with the chunk so the model, the
API and the citation all say who made the rule.

An explicit map, not inference: a code this map does not know gives no
name, never a guess. Every code in the corpus is listed (checked by test).
"""

from __future__ import annotations

from typing import Any

ISSUERS: dict[str, str] = {
    "cbic": "Central Board of Indirect Taxes and Customs",
    "cpcb": "Central Pollution Control Board",
    "dfs": "Department of Financial Services",
    "dgft": "Directorate General of Foreign Trade",
    "irdai": "Insurance Regulatory and Development Authority of India",
    "law-commission": "Ministry of Law and Justice",
    "mca": "Ministry of Corporate Affairs",
    "moefcc": "Ministry of Environment, Forest and Climate Change",
    "rbi": "Reserve Bank of India",
    "sebi": "Securities and Exchange Board of India",
    "trai": "Telecom Regulatory Authority of India",
    "trib-aptel": "Appellate Tribunal for Electricity",
    "trib-cat": "Central Administrative Tribunal",
    "trib-gst-aar": "GST Authority for Advance Ruling",
    "trib-ibbi": "Insolvency and Bankruptcy Board of India",
    "trib-tdsat": "Telecom Disputes Settlement and Appellate Tribunal",
}


def issuer_name(payload: dict[str, Any]) -> str | None:
    """The full name of a regulator instrument's issuer, or None."""
    if payload.get("category") != "regulatory":
        return None
    return ISSUERS.get(str(payload.get("department") or "").strip().lower())
