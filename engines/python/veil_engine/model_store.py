"""Shared, immutable model artifacts and transactional engine settings."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from veil_engine.catalog import canonical_entity
from veil_engine.components import EngineError
from veil_engine.labels import group_label
from veil_engine.model_configuration import approved_targets
from veil_engine.model_specs import HASH, adapter_metadata, artifact_path
from veil_engine import semantic_specs

MAX_FILE = 512 * 1024**2
MAX_ONNX_FILE = 768 * 1024**2
MAX_BUNDLE = 1024**3
BLOCK_SIZE = 1024**2


def artifact_size_limit(name, *, packaged=False, boundary=False):
    if boundary and name in semantic_specs.SIZES:
        return semantic_specs.SIZES[name]
    return MAX_ONNX_FILE if packaged and name.endswith(".onnx") else MAX_FILE


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.models = self.root / "models"
        self.models.mkdir(mode=0o700, exist_ok=True)
        catalog = self.root / "engine.sqlite3"
        if self.root.is_symlink() or catalog.is_symlink():
            raise EngineError("The local model catalog path is unsafe.")
        self.db = sqlite3.connect(catalog, isolation_level=None, timeout=10)
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            self.db.execute("PRAGMA trusted_schema = OFF")
            self.migrate()
        except BaseException:
            self.db.close()
            raise

    def migrate(self):
        with self.write():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4):
                raise EngineError("This model library uses an unsupported database schema.")
            if version == 0:
                for definition in (
                    "models (id TEXT PRIMARY KEY, data TEXT NOT NULL)",
                    "sources (key TEXT PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models ON DELETE CASCADE)",
                    "profiles (id TEXT PRIMARY KEY, data TEXT NOT NULL)",
                    "active (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), profile_id TEXT NOT NULL REFERENCES profiles)",
                ):
                    self.db.execute("CREATE TABLE IF NOT EXISTS " + definition)
            if version < 3:
                self.db.execute("""CREATE TABLE IF NOT EXISTS label_approvals (
                    model_id TEXT NOT NULL, label_key TEXT NOT NULL, target TEXT NOT NULL,
                    PRIMARY KEY (model_id, label_key, target)
                )""")
                if version < 2:
                    for model in self.installed():
                        # A pristine manifest contains publisher choices, rather than local approvals.
                        if model.get("generation", 0):
                            self.record_label_approvals(model["id"], approved_targets(model))
                self.promote_categories()
            if version < 4:
                self.db.execute("""CREATE TABLE label_approvals_v4 (
                    model_id TEXT NOT NULL REFERENCES models(id) ON DELETE CASCADE,
                    label_key TEXT NOT NULL, target TEXT NOT NULL,
                    PRIMARY KEY (model_id, label_key, target)
                )""")
                self.db.execute("""INSERT INTO label_approvals_v4
                    SELECT a.model_id, a.label_key, a.target FROM label_approvals a
                    JOIN models m ON m.id = a.model_id""")
                self.db.execute("DROP TABLE label_approvals")
                self.db.execute("ALTER TABLE label_approvals_v4 RENAME TO label_approvals")
                self.db.execute("PRAGMA user_version = 4")
            tables = {"models", "sources", "profiles", "active", "label_approvals"}
            actual = {row[0] for row in self.db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            if tables - actual:
                raise EngineError("The model catalog schema is incomplete. Recover a matching catalog or use a different app-data folder.")

    def promote_categories(self):
        for model in self.installed():
            changed = False
            for candidate in model.get("adapter_candidates", ()):
                for key, value in candidate.get("label_map", {}).items():
                    canonical_code = canonical_entity(value)
                    changed |= canonical_code != value
                    candidate["label_map"][key] = canonical_code
            for spec in model["adapters"]:
                token = spec.get("capability") == "span_detection"
                for index, label in enumerate(spec.get("labels", ())):
                    if label == "O":
                        continue
                    marker, code = group_label(label, token)
                    canonical_code = canonical_entity(code)
                    if canonical_code != code:
                        spec["labels"][index] = f"{marker}-{canonical_code}" if token else canonical_code
                        changed = True
            if changed:
                model["generation"] = model.get("generation", 0) + 1
                self.db.execute("UPDATE models SET data = ? WHERE id = ?", (canonical(model), model["id"]))
        approvals = self.db.execute("SELECT model_id, label_key, target FROM label_approvals").fetchall()
        for model_id, key, target in approvals:
            prefix, _, category = key.partition(":")
            new_key = f"category:{canonical_entity(category)}" if prefix == "category" else key
            new_target = canonical_entity(target)
            if (key, target) != (new_key, new_target):
                self.db.execute("INSERT OR IGNORE INTO label_approvals VALUES (?, ?, ?)",
                                (model_id, new_key, new_target))
                self.db.execute("DELETE FROM label_approvals WHERE model_id=? AND label_key=? AND target=?",
                                (model_id, key, target))

    @contextmanager
    def write(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def model(self, model_id):
        if isinstance(model_id, str) and HASH.fullmatch(model_id):
            row = self.db.execute("SELECT data FROM models WHERE id = ?", (model_id,)).fetchone()
            if row:
                return json.loads(row[0])
        raise EngineError("Select an installed model.")

    def contains(self, model_id):
        return self.db.execute("SELECT 1 FROM models WHERE id = ?", (model_id,)).fetchone() is not None

    def installed(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT data FROM models ORDER BY id")]

    def receipt(self, source_key):
        row = self.db.execute("SELECT model_id FROM sources WHERE key = ?", (source_key,)).fetchone()
        return self.model(row[0]) if row else None

    def label_approvals(self, *, exclude_model=None):
        rows = self.db.execute("""
            SELECT label_key, MIN(target), COUNT(DISTINCT target)
            FROM label_approvals WHERE (? IS NULL OR model_id != ?) GROUP BY label_key
        """, (exclude_model, exclude_model))
        return {key: target if count == 1 else None for key, target, count in rows}

    def record_label_approvals(self, model_id, approvals):
        self.db.execute("DELETE FROM label_approvals WHERE model_id = ?", (model_id,))
        self.db.executemany("INSERT INTO label_approvals VALUES (?, ?, ?)",
                            ((model_id, key, target) for key, target in approvals))

    def stage(self):
        return tempfile.TemporaryDirectory(prefix=".install-", dir=self.models)

    def publish(self, directory, metadata, files, source_key, checkpoint):
        identity = {key: value for key, value in metadata.items() if key != "source"}
        identity["files"] = files
        model_id = hashlib.sha256(canonical(identity).encode()).hexdigest()
        model = {**metadata, "id": model_id, "files": files,
                 "size": sum(item["size"] for item in files.values())}
        target = self.models / model_id
        with self.write():
            checkpoint()
            row = self.db.execute("SELECT data FROM models WHERE id = ?", (model_id,)).fetchone()
            if row:
                model = json.loads(row[0])
            else:
                # Reuse a complete identical orphan after an interrupted publication.
                # Keep unexpected files for a user-directed recovery.
                if target.exists() or target.is_symlink():
                    self.verify_orphan(target, files, checkpoint)
                else:
                    if os.name == "posix":
                        for parent, _, _ in os.walk(directory, topdown=False):
                            sync_directory(parent)
                    checkpoint()
                    directory.rename(target)
                    if os.name == "posix":
                        sync_directory(self.models)
                checkpoint()
                if "adapter_candidates" in model:
                    model.update(adapter_metadata(model["adapter_candidates"], files, approved=self.label_approvals()))
                self.db.execute("INSERT INTO models VALUES (?, ?)", (model_id, canonical(model)))
            if source_key:
                self.db.execute("INSERT OR REPLACE INTO sources VALUES (?, ?)", (source_key, model_id))
        return model

    def verify_orphan(self, target, files, checkpoint):
        failure = "An unregistered model directory conflicts with installation. Preserve it and contact support."
        if target.is_symlink() or not target.is_dir():
            raise EngineError(failure)
        actual = set()
        for parent, directories, names in os.walk(target, followlinks=False):
            for name in directories:
                if (Path(parent) / name).is_symlink():
                    raise EngineError(failure)
            for name in names:
                path = Path(parent) / name
                relative = path.relative_to(target).as_posix()
                expected = files.get(relative)
                if path.is_symlink() or not path.is_file() or not expected:
                    raise EngineError(failure)
                digest = hashlib.sha256()
                size = 0
                with path.open("rb") as stream:
                    while block := stream.read(BLOCK_SIZE):
                        checkpoint()
                        size += len(block)
                        if size > expected["size"]:
                            raise EngineError(failure)
                        digest.update(block)
                if size != expected["size"] or digest.hexdigest() != expected["sha256"]:
                    raise EngineError(failure)
                actual.add(relative)
                if len(actual) > len(files):
                    raise EngineError(failure)
        if actual != files.keys():
            raise EngineError(failure)

    def in_use(self, model_id):
        row = self.db.execute("""
            SELECT profiles.data FROM profiles JOIN active ON profiles.id = active.profile_id
        """).fetchone()
        return bool(row and any(step["component"] == f"model:{model_id}" for step in json.loads(row[0])["steps"]))

    def require_inactive(self, model_id):
        if self.in_use(model_id):
            raise EngineError("Switch profiles before changing a model required by the active profile.")

    def update(self, previous, updated, checkpoint, *, staging=None, staged_files=(), approvals=None):
        model_id = previous["id"]
        updated = {**updated, "generation": previous.get("generation", 0) + 1}
        with self.write():
            self.require_inactive(model_id)
            if self.model(model_id) != previous:
                raise EngineError("The installed model changed. Refresh the library and try again.")
            checkpoint()
            target = self.models / model_id
            if target.is_symlink():
                raise EngineError("The installed model directory is unsafe.")
            target.mkdir(mode=0o700, exist_ok=True)
            for name in staged_files:
                destination = target / artifact_path(name)
                parent = destination.parent
                while parent != target:
                    if parent.is_symlink():
                        raise EngineError("The installed model directory is unsafe.")
                    parent = parent.parent
                destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                # Replacements have the original verified digest. A new file becomes visible in the catalog at commit.
                os.replace(staging / name, destination)
                if os.name == "posix":
                    parent = destination.parent
                    while parent != self.models:
                        sync_directory(parent)
                        parent = parent.parent
            self.db.execute("UPDATE models SET data = ? WHERE id = ?", (canonical(updated), model_id))
            if approvals is not None:
                self.record_label_approvals(model_id, approvals)
        return updated

    def remove(self, model_id):
        with self.write():
            self.model(model_id)
            if self.in_use(model_id):
                raise EngineError("Switch or edit the active profile before removing this model.")
            self.db.execute("DELETE FROM models WHERE id = ?", (model_id,))
        with self.write():
            # Another process may have reinstalled identical files after the deletion.
            if not self.contains(model_id):
                try:
                    shutil.rmtree(self.models / model_id)
                except FileNotFoundError:
                    pass
                except OSError:
                    raise EngineError("The model was removed from the library, but its local files could not be deleted.") from None


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
