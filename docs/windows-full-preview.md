# Windows Full portable preview

Extract the entire ZIP into a short local folder and double-click
`Launch Veil.cmd`. See `INSTALL.txt` for requirements and troubleshooting.
The private workflow compiles the desktop, stages the Python engine, and
builds and validates the ZIP from one checkout. The archive includes the
full Git revision and the workflow supplies the ZIP SHA-256 separately.
Cargo and npm use their lockfiles. The build also pins the standalone
Python archive, Windows wheels, MSYS2 PDF libraries, and model artifacts.
The runner image, Microsoft CRT from Visual Studio, and installed WebView2
can change. The workflow does not promise identical compiled binaries
across runner image updates.

Veil uses the Windows Roaming AppData known folder for the model library
and Vault. Setup installs through the model store, preserving model IDs,
custom mappings and existing profile choices. For a fresh catalog, setup
preloads both neural models and saves and activates Veil Default in a
single database transaction. Subsequent launches verify the bundled
artifacts and recover missing or damaged pinned files. A malformed catalog
or unsafe path requires support so its contents can be preserved.

## Redistribution scope

- The Horizon Small checkpoint declares Apache 2.0 and ships its pinned
  model card, LICENSE and upstream NOTICE. Nym Small declares MIT in
  its pinned model card, with the upstream mmBERT MIT text included.
  Data used in training is outside this package.
- Python carries its own licenses. Installed Python wheels retain their
  distribution metadata and licenses. The Archivo fonts carry their OFL
  text. PDF libraries ship app-local MSYS2 UCRT64 DLLs and available
  notices. The private companion artifact supplies the exact matching
  MSYS2 source packages. Keep it available with the binary preview.
- Microsoft CRT files come from Visual Studio's x64 redistributable CRT
  folder. Their versions and hashes are recorded with the package.
  Distribution is subject to the Visual Studio license and applicable
  REDIST list. WebView2 is a Windows prerequisite and is acquired
  separately when absent.
- Veil has no owner-selected public distribution license. Scope is the
  authorized private preview. Public distribution requires owner and
  third-party license review.

[Horizon model revision](https://huggingface.co/Horizon-Labs/pii-redactor-small/tree/a20835db9e671267b21a2951f5bf2c76e4901708)
· [Nym model revision](https://huggingface.co/Wismut/nym-pii-multilingual-small/tree/4348999cd3c2e20c49615e9af7c6bbb45b64cd85)
· [mmBERT model](https://huggingface.co/jhu-clsp/mmBERT-small)
· [MSYS2 sources](https://repo.msys2.org/mingw/sources/)
· [Microsoft redistribution terms](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files)
· [Standalone Python release](https://github.com/astral-sh/python-build-standalone/releases/tag/20261208)

## Remaining limitations

This is unsigned and needs existing Edge WebView2 on Windows 10/11 x64.
Windows workers use Veil's Python network audit hook during local
inference. Linux's namespace isolation is platform-specific. Windows
Hello and the physical laptop experience require separate validation.
Phase 7 experimental models and runtime are optional and excluded.
