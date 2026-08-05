"""`.env.example` is the only executable documentation of configuration.

Every service reads one shared `.env` in local development, so the file is not
a per-service artefact — it is a contract across all nine at once. Three ways
it rots, each caught here:

1. A setting is added to a `config.py` and never documented.
2. A key is renamed in `config.py`, leaving a stale key in `.env.example`.
3. The dev values in it stop actually booting the services.

The third check is the one that matters most. `extra="ignore"` (see
`sportlegion_ai/config.py`) means a mistyped key is silently dropped rather
than raising at process start, which is the right trade for a shared file but
only if something else fails loudly — this module is that something.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# `KEY=value` (required, live) or `#KEY=value` (optional, showing the default).
_ENV_LINE = re.compile(r"^(#?)(SPORTLEGION_[A-Z0-9_]+)=(.*)$")


def _settings_classes() -> dict[str, Any]:
    """Load every `Settings` class without executing its module-level singleton.

    `config.py` ends in `settings = get_settings()`, so a plain import demands a
    fully populated environment. Dropping that one statement lets the class be
    introspected on its own terms — which is what a documentation test needs.
    """
    classes: dict[str, Any] = {}
    for config_path in sorted(REPO_ROOT.glob("sportlegion_*/config.py")):
        tree = ast.parse(config_path.read_text(encoding="utf-8"))
        tree.body = [
            node
            for node in tree.body
            if not (
                isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Call)
                and getattr(node.value.func, "id", "") == "get_settings"
            )
        ]
        # A real module registered in `sys.modules`, not a bare dict: every
        # config.py uses `from __future__ import annotations`, so pydantic
        # resolves `Literal[...]` and friends late, by looking the owning
        # module up by name. Without the registration it cannot find `Literal`
        # and every model fails to build.
        module_name = f"_env_example_probe_{config_path.parent.name}"
        module = ModuleType(module_name)
        sys.modules[module_name] = module
        tree = ast.fix_missing_locations(tree)
        exec(compile(tree, str(config_path), "exec"), module.__dict__)  # noqa: S102
        namespace = module.__dict__
        # `__module__` is what separates the class defined here from the
        # imported `BaseSettings`, whose name also ends in "Settings" and
        # which carries no fields at all — matching it would make every
        # comparison below trivially, silently pass.
        settings_cls = next(
            value
            for name, value in namespace.items()
            if isinstance(value, type)
            and name.endswith("Settings")
            and getattr(value, "__module__", None) == module_name
        )
        classes[config_path.parent.name] = settings_cls
    return classes


def _declared_keys() -> dict[str, tuple[str, bool]]:
    """Map every environment variable name to its service and required-ness."""
    declared: dict[str, tuple[str, bool]] = {}
    for service, settings_cls in _settings_classes().items():
        prefix = settings_cls.model_config["env_prefix"]
        for field_name, field in settings_cls.model_fields.items():
            declared[f"{prefix}{field_name}".upper()] = (service, field.is_required())
    return declared


def _documented_keys() -> dict[str, bool]:
    """Map every key in `.env.example` to whether its line is live (uncommented)."""
    documented: dict[str, bool] = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        match = _ENV_LINE.match(line)
        if match is not None:
            comment_marker, key, _ = match.groups()
            documented[key] = comment_marker == ""
    return documented


def test_env_example_exists() -> None:
    """Four files reference it as an existing artefact; absence breaks setup."""
    assert ENV_EXAMPLE.is_file(), f"{ENV_EXAMPLE} is referenced by CONTRIBUTING.md"


def test_every_setting_is_documented() -> None:
    """An undocumented setting is one a contributor discovers by crashing."""
    missing = sorted(set(_declared_keys()) - set(_documented_keys()))
    assert not missing, f"declared in config.py but absent from .env.example: {missing}"


def test_no_stale_keys() -> None:
    """A key no field consumes is silently ignored at runtime — dead documentation."""
    stale = sorted(set(_documented_keys()) - set(_declared_keys()))
    assert not stale, f"in .env.example but no field consumes it: {stale}"


def test_required_settings_are_live_and_optional_ones_are_commented() -> None:
    """Copying the file must produce a bootable `.env` that still defers defaults.

    Required keys have to be uncommented or the copy does not start. Optional
    keys have to stay commented, or every deployment freezes today's default and
    a later change to it stops taking effect.
    """
    declared = _declared_keys()
    documented = _documented_keys()
    wrong_form = {
        key: f"required={required}, live={documented[key]}"
        for key, (_, required) in declared.items()
        if key in documented and documented[key] is not required
    }
    assert not wrong_form, f"required keys must be live, optional commented: {wrong_form}"


def test_every_service_boots_from_env_example(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dev values must actually construct all nine Settings objects.

    Run against a copy in an isolated directory so a developer's real `.env`
    cannot mask a broken example — the failure this test exists to catch is
    precisely the one that only appears on a clean checkout.
    """
    (tmp_path / ".env").write_text(ENV_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for name in [key for key in os.environ if key.startswith("SPORTLEGION_")]:
        monkeypatch.delenv(name, raising=False)

    failures: dict[str, str] = {}
    for service, settings_cls in _settings_classes().items():
        try:
            settings_cls()
        except Exception as exc:  # any construction failure is the finding
            failures[service] = str(exc).splitlines()[0]
    assert not failures, f".env.example does not boot these services: {failures}"


def test_every_optional_line_is_valid_when_uncommented(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Uncommenting any line must configure the setting, not break the service.

    The failure this guards against is subtle and was live once: a setting whose
    real default is `None` was documented as `#KEY=` with nothing after it, so
    the obvious action — remove the `#` — produced an empty string, which for a
    URL or DSN field is a validation error rather than the unset it looks like.
    Uncommenting everything at once is the cheapest way to assert that every
    documented value is well-formed for its own field.
    """
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    uncommented = []
    for line in text.splitlines():
        match = re.match(r"^#(SPORTLEGION_[A-Z0-9_]+=)(.*)$", line)
        if match is None:
            uncommented.append(line)
            continue
        key, value = match.groups()
        uncommented.append(key + value.split("  # no default")[0])
    (tmp_path / ".env").write_text("\n".join(uncommented) + "\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for name in [key for key in os.environ if key.startswith("SPORTLEGION_")]:
        monkeypatch.delenv(name, raising=False)

    failures: dict[str, str] = {}
    for service, settings_cls in _settings_classes().items():
        try:
            settings_cls()
        except Exception as exc:  # any construction failure is the finding
            failures[service] = str(exc).splitlines()[0]
    assert not failures, f"uncommenting every optional line breaks: {failures}"


def test_secret_references_follow_the_adr_0077_format() -> None:
    """`_REF` settings carry `secrets://<domain>/<name>`, never a credential.

    The domain is the system the credential belongs to, not the service reading
    it — see ADR-0077. Checked here because the three-incompatible-shapes state
    this replaced was invisible until someone tried to write the Vault template.
    """
    pattern = re.compile(r"^secrets://[a-z0-9-]+(/[a-z0-9-]+)+$")
    offenders = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        match = _ENV_LINE.match(line)
        if match is None:
            continue
        _, key, value = match.groups()
        if not key.endswith("_REF"):
            continue
        candidate = value.split("  # no default")[0].strip()
        if not pattern.match(candidate):
            offenders[key] = candidate
    assert not offenders, f"malformed secret references: {offenders}"
