"""
Identity hand-off from the HRMS / ESS app.

PROVISIONAL: built as a signed-JWT hand-off so the flow can be tested and
security-reviewed before the mechanism is finally agreed with AcmeHR.
Self-contained in this package so it can be adapted or removed cleanly.

Permanent regardless of which hand-off is chosen: session.py, /auth/session,
/auth/logout and GET /api/kpi/me. Under the alternative opaque-reference design
only verify_handoff_token() changes — everything downstream is unchanged.

Temporary: dev_mint.py, a local stand-in for the HRMS minter.
"""
