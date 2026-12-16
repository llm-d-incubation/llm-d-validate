"""Bound a trusted, operator-supplied client process without a shell or inherited secrets."""

from __future__ import annotations

import contextlib
import errno
import os
import select
import selectors
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from ..http.redact import scrub

# How long a leader that refused the group kill may take to finish exiting. Measured on macOS
# under load, an exiting leader became reapable within 0.1 s; this only bounds a real failure.
EXIT_GRACE_SECONDS = 5.0
# Poll without reaping so the group ID remains reserved until cleanup.
EXIT_POLL_SECONDS = 0.05


# Only isolated pytest workers set this. Trusted clients have their own process
# groups for timeouts, so killing the worker group alone cannot stop them.
worker_directory: Path | None = None


@contextlib.contextmanager
def _registration_lock(directory: Path, worker: int):
    """Hold while reaping or signalling a worker's registered clients.

    A worker reaps a registered client only under this lock and retires its marker before
    releasing it, so a marker seen under the lock names a group whose leader the worker has not
    released. flock, unlike lockf, also excludes the worker's own watchdog thread.
    """
    import fcntl

    descriptor = os.open(directory / f"registry-{worker}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _only_exiting_members(group: int) -> bool:
    """After killpg's EPERM: whether the group's leader is ours and merely exiting or unreaped.

    macOS refuses a group signal when no member can take it, as for exited, unreaped members,
    yet still accepts a signal to that unreaped leader. A foreign or vanished leader cannot.
    """
    try:
        os.kill(group, 0)
    except OSError:
        return False
    return True


def stop_worker_clients(directory: Path, worker: int) -> None:
    """Stop every client the worker registered, then report the groups that could not be."""
    (directory / f"stopping-{worker}").touch()
    refused = []
    for marker in directory.glob(f"client-{worker}-*"):
        group = int(marker.name.rsplit("-", 1)[1])
        with _registration_lock(directory, worker):
            if not marker.exists():
                continue  # retired: the worker has reaped it, so the ID may already be reused
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                if not _only_exiting_members(group):
                    refused.append(group)
                    continue
            marker.unlink(missing_ok=True)
    if refused:
        groups = ", ".join(map(str, sorted(refused)))
        raise PermissionError(errno.EPERM, f"could not stop client process groups {groups}")


@dataclass(frozen=True)
class ProcessResult:
    code: int
    stdout: str
    stderr: str
    problem: str | None = None


def run_process(
    argv: list[str], *, cwd: Path, env: dict[str, str], timeout: float, cap: int = 262144
) -> ProcessResult:
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    problem = None
    started = time.monotonic()
    if worker_directory:
        # The client has a separate process group for its own timeout. Register
        # it from inside the new group, before exec, even if this worker dies.
        launcher = Path(__file__).with_name("_worker_exec.py")
        argv = [
            sys.executable,
            "-IS",
            str(launcher),
            str(worker_directory),
            str(os.getpid()),
            *argv,
        ]
    process = subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )  # noqa: S603 -- explicit operator-pinned executable
    marker = worker_directory / f"client-{os.getpid()}-{process.pid}" if worker_directory else None
    try:
        with selectors.DefaultSelector() as selector:
            for name in buffers:
                stream = getattr(process, name)
                selector.register(stream, selectors.EVENT_READ, name)
            while selector.get_map():
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    problem = "client timeout"
                    break
                for key, _ in selector.select(min(remaining, 0.1)):
                    data = os.read(key.fileobj.fileno(), 8192)
                    if not data:
                        selector.unregister(key.fileobj)
                        continue
                    buffer = buffers[key.data]
                    remaining_bytes = cap - len(buffer)
                    buffer.extend(data[:remaining_bytes])
                    if len(data) > remaining_bytes:
                        problem = "client output exceeded evidence cap"
                        break
                if problem:
                    break
            if problem is None and not _wait_for_exit(process.pid, started + timeout):
                problem = "client timeout"
    finally:
        with _registration(marker):
            _stop(process)
            process.wait()
            _retire(marker)
        process.stdout.close()
        process.stderr.close()
    return ProcessResult(
        process.returncode,
        scrub(buffers["stdout"].decode("utf-8", "replace")),
        scrub(buffers["stderr"].decode("utf-8", "replace")),
        problem,
    )


def _registration(marker: Path | None):
    if marker is None:
        return contextlib.nullcontext()
    return _registration_lock(marker.parent, os.getpid())


def _retire(marker: Path | None) -> None:
    if marker is not None:
        marker.unlink(missing_ok=True)


def _wait_for_exit(pid: int, deadline: float) -> bool:
    """Observe exit without releasing the group leader before _stop signals descendants."""
    if hasattr(os, "waitid"):
        flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
        while os.waitid(os.P_PID, pid, flags) is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(EXIT_POLL_SECONDS, remaining))
        return True

    # macOS Python lacks waitid. The child may already be a zombie when its pipes close.
    event = select.kevent(
        pid,
        filter=select.KQ_FILTER_PROC,
        flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
        fflags=select.KQ_NOTE_EXIT,
    )
    with contextlib.closing(select.kqueue()) as queue:
        try:
            events = queue.control([event], 1, max(0, deadline - time.monotonic()))
        except ProcessLookupError:
            return True
    if not events:
        return False
    if events[0].flags & select.KQ_EV_ERROR and events[0].data != errno.ESRCH:
        raise OSError(events[0].data, os.strerror(events[0].data))
    return True


def _stop(process: subprocess.Popen) -> None:
    # Kill descendants too, including ones that inherited pipes after the parent exited.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        # macOS answers EPERM, not ESRCH, when no member of the group can take a signal:
        # all are unreaped zombies or part-way through exiting, because the leader exited
        # before we got here. There is nothing left to kill, and raising would replace the
        # verdict (or the exception in flight) and skip the reap. A leader caught mid-exit
        # is not reapable yet, so allow it a moment; one still running after that means
        # the kill genuinely failed.
        try:
            process.wait(timeout=EXIT_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            still_running = True
        else:
            still_running = False
        if still_running:
            raise
