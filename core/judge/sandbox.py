"""Run one command in a throw-away Docker container (DESIGN 9.1).

Files are streamed in as a tar on stdin and unpacked into a tmpfs, so the container needs no bind
mounts: it sees only the files we pass for this one run (never the checker, solution or other tests).
"""
import io
import logging
import os
import subprocess
import tarfile
import tempfile
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

from django.conf import settings

log = logging.getLogger(__name__)

STDOUT_KEEP_BYTES = 4 * 1024 * 1024   # keep only the tail: the last complete solution is what counts
STDERR_KEEP_BYTES = 64 * 1024
RUNNER_UID = 1000


@dataclass
class RunResult:
    stdout_lines: list = field(default_factory=list)
    stdout_truncated: bool = False
    stderr: str = ''
    exit_code: int | None = None
    timed_out: bool = False
    elapsed_ms: int = 0

    @property
    def killed(self):
        return self.exit_code == 137 and not self.timed_out


def make_tar(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tar:
        for name, text in files.items():
            data = text.encode('utf-8')
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            info.uid = info.gid = RUNNER_UID
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def docker_argv(name, argv, memory_mb, cpus):
    mem = f'{int(memory_mb)}m'
    return [
        settings.DOCKER_BIN, 'run', '--rm', '-i', '--name', name,
        '--network', 'none',
        '--user', f'{RUNNER_UID}:{RUNNER_UID}',
        '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges',
        '--read-only',
        '--tmpfs', '/work:rw,nosuid,nodev,size=16m,mode=1777',
        '--tmpfs', '/tmp:rw,nosuid,nodev,size=128m,mode=1777',
        '--memory', mem, '--memory-swap', mem,
        '--cpus', str(cpus),
        '--pids-limit', '128',
        '--ulimit', 'nofile=256:256',
        '--workdir', '/work',
        settings.RUNNER_IMAGE,
        'run-job', *argv,
    ]


def _chunks(stream):
    # bounded reads: a single huge line must not be buffered whole
    return iter(lambda: stream.readline(1 << 20), b'')


def _pump_tail(stream, lines, state):
    size = 0
    for raw in _chunks(stream):
        lines.append(raw)
        size += len(raw)
        while size > STDOUT_KEEP_BYTES and len(lines) > 1:
            size -= len(lines.popleft())
            state['truncated'] = True


def _pump_head(stream, chunks):
    size = 0
    for raw in _chunks(stream):
        if size < STDERR_KEEP_BYTES:
            chunks.append(raw[:STDERR_KEEP_BYTES - size])
        size += len(raw)


def run(argv, files, timeout_sec, memory_mb=None, cpus=1):
    if settings.JUDGE_BACKEND == 'local':
        with tempfile.TemporaryDirectory(prefix='mzn-') as tmp:
            for name, text in files.items():
                with open(os.path.join(tmp, name), 'w', encoding='utf-8') as f:
                    f.write(text)
            return _run(argv, None, timeout_sec, cwd=tmp)
    memory_mb = memory_mb or settings.JUDGE_MEMORY_MB
    name = f'mzn-{uuid.uuid4().hex[:12]}'
    return _run(docker_argv(name, argv, memory_mb, cpus), make_tar(files), timeout_sec, container=name)


def _run(cmd, stdin_data, timeout_sec, cwd=None, container=None):
    res = RunResult()
    out_lines, err_chunks, state = deque(), [], {'truncated': False}
    start = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=True)
    t_out = threading.Thread(target=_pump_tail, args=(proc.stdout, out_lines, state), daemon=True)
    t_err = threading.Thread(target=_pump_head, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()
    try:
        if stdin_data:
            proc.stdin.write(stdin_data)
        proc.stdin.close()
    except BrokenPipeError:
        pass
    try:
        proc.wait(timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        res.timed_out = True
        if container:
            subprocess.run([settings.DOCKER_BIN, 'kill', container], capture_output=True, timeout=30)
        else:
            os.killpg(proc.pid, 9)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    t_out.join(timeout=10)
    t_err.join(timeout=10)
    res.elapsed_ms = int((time.monotonic() - start) * 1000)
    res.exit_code = proc.returncode
    res.stdout_lines = [b.decode('utf-8', 'replace') for b in out_lines]
    res.stdout_truncated = state['truncated']
    res.stderr = b''.join(err_chunks).decode('utf-8', 'replace')
    return res
