# Veil 0.1.1 Windows release acceptance

This pass started at `bf181d5` on `release/veil-windows`. The acceptance machine ran Windows 11 Pro x64, build 26300. The desktop tests used the separate `org.veilapp.windowsrelease.review` identity with a disposable Vault, model catalog and WebView2 profile. The original review fixtures were retained separately.

## Identity and migration

The production setup target is `org.veilapp.desktop`. The Windows backend keeps `%APPDATA%\com.tauri.dev` for the Vault, Office and model catalog. When the production WebView2 directory is missing and a legacy browser profile exists, it uses the legacy profile in `%LOCALAPPDATA%\com.tauri.dev`. If both profiles exist, it opens the production profile. The targeted native test covered a fresh path, a legacy-only path, and two existing profiles. The migration selects a directory without moving or overwriting either profile.

## Native Windows testing

- The full 0.1.0 review installer wrote the Ready to use marker to a new review install with an empty Veil data directory. Advanced remained unavailable. After approval, the installed app downloaded both pinned multilingual bundles from the network, verified them, loaded both, and activated the recommended profile. The two transfers totaled 454,022,330 bytes. An independent check matched all nine files to the pinned sizes, hashes and model revisions.
- The actual review NSIS update registered version 0.1.1 over 0.1.0. It preserved the Vault marker and every downloaded model file byte for byte. The updated app kept the recorded 50 MB import limit and restored the pre-upgrade Vault record exactly. The pre-upgrade interface language was not recorded for this comparison. The Windows browser-profile regression independently passed.
- After the update, the packaged app restarted with offline inference flags and an unreachable external proxy. Both models executed in English, French, Spanish and Arabic, with the expected email detected in each case. The app pseudonymized a new fictional record and restored the exact input under those same conditions.
- The real Windows Open dialog imported a fictional PDF from a path with spaces and accents. The real Save dialog wrote the freshly rendered PDF to the test folder. An independent reader reopened that exact file, found the replacement tokens and unrelated text, and confirmed that the name and email were absent. The review Vault restored the source exactly.
- The production private PDF runtime saved and independently reopened fresh and original-layout results. Both passed the token and residual-text checks, and original layout retained the source page dimensions. The original-layout path through the native Save dialog remains unverified because the automation did not establish the path of that output.
- The English and French installation guide uses screenshots of the actual private review installer. [Installation guide](WINDOWS_INSTALL.md)

## Private candidate files

The production candidate was built from `aec942fafc64b2a6921b4c820a09f446d33d6170`. Windows Authenticode reported `NotSigned`. The executable extracted from NSIS identified itself as Veil 0.1.1 and contained the production app identity. Its private runtime passed `--check-runtime` from outside the checkout with a system-only PATH and invalid developer Python and PDF paths. The standalone portable copy passed the same check.

| File | Size in bytes | SHA-256 |
| --- | ---: | --- |
| `Veil-0.1.1-windows-x64-setup.exe` | 159,424,047 | `9838bb2fb511cd4e8e855e41591d8e426d3e46dee7f9350e96e829340386ddf1` |
| `Veil-0.1.1-source.zip` | 2,971,757 | `3c1d463db3a5437ee3cb755043912b2ab21964bbd4c4ba2dcef9f98e24004fa0` |
| `Veil-0.1.1-windows-x64-notices.zip` | 1,637,800 | `66805951817f1384d113da73475bf4da988a00379f8cbef51b2d35dca2d8cc37` |

The files are in `out/windows-final-acceptance/release-files`. That folder also contains the native file inventory and `SHA256SUMS.txt`. An independent check matched every listed digest, verified the source archive's embedded commit, and reopened the notice archive to check its source, CPython and PDF license files. [Release notes](WINDOWS_RELEASE_NOTES_0.1.1.md)

## Manual and physical gates

The current Windows session lacks an administrator token and Windows Sandbox. The connected-devices check showed one laptop. A genuinely clean account or VM with fresh WebView2 and a production-identity upgrade on that account still needs to be exercised. The test kept the development laptop connected to its network. Physical network disconnection, Windows Hello, and a two-laptop Office run remain manual checks.

1. **NOT TESTED**. On a clean standard Windows account or VM, install the approved production setup. Check that Veil starts and offers detection setup with no Python, Node or model cache installed by the tester.
2. **NOT TESTED**. Take a disposable copy of an existing production installation at 0.1.0, record its interface language and one fictional Vault record, then install 0.1.1. Check the language, model status and exact restored text after restart.
3. **NOT TESTED**. After setup, physically disconnect the test machine's network and restart Veil. Detect and pseudonymize a fictional document, save it and restore it from the Vault. Reconnect before testing Office.
4. **NOT TESTED**. On two Windows laptops, approve a device in a disposable Office, lock and unlock it with Windows Hello, and check reconnect and revocation with a fictional shared project.

The installer and documents are for private approval. Public publication remains gated on signing and the corresponding-source and redistribution review. [Distribution instructions](WINDOWS_DISTRIBUTION.md)
