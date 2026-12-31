# Local document import

Veil accepts TXT, DOCX, PDF, CSV, XLSX and PPTX files through **Upload document** beside
**Paste text**. The picker is the operating system's native dialog. Parsing and
PII detection run on the device; documents are never uploaded and source files
are never modified.

## Setup and run

For development, use the project's Python 3.12 environment and install the requirements.
PDF export also needs WeasyPrint's system font libraries. The NixOS x86_64 release includes
its own Python and needs the pinned Nix store closure. See the [Phase 6 packaging guide](phase6-packaging-and-recovery.md).
Dependency installation needs package access or an offline wheel cache.

macOS, from the repository root:

```sh
engines/python/.venv/bin/python -m pip install -r engines/python/requirements.txt
cd apps/desktop
npx tauri dev
```

Windows PowerShell, from the repository root:

```powershell
engines/python/.venv/Scripts/python.exe -m pip install -r engines/python/requirements.txt
cd apps/desktop
npx tauri dev
```

The Tauri development launch does not install Tracer. Veil Default v1 and
Personal or Office workflows can run with the base Python environment and
their usual dependencies. To use an English, French, or Spanish Tracer profile
on Linux or Windows x64, first run `npm run setup:tracer` from `apps/desktop`
with Python 3.12. That command uses the desktop's Python interpreter and needs
access to the package indexes for a new installation. Open **Language profiles**,
choose a Tracer profile, then select **Verify or download Tracer**. Veil verifies
an existing complete pack locally and can resume interrupted model transfers.

The frontend invokes the Rust-owned native picker. A single-file drag and drop
gets one short-lived path authorization. Rust reads one bounded snapshot from a
regular file and sends bytes to Python. The picker path is never reopened by the
desktop parser. Veil retains the bytes of an imported DOCX for the optional
formatting-preserving export.

### PDF export on Windows (x64)

1. Install MSYS2 at its default location, `C:\msys64`. Open **MSYS2 UCRT64** and run `pacman -Syu`. If the update closes the shell, reopen it and run `pacman -Syu` again. Then install Pango and its dependencies. [MSYS2 installation](https://www.msys2.org/)

   ```sh
   pacman -S --needed mingw-w64-ucrt-x86_64-pango
   ```

2. From the repository root in PowerShell, install the version pinned in `engines/python/requirements.txt` into the existing virtual environment and verify that it can load the DLLs.

   ```powershell
   $python = (Resolve-Path .\engines\python\.venv\Scripts\python.exe).Path
   & $python -m pip install 'weasyprint==70.0'
   $env:WEASYPRINT_DLL_DIRECTORIES = 'C:\msys64\ucrt64\bin'
   & $python -m weasyprint --info
   ```

   If MSYS2 is installed elsewhere, use its `ucrt64\bin` directory. Launch `npm.cmd exec -- tauri dev` from `apps\desktop` in the same PowerShell session so Veil's bridge inherits the setting. Restart any running Veil instance after changing the setting. Windows release builds instead load their own Pango dependencies from the installed runtime folder. [WeasyPrint's Windows installation guide](https://doc.courtbouillon.org/weasyprint/v70.0/first_steps.html#windows) · [Veil Windows packaging](OFFICE_PACKAGING.md)

3. Create a one-page PDF with selectable text from this fictional sample.

   ```text
   Patient name: Maya Chen. Maya Chen signed. Maya Chen called. Email: maya.chen@example.com
   ```

   In **Anonymize**, import the PDF, choose English, and detect with **Person names** and **Email addresses** enabled. Accept each of the three name occurrences and the email. Choose **Anonymize accepted**, then **Export PDF**. Save to a new path and reopen the PDF. Search for `PERSON_001` (three occurrences) and `EMAIL_001` (one occurrence). Searches for `Maya Chen` and `maya.chen@example.com` should return no matches.

If **Export PDF** reports missing renderer or font libraries before the save dialog opens, run `& $python -m weasyprint --info` again from the shell used to launch Veil. Check that the virtual environment contains WeasyPrint and that `WEASYPRINT_DLL_DIRECTORIES` points to the UCRT64 DLL directory.

## Behavior

1. Choose **Upload document** and select a supported local file.
2. Veil shows a loading state, then the file name, type, PDF page count when
   applicable, extracted text, and any warnings.
3. Select categories and choose **Detect**, or choose **Review manually** and
   select spans directly. No detection runs automatically during import.
4. **Replace file** opens the picker again. Cancellation and parsing failures keep
   the current document and review intact. Successful replacement starts a new
   review with the imported text.
5. **Remove file** clears the imported text, file metadata and review. **Paste
   text** detaches file metadata and focuses the textarea, retaining its current
   text for convenience.
6. Editing imported text clears detections and validation, as requested for this
   feature. Pasted-text edits retain the previously implemented review-preserving
   behavior. Boundary corrections through Edit / Save correction continue to work
   for both input methods.

## Extraction and limits

- TXT and CSV accept UTF-8 and BOM-marked UTF-16 or UTF-32 in either byte order. Encoding errors are reported
  rather than silently replacing characters. Binary/NUL-containing input is rejected.
- DOCX extracts body paragraphs and tables in their document order, including
  nested tables, ordinary text-box paragraphs in mapped paragraphs and supported headers and footers. Warnings describe
  comments, notes, revisions, hidden content, images and objects when found.
- PDF extracts page by page, separated by newlines. Pages with fewer than ten
  alphanumeric characters or with embedded images trigger an extraction warning.
  Empty or scanned PDFs may return empty text. No OCR runs. Forms, annotations
  and attachments are outside reviewed text. Text layout, especially multiple
  columns, depends on underlying PDF ordering. Password-protected PDFs are rejected.
  A warning indicates when the PDF library recovered malformed or unsupported
  structures. Review the extracted text for omissions before protecting it.
- CSV uses comma, semicolon or tab delimiters and ` | ` between cells, preserving the first
  row, leading zeros stored as text, and literal `NA` values. Malformed quoting
  and oversized individual fields are rejected.
- XLSX includes sheet names and rows in workbook order. Formulas use cached
  values; formulas are never executed or recalculated. Numeric display formatting,
  charts and images are outside extraction. Hidden sheets and cells may contribute
  values, and absent formula caches can be blank. Password-encrypted workbooks are unsupported.
- Files: configurable in Settings (20, 50 or 100 MiB; default 100 MiB). Extracted text: maximum 500,000 UTF-8 bytes. Oversized extraction fails without truncating text.
- DOCX, PPTX and XLSX preflight permits 4,096 entries, 32 MiB per member and 100 MiB
  aggregate expansion. A linked chart workbook may add one level of XLSX data
  within those budgets. It stays in the original format and can contain sensitive
  data. Other nested ZIPs, unsafe or duplicate canonical names, macro-enabled
  packages, encrypted entries and XML document type declarations are rejected. Workbook complexity
  and PDF stream sizes have separate limits. PDF supports up to 500 pages. Veil
  configures pypdf's stream limits before reading, scans invoked Form XObjects with
  depth and work bounds, and checks for images without decoding their pixels.
  These library limits bound selected stages. Total process memory also depends
  on PDF objects, font parsing, decoding overhead, and native libraries. [pypdf 6.21.4 security limits](https://pypdf.readthedocs.io/en/6.21.4/user/security.html)
- Rust supervises Python parsing for 90 seconds. Linux also applies an 85 CPU-second
  limit and a 1.5 GiB address-space limit.
- Review state remains in memory, matching the existing app; import adds no
  document storage, cloud service or external API.

Email validation uses tldextract's packaged suffix snapshot, with network updates
and disk caching disabled. Detection fails if its spaCy model is absent rather
than attempting an automatic download at runtime.

## Verification

From `engines/python`:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

On Windows, replace `.venv/bin/python` with `.venv/Scripts/python.exe`.

From the repository root:

```sh
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml -- --include-ignored
node --test apps/desktop/tests/rebaseDetections.test.mjs
npm run build --prefix apps/desktop
npm run lint --prefix apps/desktop
```

The two Rust integration tests normally marked ignored require the Python venv;
`--include-ignored` runs them along with the regular unit tests. Parser tests
create fixtures locally for all five formats, malformed/empty/oversized files,
encoding, permissions, Unicode paths, encrypted PDFs, archive expansion and sparse
PDFs. Python bridge integration denies socket connections and verifies imported
text reaches the existing email detector. Rust integration additionally verifies
Rust → Python extraction → existing detection and structured parsing errors.

Manual desktop smoke check (native dialogs require a running desktop window):

- Import each supported format; confirm metadata, extracted text and warnings.
- Cancel replacement and try a damaged file; confirm the previous review remains.
- Edit imported text; confirm stale detections clear, then detect again.
- Accept/reject, correct a range, and Continue to backend validation.
- Remove the file and test pasted-text detection again.
- Import a scanned PDF; confirm the warning and disabled Detect for empty text.
- Check native picker behavior on both macOS and Windows.

## Bulk review and large text

- Filter results by category, search text, or review status, then use Accept all / Reject all. These actions include every matching result across the paginated list.
- Individual decisions are occurrence-specific. **Find repeated text** makes pending suggestions for deliberate review. Explicit rejections remain.
- Process accepted items alone or include pending detections eligible for bulk processing. The preview action reports unresolved, rejected and skipped items and asks for explicit acknowledgement when applicable. Stale or overlapping accepted selections still need correction.
- Text extraction rejects oversized content without truncation. Detection processes long text in 20,000-character windows with 1,024-character overlap and globally resolves overlapping results.
- File size and extracted-text limits are independent. A large image-heavy PDF can contain little extractable text; OCR and preservation of the original PDF layout remain separate features.

## Exporting and restoring reviewed documents

The export dialog starts with a fresh TXT copy. Fresh PDF and Word copies are also built from the processed text. These copies exclude original package components and can lose document formatting or functionality. A fresh copy can still contain identifying information. Formatting-preserving copies are available for eligible imports and may retain content outside text review. Read the inspection scope and review the saved artifact before sharing.

History export checks known values again using the saved occurrence ledger. Older entries without enough verification data require acknowledgment before export. A warning is specific to that export attempt.

**Vault → Restore from file** offers two paths. Exact restoration finds history entries in the current project with identical canonical processed text and uses their saved occurrences to recover the original wording. It cannot reconstruct the original binary document. External edits or a file format that changes text during extraction can make exact matching unavailable. Project mapping restoration proposes replacements from current mappings, lets you exclude occurrences, and may return a canonical name with different spelling from the original. Keep the relevant history for document-specific aliases and separate tokens. Saving restored content requires confirming that the copy contains original identifying information.

### Review and compatibility checks

After a failed import, the previous text can still be open. Check the
document name and the text before running detection.

- Word review includes ordinary inline and block content controls. Use a
  fresh copy if a control can regenerate the original value from a binding,
  list or date field. Placeholder prompts are outside review.
- PowerPoint review includes non-placeholder text from linked layouts and
  masters once. One edit can therefore affect several slides. A SmartArt
  diagram is editable when each text point has one matching drawing shape
  with the same paragraphs. Review other diagrams, images, charts, fields
  and notes separately.
- Excel can read supported ISO Strict workbooks through a temporary XML
  view. The exporter edits the original package. Unchanged formulas, links,
  cached results and embedded files may still contain original information.

The formatting-preserving writers remove custom properties whose names
or individual text values match a selected value after trimming and case
folding. A longer description can retain part of a value. Prefer a fresh
copy when sharing only reviewed text.

### Original-layout PDF runtime

Layout export and layout preview require the optional PyMuPDF backend. The
development test overlay pins PyMuPDF 1.26.7 and the Windows installer adds
PyMuPDF Lite 2.3 from its release wheel lock. A base source environment can
lack this backend. Import does not download dependencies.

The PDF parser budgets 500,000 operations and allows up to 250,000
additional simple path segments (move, line, close and rectangle). Text
operators, form processing, decoded bytes and total text remain bounded.
A repaired character map needs manual review. If one glyph represents
several words, use the reviewed-text export. The fresh PDF writer removes
discretionary soft hyphens before wrapping and keeps visible hyphens.
It isolates bracketed aliases such as `[PERSON_001]` in right-to-left
paragraphs. Some readers still reorder punctuation when copying text.

Some otherwise ordinary PDFs contain image XMP streams, catalog attachments
or leftover marked-content IDs. Veil can rebuild eligible pages without
these objects. It compares the rendering and cross-checks non-space
character counts before offering that layout. These checks cannot prove
reading order or remove personal information in pixels or image payloads.
A slanted or rotated text line can require an alias in the page margin.

For eligible tagged inputs, Veil creates an untagged page copy in memory.
It removes structural tags, alternate text, links and attachments. This
loses accessibility information. Only invisible text that can be removed
without altering visible content under the comparison checks is eligible.
Original graphics and image pixels can still contain sensitive values.
Review the actual saved file as well as the preview. Use a fresh copy to
exclude source graphics and inherited objects. Neither route can restore
missing information from a scan.

The tagged path checks rendered pages before replacement at bounded
resolution. The comparison allows a one-level channel difference. This does
not certify pixel identity or reading order after saving. Explicit layers,
active forms, ambiguous content, non-link annotations and cropped or offset
pages may require a fresh copy. A single selection may span lines and pages
in an exact glyph review. The alias appears on the first segment. Rotated
pages can retain their rotation when the text itself is horizontal in page
coordinates. A single ligature must be selected as a unit.

Layout checks run when importing a PDF with the optional backend. The renderer can still reject an individual replacement when it cannot verify placement or surrounding text. Images, graphics and pages without selectable text require visual review. Fresh PDF remains available when an original layout cannot be exported.

Veil reuses one verified original-layout PDF while the imported source
snapshot and processed review are current. Page navigation rasterizes the
requested page from those bytes. Saving an unchanged preview uses the same
verified bytes, and invalidating the source or review releases the cached
artifact. The preview cache lives in memory.

**Find Vault matches only** works without a detection model. It searches
the selected project's saved original values with exact spelling and
case, within enabled categories. It keeps the longest hit at a shared
start and skips a spelling that could refer to more than one enabled
category. The identity table's **Find in document** action searches only
the selected identity. Both actions send matches to review.

CSV uses consistent physical record widths. Comma takes precedence when
several delimiters work. Automatic semicolon and tab detection requires at
least two nonempty records. Check the imported columns. Export keeps the
encoding, BOM, delimiters, unchanged fields, quotes and line endings, and
rejects new formula-like fields. Review large tables carefully. The context
map for detection stops at 25,000 nonempty cells. The exporter can still
locate a reviewed change later in the table by reparsing the source.

Formatting-preserving Word, Excel and PowerPoint saves discard standard
core properties, selected extended properties, package thumbnails and ZIP
comments. They can retain custom properties and embedded data. Known-value
checks also inspect linked chart workbook XML within the inspection budget.
They cannot check every representation. Separate cells, slide shapes and
paragraphs need separate review decisions. A soft break inside a mapped
Word or PowerPoint paragraph can be included in a selection.

Word review shows a merged cell once per physical cell. Excel preserves
unaffected text runs, styles and line breaks where the cell can be mapped
to its editable XML. It does not reconstruct original internal line
breaks from an exact history record whose canonical review used spaces.
An Excel hyperlink range intersecting an edited cell is detached as a
whole. PowerPoint run and shape links are detached on supported edits.
Other objects and unedited references can retain active links.
PowerPoint notes are included in known-value inspection without editing
their content.

Fresh TXT uses UTF-8. Imported line endings and BOMs are not part of
the exact-text restoration guarantee. An original-layout PDF can place a
long alias in a separate margin or produce a different order on extraction.
The preview lists affected pages and indicates whether the saved text
matches the reviewed representation. Choose a fresh PDF to preserve
sentence context or restore the exact reviewed text from Vault history.
The layout writer supports approved printable Latin-1 replacements where
verified placement is possible. Use a fresh copy for scripts that require
additional glyph coverage or shaping.

### Optional local tools for a development checkout

From the repository root after setting up the Python test overlay, run
`engines/python/.venv/bin/python scripts/verify-pdf-copy.py file.pdf` with
Poppler on PATH. Enter a single-line test value at the prompt. The probe
checks all exact matches through layout export, preview and fresh export.
It discards the outputs. It does not test automatic detection.

To review a scan, install local Tesseract language data. Run
`tesseract --list-langs` and then
`engines/python/.venv/bin/python scripts/veil-ocr.py file.pdf review.txt --lang eng`.
Use `ara+eng` only with both packs installed. The tool reads rendered
pages, including selectable content, and writes sensitive plaintext to a
new file. Compare it with each page before processing it in Veil. OCR
can omit information or reorder columns. Export a fresh document.
The original scan is unchanged. This tool is separate from the installer.
