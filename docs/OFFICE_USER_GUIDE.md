# Veil Office user guide

## Personal, host, or join

Veil starts in Personal mode. Open **Office** to host an Office or connect to one. Personal documents and the Personal Vault stay on their own path.

### Join with a device code on Windows

1. On the host, choose **Create an Office** or **Start hosting** and verify your system sign-in. In **Team**, use **Enable device sign-in** if prompted. Select **Open enrollment**, then **Copy join code**. Share the code privately.
2. On another computer on the same network, choose **Join with device code**, enter your display name and the code, and select **Request access**. The host checks the person and device name in **Team → Device requests**, then selects **Approve** or **Decline**.
3. After approval, choose **Reconnect** and verify your system sign-in. The host assigns project permissions in **Manage access**. The host can close enrollment or revoke a device from **Team**.

Use **Connection details** to enter an address manually if automatic connection fails.

### Join with a password invitation

For password-based hosting, choose **Only this computer** for a local test or **Devices on my local network** so employees can join. Choose or enter the host address for your network. To change the address or port, stop hosting and start with the new settings.

Open **Team → Invite employee**, choose a role, select **Create invitation**, and select **Copy invitation**. Send the message privately. On the employee’s computer, choose **Use a password invitation** on Windows or **Join an Office** on other platforms and paste the message into **Office invitation**. Use **Separate codes** if you received the codes individually. For an existing account, choose **I already have an account** and sign in with your existing password and Office pairing code.

New Office account passwords use exactly 12 ASCII letters and digits, with at least one of each. Existing passwords still sign in, and Office backup passphrases have their own rules. Open **Help** in the main navigation from either mode.

## Share and review a document

1. As an administrator, choose **Shared projects → New shared project**, type a name and select **Create project**. Veil automatically gives the creator **View original text**, **Upload and edit documents** and **View processed files** on this project. Use **Manage access** to adjust these permissions later. Existing projects keep their permissions.
2. In the selected project, click **Upload document** or drop one PDF, DOCX or UTF-8 TXT file there. The limit is 8 MiB. The original is uploaded to the Office immediately. If the upload area is missing, ask a project manager for **Upload and edit documents**.
3. With permission to view original text and edit documents, review opens after upload. You can also select **Review** beside a file. Choose **Pseudonymize** or **Anonymize**, then use **Detect** or choose **Review manually**, select text, and choose **Add information**. Review the matches before previewing and publishing.
4. Use **Team** to invite people. After they join, open the project and select **Manage access**, expand their name, choose permissions and save. For someone who should only read published copies, grant only **View processed files**.

Select a file name for its revision history and published copies. The **…** menu on each row contains other permitted actions, including **Upload revision**, **Rename** and **Archive**. Select **Include archived** to recover a document.

Administrators with archive permission can choose **Delete document** from the document’s **…** menu to remove every revision and processed copy. Administrators can choose **Delete project** from the **…** menu beside **Manage access** to remove the entire project, including archived documents and project mappings. Both actions require confirmation and affect everyone. Existing backups and exported files remain unchanged.

## Upgrading existing Offices

Update the host and other computers together. Make an encrypted backup before opening an older Office in this version. The host upgrades the database automatically on opening it. Projects appear in one list. Duplicate names get numbered suffixes, and previously archived groups leave their projects archived. The upgrade removes group names and preserves project IDs, document history, permissions and pseudonyms. Older builds cannot open the upgraded database.

## Administer an Office

Open **…** beside **Projects** to see **All documents** across your projects. Administrators can use **Archived projects** to recover a project with its previous permissions. Renaming a project keeps its assignments, documents and pseudonyms.

- **Office settings** opens **Overview** automatically for administrators. Here you can rename the Office, check database and document sizes, and see the host and employees active in the last 90 seconds. Choose **Network and security** for the address and certificate details. Employees open directly to this section.
- Use **Invite employee** to issue invitations and **Pending invitations** to revoke them. **Employees** changes roles, suspends accounts, and removes employees.
- **Office account** changes the current password. The hosting administrator can create a one-use recovery code. Keep it separately from the host. While hosting is stopped, **Recover administrator password** uses that code under the original OS account.
- **Activity history** shows timestamps, event types, and signed-in usernames where applicable. Entries cover authentication, employee and grant changes, document actions, publication, and restoration. Failed sign-ins omit the attempted username. The host retains the most recent 10,000 events.
- **Leave Office** ends the employee session on this desktop. **Stop hosting** shuts down the listener. Both controls are in **Office settings**. Switching to **Personal** keeps the Office session running.

See [shared documents](OFFICE_PHASE6.md) and [shared pseudonymization](OFFICE_PHASE7.md) for the document workflow.

## Back up and recover the Office

1. On the hosting computer, open **Backups and recovery**, choose **Create encrypted backup**, enter a separate backup passphrase, then save a new `.veiloffice` file. Keep the file and the passphrase separately. The Office may pause data requests briefly while Veil takes a consistent snapshot.
2. Choose **Verify backup** and enter the backup passphrase. Veil checks the file integrity and verifies the encrypted database in temporary storage.
3. To recover, choose **Prepare recovery**. Select the backup file and a folder. Veil creates a uniquely named recovery folder and protects its database key under the current OS account. The live Office stays on its separate storage path.
4. Stop the original host. Choose **Host recovered Office**, enter the administrator password that was valid when the backup was created, and choose the recovery folder Veil gave you. The original database remains available separately. Accounts must sign in again, administrators need to issue fresh invitations, and any previous administrator recovery code is cleared from the recovered copy.

Backup files preserve the Office identity and document history. Veil uses a separately keyed SQLCipher snapshot and wraps its key with a passphrase-derived key. Verification checks the complete snapshot digest, page authentication, database integrity, and foreign keys. Creating backups is a manual host action. [SQLCipher export and integrity checks](https://www.zetetic.net/sqlcipher/sqlcipher-api/)

The Office panel checks a connected host while visible and makes up to five automatic reconnect attempts after a connection loss. Use **Reconnect** to try again. If the host restarted or revoked your session, use **Sign in again**.

## Review the copy before publishing

Review detections as in Personal. Choose a match to see it in context, or use **More** to change its category, correct its range or move to the next match. Use **Review options** to search and filter. For repeated names, confirm the identity in context before linking them.

Choose **Pseudonymize** or **Anonymize** below the results to preview the copy. This includes eligible pending matches. **Process accepted only** leaves pending matches unchanged. Check the original and result side by side before sharing. The Office host prepares the processed text without saving a published copy or retaining new mappings. Inspect the preview and any residual findings before choosing **Confirm and publish this copy**. Return to review to change your selections. If the source version, permissions or resulting pseudonyms change, Veil asks you to generate and review a new preview.

Update both the host and clients together for this feature. Veil's Office protocol negotiation requires a matching version before review data can be sent. A client that cannot connect after an upgrade should check the host version and confirm the pairing details.

## Platform choices and connection interruptions

| Platform | Host and prepare backup recovery | Join through a password invitation | Enroll or reconnect with a device code | Verify a backup |
| --- | --- | --- | --- | --- |
| Windows | Yes, with supported Windows account protection | Yes | Yes | Yes |
| macOS | Yes, with access to the account Keychain | Yes | Unavailable | Yes |
| Linux | Unavailable | Yes | Unavailable | Yes |

On Windows, choose the device join option when your administrator provided a
device code. Choose **Use a password invitation** when they sent the older
invitation message. Both workflows use the permissions assigned on the host.

While reconnecting to the same Office session, the open review stays in
memory. Veil checks access and the original revision before showing it again.
Signing out, losing access or switching accounts discards the review. If a
connection ends before Veil can confirm a publication, choose **Check or
retry publication**. This sends the same request and confirmation. The host
can return an existing receipt or complete the original request if its
preview still applies. If Veil reports a changed document or expired preview,
refresh the document and review a new preview.

Preparing recovery clears the backup's enrolled devices, active sessions,
and invitations. Enroll devices again before access is granted. The backup
restores accounts and project grants to their saved state. Review users,
roles and project assignments in the isolated recovered Office before
sharing it on your network. Restored passwords may also be older.

The host keeps an unconfirmed publication preview for up to five minutes.
Returning to review releases it when connected. Keep the original request
when a publication outcome is unknown and use **Check or retry publication**
before opening a new preview.
