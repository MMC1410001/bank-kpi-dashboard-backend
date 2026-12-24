"""
Static module settings (disclaimer/footnote/labels).

Wording is not finalised, so it lives here and is served to the frontend rather
than hardcoded in React. A config module, not a DB table: Phase 1 has no admin
UI to edit a row through.
"""
from __future__ import annotations

MODULE_SETTINGS: dict = {
    "disclaimer_text": (
        "The incentive shown is for reference purpose only. "
        "It may differ from the final release."
    ),
    "accrued_footnote": "Payable after meeting the eligibility criteria.",
    "accrued_label": "Incentive Accrued",
    "pdf_link_label": "View Incentive Structure (PDF)",
    # Placeholder only — GET /api/settings overrides this with
    # routers.structure.pdf_is_new(), which derives it from the PDF's mtime.
    "pdf_is_new": False,
    # Shown only when NOT eligible. {cases}/{lakhs} are filled from the KPI row
    # (eligibility_criteria_cases / _lakhs); all other wording + units are
    # client-editable here without a frontend rebuild. Keep the two placeholders.
    "eligibility_criteria_template": "Eligibility criteria: {cases} Cases and {lakhs} lakhs",
}
