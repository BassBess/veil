"""Install the verified, explicitly approved v1 models in a research catalog."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from veil_engine.default_recipe import MODELS
from veil_engine.model_download import download
from veil_engine.model_library import VERIFIED_MODELS, source_url
from veil_engine.model_store import Store


def install(catalog, key):
    last = -1

    def progress(done, total, stage):
        nonlocal last
        bucket = done // (16 * 1024**2)
        if bucket != last or done == total:
            print(key, done, total, stage, flush=True)
            last = bucket

    with Store(catalog) as store:
        model = download(store, source_url(VERIFIED_MODELS[key]), True, lambda: None, progress)
        print(key, model["version"], model["id"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--download", action="store_true", required=True,
                        help="authorize fetching about 433 MiB of public artifacts")
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=len(MODELS)) as pool:
        list(pool.map(lambda key: install(args.catalog, key), MODELS))
