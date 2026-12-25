# Windows provisioning review

24 December 2026 · Windows x64 · `release/veil-windows` from `fca4169`

This report covers the initial two-option setup. See the [Veil 1.0.0 installation guide](WINDOWS_INSTALL.md) for the current options.

| Phase | Result |
| --- | --- |
| 4. Provisioning | **Ready to use** records the choice and installer language. The first app launch checks the installed standard files, downloads only missing or damaged files through the existing resumable downloader, and activates standard detection once it can load both verified bundles. Pause and Resume retain partial files. Cancel discards the current partial transfer and keeps completed models. A working custom configuration is preserved during upgrades. |
| 5. Onboarding | **Essential** shows a bilingual welcome when setup is needed. The app checks the required size before offering the download. **Set up later** dismisses the welcome and leaves manual review available. The completion screen requires verified files and an active, loaded standard configuration. |
| 6. Settings | This milestone added the Standard languages, status and setup controls to **Settings → Automatic detection**. Technical model names, profile details and diagnostics stay in Developer mode. An existing interface language preference has priority over the installer language. |

## Verification

- Native Windows parser test and bilingual NSIS hook compilation passed. The NSIS test compiled the actual marker-writing hook.
- The 18 targeted frontend tests, TypeScript production build and touched-file ESLint checks passed.
- The Windows engine passed 16 targeted model tests for missing bundles, intact cached bundles, missing individual files, same-size corruption, after-restart resumption and repair. A separate offline check hashed the real cached standard bundles, returned an empty download plan, activated them and detected a fictional name and email.
- The 52 Windows export regressions passed with the pinned PyMuPDF Lite runtime and native rendering dependencies.
- Edge exercised the production frontend in a disposable profile with fixture IPC. This verified French Essential onboarding and deferral on restart, English Essential preparation and completion, and the Ready automatic start, pause, resume, cancellation, retry and activation. The normal Settings page hid technical model names.

## Next review

The previous `Veil-Setup.exe` is the Phase 3 design artifact. The new installer handoff and first-launch code are committed on this branch. A new combined installer and clean-account installation, upgrade and live download rehearsals remain for packaging acceptance. The provisioning checks used cached models and synthetic transfer fixtures.

Resume with Phase 7 after reviewing these changes. Use a disposable Windows account for the next combined installer rehearsal. Test the actual **Essential** and **Ready to use** paths, restart with an interrupted transfer, and verify that the existing Vault, Office data, model cache and interface preference survive upgrades.
