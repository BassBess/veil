"""R13C CPU decoders for short, synthetic integration checks only.

Invoked through the isolated research Python. No user-supplied model paths.
"""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parents[2]
BASE = Path.home() / ".cache/veil-76-screen/r13"
sys.path.insert(0, str(ROOT / "engines/python"))
from veil_engine.local_only import offline


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def publisher(root, name, filename):
    source = (root / filename).read_bytes()
    require(hashlib.sha256(source).hexdigest() == ASSETS[name]["sha256"][filename],
            "Model source changed")
    src = source.decode()
    if name == "cbx":
        # The pinned Transformers API no longer accepts device= in this
        # constructor. Load inside torch.device("cpu") and verify all buffers.
        old = 'type(self.backbone.rotary_emb)(config, device="cpu")'
        require(src.count(old) == 1, "Unexpected CBX source")
        src = src.replace(old, "type(self.backbone.rotary_emb)(config)")
    module = types.ModuleType("veil13_" + Path(filename).stem)
    module.__file__ = str(root / filename)
    sys.modules[module.__name__] = module
    exec(compile(src, module.__file__, "exec"), module.__dict__)
    return module


ASSETS = {'cbx': {'repo': 'CobuildX-AI/cbx-pii-extractor-17M',
         'revision': 'a1fe07bd46d376524c1d66008ad0399bcbb02e9f',
         'sha256': {'config.json': 'c9575ab17d4b116c452875b0be97909603ae41d460444b83368ea2e645370dcb',
                    'model.safetensors': 'e03581a762248d35da1c7365f110ac915c84e0cbf7573d0f60b573b157103a2d',
                    'pii.py': 'afb60b75fc326fe0ae441a9413cb4a46b75dfbdad6b94cd4892c296104c2a65e',
                    'pii_config.json': '72c5a1a10ad47c1a235d516383d9cca5177efa056531e15d5f18a49059b76a1b',
                    'tokenizer.json': '6c8aaa9a542084f2457eab775d4eeb51f92a70c0fd9de28d5edb0ddec3c08d30',
                    'tokenizer_config.json': '5926e6ec4294f80294bd98d9176defa9fbae7f140525d06a1da987488e74a973'}},
 'tracer': {'repo': 'perplexity-ai/PII-Tracer',
            'revision': 'd25c16f2e57e321f6d2527715c01df9112f956f5',
            'sha256': {'config.json': '7162c30da7009cfb9c9af6204782177ef6f5d88e2653fd87d6514308d97dcaa7',
                       'model.safetensors': 'f6204155ec540c9323f706e284110ee848b462f0325dc1ece5c7263fc517bbd0',
                       'modeling_pii_masking.py': 'c43724b9ac105a9b74d44aea7565e4c43ddc9d203f519324baa342be01269869',
                       'tokenizer.json': 'cae14d1c8dda080f23792355b0692b826bf1f1da3c86ebc1b37548a391cf6526',
                       'tokenizer_config.json': 'aa9c1b0a1c9b48c2f70bacdf64f7dab25194be4ffea0c6a6e4da262360a91d0a'}}}


def loader(name, torch):
    root = asset_path(name)
    if name == 'cbx':
        mod = publisher(root, name, 'pii.py')
        with torch.device('cpu'):
            engine = mod.PIIExtractor(path=str(root), device='cpu')
        require(all((v.device.type == 'cpu' for v in list(engine.model.parameters()) + list(engine.model.buffers()))), 'Uninitialized CBX state')
        print('CBX loaded. All parameters and buffers on CPU.', flush=True)

        def extract(t):
            with torch.inference_mode():
                spans = engine.extract(t)
            require(all((t[s['start']:s['end']] == s['text'] for s in spans)), 'CBX offset mismatch')
            return [(s['start'], s['end'], s.get('label', '?')) for s in spans]
        return extract
    from transformers import AutoTokenizer
    mod = publisher(root, name, 'modeling_pii_masking.py')
    cfg = json.loads((root / 'config.json').read_bytes())
    cls = getattr(mod, cfg['auto_map']['AutoModel'].split('.')[-1])
    net = cls.from_pretrained(str(root), local_files_only=True, use_safetensors=True, dtype=torch.float32).eval()
    tok = AutoTokenizer.from_pretrained(str(root), local_files_only=True, trust_remote_code=False)

    def extract(t):
        enc = tok(t, add_special_tokens=False, return_offsets_mapping=True, verbose=False, truncation=False)
        ids = enc['input_ids']
        off = enc['offset_mapping']
        if not ids:
            return []
        with torch.inference_mode():
            total = None
            count = torch.zeros(len(ids), 1)
            for start in range(0, len(ids), 3840):
                x = torch.tensor([ids[start:start + 4096]])
                v = net(input_ids=x, attention_mask=torch.ones_like(x)).logits[0].float()
                require(len(v) == x.shape[1] and bool(torch.isfinite(v).all()), 'Bad logits')
                if total is None:
                    total = torch.zeros(len(ids), v.shape[1])
                total[start:start + len(v)] += v
                count[start:start + len(v)] += 1
                if start + len(v) >= len(ids):
                    break
            require(bool((count > 0).all()), 'Incomplete windows')
            spans = net.viterbi.decode(total / count, off, text=t)
        return [(s.start, s.end, str(getattr(s, 'label', getattr(s, 'entity_type', '?')))) for s in spans]
    return extract


def asset_path(name):
    if name == "tracer" and os.environ.get("VEIL79_PACK"):
        return Path(os.environ["VEIL79_PACK"])
    return BASE / ASSETS[name]["revision"]


def load(name):
    offline()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
                      HF_HOME=str(BASE / "hf"), TOKENIZERS_PARALLELISM="false",
                      OPENBLAS_NUM_THREADS="2", OMP_NUM_THREADS="2", MKL_NUM_THREADS="2")
    asset = ASSETS[name]
    root = asset_path(name)
    for filename, expected in asset["sha256"].items():
        path = root / filename
        require(path.is_file() and not path.is_symlink(), "Missing pinned asset " + filename)
        with path.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == expected,
                    "Checksum mismatch for " + filename)
    sys.path.insert(0, str(BASE / "tf5"))
    import torch
    import torch._dynamo
    import transformers
    require(transformers.__version__ == "5.27.1", "Expected the R13C Transformers overlay")
    torch.set_num_threads(3)
    if name == "cbx":
        from transformers.models.modernbert.modeling_modernbert import ModernBertModel
    return loader(name, torch), dict(ready=name, revision=asset["revision"],
                                     torch=torch.__version__, transformers=transformers.__version__)


def main(name):
    stdout = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        detect, hello = load(name)
        print(json.dumps(hello), file=stdout, flush=True)
        for line in sys.stdin.buffer:
            text = json.loads(line)
            require(isinstance(text, str), "Invalid preview text")
            require(0 < len(text.encode("utf-8")) <= 500_000 if name == "tracer" else 0 < len(text) <= 512,
                    "Outside preview limit")
            print(json.dumps(detect(text)), file=stdout, flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
