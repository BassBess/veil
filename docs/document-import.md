# Local document import

Veil accepts TXT, DOCX, PDF, CSV and XLSX files through **Upload document** beside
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

The frontend invokes the Rust-owned native picker. A single-file drag and drop
gets one short-lived path authorization. Rust reads one bounded snapshot from a
regular file and sends bytes to Python. The picker path is never reopened by the
desktop parser. Veil retains the bytes of an imported DOCX for the optional
formatting-preserving export.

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
