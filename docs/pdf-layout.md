# PDF Layout / PDF 版式

All normal exports use the built-in renderer, regardless of LibreOffice availability.
Word, Excel and JSON exports remain available and keep their existing formats.
The production renderer supports arbitrary result counts and paginates dynamically.

- A4 portrait; embedded Source Han Sans CN Regular, Medium and Bold (`assets/fonts`).
- Built-in dual themes (`navy` Executive Navy briefing style by default, and `pearl`
  warm editorial style matching the desktop Pearl palette via `theme="pearl"` or
  `context["pdf_theme"]`).
- Executive masthead banner, KPI cards, direction/region summary strip, and concise
  coverage status box on page 1.
- Overview counts are mutually exclusive: a record labelled both policy and personnel
  appears only in the personnel section; policy items split into core industry-relevant
  (`政策文件（强行业相关）`) and general government reference (`政策文件（泛政务参考）`).
  Dates sort descending within each section.
- Index tables display standardized short agency names to eliminate single-character
  orphan wraps while detail cards preserve full legal agency names.
- Index titles, detail titles, and `查看原文 ↗` actions link to the original HTTP(S)
  article. Index numbers link to details inside the report. Attachment links remain
  clickable.
- The overview labels jump to their respective index headings (`#list-A`, `#list-C`,
  `#list-B`). Empty categories have no link.
- Core industry and personnel entries render as unified editorial briefing cards;
  general government reference entries render as compact reference cards.
- Short items stay together when possible. Long tables, summaries, and attachment lists
  can span pages cleanly; index and appendix table headers repeat across page breaks.
  Footer numbering includes the total number of pages (`第 X / Y 页`).
- Judgment methods/reasons and known collection failures render as high-density
  structured tables in the appendices, keeping all internal anchors and external URLs
  clickable.
- Only exact repeated fragments and repeated titles are removed from display summaries.
  Raw result data is not changed; truncated or missing facts are not invented.
