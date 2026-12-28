"""Load only explicitly supplied trusted Python source."""

import re
import sys
import uuid
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


def load(requested, generic):
    if requested in (None, "generic"):
        return generic
    path = Path(requested).resolve(strict=True)
    if path.is_dir():
        path = (path / "__init__.py").resolve(strict=True)
    if path.suffix != ".py":
        raise ValueError(f"Expected Python plugin entry: {path}")
    name = "_pdf2epub_" + uuid.uuid4().hex
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    sys.modules[name] = module
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    version = getattr(module, "api_version", None)
    missing = [n for n in ("compile", "generate_config") if not callable(getattr(module, n, None))]
    if type(version) is not int or version != 2 or missing:
        raise ValueError(f"{path}: require api_version=2, got {version!r}; missing {missing}")
    key = getattr(module, "id", None)
    if not isinstance(key, str) or not re.fullmatch("[a-z0-9][a-z0-9_-]*", key) or key == "generic":
        raise ValueError(f"{path}: invalid or reserved plugin ID {key!r}")
    return module
