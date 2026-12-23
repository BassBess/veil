# Phase 7 · Shared pseudonymization

## Walkthrough

1. Host a fictional Office. Create two shared projects. Assign the people who will review and publish **View original text** and **Upload and edit documents**. Also give them **View processed files** if they need to inspect their published copies. Give the Reviewer **View processed files** only.
2. In the first project, upload a fictional PDF, DOCX, or TXT. Review opens after upload. To return later, select **Review** or open **History** and choose a specific revision. Use **Detect** with the active local inference profile or choose **Review manually**, select text and use **Add information**. Veil analyzes extracted text on your computer with the selected built-in categories in English, French, Spanish, or Arabic.
3. Use **Accept** or **Reject** for each suggestion. Use **More → Next match** to inspect repeated text. For the first name, choose **Create new identity**. When the same confirmed person appears again in this copy, choose **Link to an earlier occurrence**. If the same name refers to two people, confirm separate identities. Publish the processed copy.
4. From a second signed-in desktop, open another document in the same project. For the confirmed person, choose **Use an existing project token**. **Find matches in this project** suggests tokens for previously confirmed spellings of that specific occurrence. For a spelling variation, enter the known token after confirming the match. Publish and verify the same token appears in both documents.
5. Open **History** to view or download the processed TXT. Use **Review and process** on the source revision to correct a match. Publishing updates that revision’s shared processed copy. Veil replaces its alias confirmations and preserves confirmations from other source revisions. A stale review must be reopened after refresh.
6. From the Reviewer account, verify that the processed copy is visible. From a separate Member account with **View processed files** and **Restore identities**, use **Restore identities** and compare the restored text with the extracted original. Repeat with **Anonymize**, which publishes category placeholders without persisting a restoration record for the copy. Use an unrelated project to check that its identities start independently.

## Boundaries

- Office publication and restoration work on extracted text. Published copies download as TXT. Document formatting, metadata, images, scans without extracted text, and other embedded content are outside this workflow. Review the full published content for remaining identifying information.
- Review accepts up to 500,000 UTF-8 source bytes, 1,000 approved ranges, and 500 Unicode scalars per range. The host produces the shared copy from the selected source revision and records a generic audit event.
- Each revision has one current processed copy. Republish replaces it. Previous downloaded copies remain with their recipients. Original revisions remain in Office and require their own grants. Anonymized copies have no associated restoration record.
- The Office host owns the encrypted mapping and returns scoped token suggestions. The employee app uses its existing local inference profile and its selected built-in categories. Personal saved phrases and the Personal Vault stay outside the Office workflow.

## Verification

From `apps/desktop/src-tauri`, run `cargo test --locked --lib shared_pseudonyms_and_restoration_work_across_independent_tls_clients` with access to the OS account key store. This uses fictional documents, several independent clients, a real loopback TLS host, and temporary databases. Run `cargo test --locked --lib authorized_office_snapshot_runs_through_local_engine_before_publication -- --ignored` with the local Python engine and English recognizers to exercise local detection from a host-authorized snapshot.

For a two-computer check, repeat the walkthrough using the trusted pairing code and an explicitly chosen private network address. Verify the native open and save dialogs and that switching out of Office clears the open review and restoration panel.
