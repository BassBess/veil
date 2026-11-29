"""Exact data contract for the audited GLiNER boundary checkpoint."""
ADAPTER = "gliner-boundary-v1"
REPOSITORY = "fastino/gliner2.5-multi-v1"
REVISION = "7b005274e82da37dcf1f5fd9d6a2ef413c6a004c"
WEIGHTS = "model.safetensors"
FILES = {
    WEIGHTS: (1149461028, "c1ff4ec0bc00031c15530b8f3c33d3677f27949e6a0cb52e1247a6224b6c5395"),
    "config.json": (4104, "3e4a96bf01da1094180f2d8998411c1a9fd6e2ae4b5b3e4bc6950318cee95bb7"),
    "encoder_config/config.json": (857, "fa4f9ef2903b5369ab172333aae4574e6a476511d7465845cf59f8360ee18716"),
    "tokenizer.json": (16035853, "c62446df87ae18ec98b133f8f84fc449a07cc89bbf8ef192a4cb5f9c53777a7a"),
    "tokenizer_config.json": (645, "0bf3ea0873234bd9bfdd3853c440395009ac6365a925b91654daed5396d655e1"),
}
HASHES = {name: sha for name, (_, sha) in FILES.items()}
SIZES = {name: size for name, (size, _) in FILES.items()}
TOTAL = sum(SIZES.values())
SCHEMA = {
    "PERSON": "Name of an individual person, including a given name or surname used as a name.",
    "ORGANIZATION": "Proper name of a company, institution or organized group.",
    "LOCATION": "Proper name of a city, country or geographic place.",
}
DESCRIPTOR = {"adapter": ADAPTER, "model": WEIGHTS, "tokenizer": "tokenizer.json",
              "labels": sorted(SCHEMA), "languages": ["ar", "en", "es", "fr"]}
MANIFEST = {"schema": 1, "name": "GLiNER2.5 Multi (experimental)", "version": REVISION,
            "license": "apache-2.0", "files": HASHES, "adapters": [DESCRIPTOR]}
RUNTIME = {"gliner2": "2.2.0", "transformers": "4.57.6", "safetensors": "0.7.0"}
