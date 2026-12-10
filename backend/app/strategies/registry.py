"""Auto-discovery registry for Strategy subclasses."""
from __future__ import annotations

import importlib
import inspect
import pkgutil
from pathlib import Path
from typing import Type

from ..settings import Settings, get_settings
from .base import Strategy


def discover_strategy_classes() -> dict[str, Type[Strategy]]:
    classes: dict[str, Type[Strategy]] = {}
    pkg_dir = Path(__file__).resolve().parent
    for mod_info in pkgutil.iter_modules([str(pkg_dir)]):
        if mod_info.name in {"base", "registry", "__init__"}:
            continue
        mod = importlib.import_module(f"app.strategies.{mod_info.name}")
        for _, obj in inspect.getmembers(mod, inspect.isclass):
            if issubclass(obj, Strategy) and obj is not Strategy and getattr(obj, "name", ""):
                classes[obj.name] = obj
    return classes


def load_strategies(
    settings: Settings | None = None,
    only_enabled: bool = False,
) -> dict[str, Strategy]:
    cfg = settings or get_settings()
    classes = discover_strategy_classes()
    instances: dict[str, Strategy] = {}
    for name, cls in sorted(classes.items()):
        strat_cfg = cfg.strategies.get(name, {})
        inst = cls(params=strat_cfg)
        if strat_cfg.get("timeframes"):
            inst.timeframes = list(strat_cfg["timeframes"])
        if only_enabled and not inst.enabled:
            continue
        instances[name] = inst
    return instances
