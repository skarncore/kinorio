from __future__ import annotations

from dataclasses import dataclass, field

from .config import get_settings


@dataclass
class FeatureFlags:
    overrides: dict[str, bool] = field(default_factory=dict)

    def is_enabled(self, name: str) -> bool:
        if name in self.overrides:
            return self.overrides[name]
        return get_settings().feature_flags().get(name, False)

    def as_dict(self) -> dict[str, bool]:
        flags = dict(get_settings().feature_flags())
        flags.update(self.overrides)
        return flags


flags = FeatureFlags()


def require_flag(name: str) -> None:
    """Raises 404 for P1/P2 endpoints when the flag is off."""
    from fastapi import HTTPException

    if not flags.is_enabled(name):
        raise HTTPException(status_code=404, detail=f"feature '{name}' is disabled")
