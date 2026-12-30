import collections
import logging
import subprocess
import threading

log = logging.getLogger("runner")

#----- a probe, a header edit and a packet listing are bounded, the listing at the edit's limit;  a full-file rewrite runs without a timeout.
PROBE_TIMEOUT = 600
EDIT_TIMEOUT = 3600
STDERR_LINES = 50


#----- Process execution
def run(cmd, timeout=None):
    log.debug("running %s", " ".join(str(c) for c in cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    log.debug("exit %d from %s", proc.returncode, cmd[0])
    return proc


#----- both streams, since mkvpropedit reports its errors on stdout.
def failure(proc, limit=400):
    return "rc=%d: %s" % (proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()[-limit:])


class Result:
    def __init__(self, returncode, stdout, stderr):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


#----- stdout goes to the callback a line at a time, since a lossless audio track lists millions of packets.
def run_lines(cmd, on_line, timeout):
    log.debug("running %s", " ".join(str(c) for c in cmd))
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
    )
    errors = collections.deque(maxlen=STDERR_LINES)
    drainer = threading.Thread(target=errors.extend, args=(proc.stderr,), name="stderr-drain", daemon=True)
    drainer.start()
    expired = threading.Event()

    def expire():
        expired.set()
        proc.kill()

    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    try:
        for line in proc.stdout:
            on_line(line)
        proc.wait()
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        drainer.join(timeout=10)
        proc.stdout.close()
    if expired.is_set():
        errors.append("stopped after %d s" % timeout)
    log.debug("exit %d from %s", proc.returncode, cmd[0])
    return Result(proc.returncode, "", "".join(errors))


#----- The tracked encode;  stdout is ffmpeg's '-progress' stream, one key=value per line.
def run_cancellable(cmd, register=None, unregister=None, on_progress=None):
    log.debug("running %s", " ".join(str(c) for c in cmd))
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    if register:
        register(proc)

    errors = []

    def drain_stderr():
        for line in proc.stderr:
            errors.append(line)

    #----- stderr must be drained or the child blocks once its pipe fills.
    drainer = threading.Thread(target=drain_stderr, name="stderr-drain", daemon=True)
    drainer.start()

    fields = {}
    try:
        for line in proc.stdout:
            key, sep, value = line.strip().partition("=")
            if not sep:
                continue
            fields[key] = value
            if key == "progress":
                if on_progress:
                    try:
                        on_progress(dict(fields))
                    except Exception:
                        log.exception("progress callback failed")
                fields.clear()
        proc.wait()
    finally:
        drainer.join(timeout=10)
        if unregister:
            unregister(proc)
    return Result(proc.returncode, "", "".join(errors))
