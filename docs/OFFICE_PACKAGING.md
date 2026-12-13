# Veil Office Windows packaging

## Runtime and first launch

The Windows release expects its private runtime at `lib/veil/engine/python.exe` beside the installed desktop executable. The portable preview layout with the executable in `bin` also resolves to `lib/veil/engine/python.exe`. Development still uses the project virtual environment or an explicitly configured debug interpreter. The packaged bridge loads Pango and its DLL dependencies from `lib/veil/engine/native`, and uses its `fonts.conf` when supplied. [Tauri resource locations](https://v2.tauri.app/reference/javascript/api/namespacepath/#resourcedir) · [WeasyPrint Windows dependencies](https://doc.courtbouillon.org/weasyprint/v70.0/first_steps.html#windows)

A lightweight package can provide the application and its runtimes with an empty model library. **Open inference setup** explains why detection is unavailable for the current language and keeps manual review available. **Settings → Inference → Profiles** offers the two pinned **Veil Default v1** model downloads and an explicit activation action. The existing model import also accepts a verified local copy. Installed model artifacts are shared by profiles.

## Reference preview

The existing `%LOCALAPPDATA%\VeilPreviewBuild54c16cb` was read as a reference. It uses the portable executable layout, private CPython, an included native font stack and verified Horizon Small and Nym Small model seeds. The tracked resolver and readiness controls work independently of the preview location. No preview files or models belong in Git.

The native Windows installer, installed-size measurements and installer smoke checks are tracked under Phase 13 in [Office progress](OFFICE_PROGRESS.md).
