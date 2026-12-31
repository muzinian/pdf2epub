"""Resolve one request against the effective compiler's configuration and scanned input."""

from collections import Counter
from dataclasses import dataclass, replace
import re

from .domain import OPERATORS, PRIMES
from .reflow import ReflowProfile
from .structured import grid_sources
from .visual import height

PASSES = ("math", "math_diagrams", "code", "tables")
PRESETS = {
    "auto": ("auto", "auto", "auto", "auto"),
    "general": ("auto", "off", "auto", "auto"),
    "mathematics": ("on", "on", "auto", "auto"),
    "computer-science": ("auto", "auto", "on", "on"),
}
MODES = ("on", "off", "auto")


@dataclass(frozen=True)
class Request:
    profile: str | None = None
    overrides: tuple[tuple[str, str], ...] = ()

    @property
    def explicit(self):
        return self.profile is not None or bool(self.overrides)

    @classmethod
    def parse(cls, profile, arguments):
        if profile is not None and profile not in PRESETS:
            raise ValueError(f"Unknown recognition profile: {profile}")
        choices = {}
        for arg in arguments:
            name, _, mode = arg.partition("=")
            if name not in PASSES or mode not in MODES:
                raise ValueError(f"Invalid --recognize {arg!r}. Expected PASS=on|auto|off")
            if name in choices and choices[name] != mode:
                raise ValueError(f"Conflicting --recognize values for {name}")
            choices[name] = mode
        return cls(profile, tuple(choices.items()))


@dataclass(frozen=True)
class Choice:
    name: str
    requested: str
    source: str
    mode: str
    reason: str = ""


@dataclass(frozen=True)
class Selection:
    preset: str
    origin: str
    choices: tuple[Choice, ...]
    profile: ReflowProfile


def resolve(config, request=Request(), limits=None):
    if not isinstance(config, dict):
        raise ValueError("recognition must be a table")
    if "profile" in config and (not isinstance(config["profile"], str)
                                or config["profile"] not in PRESETS):
        raise ValueError("Invalid recognition.profile")
    if type(config.get("diagrams", True)) is not bool:
        raise ValueError("recognition.diagrams must be boolean")
    limits = limits or ReflowProfile()
    diagrams = limits.diagrams and config.get("diagrams", True)
    preset = request.profile or config.get("profile", "legacy")
    origin = "cli" if request.profile else "toml" if "profile" in config else "legacy"
    defaults = PRESETS.get(preset, ("on",)*4)
    overrides = dict(request.overrides)
    choices = {}
    for name, default in zip(PASSES, defaults, strict=True):
        mode = config.get(name, default)
        if name == "math" and type(mode) is bool:
            mode = "on" if mode else "off"
        if mode not in MODES:
            raise ValueError(f"Invalid recognition.{name}, expected on, off or auto")
        source = "legacy" if preset == "legacy" else "profile"
        if name in config:
            source = "toml"
        if name in overrides:
            mode, source = overrides[name], "cli"
        reason = ""
        if not getattr(limits, name):
            reason = "restricted by ReflowProfile"
        if name == "math_diagrams":
            if choices["math"].mode == "off":
                reason = "requires math"
            elif not diagrams:
                reason = "requires diagrams"
        if reason and source in ("toml", "cli") and mode == "on":
            raise ValueError(f"recognition conflict: {name}=on {reason}")
        choices[name] = Choice(name, mode, source, "off" if reason else mode, reason)
    flags = {name: item.mode != "off" for name, item in choices.items()}
    labels = limits.structured_labels or choices["math_diagrams"].source != "legacy"
    profile = replace(limits, diagrams=diagrams, structured_labels=labels, **flags)
    if (limits.prepare_page and not limits.recognition_aware and
            (request.explicit or "profile" in config or "math_diagrams" in config)
            and flags["math"] and diagrams and choices["math_diagrams"].mode != "on"):
        raise ValueError("Edition prepare_page cannot control math_diagrams separately")
    return Selection(preset, origin, tuple(choices.values()), profile)


@dataclass(frozen=True)
class Evidence:
    page: int
    math: tuple[int, ...]
    math_diagrams: tuple[int, ...]
    code: tuple[int, ...]
    tables: tuple[int, ...]
    mono: int
    grids: tuple


def signals(page, profile):
    """Index original lines, without deriving new evidence from rewritten rows."""
    math, arrows, syntax, tables = set(), set(), set(), set()
    if profile.math and profile.math_sources:
        for i in profile.math_sources(page):
            if type(i) is not int or not 0 <= i < len(page.lines) or page.lines[i].mono:
                raise ValueError(f"Invalid edition math source on page {page.number}")
            math.add(i)
    mono = 0
    for i, line in enumerate(page.lines):
        if line.mono:
            mono += 1
            if re.search(r"[=;():{}]", line.text):
                syntax.add(i)
            continue
        if (any(c in OPERATORS + PRIMES + "≇̂̃⃗" for c in line.text)
                or any(w.expression or w.above or w.digit_stack or w.fraction or w.overlines
                       or any(s and s.family in ("math", "ams") for s in w.styles)
                       for w in line.fragments)):
            math.add(i)
        if any(line.box.left < s.right and s.left < line.box.right
               and line.box.top-2 <= s.top <= line.box.bottom for s in page.strokes):
            math.add(i)
        if any(abs(s.top - line.box.top) < 2 * height(line.box)
               for s, _ in page.arrows):
            arrows.add(i)
    grids = tuple(grid_sources(page))
    for role, source in grids:
        if role == "columns":
            tables.update(source.lines)
    # A single mono run is not a code listing. Require adjacent rows and
    # syntax in that group, even if unrelated code exists elsewhere.
    code = {i for role, src in grids if role == "code" and syntax.intersection(src.lines)
            for i in src.lines}
    return Evidence(page.number, tuple(sorted(math)), tuple(sorted(arrows)),
                    tuple(sorted(code)), tuple(sorted(tables)), mono, grids)


@dataclass(frozen=True)
class RecognitionPlan:
    selection: Selection
    evidence: tuple[Evidence, ...]
    unavailable: tuple[str, ...] = ()

    def flags(self, evidence):
        enabled = {c.name: c.mode == "on" or c.mode == "auto" and bool(getattr(evidence, c.name))
                   for c in self.selection.choices}
        if enabled["math_diagrams"] and evidence.math_diagrams:
            enabled["math"] = True
        enabled["math_diagrams"] &= enabled["math"]
        return replace(self.selection.profile, **enabled)

    def math_regions(self):
        if not any(c.name == "math" and c.mode == "auto" for c in self.selection.choices):
            return {}
        return {e.page: frozenset(e.math + (e.math_diagrams if self.flags(e).math_diagrams else ()))
                for e in self.evidence}

    def analysis(self):
        detected = {name: [p.page for p in self.evidence if getattr(p, name)] for name in PASSES}
        return dict(status="scanned", unavailable=self.unavailable,
                    features={name: sum(len(getattr(p, name)) for p in self.evidence) for name in PASSES},
                    mono_lines=sum(p.mono for p in self.evidence), candidate_pages=detected,
                    recommended={name: "auto" if pages else "no_evidence"
                                 for name, pages in detected.items()})

    def record(self, decisions=()):
        profile = self.selection.profile
        details = {}
        for choice in self.selection.choices:
            name = choice.name
            pages = [p.page for p in self.evidence if getattr(p, name)] if choice.mode != "off" else []
            local = [d for d in decisions if d.get("pass") == name]
            counts = Counter(d["decision"] for d in local)
            pages = sorted(set(pages).union(d["page"] for d in local))
            state = "disabled" if choice.mode == "off" else "candidates" if pages else "no_candidates"
            details[name] = dict(requested=choice.requested, source=choice.source, mode=choice.mode,
                                 state=state, reason=choice.reason or state, pages=pages,
                                 dependencies=["math", "diagrams"] if name == "math_diagrams" else [],
                                 candidates=sum(counts.values()), accepted=counts["accepted"],
                                 fallback=counts["fallback"], rejected=counts["rejected"])
        return dict(kind="recognition", version=1, profile=self.selection.preset,
                    profile_source=self.selection.origin, passes=details,
                    **{name: getattr(profile, name) for name in PASSES},
                    diagrams=profile.diagrams, edition=profile.prepare_page is not None)


def plan(raw, selection, unavailable=()):
    return RecognitionPlan(selection, tuple(signals(page, selection.profile) for page in raw.pages), unavailable)
