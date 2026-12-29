"""TOML transport and diagnostics. Each compiler owns its fields and version."""

import tomllib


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
