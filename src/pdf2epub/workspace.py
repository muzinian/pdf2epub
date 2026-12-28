"""A workspace belongs to a single source. Never infer output ownership from its name."""

import fcntl
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path


class OutputExists(ValueError):
    pass


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def save_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2).encode())


@contextmanager
def locked(source, clean=False, local_plugin=None):
    if not source.is_file():
        raise ValueError(f"Missing source: {source}")
    root = source.parent / ".pdf2epub"
    if root.is_symlink():
        raise ValueError("Workspace must not be a symlink")
    if not clean:
        root.mkdir(exist_ok=True)
    if not root.is_dir():
        raise ValueError("No workspace for this PDF")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for name in (
            "metadata.json",
            "cache",
            "book.toml",
            "plugin",
            "configs",
            "analysis.json",
            "report.json",
            "published.json",
        ):
            if (root / name).is_symlink():
                raise ValueError(f"Unexpected workspace symlink: {name}")
        meta = root / "metadata.json"
        sha = digest(source)
        if meta.exists():
            state = json.loads(meta.read_text())
            if state.get("format") != "pdf2epub-1" or state.get("sha256") != sha:
                raise ValueError("Workspace belongs to a different PDF or version")
        else:
            # A trusted plugin can be supplied before the very first analysis.
            allowed = {"plugin"}
            if local_plugin and root / "plugin" in Path(local_plugin).resolve().parents:
                allowed = {"plugin", "book.toml"}
            if clean or any(p.name not in allowed for p in root.iterdir()):
                raise ValueError("Unrecognized workspace. Preserve the existing files.")
            state = dict(format="pdf2epub-1", sha256=sha, source=source.name)
        yield root, state
    finally:
        os.close(fd)


def published_report(root):
    path = root / "published.json"
    if not path.exists():
        path = root / "report.json"  # Previous workspace format.
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and data.get("status") == "published":
        return data
    return {}


def preserve_publication(root, state):
    if (root / "published.json").exists():
        return
    previous = published_report(root)
    if (
        previous.get("output_sha256")
        and previous["output_sha256"] == state.get("output_sha256")
        and previous.get("source_sha256") == state["sha256"]
    ):
        save_json(root / "published.json", previous)


def clean_book(source):
    with locked(source, clean=True) as (root, state):
        if state.get("source") != source.name:
            raise ValueError("Source name changed. Check workspace before cleaning.")
        managed = {
            "metadata.json",
            "book.toml",
            "analysis.json",
            "report.json",
            "published.json",
            "plugin",
            "cache",
            "configs",
        }
        if any(p.name not in managed for p in root.iterdir()):
            raise ValueError("Unrecognized files in workspace. Preserve them before cleaning.")
        if any(p.is_symlink() for p in root.rglob("*")):
            raise ValueError("Refusing to remove workspace containing symlinks")
        shutil.rmtree(root)


def snapshot(output, source, root, reference=None):
    if output.is_symlink() or output.resolve() == source or root in output.resolve().parents:
        raise ValueError(f"Unsafe output path: {output}")
    if output.suffix.lower() != ".epub":
        raise ValueError("Use an .epub output path")
    if reference and (not reference.is_file() or reference.resolve() == output.resolve()):
        raise ValueError("Use a separate existing reference EPUB")
    if not output.exists():
        return None
    if (
        not output.is_file()
        or output.samefile(source)
        or (reference and output.samefile(reference))
    ):
        raise ValueError("Protected output path")
    stat = output.stat()
    return stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, digest(output)


def check_target(output, source, root, state, *, reference=None, overwrite=False, ask=None):
    original = snapshot(output, source, root, reference)
    if original is not None and not overwrite and not (ask and ask(output)):
        raise OutputExists(f"OUTPUT_EXISTS: {output}. Use -o or --overwrite")
    return original


@contextmanager
def draft_for(output, source, root, state, *, original=None, reference=None):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".epub", delete=False) as f:
        tmp = Path(f.name)
    try:
        yield tmp
        fingerprint = digest(tmp)
        if digest(source) != state["sha256"]:
            raise ValueError("Source changed during conversion")
        if snapshot(output, source, root, reference) != original:
            raise ValueError("Output changed during conversion")
        if original is None:
            os.link(tmp, output)  # exclusive even if a file appears after the check
        else:
            os.replace(tmp, output)
        state.update(output=str(output), output_sha256=fingerprint)
        try:
            save_json(root / "metadata.json", state)
        except OSError as exc:
            raise RuntimeError("EPUB published but ownership record update failed") from exc
    finally:
        tmp.unlink(missing_ok=True)


def reclaim_scratch(cache, sha):
    """Called only with the source workspace locked. Leave unknown entries alone."""
    for folder in cache.glob("scratch-*"):
        if folder.is_symlink() or not folder.is_dir():
            continue
        owner = folder / ".pdf2epub-owner"
        if owner.is_symlink() or not owner.is_file():
            continue
        if owner.stat().st_size == len(sha) and owner.read_bytes() == sha.encode():
            shutil.rmtree(folder)


@contextmanager
def build_folder(cache, work, state):
    if cache.is_dir():
        reclaim_scratch(cache, state["sha256"])
    if work is None:
        cache.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache, prefix="scratch-") as scratch:
            folder = Path(scratch)
            (folder / ".pdf2epub-owner").write_text(state["sha256"])
            yield folder
        return

    work.mkdir(parents=True, exist_ok=True)
    fd = os.open(work, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker = work / "source.sha256"
        if any(p.is_symlink() for p in work.rglob("*")):
            raise ValueError("Unexpected symlink in build directory")
        if any(work.iterdir()):
            if not marker.is_file() or marker.read_text().strip() != state["sha256"]:
                raise ValueError("Use an empty --work directory or one for this PDF")
        else:
            marker.write_text(state["sha256"])
        yield work
    finally:
        os.close(fd)
