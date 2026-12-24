"""
Pydantic response models — the API contract for the KPI screen.

Display-only: no KPI is computed here, every value is echoed from the stored
row. The passthrough/audit columns are deliberately absent from every model so
they can never reach the UI.
"""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


class KpiLatest(BaseModel):
    """One employee's newest KPI record, mirroring the KPI view. Values are
    pre-calculated upstream. Disbursement Achievement is REMOVED — do not
    reintroduce it."""
    ecode: str
    employee_name: str

    # `updated_date` drives "Updated as of" and is shown honestly even if the
    # client's file skipped this employee for several days.
    cycle_start_date: date
    cycle_end_date: date
    updated_date: date

    # KPI values — all direct passthrough, never computed here.
    insta_count: int = Field(ge=0)
    bl_non_doctor_count: int = Field(ge=0)
    disbursement_count: int = Field(ge=0)
    disbursement_value_lakhs: float = Field(ge=0)
    wirr_pct: float = Field(ge=0, le=20)
    incentive_per_lakh: int = Field(ge=0, le=600)
    # Raw rupees as stored; the frontend formats for display. Do not convert.
    incentive_accrued: float = Field(ge=0)

    # Eligibility + criteria. Both criteria fields are None when eligible —
    # only populated when is_incentive_eligible is False.
    is_incentive_eligible: bool
    eligibility_criteria_cases: int | None = Field(default=None, ge=0)
    eligibility_criteria_lakhs: int | None = Field(default=None, ge=0)


class ModuleSettings(BaseModel):
    """Text/labels served from config so the frontend never hardcodes them.
    Not a DB table: Phase 1 has no admin UI to edit a row through."""
    disclaimer_text: str
    accrued_footnote: str
    accrued_label: str
    pdf_link_label: str
    pdf_is_new: bool
    # Template for the not-eligible criteria line; frontend fills {cases}/{lakhs}.
    eligibility_criteria_template: str
