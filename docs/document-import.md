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

- TXT and CSV require UTF-8, with an optional BOM. Encoding errors are reported
  rather than silently replacing characters. Binary/NUL-containing input is rejected.
- DOCX extracts body paragraphs and tables in their document order, including
  nested table contents and supported headers and footers. Warnings describe
  comments, notes, revisions, hidden content, images and objects when found.
- PDF extracts page by page, separated by newlines. Pages with fewer than ten
  alphanumeric characters or with embedded images trigger an extraction warning.
  Empty or scanned PDFs may return empty text. No OCR runs. Forms, annotations
  and attachments are outside reviewed text. Text layout, especially multiple
  columns, depends on underlying PDF ordering. Password-protected PDFs are rejected.
  A warning indicates when the PDF library recovered malformed or unsupported
  structures. Review the extracted text for omissions before protecting it.
- CSV uses comma-separated rows and ` | ` between cells, preserving the first
  row, leading zeros stored as text, and literal `NA` values. Malformed quoting
  and oversized individual fields are rejected.
- XLSX includes sheet names and rows in workbook order. Formulas use cached
  values; formulas are never executed or recalculated. Numeric display formatting,
  charts and images are outside extraction. Hidden sheets and cells may contribute
  values, and absent formula caches can be blank. Password-encrypted workbooks are unsupported.
- Files: configurable in Settings (20, 50 or 100 MiB; default 100 MiB). Extracted text: maximum 500,000 UTF-8 bytes. Oversized extraction fails without truncating text.
- DOCX/XLSX archive preflight permits 4,096 entries, 32 MiB per member and 100 MiB
  aggregate expansion. It rejects unsafe or duplicate canonical names, nested ZIPs,
  macros, encrypted entries and XML document type declarations. Workbook complexity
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

### Original-layout PDF runtime

Layout export and page preview require PyMuPDF in the actual Veil Python runtime. The current development and test overlays pin version 1.26.7. Current pinned Linux and Windows release runtimes exclude it. Veil will show when that feature is unavailable and offers fresh PDF for eligible reviewed text. Veil does not install the dependency during import. Any release that includes it needs an approved distribution arrangement and separate installed-runtime acceptance. See the [implementation platform matrix](PROJECT_AUDIT_HIGH_SEVERITY_IMPLEMENTATION.md#platform-and-dependency-matrix).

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

CSV review uses comma-separated UTF-8 data with a consistent width. Quoted
commas and embedded line breaks are supported. Whitespace-only separator
records are kept during export. Resave semicolon- or tab-separated tables
as comma-separated data, or open them as TXT if the fields will be reviewed
as plain text. A CSV value that a spreadsheet could treat as a formula
requires a fresh text or Word copy.

Word review shows a merged cell once per physical cell. Excel preserves
unaffected text runs, styles and line breaks where the cell can be mapped
to its editable XML. It does not reconstruct original internal line
breaks from an exact history record whose canonical review used spaces.
Single-cell Excel links and PowerPoint run links are detached when their
text changes. Active links can remain on other objects and shared ranges.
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
