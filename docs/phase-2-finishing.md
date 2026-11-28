# Phase 2 finishing pass

## Navigation and preferences

The main navigation is **Anonymize**, **Pseudonymize**, **Vault**, and **Settings**. Settings contains:

| Settings tab | Controls |
| --- | --- |
| Detection Categories | Global and per-group selection, individual categories and subtypes, active custom categories, and project-scoped saved phrases |
| Inference | **Profiles** and **Model Library** |
| Documents | Import size limit |
| Vault & Security | Vault sign-in and authentication |
| Data Management | Clear workspace, clear project history, and reset the entire Vault |

Settings tabs support the Left and Right arrow keys, Home, and End. Inference keeps both panels mounted during navigation. The selected tabs, profile drafts, model configuration, and unsaved phrase edits survive tab switches. An active download keeps polling while its panel is hidden. Job controls still prevent conflicting changes to the engine during inference. Data management actions retain their confirmation prompts.

Fresh installs enable every built-in category and any custom categories supplied by the active profile. Preference schema v3 reads the existing v2 or v1 list and preserves it exactly, including an empty list or a list identical to an old default. New built-in categories stay off for established preferences until selected. Custom choices persist by code across profile changes. Global Clear all also turns off future custom categories until selected. Select all enables all currently available categories. The document controls show the enabled count and a scope notice when categories are excluded. A result with no matches refers to enabled categories only.

Saving phrases leaves the category selection intact. Enable **Indirect identifiers** to include saved phrases in a detection run.

## Credential recognition

The shared rule already accepted credentials following an explicit field separator. The Arabic example uses a joined conjunction, a possessive phrase, and a copula. With no field anchor, the detected spans depended on the models’ labels and boundaries. A bounded declaration grammar now supports Arabic, English, French, and Spanish cues. Arabic vowel marks can be folded while matching the cue. Value spans retain their original Unicode offsets.

Quoted values may contain spaces and punctuation. In narrative declarations, unquoted values stop at whitespace or a list delimiter, and sentence-ending periods remain outside the replacement. For unquoted prose declarations, a credential-like shape helps distinguish values from descriptions such as “weak” or “incorrect.” The existing field evidence favors a whole declared password over conflicting username or PIN fragments. The configured neural steps still run.

| Fictional probe | Before in the installed combined profile | After |
| --- | --- | --- |
| `وكلمة المرور الخاصة بي هي BlueTiger123.` | `BlueTiger123` labeled as username. The reported desktop run fragmented it into username and PIN. | One password at code-point offsets `[26, 38)`. The replacement is `وكلمة المرور الخاصة بي هي PASSWORD_001.` |
| Arabic declaration with diacritics, `«قمر سرّي ٣!»`, and a separate username | Username only | Whole quoted password and separate username |
| `Mon code PIN est 9384.` in the French probe | Phone | PIN |
| Arabic password declaration followed by `رقم جواز السفر: AB1234567.` | Username and passport | Password and passport |
| `كلمة المرور الخاصة بي هي خاطئة، لذا غيّرتها.` | No detection | No detection |

Weakly signaled bare values, obfuscated credentials, and language variants outside these cues still depend on the rest of the profile and user review. Use quotes to make whitespace, a list delimiter, or a trailing period part of an explicit credential.

## Modified files

- Desktop preferences and layout. `apps/desktop/src/App.tsx`, `App.css`, `EnginePanel.tsx`, `SettingsTabs.tsx`, and `taxonomy.ts`.
- Shared credential rules. `engines/python/veil_engine/structured.py`.
- Regressions. `engines/python/tests/test_credential_context.py`, `apps/desktop/tests/taxonomy.test.mjs`, and `apps/desktop/tests/settings.browser.mjs`.
- Documentation. `docs/core-engine-phase-2.md` and this report.

## Manual desktop checklist

1. Open Settings at a small window size. Traverse both tab rows by keyboard. Check that category and subtype selections remain after switching views and restarting. Try Clear all, confirm Detect is disabled, then select only Password and check the scope notice.
2. Run the Arabic examples with the combined profile. Confirm the period remains outside the replacement. Pseudonymize and restore in an isolated test Vault.
3. Open a profile draft, switch to Model Library, and return to the draft. Start an authorized download or repair and navigate away. Return to check its progress and validation state. Start detection and switch views before it finishes.
4. Open Data Management and cancel each confirmation. Verify the workspace, Vault records, and mappings remain available.

## Running the browser check

The check uses headless Firefox at 850 × 680 and substitutes Tauri IPC with local test responses. Start the Vite development server on port 5178. In another shell, start an isolated Firefox profile with `firefox --headless --no-remote --profile /path/to/empty/test-profile --remote-debugging-port 9423`. Run `node tests/settings.browser.mjs` from `apps/desktop` with Node.js 22. Native rendering and operating system file dialogs require a desktop check.

## Verification and timing

All 124 Python tests, 77 Rust checks, and 25 frontend unit tests passed. ESLint and the production build passed. The full Python and Rust suites used isolated test data and the existing temporary Arabic runtime. The frontend browser check exercised real React rendering, keyboard navigation, category controls, saved phrase and inference drafts, confirmation dialogs, and navigation during mocked Tauri download and detection requests. The model-install, repair and configuration regressions exercise the corresponding backend workflows. Installed Horizon Small and Nym Small INT8 also ran together with sockets blocked in a separate local inference check.

The timing comparison used the same installed combined profile and ten fictional probes, with 30 measured warm requests per measurement. Two rounds reversed before and after order. The isolated structured scan timed 60 warm passes over 106 fictional documents per measurement, using the same cached-email-verification stand-in in both versions.

| Measurement | Before → after, round 1 | Before → after, round 2 |
| --- | ---: | ---: |
| Median structured scan, 106-document batch | 12.72 → 15.81 ms | 14.07 → 17.02 ms |
| Combined profile median | 56.3 → 61.2 ms | 67.7 → 71.5 ms |
| Combined profile p95 | 89.9 → 94.9 ms | 109.1 → 111.1 ms |

The isolated scan added about 0.03 ms per document at the median. End-to-end timings include neural inference and vary by run. These measurements describe the fixture workload.
