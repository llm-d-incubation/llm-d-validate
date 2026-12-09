"""`llmdv preflight` -- run verify's preflight alone, and no case.

The checks are the ones `llmdv verify` runs before its first case, through the same function and
with the same report: each selected ingress's URL and key, the proxy, reachability and model
access, the declared APIs, cluster and pod-log access, and, with `--remote-output` or
`--artifact-sink`, a write check on the destination. So there is one definition of "ready".

It answers "can a verification run from here?" in seconds: a profile pointed at a new gateway
or a key taken from a CI form is checked without starting a run, and a wrapper that runs
`verify` and then `llmdv publish` can check its bucket before the suite rather than after it.
No case runs and no run directory is created.

Exit 0 when preflight is satisfied, 3 when it is not (the environment), and 2 for bad usage
or an invalid profile.
"""

from __future__ import annotations

import argparse

from .. import preflight
from ..kube import KubeContext
from ..log.setup import emit, get_logger
from ..profile import loader
from .exit_codes import OK, PREFLIGHT, USAGE
from .verify_cmd import select_ingresses, show_preflight, unknown_ingress_messages

log = get_logger("cli.preflight")


def add_parser(subparsers, parents) -> None:
    parser = subparsers.add_parser(
        "preflight",
        parents=parents,
        help="run verify's preflight alone: is the environment ready? runs no case",
        description="Run the preflight `llmdv verify` runs before its first case, and stop. "
        "Exit 0 when it is satisfied, 3 when it is not, 2 for bad usage or an invalid profile.",
    )
    # No short form: -p is pytest's plugin flag on verify, and the flags here mirror verify's.
    parser.add_argument("--profile", required=True, help="path to an infra-profile YAML")
    parser.add_argument(
        "--ingress",
        action="append",
        default=[],
        help="restrict to these ingress ids, comma-separated or repeated (a union)",
    )
    parser.add_argument(
        "--remote-output",
        default=None,
        help="check that s3://bucket/prefix or file:///path is writable, as verify does "
        "before a run it will publish",
    )
    parser.add_argument(
        "--artifact-sink",
        default=None,
        help="check that this file:// or s3:// artifact sink is writable",
    )
    parser.add_argument(
        "--pod-logs",
        default="failures",
        choices=["off", "failures", "all"],
        help="the --pod-logs the run will use: with `all`, unavailable pod logs fail "
        "preflight rather than warn (default: failures)",
    )
    parser.set_defaults(func=cmd_preflight)


def cmd_preflight(args: argparse.Namespace) -> int:
    try:
        profile = loader.load(args.profile)
    except loader.ProfileError as exc:
        log.error("%s", exc)
        return USAGE
    errors = [item for item in loader.validate(profile) if item.level == "error"]
    for item in errors:
        log.error("profile: %s", item)
    if errors:
        log.error("refusing to check an invalid profile (%d error(s))", len(errors))
        return USAGE

    selected, unknown = select_ingresses(profile, args.ingress or [])
    bad = unknown_ingress_messages(profile, unknown)
    for message in bad:
        log.error("%s", message)
    if bad:
        return USAGE
    selected = selected or list(profile.ingress_ids)

    kube = KubeContext(
        kubeconfig=args.kubeconfig or profile.environment.kubeconfig,
        context=args.context or profile.environment.context,
        namespace=profile.environment.namespace,
        cli=getattr(args, "kube_cli", None),
    )
    report = preflight.run(
        profile,
        selected,
        kube=kube,
        remote_output=args.remote_output,
        artifact_sink=args.artifact_sink,
        require_logs=args.pod_logs == "all",
    )
    show_preflight(profile, selected, report, "preflight failed")
    if not report.ok:
        emit("preflight failed: an environment problem, not a fleet result. Nothing was tested.")
        return PREFLIGHT
    emit(f"preflight passed for {', '.join(selected)}. Nothing was tested.")
    return OK
