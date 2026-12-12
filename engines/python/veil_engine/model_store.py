"""Shared, immutable model artifacts and transactional engine settings."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import re
from uuid import uuid4

from veil_engine.catalog import canonical_entity
from veil_engine.components import EngineError
from veil_engine.labels import group_label
from veil_engine.model_configuration import approved_targets, resolved_metadata
from veil_engine.model_paths import check_path, lease, open_artifact, UNSAFE
from veil_engine.model_specs import HASH, adapter_metadata, artifact_path
from veil_engine import semantic_specs

MAX_FILE = 512 * 1024**2
MAX_ONNX_FILE = 768 * 1024**2
MAX_BUNDLE = 1024**3
BLOCK_SIZE = 1024**2
STAGE_NAME = re.compile(r"[0-9a-f]{32}")
STAGE_LIMIT = 128


def artifact_size_limit(name, *, packaged=False, boundary=False):
    if boundary and name in semantic_specs.SIZES:
        return semantic_specs.SIZES[name]
    return MAX_ONNX_FILE if packaged and name.endswith(".onnx") else MAX_FILE


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def model_identity(metadata, files):
    identity = {key: value for key, value in metadata.items() if key != "source"}
    identity["files"] = files
    return hashlib.sha256(canonical(identity).encode()).hexdigest()


class Store:
    def __init__(self, root, *, readonly=False):
        requested = Path(root).absolute()
        # XDG ancestors can be deliberately redirected. The managed root itself cannot.
        self.root = requested.parent.resolve() / requested.name
        self.readonly = readonly
        self.models = self.root / "models"
        self.locks = self.root / ".locks"
        self.staging = self.root / ".staging"
        self.catalog = self.root / "engine.sqlite3"
        if readonly:
            self.check_layout()
            check_path(self.catalog)
            self.db = sqlite3.connect(self.catalog.as_uri() + "?mode=ro", uri=True,
                                      isolation_level=None, timeout=2)
            self.db.execute("PRAGMA trusted_schema = OFF")
            return
        self.check_layout(missing=True)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        check_path(self.root, directory=True)
        for directory in (self.models, self.locks, self.staging):
            directory.mkdir(mode=0o700, exist_ok=True)
        with self.global_lock():
            self.check_layout()
            self.db = sqlite3.connect(self.catalog, isolation_level=None, timeout=2)
            try:
                self.db.execute("PRAGMA foreign_keys = ON")
                self.db.execute("PRAGMA trusted_schema = OFF")
                self.migrate()
                self.stage_recovery = self.reclaim_stages()
            except BaseException:
                self.db.close()
                raise

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def check_layout(self, *, missing=False):
        if not check_path(self.root, directory=True, missing=missing):
            return
        for directory in (self.models, self.locks, self.staging):
            check_path(directory, directory=True, missing=missing)
        for suffix in ("", "-journal", "-wal", "-shm"):
            check_path(self.catalog.with_name(self.catalog.name + suffix), missing=True)

    def global_lock(self):
        check_path(self.root, directory=True)
        check_path(self.locks, directory=True)
        return lease(self.locks / "catalog", exclusive=True, timeout=2)

    def model_lease(self, model_id, *, exclusive=False, checkpoint=lambda: None):
        if not isinstance(model_id, str) or not HASH.fullmatch(model_id):
            raise EngineError("Select an installed model.")
        self.check_layout()
        return lease(self.locks / model_id, exclusive=exclusive, checkpoint=checkpoint, existing_only=self.readonly)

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
        self.check_layout()
        try:
            self.db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise EngineError("The model catalog is busy. Retry the operation.", "model_busy") from None
            raise
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def open_model_file(self, model_id, name):
        if not isinstance(model_id, str) or not HASH.fullmatch(model_id):
            raise EngineError(UNSAFE, "invalid_model_path")
        path = Path("models") / model_id / artifact_path(name)
        return open_artifact(self.root, path, managed=True)

    def model(self, model_id):
        if isinstance(model_id, str) and HASH.fullmatch(model_id):
            row = self.db.execute("SELECT data FROM models WHERE id = ?", (model_id,)).fetchone()
            if row:
                model = json.loads(row[0])
                if model.get("id", model_id) != model_id:
                    raise EngineError("The model catalog contains an invalid identity.", "invalid_model")
                return model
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

    @staticmethod
    def marker(stage):
        return b"veil stage v1 " + stage.name.encode("ascii") + b"\n"

    @contextmanager
    def stage(self):
        with self.global_lock():
            self.check_layout()
            stage = self.staging / uuid4().hex
            stage.mkdir(mode=0o700)
            marker = stage / "owner"
            with marker.open("xb") as output:
                output.write(self.marker(stage))
                output.flush()
                os.fsync(output.fileno())
            payload = stage / "payload"
            payload.mkdir(mode=0o700)
            ownership = lease(marker, exclusive=True, timeout=0)
            ownership.__enter__()
            try:
                sync_directory(stage)
                sync_directory(self.staging)
            except BaseException:
                ownership.__exit__(None, None, None)
                raise
        try:
            yield str(payload)
        finally:
            # Keep ownership until the payload is no longer in use. Cleanup competes
            # under the catalog lock so the marker cannot be unlinked while leased.
            ownership.__exit__(None, None, None)
            try:
                with self.global_lock():
                    self.reclaim_stage(stage)
            except (EngineError, OSError):
                # The next opener can recover a validated abandoned stage.
                pass

    def reclaim_stage(self, stage):
        if not STAGE_NAME.fullmatch(stage.name) or not check_path(stage, directory=True, missing=True):
            return "unknown"
        marker = stage / "owner"
        if not check_path(marker, missing=True):
            return "unknown"
        try:
            with open_artifact(stage, Path("owner"), managed=True) as stream:
                if stream.read(128) != self.marker(stage):
                    return "unknown"
            with lease(marker, exclusive=True, timeout=0):
                with os.scandir(stage) as entries:
                    for entry in entries:
                        if entry.name not in {"owner", "payload"}:
                            return "unknown"
                payload = stage / "payload"
                if check_path(payload, directory=True, missing=True):
                    self.check_tree(payload)
                    shutil.rmtree(payload)
        except EngineError as error:
            return "active" if error.code == "model_busy" else "unknown"
        marker.unlink()
        stage.rmdir()
        sync_directory(self.staging)
        return "reclaimed"

    def reclaim_stages(self):
        counts = {"reclaimed": 0, "active": 0, "unknown": 0, "scan_limited": False}
        with os.scandir(self.staging) as entries:
            for index, entry in enumerate(entries):
                if index == STAGE_LIMIT:
                    counts["scan_limited"] = True
                    break
                try:
                    state = self.reclaim_stage(Path(entry.path))
                except (OSError, EngineError):
                    state = "unknown"
                counts[state] += 1
        return counts

    @staticmethod
    def check_tree(root, files=None):
        check_path(root, directory=True)
        entries = 0
        pending = [root]
        while pending:
            with os.scandir(pending.pop()) as children:
                for entry in children:
                    entries += 1
                    if entries > 256:
                        raise EngineError(UNSAFE, "invalid_model_path")
                    path = Path(entry.path)
                    relative = path.relative_to(root).as_posix()
                    if entry.is_dir(follow_symlinks=False):
                        check_path(path, directory=True)
                        if files is not None and not any(file.startswith(relative + "/") for file in files):
                            raise EngineError(UNSAFE, "invalid_model_path")
                        pending.append(path)
                    else:
                        check_path(path)
                        if files is not None and relative not in files:
                            raise EngineError(UNSAFE, "invalid_model_path")

    def publish(self, directory, metadata, files, source_key, checkpoint):
        model_id = model_identity(metadata, files)
        model = {**metadata, "id": model_id, "files": files,
                 "size": sum(item["size"] for item in files.values())}
        target = self.models / model_id
        with self.model_lease(model_id, checkpoint=checkpoint):
            if self.contains(model_id):
                model = self.model(model_id)
                self.verify_orphan(target, model["files"], checkpoint)
                if source_key:
                    with self.write():
                        self.db.execute("INSERT OR REPLACE INTO sources VALUES (?, ?)", (source_key, model_id))
                return model
        with self.model_lease(model_id, exclusive=True, checkpoint=checkpoint):
            checkpoint()
            exists = self.contains(model_id)
            if not exists:
                if check_path(target, directory=True, missing=True):
                    self.verify_orphan(target, files, checkpoint)
                else:
                    self.check_tree(directory, files)
                    for parent, _, _ in os.walk(directory, topdown=False):
                        sync_directory(parent)
                    checkpoint()
                    directory.rename(target)
                    sync_directory(directory.parent)
                    sync_directory(self.models)
            else:
                # An idempotent install may only report success for verified bytes.
                self.verify_orphan(target, self.model(model_id)["files"], checkpoint)
            checkpoint()
            with self.write():
                if exists:
                    model = self.model(model_id)
                else:
                    if "adapter_candidates" in model:
                        model.update(adapter_metadata(model["adapter_candidates"], files,
                                                      approved=self.label_approvals()))
                    self.db.execute("INSERT INTO models VALUES (?, ?)", (model_id, canonical(model)))
                if source_key:
                    self.db.execute("INSERT OR REPLACE INTO sources VALUES (?, ?)", (source_key, model_id))
        return model

    def verify_orphan(self, target, files, checkpoint):
        failure = "An unregistered model directory conflicts with installation. Preserve it and contact support."
        try:
            self.check_tree(target, files)
        except (EngineError, OSError):
            raise EngineError(failure, "invalid_model_path") from None
        for name, expected in files.items():
            try:
                with open_artifact(target, Path(artifact_path(name)), managed=True) as stream:
                    if os.fstat(stream.fileno()).st_size != expected["size"]:
                        raise EngineError(failure)
                    digest = hashlib.sha256()
                    while block := stream.read(BLOCK_SIZE):
                        checkpoint()
                        digest.update(block)
                    if digest.hexdigest() != expected["sha256"]:
                        raise EngineError(failure)
            except OSError:
                raise EngineError(failure) from None

    def in_use(self, model_id):
        row = self.db.execute("""
            SELECT profiles.data FROM profiles JOIN active ON profiles.id = active.profile_id
        """).fetchone()
        return bool(row and any(step["component"] == f"model:{model_id}" for step in json.loads(row[0])["steps"]))

    def require_inactive(self, model_id):
        if self.in_use(model_id):
            raise EngineError("Switch profiles before changing a model required by the active profile.")

    def update(self, previous, updated, checkpoint, *, staging=None, staged_files=(), approvals=None,
               locked=False, validate=None):
        model_id = previous["id"]
        if not locked:
            with self.model_lease(model_id, exclusive=True, checkpoint=checkpoint):
                return self.update(previous, updated, checkpoint, staging=staging, staged_files=staged_files,
                                   approvals=approvals, locked=True, validate=validate)
        updated = {**updated, "generation": previous.get("generation", 0) + 1}
        target = self.models / model_id
        if check_path(target, directory=True, missing=True):
            self.check_tree(target)
        with self.write():
            self.require_inactive(model_id)
            if self.model(model_id) != previous:
                raise EngineError("The installed model changed. Refresh the library and try again.")
            if validate is not None:
                validate()
            # Recompute inferred label approvals in the publication transaction.
            if "adapter_candidates" in updated:
                approved = self.label_approvals(exclude_model=model_id)
                updated.update(resolved_metadata(updated, updated["adapter_candidates"], updated["files"], approved))
            checkpoint()
            if staged_files:
                target.mkdir(mode=0o700, exist_ok=True)
            for name in staged_files:
                destination = target / artifact_path(name)
                check_path(destination, missing=True)
                destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                # Existing records always keep the original digests. Additional files
                # become usable only after commit and are verified on a repair retry.
                os.replace(staging / name, destination)
                parent = destination.parent
                while parent != self.root:
                    sync_directory(parent)
                    parent = parent.parent
            self.db.execute("UPDATE models SET data = ? WHERE id = ?", (canonical(updated), model_id))
            if approvals is not None:
                self.record_label_approvals(model_id, approved_targets(updated))
        return updated

    def remove(self, model_id):
        with self.model_lease(model_id, exclusive=True):
            target = self.models / model_id
            model = self.model(model_id)
            present = check_path(target, directory=True, missing=True)
            if present:
                self.check_tree(target, model["files"])
            with self.stage() as stage:
                with self.write():
                    if self.in_use(model_id):
                        raise EngineError("Switch or edit the active profile before removing this model.")
                    self.db.execute("DELETE FROM models WHERE id = ?", (model_id,))
                if present:
                    # Before this rename a crash leaves a reusable orphan. After it
                    # the exclusively owned stage is reclaimable on next startup.
                    payload = Path(stage)
                    try:
                        if os.name == "nt":
                            payload.rmdir()
                        target.rename(payload)
                        sync_directory(self.models)
                        sync_directory(payload.parent)
                    except OSError:
                        raise EngineError("The model was removed from the library, but its local files could not be deleted.") from None


def sync_directory(path):
    if os.name != "posix":
        return
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
