# Veil Office user guide

## Personal, host, or join

Veil starts in Personal mode. Open **Office** to host an Office or connect to one. Personal documents and the Personal Vault stay on their own path.

Create an Office with an administrator password and an address such as `127.0.0.1:7443` for a test on one computer. For a local network, use the host computer’s private IPv4 address and an available port. To change the address or port, stop hosting and start again with the new address. Share the pairing code through an already trusted channel and issue a single-use invitation for each new employee. The employee chooses **Join an Office**, enters the pairing code and invitation, and creates an account. A returning employee uses **Sign in** with the pairing code and their password.

## Administer an Office

- **Office Settings** shows the encrypted database size, document content size, and employees who contacted the host within the last 90 seconds. It also shows the network and certificate verification settings. Administrators can rename the Office and refresh the overview.
- **Employee invitations** issues and revokes invitations. **Employees** changes roles, suspends accounts, and removes employees. Open a project’s **Project assignments** to give individual employees the permissions they need.
- **Office account** changes the current password. The hosting administrator can create a one-use recovery code. Keep it separately from the host. While hosting is stopped, **Recover administrator password** uses that code under the original OS account.
- **Activity history** shows timestamps, event types, and signed-in usernames where applicable. Entries cover authentication, employee and grant changes, document actions, publication, and restoration. Failed sign-ins omit the attempted username. The host retains the most recent 10,000 events.
- **Leave Office** ends the employee session on this desktop. **Stop hosting** shuts down the listener. Returning to Personal also ends the current Office connection or stops the host.

See [shared documents](OFFICE_PHASE6.md) and [shared pseudonymization](OFFICE_PHASE7.md) for the document workflow.
