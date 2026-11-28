"""Mandated screening statements (exact wording from the product specification).

These sentences deliberately name the conclusions VerifyAI must never draw, in order to deny
them ("does not establish that a document is ... fraudulent"). They live in this one module, which
the product-boundary test allowlists; no other source file may use that vocabulary.
"""

from __future__ import annotations

NO_SUSPICIOUS_INDICATORS = (
    "No suspicious indicators were detected by the automated checks performed. This does not "
    "establish that the document is authentic."
)
SUSPICIOUS_INDICATORS = (
    "One or more automated checks identified characteristics requiring human review. This does "
    "not establish that the document is fraudulent."
)
SCREENING_DISCLAIMER = (
    "VerifyAI performs automated preliminary screening of candidate-provided information and "
    "documents. Automated findings identify potential inconsistencies or suspicious "
    "characteristics requiring human review. They do not establish that a document is authentic, "
    "original, fraudulent or officially verified. No government, issuer or authoritative "
    "verification service was used for this analysis."
)

# Mandated wording after a QR code or barcode is decoded (Phase 5).
QR_DECODED_STATEMENT = "QR code decoded. No authoritative issuer verification was performed."
