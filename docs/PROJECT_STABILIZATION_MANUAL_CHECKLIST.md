# Veil manual acceptance checklist

Use the fictional files in `out/Veil Manual Acceptance Pack` and check `ANSWER KEY.md` for expected values. Write exports outside the pack so the originals stay available. Use a disposable Vault and Office.

1. Open Veil, choose **Anonymize**, and click **Upload document**. Open `EN-01 Clinic intake.txt`, select English, and click **Detect**. Open **Review**, accept one occurrence of the repeated email, and reject the other. Click **Anonymize**, then **Export**. Save under a new filename and reopen it. The accepted occurrence should be replaced; the rejected one and the ordinary blue-room sentence should remain. File a bug if the highlight points at the wrong text, the rejected occurrence changes, or the original file changes.
2. Repeat with one English and one French file of each format. Choose French for the French files. Check the specific features in the answer key, including CSV quoting, Word layout, spreadsheet formulas, slideshow notes, and the PDF pages. If a format offers plain text or a fresh PDF in place of original layout, verify the options shown in the export dialog and record which you used. Check hidden content separately for exports that preserve the original layout.
3. Open **Pseudonymize**, unlock the disposable Vault, and pick or create a test project. Upload a fixture, click **Detect**, approve two occurrences of the same confirmed identity, then click **Pseudonymize**. The two replacements should match. Go to **Vault**, open the project and its saved document, and restore it. Lock the Vault, exit Veil, reopen it, and repeat restoration. The original text should return, including accents. A different project must keep its own identity records.
4. Import `Mixed EN FR ES AR.txt` and `Holdout/Unseen multilingual handover.txt`. Try Auto if your profile supports it, then repeat with explicit language choices. Compare the highlight text with the answer key. In particular, both contacts in the mixed sample should be recognized and `twice` should remain ordinary text. Record any fragmented names and which profile and language produced them.
5. Import `Edge cases/Invalid PDF.pdf`, then `Edge cases/Image-only scan.pdf`. Expect an actionable import error for the invalid file and a clear no-text or OCR limitation for the image-only scan. Import `Long 10000 words.txt`, click **Detect**, cancel during processing if available, then scan again. The completed scan should find the final email. A late result from a cancelled scan must never overwrite a newer document.
6. Open **Settings**, change the interface to French, and restart. Check that the choice persists and pasted text stays unchanged. Turn Developer mode on, inspect the advanced controls, then turn it off and run the same fixture using ordinary detection. With a separate test account or empty model directory, verify that missing models show a setup action and size. Cancel it before download. Manual review should remain available.
7. With the required models verified and installed, disconnect from the network when convenient and repeat one Personal scan, export, and Vault restoration. Reconnect afterwards. Record any message that blocks a flow with the files already installed.
8. In **Office**, start a disposable Office, copy its join code, and open **Join an Office** on a second device on the same private network. Enter a fictional display name and the code. Decline the first request; it should gain no access. Approve a second request and assign the employee to one test project. Publish a processed document from the host and check it appears on the employee device. Check that the employee cannot see a second unassigned project or restore without permission. Reconnect after locking the employee device, then revoke it on the host and check access ends. An expired code should fail. Keep Windows Firewall enabled.

Record the date, build revision, file, selected language/profile, and the first unexpected step. Manual status uses `PASS`, `FAIL` or `NOT TESTED`. Only Assil's confirmation changes these statuses. Automated and operator-run native evidence is recorded separately.

| Manual check | Assil’s result |
| --- | --- |
| Anonymize with accepted and rejected repeats, then save and reopen | NOT TESTED |
| EN and FR import, export, reopen and formatting across all six formats | NOT TESTED |
| Pseudonymization, project isolation and Vault restore after restart | NOT TESTED |
| Four languages, repeated entities and detection boundaries | NOT TESTED |
| Invalid/scanned input, long scan, cancellation and retry | NOT TESTED |
| French persistence, Developer mode, missing models and setup cancellation | NOT TESTED |
| Offline scan, export and restore | NOT TESTED |
| Office approval, project access, publication, reconnect and revocation | NOT TESTED |
