# Data in Brief — Author Guide (AI condensed)

Condensed from `data in brief guide.pdf` (Elsevier "Guide for authors", Data in Brief, ISSN 2352-3409, captured 2026-10-19, 20 pages). Read this file instead of the PDF. The PDF is a scanned image with no text layer, so reading it is expensive.
Article template in repo: `data-in-brief-article-template.docx`. **Data articles must use this template.**

---

## 1. Journal essentials
- Multidisciplinary, open access, peer-reviewed. Publishes short data articles that describe research data and give access to it. Supports FAIR (Findable, Accessible, Interoperable, Reusable).
- All subject areas. Preliminary, replication, proof-of-concept and negative-result data are welcome.
- Data must be collected with a scientific method and be valuable to the community.
- **Rejected:** data already described as supplementary material of a published research article; datasets with insufficient variables or samples.
- Peer review: single anonymized (single-blind), editor screening first, then at least 2 reviewers. One appeal per submission is allowed, and its outcome is final.
- Open access with an APC. The corresponding author's affiliation decides eligibility for a publishing agreement or discount.

## 2. Article types
| Type | Templated? | Notes |
|---|---|---|
| **Data article** | YES (mandatory) | Describes data that is public in a repository. Must link to a repository holding data produced and owned by the authors or their institution. The dataset gets a DOI. |
| Update article | YES (template from dib-me@elsevier.com) | Significant update or expansion of a dataset already published in DiB, using the same method. |
| Letter to the Editor | No | Comments on a DiB dataset with recommendations for improvement. Free of charge. The original authors may reply with a rebuttal. Needs competing interests, ethics statement and CRediT. |
| Review | No | Overview of data practices in a field (collection, description, standards, repositories, data-sharing culture). Tutorial style. Systematic reviews follow PRISMA or Cochrane. No length limit. Needs background, review, conclusion, competing interests, ethics and CRediT. |
| Perspective | No | Data practices in a field plus recommendations for data management and sharing. Needs background, manuscript, conclusion, competing interests, ethics and CRediT. |

## 3. Writing & formatting rules (apply when drafting)

**File:** .doc/.docx (single column) or .tex (two columns allowed only in LaTeX). A PDF is not accepted as the source file. Remove strikethrough and underline unless they carry scientific meaning.

**Language:** American OR British English, never mixed. Use inclusive language: no bias on age, gender, race, ethnicity, culture, sexual orientation or disability. Use plural or gender-neutral nouns and avoid "he/she". Use personal descriptors only when they are relevant.

**Title page**
- Title: concise and informative. Avoid abbreviations and formulae unless widely known (e.g. DNA).
- Authors: given name and family name. The order must match the submission system. A native-script name may follow in parentheses.
- Affiliations: lowercase superscript letters (a, b, …). Give the full institution name and postal address, including country. Use the full official institution name or its standard abbreviation.
- Corresponding author: exactly one, marked, with email (the email is published).
- Present or permanent address: footnote with superscript Arabic numerals. The main affiliation stays where the work was done.
- Group authorship: declare at submission, e.g. "on behalf of the [Consortium Name]", and list group members in an appendix.

**Abstract:** at most **250 words**, stands alone. It states the purpose, basic procedures, main findings and what is new. No references; if one is unavoidable, cite author(s) and year in full. Define any non-standard abbreviation.

**Keywords:** **1–7**, in English. Avoid multi-word keywords joined by "and" or "of". Use only established abbreviations.

**Graphical abstract (optional, encouraged):** separate file, at least 1328 px wide, landscape, readable at 13 cm. Use TIFF, EPS, PDF or MS Office formats.

**Units:** SI. Give the SI equivalent for any other unit.

**Math:** editable text, not images. Put simple formulae inline and use a solidus for small fractions (X/Y). Variables in *italics*. Write powers of e with `exp`. Number displayed equations consecutively.

**Tables:** editable text, not images. Cite every table in the text and number tables consecutively. Captions go with the table and notes go below the body. No vertical rules or cell shading. Don't duplicate content shown elsewhere.

**Figures**
- Cite every figure in the text and number figures in order. Submit each as a separate file (Figure_1, Figure_2, …). Every figure needs a caption: a short title (not drawn on the figure) plus a description that explains all symbols and abbreviations.
- Formats: vector → EPS/PDF with fonts embedded. Photos → TIFF/JPG/PNG at ≥300 dpi (1063 px single column, 2244 px full page). Line art → TIFF/JPG/PNG at ≥1000 dpi (3543 / 7480 px). Charts and large tables → XLS/XLSX. Annotated images → PPT/PPTX with ≥300 dpi images embedded.
- Don't submit low-resolution images, tiny text, or several images combined into one file (except before/after comparisons).
- Colour appears online at no cost. Make colours readable for colour-blind readers.
- Image manipulation: never enhance, obscure, move, remove or add a specific feature. Global brightness, contrast and colour changes are OK if no information is lost. Disclose nonlinear changes (e.g. gamma) in the legend.
- Maps: show only the studied area, locatable on common map platforms. Add the note: *"map lines delineate study areas and do not necessarily depict accepted national boundaries."*

**Supplementary material:** accurate and relevant, cited in the text, submitted together with the manuscript, with a concise caption per file. It is published as-is (not typeset). After submission it can only be changed at revision.

**Video:** cite it in the text where it belongs, with clear file names and a still image per file. Max 150 MB per file and 1 GB in total. Add descriptive text for accessibility.

## 4. Research data (core for DiB) — Option D: mandatory
- **Deposit** the data in a relevant repository and **cite and link** the dataset in the article.
- Give the dataset link when the submission system asks for it. Inline identifiers use the format `Database: ID` (e.g. `PDB: 1XFN`).
- Research data includes observations, software, code, models, algorithms and protocols.

## 5. Article structure & end sections
Use clear headings and follow the template's section order. Required or expected end sections, in order before the references:
1. **Ethics statement**. For human studies it includes approval committee, date and reference number, plus informed consent. If no approval was needed, explain why and how participants' rights were protected.
2. **CRediT author statement**. Roles: Conceptualization, Data curation, Formal analysis, Funding acquisition, Investigation, Methodology, Project administration, Resources, Software, Supervision, Validation, Visualization, Writing – original draft, Writing – review & editing.
3. **Acknowledgements**. A separate section directly before the references, never on the title page or in footnotes. Covers help with language, writing and proofreading.
4. **Funding**, in this format: *"This work was supported by the [Funder] [grant number xxxx]; …"*. With no funding: *"This research did not receive any specific grant from funding agencies in the public, commercial, or not-for-profit sectors."* State the sponsor's role, or that it had none.
5. **Declaration of competing interests**. Covers employment, consultancy, stock, honoraria, testimony, patents, grants and journal-editor roles. With none, use "I have nothing to declare" (declarations tool, uploaded as .docx). Editor-author text: *"Given their role as [ROLE], [NAME] had no involvement in the peer review of this article and has no access to information regarding its peer review. Full responsibility for the editorial process for this article was delegated to another journal editor."*
6. **Declaration of generative AI use**, only if AI was used beyond grammar or spelling checks. It is a new section placed before the references:
   - Heading: *Declaration of generative AI and AI-assisted technologies in the manuscript preparation process*
   - Text: *During the preparation of this work the author(s) used [TOOL/SERVICE] to [REASON]. After using this tool/service, the author(s) reviewed and edited the content as needed and take(s) full responsibility for the content of the published article.*
   - AI can never be listed as an author. Verify every AI output, especially references, which may be fabricated.

**Appendices:** label A, B, …; number items within them as Eq. (A.1), Table A.1, Fig. A.1, and so on.

## 6. AI rules for images
- Allowed: explanatory images (flowcharts, schematics, conceptual diagrams) and data visualizations generated reproducibly from the data.
- Forbidden: creating or altering primary data images (blots, microscopy, histology, patient images), including AI-based brightness or contrast changes.
- Disclose AI-generated images in the caption **and** in the AI declaration.

## 7. References (numbered style)
- In the text: numbers in square brackets in order of first appearance, e.g. "as demonstrated [3,6]. Barnaby and Jones [8] obtained…".
- Every reference must exist and match the list one-to-one. Include DOIs where available. Abbreviate journal names using the LTWA. "In press" means accepted for publication. Avoid personal communications and unpublished results in the list.
- Formats:
  - Journal: `[1] J. van der Geer, T. Handgraaf, R.A. Lupton, The art of writing a scientific article, J. Sci. Commun. 163 (2020) 51–59. https://doi.org/10.1016/j.sc.2020.00372.`
  - Article number: `[2] J. van der Geer, T. Handgraaf, R.A. Lupton, 2022. The art of writing a scientific article. Heliyon. 19, e00205. https://doi.org/...`
  - Book: `[3] W. Strunk Jr., E.B. White, The Elements of Style, fourth ed., Longman, New York, 2000.`
  - Chapter: `[4] G.R. Mettam, L.B. Adams, How to prepare an electronic version of your article, in: B.S. Jones, R.Z. Smith (Eds.), Introduction to the Electronic Age, E-Publishing Inc., New York, 2020, pp. 281–304.`
  - Website: `[5] Cancer Research UK, Cancer statistics reports for the UK. http://..., 2023 (accessed 13 March 2023).` A full URL and access date are the minimum.
  - **Dataset:** `[6] M. Oguro, S. Imahiro, S. Saito, T. Nakashizuka, Mortality data for Japanese oak wilt disease and surrounding forest compositions [dataset], Mendeley Data, v1, 2015. https://doi.org/10.1234/abc12nb39r1.` It needs authors, title, repository, version, year and a persistent ID. Put `[dataset]` immediately before the reference in the manuscript; the tag is not printed.
  - Software: `[7] E. Coon, …, Advanced Terrestrial Simulator (ATS) v0.88 [software], Zenodo, March 25, 2020. https://doi.org/10.1234/zenodo.3727209.`
  - Preprint: label it "preprint" or name the server and give the DOI. Use the published version once it exists.
- Remove reference-manager field codes before submission. A CSL/Mendeley style is available.

## 8. Ethics & policy quick list
- Not published elsewhere (preprints and theses are OK) and not under review elsewhere. All authors and institutions approve.
- Authorship needs all three: (1) conception, data acquisition or analysis; (2) drafting or critical revision; (3) final approval. Author list changes need editor approval and the Authorship Change Request form before acceptance. No changes after acceptance.
- Human studies: follow the Declaration of Helsinki and ICMJE. Informed consent is required (written where the law demands it; justify verbal consent). De-identify data: no names, initials, IDs or dates of birth. Blurring or eye bars without consent is not enough. Vulnerable groups need extra approval. Report sex and gender per SAGER and define the terms used.
- Human tissue: follow the WHO principles. Never use organs or tissue from executed prisoners or prisoners of conscience.
- Preprints: free posting on SSRN, optional. All co-authors must agree.

## 9. Pre-submission checklist
- [ ] DiB template used (data or update article)
- [ ] Data deposited in a repository, with link and DOI cited, and a `[dataset]` reference listed
- [ ] One corresponding author with full contact details and email
- [ ] Abstract ≤250 words; 1–7 keywords
- [ ] All figures and tables cited, numbered and captioned; figures as separate files at the right dpi; tables editable
- [ ] Every in-text citation appears in the reference list and vice versa; DOIs included; references verified as real
- [ ] Ethics, CRediT, Acknowledgements, Funding and Competing interests sections present (plus AI declaration if relevant)
- [ ] Permission obtained for any copyrighted material
- [ ] Spelling and grammar checked; one English variant throughout
- [ ] Authors understand the APC
- [ ] After acceptance: return proof corrections **within 2 days** (check the AI-generated alt text)
