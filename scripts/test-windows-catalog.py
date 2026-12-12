"""Run recovery cases with both real models from the extracted Windows ZIP."""
import importlib.util
from pathlib import Path
import sys

from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.profiles import DEFAULT_STEPS
from veil_engine.default_recipe import profile_template
from veil_engine.service import Engine

prefix, scratch = map(Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location("windows_setup", prefix / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
setup.verify_runtime(prefix)
offline()

scratch.mkdir()
target = scratch / "privacy-engine"
target.mkdir()
vault = scratch / "identities.vault"
vault.write_bytes(b"fictional preservation fixture")
setup.provision(prefix / "m", target)
with Store(target) as store:
    engine = Engine(store)
    recommended = engine.profiles.active_id()
    assert recommended is not None
    assert engine.profiles.get(recommended)["recipe"] == {"id": "veil.default", "version": 1}
    models = store.installed()
    assert len(models) == 2
    for model in models:
        store.verify_orphan(store.models / model["id"], model["files"], lambda: None)
print("PASS existing empty directory initializes and activates Veil Default v1")

first, second = models
first_dir = target / "models" / first["id"]
second_dir = target / "models" / second["id"]
with Store(target) as store:
    engine = Engine(store)
    custom = engine.profiles.save({**profile_template(DEFAULT_STEPS), "name": "Fictional custom profile"})
    engine.profiles.activate(custom["id"])
    store.remove(second["id"])
    (first_dir / "tokenizer.json").unlink()
    intact = first_dir / "config.json"
    before = intact.stat().st_mtime_ns

setup.provision(prefix / "m", target)
with Store(target) as store:
    engine = Engine(store)
    assert engine.profiles.active_id() == custom["id"]
    assert engine.profiles.get(custom["id"])["name"] == custom["name"]
    assert store.installed() == models
    for model in models:
        store.verify_orphan(store.models / model["id"], model["files"], lambda: None)
    assert intact.stat().st_mtime_ns == before
print("PASS partially installed catalog repaired with stable model IDs, custom profile and active choice")

times = {path: path.stat().st_mtime_ns for directory in (first_dir, second_dir)
         for path in directory.rglob("*") if path.is_file()}
setup.provision(prefix / "m", target)
with Store(target) as store:
    engine = Engine(store)
    assert len(engine.profiles.listing()) == 2
    assert engine.profiles.active_id() == custom["id"]
    assert {path: path.stat().st_mtime_ns for path in times} == times
    assert vault.read_bytes() == b"fictional preservation fixture"
    engine.profiles.activate(None)
setup.provision(prefix / "m", target)
with Store(target) as store:
    assert Engine(store).profiles.active_id() is None
print("PASS valid catalogs and Vault fixture preserved on repeated setup, including explicit deactivation")
