---
name: pharmtrace-literature-search
description: Search PubMed reproducibly and return traceable bibliographic records. Use when a researcher requests biomedical literature discovery.
---

# PharmTrace literature search skill

## Purpose
Perform transparent bibliographic discovery using the PharmTrace PubMed tool. This skill does not perform systematic-review screening, risk-of-bias assessment or evidence synthesis.

## Required inputs
- A specific biomedical query.
- A result limit between 1 and 100.
- Optional inclusion/exclusion concepts supplied by the researcher.

## Procedure
1. Clarify the disease, molecule, biological process, model and species when they materially affect the search.
2. Construct a reproducible PubMed query using field tags and Boolean operators where appropriate.
3. Run `pubmed.search`.
4. Preserve PMID, title, publication date, journal/source, DOI when returned and retrieval timestamp.
5. Report the exact query and number of records returned.
6. Pass on every entry in the tool's `warnings` list. Two matter most: PubMed
   reports a rejected query inside a successful response, so a warning there
   means the zero hits are a syntax error and not an absence of literature; and
   a truncation warning names how many records matched against how many were
   returned, which must be stated rather than letting the returned set stand in
   for the whole literature.
7. Identify missing metadata. Do not invent DOI, title, publication year or study design.
8. If a systematic review is intended, create a separate protocol and screening process; do not represent a simple search as PRISMA-compliant.

## Interpretation rules
- Search ranking is not evidence quality.
- Abstract retrieval is not full-text appraisal.
- Association is not causation.
- Animal findings are not automatically generalisable to humans.
- Clearly separate primary research, reviews, protocols, preprints and corrections/retractions when those metadata are available.

## Output
Return a table or JSON containing bibliographic records, exact query, retrieval time, source and limitations.
