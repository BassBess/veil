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

The old full-size `audit-weights.partial` failed its SHA-256 check. The separate sequential model checkpoint and partial Torch wheel still need final-file verification. Staging in `out/advanced-windows/catalog` preserved the original caches. `out/advanced-windows/jobs.json` records the two job IDs. The network transfer awaits separate approval. Installed Advanced storage and real transfer volume remain unmeasured.

The runtime lock reuses 13 dependencies already in the private Windows base. The Windows release interpreter matched all 13 versions. The runtime worker stages the optional wheels, verifies their sizes and SHA-256, installs from local files, checks imports offline, and publishes the user-data runtime after the check passes. A verified model pack can repair only missing or damaged files. [Windows audit](TRACER_WINDOWS_AUDIT.md) · [PyTorch CPU artifacts](https://download.pytorch.org/whl/cpu/torch/) · [Transformers pinned artifact](https://pypi.org/project/transformers/5.27.1/#files)

## Application and verification

Developer mode can explicitly request the pinned Windows CPU runtime through the existing resumable download worker. It asks before downloading and leaves profile activation separate. Automatic detection shows the pinned full download size and explains supported languages. The regular Advanced controls and third installer choice remain unavailable. Standard remains the Arabic configuration.

Twenty targeted Windows Python tests passed, covering runtime download authorization, pinned wheel resume and reuse, failed runtime publication, model repair, and preservation of Standard after failed Tracer activation. Test fixtures exercised those failure paths. Thirteen frontend tests, the TypeScript build check, and targeted lint passed. Fresh and original-layout PDF smoke tests passed with the existing private Windows runtime. The Windows Standard benchmark used the verified disposable catalog offline, with fixed annotations selected before running either detector.

| Language | Correct spans | False positives | Misses | Scan time |
| --- | ---: | ---: | ---: | ---: |
| English | 3 | 0 | 0 | 2,801 ms |
| French | 3 | 0 | 0 | 2,401 ms |
| Spanish | 2 | 0 | 0 | 129 ms |
| Arabic | 2 | 0 | 0 | 111 ms |

The engine's working set was 1.17–1.20 GB in this small baseline run. These fictional examples establish a comparison baseline. They do not measure general detection accuracy.

## Resume after approval

1. Continue both staged jobs in the same disposable catalog. Use the recorded job IDs and the sources in `tracer_provision.py` and `language_pack.py`. Start the runtime job first. Retain the two partials unless final verification rejects them.
2. Use a disposable private Python runtime with the current tracked Veil engine. Keep the verified Standard models in the test catalog. Run `scripts/test-windows-advanced.py --disposable-catalog <path>`. The harness compares fixed annotations, records runtime and model storage, samples Windows worker memory, and checks offline activation, long input, cancellation, and switching back to Standard.
3. Verify the flows in the Windows desktop app, including interrupted downloads and recovery from failed activation. Finish ordinary Settings activation, switching, and safe removal. Enable the third installer choice only after the native Advanced checks pass. Rebuild in a new output directory and verify both PDF paths.

After approval, a disposable private interpreter containing the current engine can resume the staged runtime with the following handoff. Repeat with `$jobs.model` and the exact `SOURCE` from `language_pack.py` after the runtime installs.

```powershell
$jobs = Get-Content ./out/advanced-windows/jobs.json -Raw | ConvertFrom-Json
$catalog = (Resolve-Path ./out/advanced-windows/catalog).Path
@{ source = 'veil:tracer-runtime/windows-x64'; job_id = $jobs.runtime; authorized = $true } |
  ConvertTo-Json -Compress |
  & $privatePython -I -B -m veil_engine.service download $catalog
```
