from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Protocol, Type, TypeVar, runtime_checkable
from urllib.parse import urlparse
from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


@runtime_checkable
class SchemaSource(Protocol):
    """Універсальний контракт постачальника даних (диск, пам'ять, бандл, БД)."""
    def load_all(self) -> Iterable[Dict[str, Any]]:
        ...


class DirectorySource:
    """Читає *.json артефакти рекурсивно з каталогу на диску."""
    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir

    def load_all(self) -> Iterable[Dict[str, Any]]:
        if not self.root_dir.exists():
            raise FileNotFoundError(f"Каталог джерела не знайдено: {self.root_dir}")
        for file_path in sorted(self.root_dir.rglob("*.json")):
            yield json.loads(file_path.read_text(encoding="utf-8"))


class MemorySource:
    """Читає артефакти зі словника або списку в пам'яті (для тестів, SIL, прошивки)."""
    def __init__(self, items: Iterable[Dict[str, Any]]) -> None:
        self._items = list(items)

    def load_all(self) -> Iterable[Dict[str, Any]]:
        return self._items


class BundleSource:
    """Читає артефакти з єдиного запакованого JSON-бандлу."""
    def __init__(self, bundle_path: Path) -> None:
        self.bundle_path = bundle_path

    def load_all(self) -> Iterable[Dict[str, Any]]:
        if not self.bundle_path.exists():
            raise FileNotFoundError(f"Бандл не знайдено: {self.bundle_path}")
        data = json.loads(self.bundle_path.read_text(encoding="utf-8"))
        return data.values() if isinstance(data, dict) else data


class ProjectConfig(BaseModel):
    """Маніфест робочого простору: описує, де брати артефакти і що є точкою входу."""
    project: str
    sources: List[str] = Field(default_factory=list)
    entry_deploy: str


class ArtifactRegistry:
    """
    Єдине сховище символів для всіх рівнів (Tasks, System, Hardware, Execution).
    Ізолює бізнес-логіку та компілятор від фізичного носія.
    """
    def __init__(self) -> None:
        self._items: Dict[str, Dict[str, Any]] = {}
        self._custom_schemes: Dict[str, Callable[[str, Path], SchemaSource]] = {}

    def register_scheme(self, scheme: str, factory: Callable[[str, Path], SchemaSource]) -> None:
        """Дозволяє підключати власні протоколи (напр. 'db://', 'http://', 'flash://')."""
        self._custom_schemes[scheme] = factory

    def mount(self, source: SchemaSource, id_field: str = "id") -> ArtifactRegistry:
        for raw in source.load_all():
            item_id = raw.get(id_field)
            if not item_id:
                raise ValueError(f"Артефакт не містить обов'язкового поля '{id_field}': {raw}")
            if item_id in self._items:
                raise ValueError(f"Конфлікт імен у реєстрі: '{item_id}' вже зареєстровано")
            self._items[item_id] = raw
        return self

    def resolve_uri(self, uri: str, base_dir: Path) -> SchemaSource:
        parsed = urlparse(uri)
        scheme = parsed.scheme or "file"
        raw_path = f"{parsed.netloc}{parsed.path}"

        if scheme in self._custom_schemes:
            return self._custom_schemes[scheme](raw_path, base_dir)
        if scheme == "file":
            return DirectorySource((base_dir / raw_path).resolve())
        if scheme == "bundle":
            return BundleSource((base_dir / raw_path).resolve())
        raise ValueError(f"Непідтримувана схема джерела '{scheme}' у URI '{uri}'")

    def get_raw(self, item_id: str) -> Optional[Dict[str, Any]]:
        return self._items.get(item_id)

    def get_as(self, item_id: str, model_cls: Type[T]) -> Optional[T]:
        raw = self._items.get(item_id)
        return model_cls.model_validate(raw) if raw is not None else None

    def require_as(self, item_id: str, model_cls: Type[T]) -> T:
        obj = self.get_as(item_id, model_cls)
        if obj is None:
            raise KeyError(f"Артефакт '{item_id}' ({model_cls.__name__}) не знайдено в реєстрі")
        return obj

    def all_as(self, model_cls: Type[T], filter_fn: Optional[Callable[[Dict[str, Any]], bool]] = None) -> List[T]:
        res: List[T] = []
        for raw in self._items.values():
            if filter_fn is None or filter_fn(raw):
                res.append(model_cls.model_validate(raw))
        return res

    @classmethod
    def from_project(cls, project_path: str | Path) -> tuple[ArtifactRegistry, ProjectConfig]:
        proj_file = Path(project_path).resolve()
        config = ProjectConfig.model_validate_json(proj_file.read_text(encoding="utf-8"))
        registry = cls()
        for uri in config.sources:
            registry.mount(registry.resolve_uri(uri, proj_file.parent))
        return registry, config