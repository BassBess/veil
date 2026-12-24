# Veil 0.1.2 Advanced detection acceptance

Windows 11 x64, beginning at `96186f6` on `release/veil-windows`. The existing 0.1.1 setup still matches SHA-256 `9838bb2fb511cd4e8e855e41591d8e426d3e46dee7f9350e96e829340386ddf1`.

## Cache and download

| Item | Bytes | Evidence |
| --- | ---: | --- |
| Pinned model pack | 1,203,735,744 | Five files in the existing model manifest |
| Pinned Windows CPU wheels | 646,958,824 | Nine wheels, including the temporary offline installation helper |
| Full download | 1,850,694,568 | Sum of the locked payloads |
| Verified files staged for reuse | 16,706,765 | Four complete wheels and the model configuration independently matched SHA-256 |
| Staged partial files | 244,187,001 | 233,832,448 bytes of model weights and 10,354,553 bytes of the Torch wheel |
| Estimated new network traffic | 1,589,800,802 | Assumes both servers honor the resume offsets and final verification succeeds |

The old full-size `audit-weights.partial` failed its SHA-256 check. The separate sequential model checkpoint and partial Torch wheel still need final-file verification. Staging in `out/advanced-windows/catalog` preserved the original caches. `out/advanced-windows/jobs.json` records the two job IDs.

The requested run used local assets only. The known Veil, Hugging Face, pip and Python environments contained no complete pinned Advanced runtime or model. Missing assets are the rest of the Torch wheel, the SymPy, NetworkX, Kernels and TOMLKit wheels, the rest of the weights, and the pinned model implementation and both tokenizer files. Installed Advanced storage, a live transfer, and real Advanced inference remain unverified.

The runtime lock reuses 13 dependencies already in the private Windows base. The Windows release interpreter matched all 13 versions. The runtime worker stages the optional wheels, verifies their sizes and SHA-256, installs from local files, checks imports offline, and publishes the user-data runtime after the check passes. A verified model pack can repair only missing or damaged files. [Windows audit](TRACER_WINDOWS_AUDIT.md) · [PyTorch CPU artifacts](https://download.pytorch.org/whl/cpu/torch/) · [Transformers pinned artifact](https://pypi.org/project/transformers/5.27.1/#files)

## Application and verification

Developer mode can explicitly request the pinned Windows CPU runtime through the existing resumable download worker. It asks before downloading and leaves profile activation separate. Automatic detection can switch between the two profiles once the pinned library and runtime pass the availability checks. It also offers confirmed removal of inactive managed files. Active workers hold leases on the files they use. The Advanced profile adds the optional detector to the Standard recipe and skips that step for Arabic. Advanced remains unavailable when the assets are missing, and the third installer choice is disabled.

Twenty-two targeted Windows Python tests passed, covering runtime download authorization, pinned wheel resume and reuse, failed runtime publication, model repair, managed removal, and preservation of Standard after failed Tracer activation. Test fixtures exercised those failure paths. They also verified that the Advanced recipe retains both Standard models, skips Tracer for Arabic, and can switch back. Thirteen frontend tests, the TypeScript build check, targeted lint and one native Rust regression passed. The packaged Windows interpreter also used the exact cached pip wheel to install the exact cached mpmath wheel offline in a disposable folder and imported it successfully. Fresh and original-layout PDF smoke tests passed with the existing private Windows runtime. The Windows Standard benchmark used the verified disposable catalog offline, with fixed annotations selected before running either detector.

The model pack has file-level repair. A failed runtime setup can reuse verified wheels in its staging job. Repair of a damaged runtime after its staging files have been removed currently reinstalls the pinned runtime as a unit.

The production frontend bundle also passed a local headless Edge check with fictional IPC. It covered the unavailable state, failed activation with Standard retained, switching in English and French, and confirmed removal. This exercised the application controls with fixtures and did not execute Tracer.

| Language | Correct spans | False positives | Misses | Scan time |
| --- | ---: | ---: | ---: | ---: |
| English | 3 | 0 | 0 | 2,801 ms |
| French | 3 | 0 | 0 | 2,401 ms |
| Spanish | 2 | 0 | 0 | 129 ms |
| Arabic | 2 | 0 | 0 | 111 ms |

The engine's working set was 1.17–1.20 GB in this small baseline run. These fictional examples establish a comparison baseline. They do not measure general detection accuracy.

## Resume with complete assets

1. Supply the missing assets from a local bundle that matches both locks, or seek separate approval for a future network transfer. Use the recorded job IDs and source identities in `tracer_provision.py` and `language_pack.py` to reuse the staged files. Start the runtime job first.
2. Use a disposable private Python runtime with the current tracked Veil engine. Keep the verified Standard models in the test catalog. Run `scripts/test-windows-advanced.py --disposable-catalog <path>`. The harness compares fixed annotations, records runtime and model storage, samples Windows worker memory, and checks offline activation, long input, cancellation, and switching back to Standard.
3. Verify the flows in the Windows desktop app, including interrupted downloads, switching, safe removal and recovery from failed activation. Connect ordinary Settings to optional provisioning once the native path is verified. Enable the third installer choice only after the native Advanced checks pass. Rebuild in a new output directory and verify both PDF paths.

After approval, a disposable private interpreter containing the current engine can resume the staged runtime with the following handoff. Repeat with `$jobs.model` and the exact `SOURCE` from `language_pack.py` after the runtime installs.

```powershell
$jobs = Get-Content ./out/advanced-windows/jobs.json -Raw | ConvertFrom-Json
$catalog = (Resolve-Path ./out/advanced-windows/catalog).Path
@{ source = 'veil:tracer-runtime/windows-x64'; job_id = $jobs.runtime; authorized = $true } |
  ConvertTo-Json -Compress |
  & $privatePython -I -B -m veil_engine.service download $catalog
```
