"""Pytest configuration to load pure-Python integration modules without HA runtime."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "custom_components" / "advizeo_infra"


def _ensure_package_stubs() -> None:
    if "custom_components" not in sys.modules:
        cc_pkg = types.ModuleType("custom_components")
        cc_pkg.__path__ = [str(ROOT / "custom_components")]
        sys.modules["custom_components"] = cc_pkg

    if "custom_components.advizeo_infra" not in sys.modules:
        adv_pkg = types.ModuleType("custom_components.advizeo_infra")
        adv_pkg.__path__ = [str(PKG_DIR)]
        sys.modules["custom_components.advizeo_infra"] = adv_pkg

    for mod_name in ("const", "api", "statistics"):
        full_name = f"custom_components.advizeo_infra.{mod_name}"
        if full_name not in sys.modules:
            spec = importlib.util.spec_from_file_location(
                full_name, PKG_DIR / f"{mod_name}.py"
            )
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[full_name] = module
            spec.loader.exec_module(module)


_ensure_package_stubs()
