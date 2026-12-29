"""Pass outcomes are independent of the language of their diagnostics."""

from dataclasses import dataclass
from enum import StrEnum

from .domain import Diagnostic, Severity


class CheckStatus(StrEnum):
    PASS = "PASS"
    WARNING = "WARNING"
    SKIP = "SKIP"
    FAIL = "FAIL"


@dataclass(frozen=True)
class CheckResult:
    status: CheckStatus = CheckStatus.PASS
    diagnostics: tuple[Diagnostic, ...] = ()

    def __post_init__(self):
        if not isinstance(self.status, CheckStatus):
            raise TypeError("Expected CheckStatus")
        if self.status != CheckStatus.PASS and not self.diagnostics:
            raise ValueError("Provide a reason for an incomplete check")
        if self.status != CheckStatus.FAIL and any(
            issue.severity == Severity.ERROR for issue in self.diagnostics
        ):
            raise ValueError("Error diagnostics require FAIL")

    @classmethod
    def review(cls, issues):
        findings = tuple(issues)
        return cls(CheckStatus.WARNING, findings) if findings else cls()

    @classmethod
    def skip(cls, reason):
        return cls(CheckStatus.SKIP, (Diagnostic("check.skipped", reason),))

    @classmethod
    def fail(cls, reason):
        issue = Diagnostic("check.failed", reason, severity=Severity.ERROR)
        return cls(CheckStatus.FAIL, (issue,))
