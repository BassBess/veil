# Veil Office user guide

## Personal, host, or join

Veil starts in Personal mode. Open **Office** to host an Office or connect to one. Personal documents and the Personal Vault stay on their own path.

Choose **Create an Office** or **Start hosting**. Select **Only this computer** for a local test or **Devices on my local network** so employees can join. In local-network mode, choose the host address for the network your team uses. Enter it manually if Veil cannot find it. To change the address or port, stop hosting and start with the new settings.

Open **Team**, create an invitation, and select **Copy invitation**. Send that message to the employee through a trusted channel. On the employee’s computer, open **Office → Connect to an Office** and paste the whole message into **Office invitation**. Use **Separate codes** if you received the codes individually. For an existing account, choose **I already have an account** and sign in with your existing password and Office pairing code.

New Office account passwords use exactly 12 ASCII letters and digits, with at least one of each. Existing passwords still sign in, and Office backup passphrases have their own rules. Open **Help** in the main navigation from either mode.

## Administer an Office

**Documents** starts at the client list. Open a client, then a project. The links above the list return to the client or project list. Open **View options → Browse all** to switch between the clients, projects, or documents the current account can access. Administrators use **Team** for employees and invitations. **Settings** contains the account, security and Office administration controls available to your role.

Use **Manage access** inside a project to give employees the permissions they need. If you are the host and need to upload or open originals, explicitly grant the appropriate project permissions to your account. Use **Upload document** to share a file. **History** shows the accessible revisions and processed copies. If **Review latest revision** appears, open **More** to find **History**. Secondary actions such as renaming, archiving and uploading a revision are also under **More**. Renaming a project keeps its existing assignments, documents and pseudonyms.

- **Office Settings** shows the encrypted database size, document content size, and employees who contacted the host within the last 90 seconds. It also shows the network and certificate verification settings. Administrators can rename the Office and refresh the overview.
- **Employee invitations** issues and revokes invitations. **Employees** changes roles, suspends accounts, and removes employees.
- **Office account** changes the current password. The hosting administrator can create a one-use recovery code. Keep it separately from the host. While hosting is stopped, **Recover administrator password** uses that code under the original OS account.
- **Activity history** shows timestamps, event types, and signed-in usernames where applicable. Entries cover authentication, employee and grant changes, document actions, publication, and restoration. Failed sign-ins omit the attempted username. The host retains the most recent 10,000 events.
- **Leave Office** ends the employee session on this desktop. **Stop hosting** shuts down the listener. Returning to Personal also ends the current Office connection or stops the host.

See [shared documents](OFFICE_PHASE6.md) and [shared pseudonymization](OFFICE_PHASE7.md) for the document workflow.

## Back up and recover the Office

1. On the hosting computer, open **Backups and recovery**, choose **Create encrypted backup**, enter a separate backup passphrase, then save a new `.veiloffice` file. Keep the file and the passphrase separately. The Office may pause data requests briefly while Veil takes a consistent snapshot.
2. Choose **Verify backup** and enter the backup passphrase. Veil checks the file integrity and verifies the encrypted database in temporary storage.
3. To recover, choose **Prepare recovery**. Select the backup file and a folder. Veil creates a uniquely named recovery folder and protects its database key under the current OS account. The live Office stays on its separate storage path.
4. Stop the original host. Choose **Host recovered Office**, enter the administrator password that was valid when the backup was created, and choose the recovery folder Veil gave you. The original database remains available separately. Accounts must sign in again, administrators need to issue fresh invitations, and any previous administrator recovery code is cleared from the recovered copy.

Backup files preserve the Office identity and document history. Veil uses a separately keyed SQLCipher snapshot and wraps its key with a passphrase-derived key. Verification checks the complete snapshot digest, page authentication, database integrity, and foreign keys. Creating backups is a manual host action. [SQLCipher export and integrity checks](https://www.zetetic.net/sqlcipher/sqlcipher-api/)

The Office panel checks a connected host while visible and makes up to five automatic reconnect attempts after a connection loss. Use **Reconnect** to try again. If the host restarted or revoked your session, use **Sign in again**.

## Review the copy before publishing

Choose **Preview publication** after reviewing the occurrences. The Office host prepares the processed text without saving a published copy or retaining new mappings. Inspect the preview and any residual findings before choosing **Confirm and publish this copy**. Return to review to change your selections. If the source version, permissions or resulting pseudonyms change, Veil asks you to generate and review a new preview.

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
