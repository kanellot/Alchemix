"""Models manifest loading and schema/policy validation (SPEC-TECH §4.3, ADR-005)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from alchemix.core.config import VALID_MODES, ModeId

REQUIRED_TASKS: tuple[str, ...] = ("acapella", "instrumental", "stems")
DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parents[3] / "manifests" / "models_manifest.json"


@dataclass(frozen=True)
class ModelSource:
    """Download source descriptor for a model artifact."""

    type: str
    filename: str
    repo_id: str | None = None
    url: str | None = None
    revision: str = "main"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": self.type,
            "filename": self.filename,
        }
        if self.repo_id is not None:
            payload["repo_id"] = self.repo_id
        if self.url is not None:
            payload["url"] = self.url
        if self.revision != "main":
            payload["revision"] = self.revision
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ModelSource:
        src_type = str(data.get("type", "")).strip()
        filename = str(data.get("filename", "")).strip()
        if not src_type:
            raise ValueError("Model source missing 'type'")
        if not filename:
            raise ValueError("Model source missing 'filename'")
        repo_id = data.get("repo_id")
        url = data.get("url")
        if src_type == "huggingface" and not repo_id:
            raise ValueError(f"Hugging Face source for {filename!r} missing 'repo_id'")
        if src_type == "url" and not url:
            raise ValueError(f"URL source for {filename!r} missing 'url'")
        return cls(
            type=src_type,
            filename=filename,
            repo_id=str(repo_id).strip() if repo_id is not None else None,
            url=str(url).strip() if url is not None else None,
            revision=str(data.get("revision", "main")).strip() or "main",
        )


@dataclass(frozen=True)
class ModelRequirements:
    """Hardware memory requirements for a single model."""

    vram_min_gb: float
    vram_recommended_gb: float
    ram_min_gb: float
    unified_mem_min_gb: float

    def to_dict(self) -> dict[str, float]:
        return {
            "vram_min_gb": self.vram_min_gb,
            "vram_recommended_gb": self.vram_recommended_gb,
            "ram_min_gb": self.ram_min_gb,
            "unified_mem_min_gb": self.unified_mem_min_gb,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ModelRequirements:
        return cls(
            vram_min_gb=float(data.get("vram_min_gb", 0.0)),
            vram_recommended_gb=float(data.get("vram_recommended_gb", 0.0)),
            ram_min_gb=float(data.get("ram_min_gb", 0.0)),
            unified_mem_min_gb=float(data.get("unified_mem_min_gb", 0.0)),
        )


@dataclass(frozen=True)
class ModelEntry:
    """Validated model catalog entry enforcing MIT license and gated == False."""

    id: str
    name: str
    license: str
    gated: bool
    format: str
    sample_rate: int
    stems: tuple[str, ...]
    engines: tuple[str, ...]
    size_bytes: int
    sha256: str
    requirements: ModelRequirements
    sources: tuple[ModelSource, ...]

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("Model entry 'id' must be non-empty")
        if self.license != "MIT":
            raise ValueError(
                f"Model {self.id!r} has disallowed license {self.license!r}; expected 'MIT'"
            )
        if self.gated is not False:
            raise ValueError(f"Model {self.id!r} must have gated=False in v0.1")
        if self.size_bytes < 0:
            raise ValueError(f"Model {self.id!r} has negative size_bytes={self.size_bytes}")
        if not self.sources:
            raise ValueError(f"Model {self.id!r} must declare at least one download source")

    @property
    def primary_filename(self) -> str:
        return Path(self.sources[0].filename).name

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "license": self.license,
            "gated": self.gated,
            "format": self.format,
            "sample_rate": self.sample_rate,
            "stems": list(self.stems),
            "engines": list(self.engines),
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "requirements": self.requirements.to_dict(),
            "sources": [src.to_dict() for src in self.sources],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ModelEntry:
        raw_sources = data.get("sources")
        if not isinstance(raw_sources, list) or not raw_sources:
            raise ValueError(f"Model {data.get('id')!r} must have a non-empty 'sources' list")
        sources = tuple(ModelSource.from_dict(item) for item in raw_sources)
        raw_req = data.get("requirements")
        if not isinstance(raw_req, Mapping):
            raise ValueError(f"Model {data.get('id')!r} missing 'requirements' object")
        raw_gated = data.get("gated")
        if not isinstance(raw_gated, bool):
            raise ValueError(f"Model {data.get('id')!r} 'gated' must be a boolean")
        return cls(
            id=str(data.get("id", "")).strip(),
            name=str(data.get("name", "")).strip(),
            license=str(data.get("license", "")).strip(),
            gated=raw_gated,
            format=str(data.get("format", "")).strip(),
            sample_rate=int(data.get("sample_rate", 44100)),
            stems=tuple(str(s) for s in data.get("stems", ())),
            engines=tuple(str(e) for e in data.get("engines", ())),
            size_bytes=int(data.get("size_bytes", 0)),
            sha256=str(data.get("sha256", "")).strip(),
            requirements=ModelRequirements.from_dict(raw_req),
            sources=sources,
        )


@dataclass(frozen=True)
class ModelsManifest:
    """Complete parsed models manifest with intramode-only deduplication."""

    manifest_version: str
    spec_series: str
    mode_task_mapping: dict[ModeId, dict[str, tuple[str, ...]]]
    models: dict[str, ModelEntry]

    def __post_init__(self) -> None:
        for mode_id in VALID_MODES:
            if mode_id not in self.mode_task_mapping:
                raise ValueError(f"Manifest missing mode_task_mapping for {mode_id!r}")
            task_map = self.mode_task_mapping[mode_id]
            for task_name in REQUIRED_TASKS:
                if task_name not in task_map:
                    raise ValueError(
                        f"Manifest missing task {task_name!r} under mode {mode_id!r}"
                    )
                for model_id in task_map[task_name]:
                    if model_id not in self.models:
                        raise ValueError(
                            f"Manifest references unknown model {model_id!r} "
                            f"in mode {mode_id!r}, task {task_name!r}"
                        )

    def get_model(self, model_id: str) -> ModelEntry:
        """Return the ModelEntry for model_id or raise KeyError."""
        return self.models[model_id]

    def get_mode_task_models(self, mode_id: ModeId) -> dict[str, list[ModelEntry]]:
        """Return task -> ordered ModelEntry list for the given mode."""
        task_map = self.mode_task_mapping[mode_id]
        return {
            task_name: [self.models[mid] for mid in model_ids]
            for task_name, model_ids in task_map.items()
        }

    def get_mode_models(self, mode_id: ModeId) -> list[ModelEntry]:
        """Return unique ModelEntry objects for mode_id (deduplicated strictly intramode)."""
        if mode_id not in self.mode_task_mapping:
            raise ValueError(f"Unsupported mode_id: {mode_id!r}")
        seen: set[str] = set()
        result: list[ModelEntry] = []
        task_map = self.mode_task_mapping[mode_id]
        for task_name in REQUIRED_TASKS:
            for model_id in task_map[task_name]:
                if model_id not in seen:
                    seen.add(model_id)
                    result.append(self.models[model_id])
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_version": self.manifest_version,
            "spec_series": self.spec_series,
            "mode_task_mapping": {
                mode_id: {task: list(ids) for task, ids in tasks.items()}
                for mode_id, tasks in self.mode_task_mapping.items()
            },
            "models": [entry.to_dict() for entry in self.models.values()],
        }


def load_manifest(path: Path | None = None) -> ModelsManifest:
    """Load and validate manifests/models_manifest.json."""
    manifest_path = Path(path) if path is not None else DEFAULT_MANIFEST_PATH
    if not manifest_path.exists():
        raise FileNotFoundError(f"Models manifest not found: {manifest_path}")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise ValueError(f"Invalid manifest root in {manifest_path}: expected JSON object")

    raw_mapping = raw.get("mode_task_mapping")
    if not isinstance(raw_mapping, Mapping):
        raise ValueError("Manifest missing 'mode_task_mapping' object")
    mode_task_mapping: dict[ModeId, dict[str, tuple[str, ...]]] = {}
    for mode_key, tasks_obj in raw_mapping.items():
        if mode_key not in VALID_MODES:
            raise ValueError(f"Manifest contains unknown mode {mode_key!r}")
        if not isinstance(tasks_obj, Mapping):
            raise ValueError(f"Manifest tasks for mode {mode_key!r} must be an object")
        mode_task_mapping[cast(ModeId, mode_key)] = {
            str(task_name): tuple(str(mid) for mid in model_ids)
            for task_name, model_ids in tasks_obj.items()
        }

    raw_models = raw.get("models")
    if not isinstance(raw_models, list) or not raw_models:
        raise ValueError("Manifest must contain a non-empty 'models' list")
    models: dict[str, ModelEntry] = {}
    for item in raw_models:
        if not isinstance(item, Mapping):
            raise ValueError("Each entry in manifest 'models' must be an object")
        entry = ModelEntry.from_dict(item)
        if entry.id in models:
            raise ValueError(f"Duplicate model id {entry.id!r} in manifest")
        models[entry.id] = entry

    return ModelsManifest(
        manifest_version=str(raw.get("manifest_version", "")).strip(),
        spec_series=str(raw.get("spec_series", "")).strip(),
        mode_task_mapping=mode_task_mapping,
        models=models,
    )


__all__ = [
    "DEFAULT_MANIFEST_PATH",
    "REQUIRED_TASKS",
    "ModelEntry",
    "ModelRequirements",
    "ModelsManifest",
    "ModelSource",
    "load_manifest",
]
