# Phase 6.1 third-party materials

The private NixOS install tree includes the native Veil binary, bundled frontend assets, the default Python environment, and a root for a pinned Nix closure. Optional GLiNER is acquired and installed separately. The dependency inventory records exact versions, declared licenses, reference indexes and sources where available, Cargo Linux build/runtime classification, npm lock integrity, and the native store closure. Package metadata is declarative evidence. License-text and source-offer obligations still require review for any redistributed artifact.

| Material | Declared terms and packaging boundary |
| --- | --- |
| Archivo Black and Archivo Narrow | SIL Open Font License 1.1. Both bundled fonts ship with their OFL notices. |
| DejaVu, Noto, Noto CJK and Noto Color Emoji | Supplied by the Nix runtime closure. DejaVu has Bitstream Vera-derived terms. Noto families are recorded as OFL where the pinned Nix metadata supplies that declaration. Review the exact closure and its upstream notices before redistribution. |
| WeasyPrint and PDF parsing | The package uses WeasyPrint 70.0 and pypdf 6.21.4. Review the installed metadata and their dependencies' terms. The AGPL/commercial PyMuPDF development inspection package stays out of the release tree. |
| GTK3, GLib, WebKitGTK, Pango, HarfBuzz, fontconfig and native libraries | Supplied by pinned Nix paths or vendored build dependencies. The selected Nix metadata and full closure list are in the inventory. Inspect native notices, bundled components and source obligations before shipping. |
| SQLCipher, SQLite and OpenSSL | The Rust lock resolves rusqlite with bundled SQLCipher and vendored OpenSSL. Review the exact vendored SQLite, SQLCipher and cryptographic components and their notices with the build provenance. |
| Optional GLiNER and CPU Torch | Separate Linux CPython 3.12 lock. PyPI supplies the GLiNER dependencies and PyTorch's CPU index supplies the CPU wheel. The installed runtime records each distribution's declaration. Some packages declare different licenses for bundled files. |
| Horizon Small, Nym Small and GLiNER2.5 Multi | Model declarations list Apache-2.0, MIT and Apache-2.0 respectively. Weights remain separately authorized downloads or imports. Review each pinned repository and any upstream attribution conditions. |
| Legacy language assets and research data | Outside the release package. Terms differ by source. Some previously used research materials carry noncommercial conditions. Preserve source-specific notices and resolve any missing terms before sharing. |

Veil has no owner-selected distribution license in this checkout. A private working install and verified hashes do not grant redistribution rights. The owner must decide the application license, distribution scope, notices and source obligations before any public release.

Phase 6.2 updates the desktop tooling lock to MIT-licensed cross-spawn 7.1.2 through ESLint's existing semver range. The separate hashed test overlay keeps PyMuPDF and the legacy NLP fixtures out of the packaged environment. Consult the Phase 6.2 dependency inventory and release gates for current advisory coverage. [Corrective maintenance](phase6-2-corrective-maintenance.md)
