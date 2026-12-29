"""TOML transport and diagnostics. Each compiler owns its fields and version."""

import os
import tempfile
import tomllib
from hashlib import sha256


def read_config(data, schema=None):
    settings = tomllib.loads(data.decode("utf-8"))
    if schema is not None:
        version = settings.get("schema")
        if type(version) is not int or version != schema:
            raise ValueError(f"schema must be integer {schema}, got {version!r}")
    return settings


def validate_config(data, plugin, path, report):
    try:
        read_config(data, getattr(plugin, "config_schema", None))
    except ValueError as exc:
        syntax = isinstance(exc, (UnicodeError, tomllib.TOMLDecodeError))
        message = f"{path}: {exc}"
        report.warn(
            None,
            message,
            severity="error", code="config.invalid",
            path=str(path),
            plugin=plugin.id,
            field="TOML" if syntax else "schema",
            action="fix configuration and retry",
        )
        raise ValueError(message) from exc


def config_warnings(plugin, path, report):
    def warn(page, reason, **details):
        if "field" in details:
            details.update(path=str(path), plugin=plugin.id)
            print(
                f"WARNING: {path} {details['field']}={details.get('value')!r}: "
                f"{reason} ({details.get('action', 'ignore')})"
            )
        report.warn(page, reason, **details)

    return warn


def setting_warning(warn, field, value, reason, action, *, degraded=True):
    """Keep arbitrary TOML values, including dates and NaN, out of JSON numbers."""
    if type(value) not in (str, int, bool):
        value = repr(value)
    if isinstance(value, str):
        value = value[:160]
    warn(None, reason, code="config.field", field=field, value=value, action=action, degraded=degraded)


def ignore_unknown(table, allowed, prefix, warn):
    for name in table:
        if name not in allowed:
            setting_warning(
                warn, prefix + name, table[name], "Unknown field", "ignore field", degraded=False
            )


def config_for(root, state, plugin, context, report):
    configs = root / "configs"
    configs.mkdir(exist_ok=True)
    path = configs / (plugin.id + ".toml")
    if path.is_symlink() or any(
        p.name != path.name and p.name.casefold() == path.name.casefold() for p in configs.iterdir()
    ):
        raise ValueError("Unsafe or conflicting plugin configuration path")
    if path.exists():
        data = path.read_bytes()
        validate_config(data, plugin, path, report)
        return path, data
    old = root / "book.toml"
    if (
        old.exists()
        and state.get("legacy_owner") == plugin.id
        and plugin.id not in state.get("configs", {})
    ):
        data = old.read_bytes()
        validate_config(data, plugin, old, report)
    elif context is None:
        return None  # First use requires analysis to generate a configuration.
    else:
        if plugin.id in state.get("configs", {}) or state.get("plugin") == plugin.id:
            report.warn(
                None, "Missing configuration; defaults cannot recover corrections", code="config.missing", path=str(path)
            )
        if old.exists() and not state.get("plugin"):
            report.warn(None, "Ignoring unassigned legacy settings", code="config.legacy", path=str(old))
        data = plugin.generate_config(context)
        if not isinstance(data, bytes):
            raise ValueError("generate_config must return TOML bytes")
        validate_config(data, plugin, path, report)
    with tempfile.NamedTemporaryFile(dir=configs) as f:
        f.write(data)
        f.flush()
        os.link(f.name, path)
    return path, data


class Configurations:
    """One snapshot per compiler, even if a plugin invokes generic more than once."""

    def __init__(self, root, state, report):
        self.root = root
        self.state = state
        self.report = report
        self.snapshots = {}
        if (root / "book.toml").exists():
            state.setdefault("legacy_owner", state.get("plugin"))

    def load(self, plugin, context=None):
        if plugin.id not in self.snapshots:
            entry = config_for(self.root, self.state, plugin, context, self.report)
            if entry is not None:
                self.snapshots[plugin.id] = entry
        return self.snapshots.get(plugin.id)

    def verify(self):
        for path, data in self.snapshots.values():
            if path.parent.is_symlink() or path.is_symlink() or path.read_bytes() != data:
                raise ValueError(f"Configuration changed: {path}")

    def fingerprints(self):
        return {key: sha256(data).hexdigest() for key, (_, data) in self.snapshots.items()}
