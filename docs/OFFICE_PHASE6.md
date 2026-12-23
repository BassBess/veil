# Phase 6 · Shared projects and documents

## Walkthrough

1. Start hosting in Veil and connect an employee with an Office invitation. Use the same build on the host and employee computers.
2. In **Office → Shared projects**, choose **New shared project** and enter a name.
3. Open the project and choose **Manage access**. For the fictional test, assign a Member original viewing, original downloading, editing, and archiving permissions. Check the hosting administrator’s grants if they need to open files. Reviewer access is limited to explicitly granted processed content.
4. From the Member desktop, refresh and open the project. Upload a PDF, DOCX, or UTF-8 TXT file. The limit is 8 MiB per file. A host with the existing Python document runtime validates PDF and DOCX files. Original bytes and extracted text are encrypted separately.
5. Open **History** to view a text preview or save an authorized revision through the native file picker. Use **Upload revision** to replace a file with the same format. Rename retains the original extension. Archive and recover through **Include archived**.
6. On the other desktop, use **Refresh** to pick up changes. Open the same revision on both computers, upload competing revisions, and confirm that the stale upload is rejected. Refresh before retrying an edit. For a lost response, retry the same file from the same workspace without changing its requested document version.

Use fictional files. A preview represents extracted text and may omit PDF images or container metadata. Downloading an original returns the original bytes. Phase 6 exposes existing processed content to authorized reviewers. Producing shared pseudonyms and restoration is Phase 7.

## Storage and authorization

Schema version 2 adds optimistic versions to documents and durable upload receipts tied to the employee, transfer ID, document, revision, and request digest. The store commits the revision, original bytes, extracted text, receipt and audit event as a single transaction. It publishes no document when a connection drops before sending the full body. Retrying the same request returns its committed revision, while reusing its transfer ID for a different file is rejected.

Only the native host opens SQLCipher. Browsing and history apply permissions in the host queries. Clients cannot specify a project to override the project stored on a document. Original viewing and downloading are checked separately. Processed-only readers search neutral document labels and receive no original filename, upload author, or upload date. Administrators may manage projects and assignments, but document reads require explicit project grants. Assignment edits compare the prior grant set against current storage.

Each authenticated TLS file exchange starts with a bounded request and sends the bytes separately from the JSON metadata. The host authorizes the upload before accepting its body, caps simultaneous transfers, verifies the complete body and checks authorization again before committing. Downloads verify the stored digest on the host and the transfer digest on the desktop before a file can be saved. The native picker keeps paths in Rust. For drag and drop, the desktop checks the submitted path against a single-use native drop before reading the file.

## Verification boundaries

The repeatable tests use temporary directories and independent clients over real loopback TLS. The focused PDF and DOCX test requires the local document runtime and two fictional fixtures named `fictional.pdf` and `fictional.docx` under `VEIL_OFFICE_FORMAT_FIXTURES`. Each fixture should contain the text `Fictional format check`. Run `cargo test --locked --lib office_pdf_and_docx_through_real_tls -- --ignored` from `apps/desktop/src-tauri`.

For a physical test, bind the host to its private IPv4 address and connect two Veil desktops using the trusted pairing code. Repeat the workflow once with a Member and once with a Reviewer. Check native file dialogs, disconnect and retry, and confirm the Reviewer cannot discover original-only files. Office keeps its own catalog and never imports the Personal Vault.
