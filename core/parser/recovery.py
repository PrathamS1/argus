"""Layout recovery for uploads whose section structure was lost (typically PDF extraction).

Applied by the product only, and only when the normal parse finds little structure. The benchmark
uses `parse_agreement` directly, so its frozen parser output is unaffected.
"""

from __future__ import annotations

import re

from .agreement_parser import _normalize_text, parse_agreement
from .models import ParsedAgreement

_SECTION_SIGN_RE = re.compile(r"§+\s*(?=\d)")
_PAREN_HEADING_RE = re.compile(r"(?m)^([ \t]*)(\d{1,4})\)[ \t]+(?=[A-Z\"])")
_INLINE_HEADING_RE = re.compile(
    r"(?<=[.;:])\s+(?=(?:(?:Section|Clause|Article|SECTION|ARTICLE)\s+)?\d{1,4}(?:\.\d{1,2})?\.\s+"
    r"[A-Z][A-Za-z,'/&\- ]{2,60}\.\s)"
)


def structure_warning(parsed: ParsedAgreement) -> str | None:
    """Explain in plain words when a parse gives the graph little to work with."""
    if len(parsed.sections) <= 1:
        return (
            "No numbered sections were recognised, so links between sections are unavailable. "
            "Answers rely on text search only."
        )
    if not parsed.defined_terms and not parsed.cross_references:
        return (
            "No defined terms or cross-references were recognised, so the graph adds no links. "
            "Answers rely on text search only."
        )
    return None


def recover_layout(raw_text: str) -> str:
    """Normalise section signs, `1)` headings and headings that lost their line breaks."""
    text = _normalize_text(raw_text)
    text = _SECTION_SIGN_RE.sub("Section ", text)
    text = _PAREN_HEADING_RE.sub(r"\1\2. ", text)
    return _INLINE_HEADING_RE.sub("\n\n", text)


def parse_uploaded_agreement(raw_text: str, agreement_id: str) -> tuple[ParsedAgreement, bool]:
    """Parse an upload, retrying with layout recovery when that finds more structure."""
    parsed = parse_agreement(raw_text, agreement_id=agreement_id, extended_numbering=True)
    recovered_text = recover_layout(raw_text)
    if recovered_text == _normalize_text(raw_text):
        return parsed, False
    recovered = parse_agreement(recovered_text, agreement_id=agreement_id, extended_numbering=True)

    def links(p: ParsedAgreement) -> int:
        return len(p.sections) + len(p.cross_references) + len(p.defined_terms)

    return (recovered, True) if links(recovered) > links(parsed) else (parsed, False)
