"""Smoke tests over the package layout itself.

These do not exercise behaviour — there is none yet. They assert the invariants
that silently rot while a repository is still design-first: a service directory
that exists on disk but was never added to the build, an ``__init__`` that stops
importing, or a service count that drifts away from what the ADRs claim.

Each failure here is a packaging defect that would otherwise surface as a broken
wheel or a missing service at deploy time.
"""

from __future__ import annotations

import importlib
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent

# ADR-0071 fixes the decomposition at nine services. If this number changes, the
# ADR changes first and this constant follows it — not the other way round.
EXPECTED_SERVICE_COUNT = 9


def _declared_packages() -> list[str]:
    """Package names the wheel build is configured to ship."""
    with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
        pyproject = tomllib.load(fh)
    return pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"]


def _packages_on_disk() -> list[str]:
    return sorted(
        path.name
        for path in REPO_ROOT.iterdir()
        if path.is_dir()
        and path.name.startswith("sportlegion_")
        and (path / "__init__.py").exists()
    )


def test_every_service_directory_is_declared_for_packaging() -> None:
    """A service that exists but is not in the wheel config ships as nothing."""
    assert _packages_on_disk() == sorted(_declared_packages())


def test_service_count_matches_the_decomposition_adr() -> None:
    assert len(_packages_on_disk()) == EXPECTED_SERVICE_COUNT


@pytest.mark.parametrize("package", _packages_on_disk())
def test_package_imports_and_declares_a_version(package: str) -> None:
    """Import must not require configuration — settings load lazily, per service."""
    module = importlib.import_module(package)
    assert getattr(module, "__version__", None), f"{package} does not declare __version__"
