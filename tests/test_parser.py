from core.parser import ParsedAgreement, parse_agreement

SAMPLE_AGREEMENT = """\ufeffExhibit 2.1

AGREEMENT AND PLAN OF MERGER
BY AND AMONG
ALPHA CORP., a Delaware corporation (the “Company”),
AND
OMEGA HOLDINGS, INC., a Delaware corporation (“Parent”).

TABLE OF CONTENTS
ARTICLE I THE MERGER 1
Section 1.1 The Merger 1
Section 1.2 Closing 2
ARTICLE V COVENANTS 10
Section 5.3 No Solicitation 10

ARTICLE I
THE MERGER

Section 1.1. Definitions.
“Superior Proposal” means any bona fide written Acquisition Proposal that the Board determines is more favorable to the Company stockholders.
“Acceptable Confidentiality Agreement” (or “Customary NDA”) shall mean an agreement with terms no less favorable than those in Section 5.3(b).
“Closing Date” has the meaning set forth in Section 1.2.

Section 1.2. Closing.
The consummation of the Merger (the “Closing”) shall occur on the third Business Day after satisfaction of conditions.

ARTICLE V
COVENANTS

Section 5.3. No Solicitation.
(a) The Company shall not solicit any Acquisition Proposal except in response to a Superior Proposal under Sections 1.1 and 1.2 or Article I.
(b) Section 1.2 is satisfied only upon delivery of the notice.
"""


def test_parse_bom_toc_sections_and_clauses():
    parsed = parse_agreement(SAMPLE_AGREEMENT, agreement_id="sample_0")
    sec_nums = [s.section_num for s in parsed.sections]
    assert "0" in sec_nums
    assert "1.1" in sec_nums
    assert "1.2" in sec_nums
    assert "5.3" in sec_nums
    # Inline prose "Section 1.2 is satisfied" must NOT create a bogus section header
    assert len([s for s in parsed.sections if s.section_num.startswith("1.2")]) == 1


def test_party_aliases_and_defined_terms():
    parsed = parse_agreement(SAMPLE_AGREEMENT, agreement_id="sample_0")
    assert parsed.party_aliases.get("Company") == "ALPHA CORP."
    assert parsed.party_aliases.get("Parent") == "OMEGA HOLDINGS, INC."

    by_name = {t.name: t for t in parsed.defined_terms}
    assert "Superior Proposal" in by_name
    assert by_name["Superior Proposal"].definition_kind == "explicit_means"
    assert "Acceptable Confidentiality Agreement" in by_name
    assert "Customary NDA" in by_name["Acceptable Confidentiality Agreement"].aliases
    assert "Closing Date" in by_name
    assert by_name["Closing Date"].definition_kind == "section_pointer"
    assert "Closing" in by_name


def test_term_usage_and_cross_references():
    parsed = parse_agreement(SAMPLE_AGREEMENT, agreement_id="sample_0")
    sec53_clauses = [c for c in parsed.clauses if c.section_num == "5.3"]
    assert sec53_clauses
    combined_used = {tid for c in sec53_clauses for tid in c.defined_terms_used}
    assert "sample_0::term:superior_proposal" in combined_used

    # Defining clause for Superior Proposal should NOT self-link Superior Proposal in defined_terms_used
    sup_term = next(t for t in parsed.defined_terms if t.name == "Superior Proposal")
    def_clause = next(c for c in parsed.clauses if c.source_id == sup_term.definition_clause_id)
    assert sup_term.term_id not in def_clause.defined_terms_used

    combined_refs = {r for c in sec53_clauses for r in c.cross_references}
    assert "1.1" in combined_refs
    assert "1.2" in combined_refs


def test_roundtrip_serialization():
    parsed = parse_agreement(SAMPLE_AGREEMENT, agreement_id="sample_0")
    roundtrip = ParsedAgreement.from_dict(parsed.to_dict())
    assert roundtrip.agreement_id == parsed.agreement_id
    assert len(roundtrip.sections) == len(parsed.sections)
    assert len(roundtrip.clauses) == len(parsed.clauses)
    assert len(roundtrip.defined_terms) == len(parsed.defined_terms)
    assert roundtrip.party_aliases == parsed.party_aliases


def test_dotted_numbered_sections_mixed_case_parties_and_def_table():
    dotted_doc = """\ufeffAGREEMENT AND PLAN OF MERGER

This AGREEMENT AND PLAN OF MERGER is entered into by and among Cisco Systems, Inc., a California corporation (“Parent”), Amarone Acquisition Corp., a Delaware corporation (“Sub”), and Acacia Communications, Inc., a Delaware corporation (the “Company”).

ARTICLE I
1.1. Certain Definitions.
“Material Adverse Effect” means any change or effect that is materially adverse to the Company.
“Superior Proposal” 5.3(c)

1.2. The Merger.
Subject to the terms hereof, Sub shall merge with and into the Company.

5.3. No Solicitation.
The Company shall not solicit any proposal except a Superior Proposal.
"""
    parsed = parse_agreement(dotted_doc, agreement_id="dotted_0")
    sec_nums = [s.section_num for s in parsed.sections]
    assert "1.1" in sec_nums
    assert "1.2" in sec_nums
    assert "5.3" in sec_nums
    assert parsed.party_aliases.get("Parent") == "Cisco Systems, Inc."
    assert parsed.party_aliases.get("Sub") == "Amarone Acquisition Corp."
    assert parsed.party_aliases.get("Company") == "Acacia Communications, Inc."
    by_name = {t.name: t for t in parsed.defined_terms}
    assert "Superior Proposal" in by_name
    assert by_name["Superior Proposal"].definition_kind == "section_pointer"


def test_single_level_nda_sections_and_clause_refs():
    nda_doc = """MUTUAL NON-DISCLOSURE AGREEMENT

1. Definitions.
"Confidential Information" means any non-public technical or business information disclosed by Disclosing Party.

2. Obligations.
Receiving Party shall protect Confidential Information and comply with the exceptions in Section 1 and Clause 3.

3. Exceptions.
Confidential Information does not include information already in the public domain.
"""
    parsed = parse_agreement(nda_doc, agreement_id="nda_0")
    sec_nums = [s.section_num for s in parsed.sections]
    assert "1" in sec_nums
    assert "2" in sec_nums
    assert "3" in sec_nums

    sec2 = [c for c in parsed.clauses if c.section_num == "2"]
    assert sec2
    refs = {r for c in sec2 for r in c.cross_references}
    assert "1" in refs
    assert "3" in refs
    used = {t for c in sec2 for t in c.defined_terms_used}
    assert "nda_0::term:confidential_information" in used


def test_upload_long_numbering_preserves_references_and_frozen_parser():
    from core.parser import parse_uploaded_agreement

    text = "NDA\n" + "\n".join(
        f"{i}. Obligations.\nApply Section 100." for i in range(1, 1001)
    )
    uploaded, _ = parse_uploaded_agreement(text, "long")
    assert [s.section_num for s in uploaded.sections] == [str(i) for i in range(1001)]
    assert len(uploaded.cross_references) == 999
    assert all(ref.target_section_num == "100" for ref in uploaded.cross_references)
    assert parse_agreement(text, "frozen").sections[-1].section_num == "99"


def test_upload_recovers_large_parenthesized_headings():
    from core.parser import parse_uploaded_agreement

    text = "NDA\n99) Duties.\nFollow the terms of § 100.\n100) Exceptions.\nPublic data."
    uploaded, recovered = parse_uploaded_agreement(text, "long")
    assert recovered
    assert [ref.target_section_num for ref in uploaded.cross_references] == ["100"]


def test_upload_does_not_read_wrapped_years_as_sections():
    from core.parser import parse_uploaded_agreement

    text = (
        "NDA\n1. Term.\nThis Agreement continues until December 31,\n"
        "2026. The parties may renew it.\n2. Return.\nReturn all data under Section 1."
    )
    uploaded, _ = parse_uploaded_agreement(text, "years")
    assert [s.section_num for s in uploaded.sections] == ["0", "1", "2"]
    assert "2026. The parties may renew it." in uploaded.sections[1].text
