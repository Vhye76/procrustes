import logging
import subprocess
import threading

log = logging.getLogger("runner")

#----- a probe and a header edit are bounded;  a full-file rewrite runs without a timeout.
PROBE_TIMEOUT = 600
EDIT_TIMEOUT = 3600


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
