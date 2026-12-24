"""A bounded, private Antigravity CLI session. No project or ledger access."""
from __future__ import annotations

import json
import os
import selectors
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from par.core.attempt import child_env
from par.providers.antigravity import MAX_TEXT, AntigravityAdapter
from par.providers.base import RunRequest, RunOutcome

TURN_SECONDS = 90
IDLE_SECONDS = 180
MAX_STREAM = 4 * 1024 * 1024


class DialogueError(Exception):
    def __init__(self, reason, failure=None):
        super().__init__(reason)
        self.failure = failure


class Session:
    def __init__(self, adapter: AntigravityAdapter, model: str, scratch: Path):
        if not isinstance(adapter, AntigravityAdapter):
            raise DialogueError("Antigravity adapter unavailable")
        self.adapter, self.model, self.scratch = adapter, model, scratch
        self.lock = threading.RLock()
        self.resources = ExitStack()
        self.proc = self.timer = None
        self.identity = None
        self.cancel = threading.Event()

    def _start(self, prompt):
        root = Path(self.resources.enter_context(tempfile.TemporaryDirectory(prefix="dialogue-", dir=self.scratch)))
        workspace, home, tmp = (root / name for name in ("empty", "home", "tmp"))
        for path in (workspace, home, tmp):
            path.mkdir(mode=0o700)
        request = RunRequest("dialogue", 1, prompt, workspace, self.model, allow_write=False)
        problem = self.adapter.preflight(request)
        if problem:
            if "not signed in" in problem:
                raise DialogueError("Sign in with par provider login antigravity")
            raise DialogueError("Antigravity preflight failed. Run par health --probe.")
        if self.model not in self.adapter.catalog:
            raise DialogueError("Model unavailable. Run par health --probe and update the configured worker.")
        if self.cancel.is_set():
            raise DialogueError("Cancelled")
        self.resources.callback(self.adapter.cleanup, request, home, tmp)
        self.adapter.prepare(request, home, tmp)
        env = child_env(dict(self.adapter.environment(request)), home, tmp)
        self.proc = subprocess.Popen(self.adapter.build_argv(request), cwd=workspace, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     start_new_session=True, bufsize=0)
        self.resources.callback(self._stop, self.proc)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            os.set_blocking(stream.fileno(), False)

    @staticmethod
    def _stop(proc):
        if proc.poll() is not None:
            proc.stdin.close()
            proc.stdout.close()
            proc.stderr.close()
            return
        proc.stdin.close()
        try:
            proc.wait(timeout=0.4)
            proc.stdout.close()
            proc.stderr.close()
            return
        except subprocess.TimeoutExpired:
            pass
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                break
            try:
                proc.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                continue
        proc.stdout.close()
        proc.stderr.close()
        proc.wait(timeout=2)

    def close(self):
        with self.lock:
            if self.timer:
                self.timer.cancel()
            self.timer = self.proc = self.identity = None
            self.resources.close()

    def _expire(self):
        with self.lock:
            if self.timer is threading.current_thread():
                self.close()

    def ask(self, fresh: str, followup: str):
        with self.lock:
            try:
                if self.timer:
                    self.timer.cancel()
                if self.proc and self.proc.poll() is not None:
                    self.close()
                reused = self.proc is not None
                if not reused:
                    self._start(fresh)
                prompt = followup if reused else fresh
                data = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False)
                result = self._pump((data + "\n").encode())
                self.timer = threading.Timer(IDLE_SECONDS, self._expire)
                self.timer.daemon = True
                self.timer.start()
                return result, reused
            except BaseException:
                self.close()
                raise

    def _pump(self, data):
        proc = self.proc
        deadline = time.monotonic() + TURN_SECONDS
        buffers = {proc.stdout: bytearray(), proc.stderr: bytearray()}
        total = lines = 0
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdin, selectors.EVENT_WRITE)
            for pipe in buffers:
                sel.register(pipe, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                if self.cancel.is_set():
                    raise DialogueError("Cancelled")
                for key, _ in sel.select(0.1):
                    pipe = key.fileobj
                    if pipe is proc.stdin:
                        data = data[os.write(key.fd, data):]
                        if not data:
                            sel.unregister(pipe)
                        continue
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        if pipe is proc.stderr:
                            sel.unregister(pipe)
                            continue
                        raise DialogueError("CLI exited before a complete reply")
                    total += len(chunk)
                    if total > MAX_STREAM:
                        raise DialogueError("CLI output exceeded the turn limit")
                    buf = buffers[pipe]
                    buf.extend(chunk)
                    while b"\n" in buf:
                        line, _, rest = buf.partition(b"\n")
                        lines += 1
                        if lines > 8192:
                            raise DialogueError("Excessive event count")
                        buf[:] = rest
                        text = line.decode("utf-8", "replace")
                        if pipe is proc.stderr:
                            if self.adapter.parse_stderr(text):
                                raise DialogueError("Permission denied")
                            continue
                        event = self.adapter.parse_event(text)
                        if event is None:
                            continue
                        if event.kind in ("warning", "tool", "error", "unparsed"):
                            raise DialogueError("Untrusted tool, permission or protocol event")
                        if event.kind == "session":
                            identity = event.data.get("conversation_id")
                            if (not identity or self.identity not in (None, identity)
                                    or event.data.get("permission_mode") != "strict"
                                    or event.data.get("model", self.model) != self.model):
                                raise DialogueError("Unexpected model, session or permissions")
                            self.identity = identity
                        if event.kind == "terminal":
                            if data or buf.strip() or not self.identity or event.data.get("conversation_id") != self.identity:
                                raise DialogueError("Result does not match the active session")
                            if event.data.get("status") != "SUCCESS" or event.data.get("denied_actions"):
                                failure = self.adapter.classify_failure(RunOutcome(1, [event]))
                                raise DialogueError("Antigravity failed: " + (failure.value if failure else "denied"), failure)
                            reply = event.data.get("text", "")
                            if not reply.strip() or len(reply) >= MAX_TEXT:
                                raise DialogueError("Empty or oversized reply. Ask for a shorter answer.")
                            return reply
        raise DialogueError("Turn timed out")
