"""Finds every Extractor subclass in app/extractors/sites/ automatically."""
import importlib
import pkgutil
from functools import lru_cache

from app.crawler.domains import domain_matches, host_of
from app.extractors import sites
from app.extractors.base import Extractor


@lru_cache
def all_extractors() -> dict[str, Extractor]:
    for module in pkgutil.iter_modules(sites.__path__):
        importlib.import_module(f"{sites.__name__}.{module.name}")
    found: dict[str, Extractor] = {}
    for cls in _subclasses(Extractor):
        if cls.name and not getattr(cls, "__abstractmethods__", None):
            if cls.name in found:
                raise ValueError(f"Two extractors are named '{cls.name}'")
            found[cls.name] = cls()
    return found


def _subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _subclasses(sub)


def get_extractor(name: str | None, seed_url: str) -> Extractor:
    """By explicit name, else by the seed URL's domain."""
    extractors = all_extractors()
    if name:
        if name not in extractors:
            raise ValueError(f"Unknown extractor '{name}'. Available: {sorted(extractors)}")
        return extractors[name]
    host = host_of(seed_url)
    for extractor in extractors.values():
        if any(domain_matches(host, d) for d in extractor.domains):
            return extractor
    raise ValueError(f"No extractor handles '{host}'. Available: {sorted(extractors)}")
