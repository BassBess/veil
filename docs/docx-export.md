# Protected DOCX export

**Export text-derived DOCX** is the default Word output from a processed preview or Vault history.
It creates a fresh package, with paragraph, tab and Unicode text parity checked after reopening.
It has simple formatting and carries no source package, author metadata, links, media or comments.
A zero-selection preview requires explicit acknowledgement.

**Export formatting-preserving DOCX** is available from a current review of an imported Word file.
It modifies the authorized source snapshot and can retain original or hidden content.
The save confirmation shows known-value matches in inspected package structures and describes the scope.

## Workflow

1. Upload a DOCX in the Anonymize or Pseudonymize workspace.
2. Detect or review manually. Add missed detections or correct categories and boundaries as needed.
3. Process accepted detections or eligible pending detections and confirm any partial output.
4. Choose the text-derived or formatting-preserving option, then save to a new destination.
5. Open the output in Word and review it before sharing.

Adding or editing a detection does not change the source text. Editing the imported text itself invalidates formatted export. Reimport and process the original document to enable it again. Cancelled or failed imports do not replace a successful source snapshot.

The original DOCX snapshot and export mappings are available only in the current workspace session. Saved Vault history can export text-derived DOCX. The source snapshot is not added to Vault storage. Closing the app releases it. The export also works if the original file is removed after importing it.

## Preserved content

Supported replacements cover normal paragraphs, ordinary text boxes inside them, nested table cells, and available header and footer variants. Compatibility branches can have separate copies of text. Review each one. Import and export use the same extraction order and Unicode character positions. Only selected occurrences change, including repeated values.

The exporter retains run and paragraph styles, tables, images and explicit page breaks. It drops package thumbnails, standard core properties, selected application metadata and ZIP comments. If a selection spans several differently formatted text runs, the replacement inherits the formatting at the start of the selection. Surrounding text retains its own formatting. Fonts still depend on the software and fonts installed on the recipient's computer. Replacement length can change wrapping and pagination; fixed page geometry is not guaranteed.

Links containing replaced text are converted to ordinary styled runs. The hyperlink wrapper, including its tooltip, is removed. Its relationship is removed when no other content in that part references it. Unselected links remain, including a destination intentionally retained by another unselected occurrence.

## Scope and limitations

Formatting-preserving output replaces reviewed text. Rejected and undetected information remains. Images, comments, tracked changes, unsupported drawings, footnotes, endnotes, field instructions, metadata, custom XML, and embedded files are outside the reviewed text mapping and can retain sensitive information. Review or remove that content separately before sharing. Images are preserved rather than analyzed with OCR.

A selection can span a soft line break within a paragraph. Paragraph boundaries, table-cell separators, tabs and page breaks remain separate. Review smaller selections. A merged table cell can appear multiple times in the extracted text while referring to the same underlying XML; those appearances must receive consistent replacement decisions.

Unsupported or malformed Word structures can fail import or export. DOC, DOCM, and encrypted Word files are not supported by this feature. See the [PDF export guide](document-import.md#original-layout-pdf-runtime) for separate PDF options.

## Validation and implementation

- Native imports retain bounded original bytes and exact extracted text behind a source identifier.
- Processing returns transient start, end, original-text, and replacement-token mappings. These mappings do not change the serialized Vault record format.
- Rust checks mappings, Unicode positions, overlap, source identity, and exact reconstruction of the processed preview.
- Python checks source text, bounds, overlap, editable text-node coverage, and merged-cell consistency before modifying XML.
- Python export runs locally without loading detection models or downloading resources.
- Native output uses the save dialog, a temporary output file, and atomic publication after rechecking the review and destination. Python rendering has a shared 90-second wall-clock limit for request and response.
- Existing configurable import limits and the 500,000 UTF-8-byte extracted-text limit remain applicable. Expanded DOCX archives are bounded separately.

## Tests

For the full current suite and installed-package checks, see [Phase 6 testing](phase6-packaging-and-recovery.md).
The existing formatting-specific tests can also run from engines/python:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_docx_export.py -v
```

The 12 DOCX tests cover split styles, exact repeated occurrences, Unicode, headers/tables/footers, adjacent replacements, invalid and stale requests, structural boundaries, merged cells, offline bridge export, structured errors, and hyperlink destinations and tooltips.

Run from apps/desktop:

```powershell
cargo test --locked --manifest-path src-tauri/Cargo.toml
cargo test --locked --manifest-path src-tauri/Cargo.toml original_snapshot_exports_after_source_file_is_removed -- --ignored
npm run build
npm run lint
```

Native tests cover exact Unicode output reconstruction, invalid mappings, source-cache cleanup, transient processing mappings in both modes, and exporting from the original snapshot after deleting the source file. The snapshot integration test requires the local Python environment and python-docx dependency.

Earlier formatting-mode manual checks passed for basic font preservation, headers and footers, tables and images, both processing modes, selecting only the second repeated name, a name split across differently styled runs, edited-source export blocking, Arabic replacements including a manually added name, and three-page output with distinct local font settings and a retained table.

Detection observations for FYP-16: the Arabic example missed the name فاطمة and classified الجامعة الأمريكية as a location. The English sample also produced false positives for font names and the words Remain and Remains. These were corrected or rejected during review; detector changes are outside FYP-17.
