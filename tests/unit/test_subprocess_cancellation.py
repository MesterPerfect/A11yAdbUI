"""Tests for SubprocessProcessRunner cancellation integration."""

import errno
import subprocess
import sys
import threading
import time
from unittest.mock import MagicMock, patch

from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.infrastructure.processes.subprocess_runner import SubprocessProcessRunner


def test_subprocess_cancellation_before_execution() -> None:
    """Verify runner exits immediately without spawning process if token is pre-cancelled."""
    runner = SubprocessProcessRunner()
    token = CancellationToken()
    token.cancel()

    result = runner.run(
        sys.executable,
        ["-c", "import time; time.sleep(10)"],
        cancellation_token=token,
    )

    assert result.exit_code == -1
    assert result.success is False
    assert "cancelled before start" in result.stderr.lower()


def test_subprocess_cancellation_during_execution() -> None:
    """Verify cancelling token while process is running terminates the process promptly."""
    runner = SubprocessProcessRunner()
    token = CancellationToken()

    start_time = time.time()

    # Cancel after 0.2 seconds in a background timer
    timer = threading.Timer(0.2, token.cancel)
    timer.start()

    # Run command that would otherwise take 10 seconds
    result = runner.run(
        sys.executable,
        ["-c", "import time; time.sleep(10)"],
        cancellation_token=token,
    )
    elapsed = time.time() - start_time

    assert elapsed < 2.0  # Terminated promptly rather than waiting 10s
    assert result.exit_code == -1
    assert result.success is False
    assert "cancellation" in result.stderr.lower() or "cancelled" in result.stderr.lower()


def test_cancellation_does_not_close_pipes_while_communicate_runs() -> None:
    """Verify _kill_on_cancel leaves pipes open so POSIX selector.select/os.read won't EBADF."""
    runner = SubprocessProcessRunner()
    token = CancellationToken()

    fake_stdout = MagicMock()
    fake_stdout.closed = False
    fake_stderr = MagicMock()
    fake_stderr.closed = False
    fake_proc = MagicMock()
    fake_proc.pid = 42424
    fake_proc.stdout = fake_stdout
    fake_proc.stderr = fake_stderr
    fake_proc.stdin = None
    fake_proc.poll.return_value = None
    fake_proc.returncode = -9

    pipe_closed_during_communicate = False

    def fake_communicate(timeout: float | None = None) -> tuple[str, str]:
        nonlocal pipe_closed_during_communicate
        token.cancel()
        pipe_closed_during_communicate = fake_stdout.close.called or fake_stderr.close.called
        return "", ""

    fake_proc.communicate.side_effect = fake_communicate

    with patch.object(subprocess, "Popen", return_value=fake_proc):
        result = runner.run(sys.executable, ["-c", "pass"], cancellation_token=token)

    assert pipe_closed_during_communicate is False
    assert result.exit_code == -1
    assert "cancellation" in result.stderr.lower()


def test_communicate_ebadf_during_cancellation_returns_cancelled_result() -> None:
    """Verify an OSError(EBADF) during communicate() on a cancelled process is handled cleanly."""
    runner = SubprocessProcessRunner()
    token = CancellationToken()

    fake_proc = MagicMock()
    fake_proc.pid = 52525
    fake_proc.stdout = None
    fake_proc.stderr = None
    fake_proc.stdin = None
    fake_proc.poll.return_value = None

    def raise_ebadf(timeout: float | None = None) -> tuple[str, str]:
        token.cancel()
        raise OSError(errno.EBADF, "Bad file descriptor")

    fake_proc.communicate.side_effect = raise_ebadf

    with patch.object(subprocess, "Popen", return_value=fake_proc):
        result = runner.run(sys.executable, ["-c", "pass"], cancellation_token=token)

    assert result.exit_code == -1
    assert result.success is False
    assert "cancellation" in result.stderr.lower()
