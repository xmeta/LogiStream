# Check registered claim sections (v0.2)

From the repository root:

```sh
python -m reproduction.check_claim_sections
python -m unittest discover -s tests -p 'test_claim_sections.py'
```

This optional offline checker runs the existing registry validator (exact
ID, statement, status, anchor and registry relations) and then checks
the numbered section for each of the 33 reviewed register entries. For
example, LS-HME-R and LS-HME-ROUTER both belong to §8.6, and
LS-LOJBAN-EFFECT belongs to §11.2.1, not just §11.2. In this document the
claim heading and its numbered subsection can both be level three. It
is the active numbered section and its numbered ancestors, not the
claim heading level, that determine placement. Number prefixes are
split at dots, so §10.2 and §10.20 are different sections.

The reviewed number/title pairs and claim assignments are in the
checker. Review a proposed new scope against the manuscript before
updating those assignments. A move within the same section or extra
blank lines outside the registered block need not change its placement.
An empty or unnumbered heading at the same or a higher level ends the
current scope. Only the canonical heading immediately following its
registered anchor is excluded from that boundary rule. Duplicate or
ambiguous numbered sections are refused. The scanner is
limited to the document's ATX heading and top-level literal conventions
(including fenced code and whole-line HTML comment openings); it is
not a general Markdown or scientific validation tool.

This does not replace the generated-table placement check or the
fixed-input paper lookup. The former checks tables; the latter rejects
any manuscript byte change, including extra blank lines. The default
registry validator and existing CI settings are unchanged. The new
unit tests are included in standard test discovery. A pass means the registered
blocks are in their reviewed numbered sections, not that the surrounding
paragraphs support every claim or that #104 as a whole is accepted.
