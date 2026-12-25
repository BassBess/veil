# Veil 0.1.1 for Windows x64

Private release candidate. [Installation guide in English and French](WINDOWS_INSTALL.md)

- The 0.1.1 Windows installer offered **Essential** and **Ready to use** in English and French. Ready to use sets up Standard detection for English, French, Spanish and Arabic. Essential lets users finish setup later. See the [Veil 1.0.0 installation guide](WINDOWS_INSTALL.md) for current options.
- The installer includes a private runtime, fresh PDF export, and original-layout export for eligible PDFs.
- The production app keeps the existing Windows Vault, Office and model directory. When upgrading from the legacy identity, it can reopen the old WebView2 preferences. An existing production browser profile takes priority.

## Notes de version en français

- Le programme d’installation propose **Essentiel** et **Prêt à l’emploi**. La détection standard prend en charge l’anglais, le français, l’espagnol et l’arabe. L’option **Avancé** est indisponible.
- Veil inclut les composants nécessaires à l’export PDF, avec conservation de la mise en page d’origine pour les fichiers compatibles.
- La mise à jour conserve le dossier Windows qui contient le coffre, les données Office et les modèles. Elle ouvre les anciennes préférences d’interface si aucun profil de production n’existe déjà.

## Release files and source

The setup, exact Veil source archive, Windows third-party notices, native runtime file inventory and `SHA256SUMS.txt` are prepared together. `notices/VEIL-SOURCE.txt` inside the installer identifies the compiled commit. Use the source archive from that same build.

The Veil archive includes the project license, dependency locks and build instructions. The original-layout backend uses the pinned PyMuPDF Lite 2.3 wheel. Its upstream source distribution and license are listed on the pinned release page. The native runtime inventory and notices describe the shipped files. The matching third-party native source and redistribution review remain public distribution gates. [Windows packaging instructions](OFFICE_PACKAGING.md) · [Distribution and corresponding source](WINDOWS_DISTRIBUTION.md) · [PyMuPDF Lite 2.3 files](https://pypi.org/project/pymupdf-lite/2.3/#files)
