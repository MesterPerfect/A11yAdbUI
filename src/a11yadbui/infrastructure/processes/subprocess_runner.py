import logging
import os
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from a11yadbui.core.interfaces.adb import ProcessResult, ProcessRunner
from a11yadbui.core.operations.cancellation import CancellationToken
from a11yadbui.infrastructure.logging.logger_config import sanitize_adb_args, truncate_for_log

logger = logging.getLogger(__name__)

# Number of trailing stderr lines kept from streaming processes for diagnostics.
_STREAM_STDERR_TAIL_LINES = 20

# Suppresses the console window of child processes on Windows. The flag only exists
# on Windows; elsewhere it is 0 (getattr keeps type checking working on every OS).
_NO_WINDOW_FLAGS: int = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _taskkill_path() -> str:
    """Return the absolute path of taskkill.exe so it cannot be hijacked via CWD/PATH."""
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    return os.path.join(system_root, "System32", "taskkill.exe")


class SubprocessProcessRunner(ProcessRunner):
    """Executes external processes using Python's subprocess module.

    Ensures no shell=True is used, suppresses console popups on Windows,
    tracks running child processes for deterministic cleanup, supports timeouts,
    cooperative cancellation with process termination, and scoped process-tree
    cleanup on Windows.
    """

    def __init__(self) -> None:
        self._active_processes: set[subprocess.Popen[Any]] = set()
        self._lock = threading.Lock()

    @property
    def active_process_count(self) -> int:
        """Return the count of actively running child processes."""
        with self._lock:
            return len(self._active_processes)

    def get_active_pids(self) -> list[int]:
        """Return a snapshot of PIDs for currently active tracked processes."""
        with self._lock:
            return [proc.pid for proc in self._active_processes if proc.poll() is None]

    def is_tracked(self, pid: int) -> bool:
        """Check whether a process with the given PID is tracked by this runner."""
        with self._lock:
            return any(proc.pid == pid for proc in self._active_processes)

    @staticmethod
    def _terminate_process(
        process: subprocess.Popen[Any],
        timeout: float = 1.0,
        *,
        close_pipes: bool = True,
    ) -> None:
        """Terminate a process safely, using process-tree termination on Windows if needed."""
        pid = getattr(process, "pid", "unknown")
        logger.debug("Terminating process [PID %s]", pid)
        try:
            if process.poll() is None:
                if sys.platform == "win32":
                    # On Windows, taskkill with /T terminates the target process and its
                    # complete child process tree. Must run while root PID is alive so
                    # child processes are not orphaned.
                    try:
                        subprocess.run(
                            [_taskkill_path(), "/F", "/T", "/PID", str(process.pid)],
                            capture_output=True,
                            creationflags=_NO_WINDOW_FLAGS,
                            timeout=timeout,
                        )
                    except Exception:
                        pass

                    # Fallback direct kill if process or children remain
                    if process.poll() is None:
                        try:
                            process.kill()
                        except Exception:
                            pass
                else:
                    try:
                        process.kill()
                    except Exception:
                        pass

                try:
                    process.wait(timeout=timeout)
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            if close_pipes:
                # Close standard pipes to release handles and unblock reader threads
                for pipe in (process.stdout, process.stderr, process.stdin):
                    if pipe is not None and not getattr(pipe, "closed", True):
                        try:
                            pipe.close()
                        except Exception:
                            pass

    def terminate_process_by_pid(self, pid: int, timeout: float = 1.0) -> bool:
        """Terminate a tracked process by PID."""
        target: subprocess.Popen[Any] | None = None
        with self._lock:
            for proc in self._active_processes:
                if proc.pid == pid:
                    target = proc
                    break
        if target is not None:
            self._terminate_process(target, timeout=timeout)
            with self._lock:
                self._active_processes.discard(target)
            return True
        return False

    def terminate_all(self, timeout: float = 1.0) -> None:
        """Terminate all currently active processes spawned by this runner."""
        with self._lock:
            active = list(self._active_processes)
        for proc in active:
            self._terminate_process(proc, timeout=timeout)
        with self._lock:
            self._active_processes.clear()

    def close(self) -> None:
        """Terminate all active processes and release runner resources."""
        self.terminate_all()

    def run(
        self,
        executable: str | Path,
        args: list[str],
        cwd: Path | None = None,
        timeout: float | None = None,
        cancellation_token: CancellationToken | None = None,
        binary: bool = False,
    ) -> ProcessResult:
        """Run an external process with argument list safely."""
        start_time = time.perf_counter()
        sanitized_args = sanitize_adb_args(args)
        if cancellation_token and cancellation_token.is_cancelled:
            logger.info(
                "Process execution cancelled before start: %s %s",
                executable,
                sanitized_args,
            )
            return ProcessResult(
                exit_code=-1,
                stdout="",
                stderr="Process execution cancelled before start.",
                stdout_bytes=b"",
            )

        cmd = [str(executable), *args]
        creationflags = _NO_WINDOW_FLAGS

        logger.debug(
            "Starting process: %s args=%s (timeout=%s, binary=%s, cwd=%s)",
            executable,
            sanitized_args,
            timeout,
            binary,
            cwd,
        )

        process: subprocess.Popen[Any]
        try:
            if binary:
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=False,
                    cwd=str(cwd) if cwd is not None else None,
                    creationflags=creationflags,
                )
            else:
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=str(cwd) if cwd is not None else None,
                    creationflags=creationflags,
                )
        except OSError as e:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.error(
                "Failed to start process '%s': %s (duration_ms=%.1f)",
                cmd[0],
                e,
                duration_ms,
                exc_info=True,
            )
            return ProcessResult(
                exit_code=-1,
                stdout="",
                stderr=f"Failed to start process '{cmd[0]}': {e}",
                stdout_bytes=b"",
            )

        pid = process.pid
        logger.debug("Process started [PID %s]: %s", pid, cmd[0])

        with self._lock:
            self._active_processes.add(process)

        kill_callback: Callable[[], None] | None = None
        if cancellation_token:

            def _kill_on_cancel() -> None:
                logger.info("Cancellation requested for process [PID %s]", pid)
                # Leave pipes open while process.communicate() is active; on POSIX,
                # closing them from another thread races with selector/os.read (EBADF).
                self._terminate_process(process, close_pipes=False)

            kill_callback = _kill_on_cancel
            cancellation_token.add_callback(kill_callback)

        try:
            try:
                raw_stdout, raw_stderr = process.communicate(timeout=timeout)
            except (OSError, ValueError):
                # If another thread (e.g. terminate_all/close) closed the pipes while
                # communicate() was reading on POSIX, treat cancellation/shutdown cleanly.
                if cancellation_token and cancellation_token.is_cancelled:
                    raw_stdout, raw_stderr = (b"", b"") if binary else ("", "")
                elif not self.is_tracked(pid) or process.poll() is not None:
                    return ProcessResult(
                        exit_code=-1,
                        stdout="",
                        stderr="Process terminated before completion.",
                        stdout_bytes=b"",
                    )
                else:
                    raise
            duration_ms = (time.perf_counter() - start_time) * 1000

            if cancellation_token and cancellation_token.is_cancelled:
                logger.info(
                    "Process terminated due to cancellation [PID %s] (duration_ms=%.1f)",
                    pid,
                    duration_ms,
                )
                if binary:
                    return ProcessResult(
                        exit_code=-1,
                        stdout="",
                        stderr="Process terminated due to cancellation.",
                        stdout_bytes=raw_stdout if isinstance(raw_stdout, bytes) else b"",
                    )
                cancel_err = (
                    raw_stderr.decode("utf-8", errors="replace")
                    if isinstance(raw_stderr, bytes)
                    else str(raw_stderr or "")
                )
                return ProcessResult(
                    exit_code=-1,
                    stdout=str(raw_stdout or ""),
                    stderr=f"Process terminated due to cancellation. {cancel_err}".strip(),
                )

            if binary:
                stdout_b = raw_stdout if isinstance(raw_stdout, bytes) else b""
                stderr_str = (
                    raw_stderr.decode("utf-8", errors="replace")
                    if isinstance(raw_stderr, bytes)
                    else str(raw_stderr or "")
                )
                logger.debug(
                    "Process completed [PID %s] exit_code=%s duration_ms=%.1f bytes=%d stderr=%s",
                    pid,
                    process.returncode,
                    duration_ms,
                    len(stdout_b),
                    truncate_for_log(stderr_str, 200),
                )
                return ProcessResult(
                    exit_code=process.returncode,
                    stdout="",
                    stderr=stderr_str,
                    stdout_bytes=stdout_b,
                )

            out_str = str(raw_stdout or "")
            err_str = str(raw_stderr or "")
            logger.debug(
                "Process completed [PID %s] exit_code=%s duration_ms=%.1f "
                "| stdout: %s | stderr: %s",
                pid,
                process.returncode,
                duration_ms,
                truncate_for_log(out_str, 300),
                truncate_for_log(err_str, 300),
            )
            return ProcessResult(
                exit_code=process.returncode,
                stdout=out_str,
                stderr=err_str,
            )
        except subprocess.TimeoutExpired:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning(
                "Process timed out [PID %s] after %.1fs (duration_ms=%.1f)",
                pid,
                timeout or 0,
                duration_ms,
            )
            self._terminate_process(process, close_pipes=False)
            t_stdout, t_stderr = process.communicate()
            t_stderr_str = (
                t_stderr.decode("utf-8", errors="replace")
                if isinstance(t_stderr, bytes)
                else str(t_stderr or "")
            )
            if binary:
                return ProcessResult(
                    exit_code=-1,
                    stdout="",
                    stderr=f"Process timed out after {timeout} seconds. {t_stderr_str}".strip(),
                    stdout_bytes=t_stdout if isinstance(t_stdout, bytes) else b"",
                )
            return ProcessResult(
                exit_code=-1,
                stdout=str(t_stdout or ""),
                stderr=f"Process timed out after {timeout} seconds. {t_stderr_str}".strip(),
            )
        finally:
            for pipe in (process.stdout, process.stderr, process.stdin):
                if pipe is not None and not getattr(pipe, "closed", True):
                    try:
                        pipe.close()
                    except Exception:
                        pass
            with self._lock:
                self._active_processes.discard(process)
            if cancellation_token and kill_callback is not None:
                cancellation_token.remove_callback(kill_callback)

    def stream(
        self,
        executable: str | Path,
        args: list[str],
        cwd: Path | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        """Run process and yield stdout lines incrementally."""
        sanitized_args = sanitize_adb_args(args)
        if cancellation_token and cancellation_token.is_cancelled:
            logger.info(
                "Streaming process execution cancelled before start: %s %s",
                executable,
                sanitized_args,
            )
            return

        cmd = [str(executable), *args]
        creationflags = _NO_WINDOW_FLAGS

        logger.debug(
            "Starting streaming process: %s args=%s (cwd=%s)",
            executable,
            sanitized_args,
            cwd,
        )

        process: subprocess.Popen[Any]
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                cwd=str(cwd) if cwd is not None else None,
                creationflags=creationflags,
            )
        except OSError as e:
            logger.error("Failed to start streaming process '%s': %s", cmd[0], e, exc_info=True)
            return

        pid = process.pid
        logger.debug("Streaming process started [PID %s]: %s", pid, cmd[0])

        with self._lock:
            self._active_processes.add(process)

        stream_kill_callback: Callable[[], None] | None = None
        if cancellation_token:

            def _kill_on_cancel() -> None:
                logger.info("Cancellation requested for streaming process [PID %s]", pid)
                self._terminate_process(process)

            stream_kill_callback = _kill_on_cancel
            cancellation_token.add_callback(stream_kill_callback)

        # stderr must be drained concurrently: if its pipe buffer filled up while we
        # only read stdout, the child would block and the stream would stall.
        stderr_tail: deque[str] = deque(maxlen=_STREAM_STDERR_TAIL_LINES)

        def _drain_stderr() -> None:
            stderr_pipe = process.stderr
            if stderr_pipe is None:
                return
            try:
                for err_line in iter(stderr_pipe.readline, ""):
                    stderr_tail.append(err_line.rstrip())
            except (OSError, ValueError):
                pass

        stderr_thread = threading.Thread(
            target=_drain_stderr, daemon=True, name=f"StreamStderr-{pid}"
        )
        stderr_thread.start()

        try:
            if process.stdout:
                for line in iter(process.stdout.readline, ""):
                    if cancellation_token and cancellation_token.is_cancelled:
                        break
                    yield line
        finally:
            try:
                self._terminate_process(process, timeout=1.0)
            finally:
                with self._lock:
                    self._active_processes.discard(process)
                if cancellation_token and stream_kill_callback is not None:
                    cancellation_token.remove_callback(stream_kill_callback)
                stderr_thread.join(timeout=1.0)
                if stderr_tail:
                    logger.debug(
                        "Streaming process [PID %s] stderr (last lines): %s",
                        pid,
                        truncate_for_log(" | ".join(stderr_tail), 500),
                    )
