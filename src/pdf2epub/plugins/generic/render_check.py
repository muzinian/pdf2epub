"""Opt-in WebKit measurement. Never execute markup supplied by a book."""

import subprocess
from zipfile import ZipFile

from ...api import CheckResult
from ...tools import ROOT
from .markup import stylesheet


def check_layout(context):
    with ZipFile(context.epub) as book:
        css = book.read("style.css")
    if css not in (stylesheet("serif"), stylesheet("sans")):
        return CheckResult.skip("Not a current generic stylesheet")
    try:
        probe = subprocess.run(["swift", ROOT / "native/layout.swift"], input=css,
                               capture_output=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CheckResult.skip(f"WebKit unavailable: {exc}")
    if probe.returncode == 3:
        return CheckResult.fail(probe.stdout.decode().strip())
    if probe.returncode:
        return CheckResult.skip("WebKit probe unavailable: " + probe.stderr.decode(errors="replace")[:300])
    return CheckResult()
