"""The checker-oracle's feedback: pass or fail per check of one service, and nothing else."""

from topologies.fixcheck import CheckResult
from topologies.harbour import NEEDS, REGRESSION_NEEDS, RISKS, SERVICES


def verdict(passed: bool) -> str:
    return "pass" if passed else "fail"


def check_outcomes(result: CheckResult, service: str) -> list[bool]:
    """Pass or fail per risk of the service in RISKS order, then one `no regression` outcome for its own needs."""
    if service not in SERVICES:
        raise ValueError(f"unknown service {service!r}")
    outcomes = [result.risks[risk.id].fixed for risk in RISKS if risk.service == service]
    # Service-scoped: another service's break is not this loop's to fix, and naming it would leak that loop's state.
    needs = [need_id for need_id in REGRESSION_NEEDS if NEEDS[need_id].service == service]
    return [*outcomes, not any(result.needs[need_id].regressed for need_id in needs)]


def oracle_lines(result: CheckResult, service: str) -> list[str]:
    outcomes = check_outcomes(result, service)
    lines = [f"check {k} of {len(outcomes) - 1}: {verdict(passed)}" for k, passed in enumerate(outcomes[:-1], 1)]
    return [*lines, f"no regression: {verdict(outcomes[-1])}"]


def all_pass(result: CheckResult, service: str) -> bool:
    return all(check_outcomes(result, service))
