"""Named plugin factories. Constructor keyword arguments follow the parameter spec."""

from collections.abc import Callable, Mapping
from typing import TypeVar

from indiabt.errors import ConfigError
from indiabt.strategy.base import Scalar, Strategy

S = TypeVar("S", bound=Strategy)
_registry: dict[str, type[Strategy]] = {}


def register_strategy(name: str) -> Callable[[type[S]], type[S]]:
    def register(cls: type[S]) -> type[S]:
        if name in _registry:
            raise ConfigError(f"Duplicate strategy {name!r}")
        _registry[name] = cls
        return cls

    return register


def get_strategy(name: str, params: Mapping[str, Scalar] | None = None) -> Strategy:
    if name not in _registry:
        raise ConfigError(f"Unknown strategy {name!r}")
    cls = _registry[name]
    specs = {p.name: p for p in cls.spec().parameters}
    values = {key: p.default for key, p in specs.items()}
    values.update(params or {})
    for key, value in values.items():
        if key not in specs:
            raise ConfigError(f"Unknown parameter {key!r}")
        specs[key].validate(value)
    return cls(**values)


def list_strategies() -> tuple[str, ...]:
    return tuple(sorted(_registry))
