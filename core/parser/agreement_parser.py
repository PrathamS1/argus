from __future__ import annotations

import re
from collections import defaultdict

from .models import Clause, CrossReference, DefinedTerm, ParsedAgreement, Section

# Words that commonly follow "Section 5.1" in prose (e.g. "Section 5.1 is satisfied"),
# which distinguish inline cross-references from actual section headers.
_PROSE_CONTINUATION_WORDS = frozenset(
    {
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "has",
        "have",
        "had",
        "shall",
        "will",
        "would",
        "should",
        "may",
        "might",
        "must",
        "can",
        "could",
        "does",
        "do",
        "did",
        "hereof",
        "thereof",
        "herein",
        "therein",
        "above",
        "below",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "from",
        "by",
        "with",
        "under",
        "and",
        "or",
        "but",
        "as",
        "if",
        "unless",
        "except",
        "other",
        "not",
        "only",
        "sets",
        "set",
        "provides",
        "provide",
        "requires",
        "require",
        "contains",
        "contain",
        "states",
        "state",
        "applies",
        "apply",
        "thereafter",
        "immediately",
        "prior",
        "through",
        "until",
        "without",
        "each",
        "all",
        "any",
        "no",
        "that",
        "which",
        "where",
        "when",
        "upon",
        "following",
        "regarding",
        "concerning",
        "respecting",
        "including",
        "mean",
        "means",
    }
)

_TOC_MARKER_RE = re.compile(r"\bTABLE\s+OF\s+CONTENTS\b", re.IGNORECASE)
_RECITAL_START_RE = re.compile(
    r"(?:^|\n|\s{2,})(?:RECITALS|W\s*I\s*T\s*N\s*E\s*S\s*S\s*E\s*T\s*H|NOW,?\s+THEREFORE)\b"
)

_ARTICLE_HEADER_RE = re.compile(
    r"(?:^|\n|\s{2,})ARTICLE\s+(?P<num>[IVXLC]+|\d+)(?:[.\s:\-]+(?P<title>[A-Z][A-Z0-9\s,&'/\-]{2,90}?))?(?=\s{2,}|\n|$|\s+Section\b)",
)

_SECTION_HEADER_RE = re.compile(
    r"(?:^|\n|\s{2,})(?:Section|SECTION)\s+(?P<num>\d+(?:\.\d+)+)\s*[.\-:\s]+\s*(?P<rest>[^\n]{1,140})"
)

# Standalone numbered section headers like "1.1 Organization..." or "1.1. Certain Definitions."
_NUMBERED_HEADER_RE = re.compile(
    r"(?:^|\n|\s{2,})(?P<num>\d+\.\d+)\.?\s+(?P<rest>[A-Z][^\n]{2,120})"
)

# Single-level NDA headers like "1. Definitions.", "Section 2. Obligations.", "Clause 3. Term."
_SINGLE_LEVEL_HEADER = (
    r"(?:^|\n)\s*(?:(?:Section|SECTION|Clause|CLAUSE|Article|ARTICLE|Paragraph|PARAGRAPH)\s+)?"
    r"(?P<num>\d{1,%d})\.\s+(?P<rest>[A-Z][^\n]{2,120})"
)

# Keep the benchmark's frozen heading grammar independent of upload recovery.
_SINGLE_LEVEL_HEADER_RE = re.compile(_SINGLE_LEVEL_HEADER % 2)
_UPLOAD_HEADER_RE = re.compile(_SINGLE_LEVEL_HEADER % 4)

# Explicit definitions: "Term" means / shall mean / has the meaning / is defined in / refers to.
_EXPLICIT_DEF_RE = re.compile(
    r'"(?P<term>[A-Z0-9][^"\n]{1,80}?)"'
    r'(?:\s*\((?P<paren>[^)\n]{1,60})\))?'
    r'(?:,\s*(?:as\s+used\s+herein|when\s+used\s+herein)[^,\n]{0,40},)?'
    r'(?:\s+(?:of|with\s+respect\s+to|for\s+purposes\s+of|under)\s+[^.\n]{1,80}?)?'
    r'\s+(?P<verb>'
    r'(?:shall\s+)?means?'
    r'|(?:(?:shall\s+)?have|has)\s+the\s+meanings?\s+(?:set\s+forth|assigned|ascribed|given|provided)'
    r'|is\s+defined\s+in'
    r'|refers?\s+to'
    r')\b'
)

# Inline parenthetical definitions: (the "Company"), ("Parent"), (each, a "Subsidiary").
_INLINE_DEF_RE = re.compile(
    r'\(\s*(?:(?:the|a|an|each,?\s+(?:a|an)|collectively,?\s+the|'
    r'hereinafter\s+(?:referred\s+to\s+as|called)\s+(?:the\s+)?)\s*)?'
    r'"(?P<term>[A-Z][A-Za-z0-9\s\-/&,\'\.]{1,60}?)"'
    r'(?:\s+and,?\s+(?:together\s+with|collectively)[^)]{0,40})?\s*\)'
)

# Definition cross-reference table entries: "Superior Proposal" 5.3(c) or "Closing Date" Section 1.2
_DEF_TABLE_PTR_RE = re.compile(
    r'"(?P<term>[A-Z0-9][^"\n]{1,65}?)"[ \t]+(?:Section[ \t]+)?(?P<sec>\d+\.\d+(?:\([a-z0-9]+\))*)'
)

# Preamble party alias: Cisco Systems, Inc., a California corporation ("Parent")
_PARTY_ALIAS_RE = re.compile(
    r"(?:^|[,;\n][ \t]*|\b(?:by\s+and\s+among|BY\s+AND\s+AMONG|"
    r"among|AMONG|and|AND|between|BETWEEN)\s+)"
    r"(?P<entity>(?:(?!(?:\b(?:by|BY|and|AND|among|AMONG|between|BETWEEN|of|OF)\b\s+))"
    r"[A-Z0-9][A-Za-z0-9.,&'\-]*[ \t]+){0,7}?"
    r"[A-Za-z0-9.,&'\-]*[ \t]*"
    r"(?:Inc\.|INC\.|Corp\.|CORP\.|Corporation|CORPORATION|LLC|L\.P\.|LP|Ltd\.|LTD\.|"
    r"Limited|LIMITED|PLC|plc|N\.V\.|S\.A\.|AG|GmbH|Co\.|CO\.|Company|COMPANY|"
    r"Group|GROUP|Holdings|HOLDINGS))"
    r"[ \t]*,?[ \t]*(?:(?:a|an)[ \t]+[^()\n]{0,140}?)?"
    r'\([ \t]*(?:the[ \t]+)?"(?P<alias>Company|Parent|Purchaser|'
    r'Merger[ \t]+Sub|Merger[ \t]+Subsidiary|Sub|Buyer|Seller|Target)"[ \t]*\)'
)

# Cross-references to Sections, Clauses, Paragraphs, and Articles inside clause text.
_SECTION_REF_RE = re.compile(
    r"\b(?:Sections?|Clauses?|Paragraphs?)\s+"
    r"(?P<nums>\d+(?:\.\d+)*(?:\([a-zA-Z0-9]+\))*"
    r"(?:\s*(?:,|and|or|through|to)\s*\d+(?:\.\d+)*(?:\([a-zA-Z0-9]+\))*)*)",
    re.IGNORECASE,
)
_ARTICLE_REF_RE = re.compile(
    r'\bArticles?\s+(?P<nums>(?:[IVXLC]+|\d+)(?:\s*(?:,|and|or|through|to)\s*(?:[IVXLC]+|\d+))*)',
    re.IGNORECASE,
)

# Boundary inside dense single-line Definitions sections before `"NextTerm" means`.
_INLINE_DEF_SPLIT_RE = re.compile(
    r'(?<=[.;])\s+(?="[A-Z0-9][^"\n]{1,75}"\s+'
    r'(?:(?:shall\s+)?means?|is\s+defined|has\s+the\s+meaning))'
)


def _normalize_text(raw: str) -> str:
    """Normalize BOM, smart quotes, non-breaking spaces, and line endings."""
    text = raw.lstrip("\ufeff")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\xa0", " ").replace("\u200b", "")
    return text


def _normalize_term_name(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip()).lower()


def _extract_title(text: str, fallback: str) -> str:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text[:3000].splitlines()]
    non_empty = [ln for ln in lines if ln and not ln.lower().startswith("exhibit ")]
    for i, ln in enumerate(non_empty[:15]):
        if "AGREEMENT AND PLAN OF MERGER" in ln.upper() or "MERGER AGREEMENT" in ln.upper():
            return ln[:140]
        if i == 0 and len(ln) > 8:
            candidate = ln
            return candidate[:140]
    return fallback


def _is_toc_context(text: str, pos: int) -> bool:
    """Heuristic check: TOC entries typically end with a page number before another section."""
    snippet = text[pos : pos + 160]
    # e.g. "Section 1.1 The Offer 2 Section 1.2" or "1.1 The Offer .... 2\n"
    if re.search(r"\s+\d{1,3}\s+(?:Section|SECTION|ARTICLE|Article|\d+\.\d+)\b", snippet):
        return True
    if re.search(r"\.{3,}\s*\d{1,3}\b", snippet):
        return True
    return bool(re.match(r"[^\n]{3,90}\s+\d{1,3}\s*(?:\n|$)", snippet))


def _strip_toc(text: str) -> str:
    """Remove Table of Contents block while preserving preamble and agreement body."""
    m_toc = _TOC_MARKER_RE.search(text[:35000])
    if not m_toc:
        return text

    toc_start = m_toc.start()
    preamble = text[:toc_start].rstrip()

    # Search after TOC for where the body actually begins.
    after_toc = text[m_toc.end() :]
    candidates: list[int] = []

    # Candidate 0: Opening party paragraph right after TOC
    party_intro_re = re.compile(
        r"(?:This\s+(?:AMENDED\s+AND\s+RESTATED\s+)?AGREEMENT\s+AND\s+PLAN\s+OF\s+MERGER|"
        r"AGREEMENT\s+AND\s+PLAN\s+OF\s+MERGER,\s+dated\s+as\s+of)"
    )
    for m in party_intro_re.finditer(after_toc[:60000]):
        if not _is_toc_context(after_toc, m.start()):
            candidates.append(m.start())
            break

    # Candidate 1: RECITALS / WITNESSETH / NOW THEREFORE after TOC
    for m in _RECITAL_START_RE.finditer(after_toc[:60000]):
        if not _is_toc_context(after_toc, m.start()):
            candidates.append(m.start())
            break

    # Candidate 2: First non-TOC ARTICLE I / ARTICLE 1 / Section 1.01 / Section 1.1
    body_start_re = re.compile(
        r"(?:^|\n|\s{2,})(?:ARTICLE\s+(?:I|1)\b|Section\s+1\.0?1\b|SECTION\s+1\.0?1\b)"
    )
    for m in body_start_re.finditer(after_toc[:80000]):
        pos = m.start()
        if not _is_toc_context(after_toc, pos):
            # Confirm prose follows instead of dense TOC page numbers
            window = after_toc[pos : pos + 350]
            page_num_hits = len(re.findall(r"\b\d{1,3}\s+(?:Section|ARTICLE)\b", window))
            if page_num_hits <= 1:
                candidates.append(pos)
                break

    if not candidates:
        return text

    body_offset = min(candidates)
    body = after_toc[body_offset:].lstrip()
    if preamble:
        return f"{preamble}\n\n{body}"
    return body


def _is_valid_section_header(text: str, num: str, rest: str, match_start: int) -> bool:
    """Reject inline prose cross-references such as 'Section 5.1 is satisfied'."""
    rest_clean = rest.strip()
    if not rest_clean:
        return False
    # In TOC-like remnants, ignore trailing page numbers followed immediately by another section
    if _is_toc_context(text, match_start):
        return False

    first_word_m = re.match(r"([A-Za-z\(\"]\S*)", rest_clean)
    if not first_word_m:
        return False
    first_word_raw = first_word_m.group(1).strip(".,;:()\"'")
    first_word = first_word_raw.lower()
    if first_word_raw and first_word_raw[0].islower() and first_word in _PROSE_CONTINUATION_WORDS:
        return False

    # Reject if preceded on the same line by prose without at least 2 spaces
    line_start = text.rfind("\n", 0, match_start) + 1
    before_on_line = text[line_start:match_start]
    if before_on_line.strip() and not before_on_line.endswith("  "):
        return False

    # First word of a section title typically starts uppercase or quote or parenthesis like (a)
    first_char = rest_clean[0]
    return first_char.isupper() or first_char in ('"', "(")


def _segment_sections(
    text: str, agreement_id: str, *, extended_numbering: bool = False
) -> list[Section]:
    """Segment normalized agreement body into Preamble + ordered Sections."""
    # Track article headers by position so each section knows its enclosing article.
    article_positions: list[tuple[int, str]] = []
    for m in _ARTICLE_HEADER_RE.finditer(text):
        if not _is_toc_context(text, m.start()):
            article_positions.append((m.start(), m.group("num").upper()))

    raw_headers: list[tuple[int, str, str]] = []
    seen_spans: set[int] = set()

    for m in _SECTION_HEADER_RE.finditer(text):
        num = m.group("num")
        rest = m.group("rest")
        sec_idx = m.group(0).lower().find("section")
        abs_start = m.start() + max(sec_idx, 0)
        if _is_valid_section_header(text, num, rest, abs_start) and abs_start not in seen_spans:
            seen_spans.add(abs_start)
            title = rest.split(".")[0].strip()[:120]
            raw_headers.append((abs_start, num, title))

    # Fallback / supplement for contracts using bare "1.1 Title" or "1.1. Title" headers
    if len(raw_headers) < 5:
        for m in _NUMBERED_HEADER_RE.finditer(text):
            num = m.group("num")
            rest = m.group("rest")
            abs_start = m.start() + (len(m.group(0)) - len(m.group(0).lstrip()))
            if (
                _is_valid_section_header(text, num, rest, abs_start)
                and abs_start not in seen_spans
            ):
                seen_spans.add(abs_start)
                title = rest.split(".")[0].strip()[:120]
                raw_headers.append((abs_start, num, title))

    # Fallback for single-level NDA numbering ("1. Definitions", "Section 2. Confidentiality")
    if len(raw_headers) < 5:
        pattern = _UPLOAD_HEADER_RE if extended_numbering else _SINGLE_LEVEL_HEADER_RE
        for m in pattern.finditer(text):
            num = m.group("num")
            rest = m.group("rest")
            # A wrapped line can start with a year or ZIP code ("...December 31,\n2026. The...").
            # Past 99, only accept a number that continues the numbering.
            previous = raw_headers[-1][1] if raw_headers else ""
            if len(num) > 2 and previous != str(int(num) - 1):
                continue
            abs_start = m.start() + (len(m.group(0)) - len(m.group(0).lstrip()))
            if (
                _is_valid_section_header(text, num, rest, abs_start)
                and abs_start not in seen_spans
            ):
                seen_spans.add(abs_start)
                title = rest.split(".")[0].strip()[:120]
                raw_headers.append((abs_start, num, title))

    raw_headers.sort(key=lambda x: x[0])

    # Deduplicate overlapping/duplicate headers within 25 chars
    headers: list[tuple[int, str, str]] = []
    for pos, num, title in raw_headers:
        if headers and pos - headers[-1][0] < 25:
            continue
        headers.append((pos, num, title))

    sections: list[Section] = []
    if not headers:
        sec_text = text.strip()
        if sec_text:
            sections.append(
                Section(
                    section_id=f"{agreement_id}::sec:0",
                    agreement_id=agreement_id,
                    article_num=None,
                    section_num="0",
                    title="Agreement Body",
                    text=sec_text,
                    char_start=0,
                    char_end=len(text),
                )
            )
        return sections

    # Preamble before first section header
    first_pos = headers[0][0]
    preamble_text = text[:first_pos].strip()
    if preamble_text:
        sections.append(
            Section(
                section_id=f"{agreement_id}::sec:0",
                agreement_id=agreement_id,
                article_num=None,
                section_num="0",
                title="Preamble and Recitals",
                text=preamble_text,
                char_start=0,
                char_end=first_pos,
            )
        )

    def _enclosing_article(pos: int) -> str | None:
        current: str | None = None
        for apos, anum in article_positions:
            if apos <= pos:
                current = anum
            else:
                break
        return current

    seen_sec_nums: dict[str, int] = defaultdict(int)
    for idx, (pos, num, title) in enumerate(headers):
        end = headers[idx + 1][0] if idx + 1 < len(headers) else len(text)
        sec_text = text[pos:end].strip()
        if not sec_text:
            continue
        seen_sec_nums[num] += 1
        unique_num = num if seen_sec_nums[num] == 1 else f"{num}#{seen_sec_nums[num]}"
        sections.append(
            Section(
                section_id=f"{agreement_id}::sec:{unique_num}",
                agreement_id=agreement_id,
                article_num=_enclosing_article(pos),
                section_num=unique_num,
                title=title,
                text=sec_text,
                char_start=pos,
                char_end=end,
            )
        )

    return sections


def _split_long_block(block: str, max_chars: int = 1200) -> list[str]:
    """Split an oversized paragraph at sentence boundaries without breaking mid-clause."""
    if len(block) <= max_chars:
        return [block]
    sentences = re.split(r"(?<=[.;])\s+(?=[A-Z\"\(])", block)
    out: list[str] = []
    cur = ""
    for sent in sentences:
        if not cur:
            cur = sent
        elif len(cur) + 1 + len(sent) <= max_chars:
            cur = f"{cur} {sent}"
        else:
            out.append(cur)
            cur = sent
    if cur:
        out.append(cur)
    return out


def _split_section_clauses(section: Section) -> list[Clause]:
    """Split a section into focused clause passages with deterministic source_ids."""
    # First split on blank lines or inline definition boundaries or indented subsection starts
    raw_blocks = re.split(r"\n\s*\n+|\s{3,}(?=\([a-z0-9]+\)\s)", section.text)
    expanded: list[str] = []
    for blk in raw_blocks:
        blk = blk.strip()
        if not blk:
            continue
        # Split packed single-line definition lists at `"NextTerm" means` boundaries
        sub_blks = _INLINE_DEF_SPLIT_RE.split(blk)
        for sub in sub_blks:
            sub = re.sub(r"\s+", " ", sub).strip()
            if sub:
                expanded.extend(_split_long_block(sub))

    # Merge tiny consecutive fragments (< 140 chars) into the previous/next clause when safe
    merged: list[str] = []
    for blk in expanded:
        can_merge_prev = (
            merged
            and len(merged[-1]) < 140
            and len(merged[-1]) + 1 + len(blk) <= 1200
        )
        can_merge_small = (
            len(blk) < 120
            and merged
            and len(merged[-1]) + 1 + len(blk) <= 1300
        )
        if can_merge_prev or can_merge_small:
            merged[-1] = f"{merged[-1]} {blk}"
        else:
            merged.append(blk)

    clauses: list[Clause] = []
    cursor = 0
    for idx, text in enumerate(merged):
        # Approximate character span relative to the agreement
        clauses.append(
            Clause(
                source_id=f"{section.agreement_id}::sec:{section.section_num}::c{idx}",
                agreement_id=section.agreement_id,
                section_num=section.section_num,
                clause_index=idx,
                text=text,
                char_start=section.char_start + cursor,
                char_end=section.char_start + cursor + len(text),
            )
        )
        cursor += len(text) + 1
    return clauses


def _extract_defined_terms(
    clauses: list[Clause], agreement_id: str
) -> tuple[list[DefinedTerm], dict[str, str]]:
    """Extract defined terms and preamble party aliases using generic legal patterns."""
    # Kind priority: explicit_means (3) > section_pointer (2) > inline_parenthetical (1)
    kind_rank = {"explicit_means": 3, "section_pointer": 2, "inline_parenthetical": 1}
    best_by_norm: dict[str, tuple[int, DefinedTerm]] = {}
    party_aliases: dict[str, str] = {}

    def _register(
        raw_name: str,
        clause: Clause,
        kind: str,
        extra_aliases: list[str] | None = None,
    ) -> None:
        clean_name = re.sub(r"\s+", " ", raw_name).strip(" ,.;:")
        if len(clean_name) < 2 or len(clean_name) > 75:
            return
        # Skip pure numbers or section numbers
        if re.fullmatch(r"[\d.\-]+", clean_name):
            return
        norm = _normalize_term_name(clean_name)
        rank = kind_rank[kind]
        existing = best_by_norm.get(norm)
        if existing is not None and existing[0] >= rank:
            if extra_aliases:
                for al in extra_aliases:
                    if al not in existing[1].aliases:
                        existing[1].aliases.append(al)
            return
        term_id = f"{agreement_id}::term:{re.sub(r'[^a-z0-9]+', '_', norm).strip('_')}"
        term = DefinedTerm(
            term_id=term_id,
            name=clean_name,
            normalized_name=norm,
            definition_clause_id=clause.source_id,
            definition_text=clause.text,
            definition_kind=kind,
            aliases=list(extra_aliases or []),
        )
        best_by_norm[norm] = (rank, term)

    for clause in clauses:
        text = clause.text

        # Party aliases in preamble
        if clause.section_num == "0":
            for m in _PARTY_ALIAS_RE.finditer(text):
                entity_name = re.sub(r"\s+", " ", m.group("entity")).strip(" ,")
                alias = re.sub(r"\s+", " ", m.group("alias")).strip()
                party_aliases.setdefault(alias, entity_name)

        # Pattern A: Explicit definitions ("Term" means / has the meaning / is defined in)
        for m in _EXPLICIT_DEF_RE.finditer(text):
            term_name = m.group("term")
            verb = m.group("verb").lower()
            is_ptr = "defined in" in verb or "meaning" in verb
            kind = "section_pointer" if is_ptr else "explicit_means"
            extra_aliases: list[str] = []
            paren = m.group("paren")
            if paren:
                for sub_q in re.findall(r'"([A-Z][^"]{1,60})"', paren):
                    extra_aliases.append(sub_q.strip())
            if term_name in party_aliases:
                extra_aliases.append(party_aliases[term_name])
            _register(term_name, clause, kind, extra_aliases=extra_aliases)

        # Pattern B: Inline parenthetical definitions ((the "Company"), ("Closing"))
        for m in _INLINE_DEF_RE.finditer(text):
            term_name = m.group("term")
            extra_aliases = [party_aliases[term_name]] if term_name in party_aliases else []
            _register(term_name, clause, "inline_parenthetical", extra_aliases=extra_aliases)

        # Pattern C: Definition cross-reference table pointers ("Superior Proposal" 5.3(c))
        for m in _DEF_TABLE_PTR_RE.finditer(text):
            _register(m.group("term"), clause, "section_pointer")

    # Attach party aliases onto matching defined terms
    for term_key, entity_name in party_aliases.items():
        norm = _normalize_term_name(term_key)
        if norm in best_by_norm:
            term_obj = best_by_norm[norm][1]
            if entity_name not in term_obj.aliases:
                term_obj.aliases.append(entity_name)

    terms = [pair[1] for pair in best_by_norm.values()]
    return terms, party_aliases


def _link_usages_and_cross_refs(
    clauses: list[Clause],
    sections: list[Section],
    defined_terms: list[DefinedTerm],
) -> list[CrossReference]:
    """Populate defined_terms_used and cross_references on every clause."""
    valid_section_nums = {s.section_num for s in sections}
    article_to_first_sec: dict[str, str] = {}
    for s in sections:
        if s.article_num and s.article_num not in article_to_first_sec:
            article_to_first_sec[s.article_num] = s.section_num

    # Build compiled regex over all defined terms (longest first) for fast single-pass scan
    name_to_term_id: dict[str, str] = {}
    term_patterns: list[str] = []
    for term in sorted(defined_terms, key=lambda t: len(t.name), reverse=True):
        if len(term.name) < 3:
            continue
        name_to_term_id[term.name] = term.term_id
        term_patterns.append(re.escape(term.name))

    term_usage_re = (
        re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(term_patterns) + r")(?![A-Za-z0-9])")
        if term_patterns
        else None
    )

    all_cross_refs: list[CrossReference] = []

    for clause in clauses:
        if term_usage_re is not None:
            matched_ids: list[str] = []
            seen_terms: set[str] = set()
            for m in term_usage_re.finditer(clause.text):
                tid = name_to_term_id.get(m.group(0))
                if tid and tid not in seen_terms:
                    # Exclude self-edge when clause itself is the defining clause
                    seen_terms.add(tid)
                    matched_ids.append(tid)
            # Filter out the term(s) defined in this exact clause
            clause_defined = {
                t.term_id for t in defined_terms if t.definition_clause_id == clause.source_id
            }
            clause.defined_terms_used = [tid for tid in matched_ids if tid not in clause_defined]

        seen_targets: set[str] = set()
        for m in _SECTION_REF_RE.finditer(clause.text):
            raw_nums = m.group("nums")
            for num_token in re.findall(r"\d+(?:\.\d+)*", raw_nums):
                target = num_token
                if target not in valid_section_nums:
                    # Try base section if e.g. 5.3.1 maps to 5.3
                    parts = target.split(".")
                    if len(parts) > 2 and ".".join(parts[:2]) in valid_section_nums:
                        target = ".".join(parts[:2])
                    else:
                        continue
                if target != clause.section_num and target not in seen_targets:
                    seen_targets.add(target)
                    clause.cross_references.append(target)
                    all_cross_refs.append(
                        CrossReference(
                            source_clause_id=clause.source_id,
                            target_section_num=target,
                            raw_text=m.group(0),
                        )
                    )

        for m in _ARTICLE_REF_RE.finditer(clause.text):
            raw_nums = m.group("nums")
            for art_token in re.findall(r"\b(?:[IVXLC]+|\d+)\b", raw_nums):
                first_sec = article_to_first_sec.get(art_token.upper())
                if first_sec and first_sec != clause.section_num and first_sec not in seen_targets:
                    seen_targets.add(first_sec)
                    clause.cross_references.append(first_sec)
                    all_cross_refs.append(
                        CrossReference(
                            source_clause_id=clause.source_id,
                            target_section_num=first_sec,
                            raw_text=m.group(0),
                        )
                    )

    return all_cross_refs


def parse_agreement(
    raw_text: str, agreement_id: str, *, extended_numbering: bool = False
) -> ParsedAgreement:
    """Parse a merger agreement into sections, clauses, defined terms, and cross-references."""
    normalized = _normalize_text(raw_text)
    title = _extract_title(normalized, fallback=agreement_id)
    body_text = _strip_toc(normalized)
    sections = _segment_sections(
        body_text, agreement_id=agreement_id, extended_numbering=extended_numbering
    )

    clauses: list[Clause] = []
    for section in sections:
        sec_clauses = _split_section_clauses(section)
        section.clause_ids = [c.source_id for c in sec_clauses]
        clauses.extend(sec_clauses)

    defined_terms, party_aliases = _extract_defined_terms(clauses, agreement_id=agreement_id)
    cross_references = _link_usages_and_cross_refs(clauses, sections, defined_terms)

    return ParsedAgreement(
        agreement_id=agreement_id,
        title=title,
        sections=sections,
        clauses=clauses,
        defined_terms=defined_terms,
        cross_references=cross_references,
        party_aliases=party_aliases,
    )
