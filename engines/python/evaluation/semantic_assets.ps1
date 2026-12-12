param(
    [string]$OutputDirectory = '.venv/phase7-continuation',
    [string[]]$Groups = @('tab', 'spia', 'sitr', 'meddocan', 'redactionbench', 'rat', 'mapa', 'minilm', 'yalen')
)

$ErrorActionPreference = 'Stop'

function Get-PinnedFile([string]$Url, [string]$RelativePath) {
    $destination = Join-Path $OutputDirectory $RelativePath
    $partial = "$destination.partial"
    New-Item -ItemType Directory -Force (Split-Path -Parent $destination) | Out-Null
    if (Test-Path -LiteralPath $destination -PathType Leaf) { return }
    & curl.exe --fail --location --silent --show-error --retry 2 --continue-at - --output $partial $Url
    if ($LASTEXITCODE -ne 0) { throw "Download failed for $RelativePath" }
    Move-Item -LiteralPath $partial -Destination $destination
}

foreach ($group in $Groups) {
    switch ($group) {
        'tab' {
            $revision = '558e09e26d6b36f5f78440074e6a233946d98bd9'
            $base = "https://raw.githubusercontent.com/NorskRegnesentral/text-anonymization-benchmark/$revision"
            foreach ($name in 'echr_train.json','echr_dev.json','echr_test.json','evaluation.py','LICENSE.txt') {
                Get-PinnedFile "$base/$name" "tab-pinned/$name"
            }
        }
        'spia' {
            $base = 'https://raw.githubusercontent.com/maisonOP/spia/3fa78a1b3c75788c6294f40024fc79e1ef42923f'
            Get-PinnedFile "$base/data/entity/entity_panorama_151.jsonl" 'spia/entity_panorama_151.jsonl'
            Get-PinnedFile "$base/data/spia/spia_panorama_151.jsonl" 'spia/spia_panorama_151.jsonl'
            Get-PinnedFile "$base/LICENSE" 'spia/LICENSE'
        }
        'sitr' {
            $base = 'https://huggingface.co/datasets/mabahboh/sitr-arabic-pii/resolve/9635384c7e241c57258ac8db73120deba3f34223'
            Get-PinnedFile "$base/data/test.jsonl" 'sitr/test.jsonl'
        }
        'meddocan' {
            Get-PinnedFile 'https://zenodo.org/records/4279323/files/meddocan.zip?download=1' '../phase7-meddocan.zip'
        }
        'redactionbench' {
            $base = 'https://huggingface.co/datasets/RedactionBench/RedactionBench/resolve/77684d7ea74207e6086ae3a05f46ddc69ca753d2'
            Get-PinnedFile "$base/data/documents.ndjson" 'redactionbench/documents.ndjson'
        }
        'rat' {
            $base = 'https://huggingface.co/datasets/imperial-cpg/rat-bench/resolve/e439e9171dd43c5e26d91b678e3df6264fea5239'
            foreach ($level in 1,2,3) {
                Get-PinnedFile "$base/benchmark/english/level_$level.jsonl" "rat/en$level.jsonl"
            }
        }
        'mapa' {
            $base = 'https://huggingface.co/datasets/piimb/mapa-eur-lex-pii/resolve/a44958f9799ec2377d0e7d6ef8438411c2344449'
            Get-PinnedFile "$base/data/mapa-eur-lex.jsonl" 'mapa/mapa.jsonl'
        }
        'minilm' {
            $base = 'https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/resolve/e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
            Get-PinnedFile "$base/tokenizer.json" 'minilm/tokenizer.json'
            Get-PinnedFile "$base/onnx/model_quint8_avx2.onnx" 'minilm/onnx/model_quint8_avx2.onnx'
        }
        'yalen' {
            $base = 'https://huggingface.co/YalenLabs/yalen-pii-ner-multilingual/resolve/cc290600797dac78051ecebd561a769852999d67'
            Get-PinnedFile "$base/tokenizer.json" 'yalen/tokenizer.json'
            Get-PinnedFile "$base/model_quantized.onnx" 'yalen/model_quantized.onnx'
        }
        'opf' {
            $base = 'https://huggingface.co/openai/privacy-filter/resolve/7ffa9a043d54d1be65afb281eddf0ffbe629385b'
            foreach ($name in 'tokenizer.json','onnx/model_q4.onnx','onnx/model_q4.onnx_data') {
                Get-PinnedFile "$base/$name" "opf/$name"
            }
        }
        default { throw "Unknown research asset group: $group" }
    }
}
