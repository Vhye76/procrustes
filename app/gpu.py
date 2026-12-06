import logging
import os
import subprocess

from . import media, runner

log = logging.getLogger("gpu")

VAINFO = os.environ.get("VAINFO", "vainfo")

REQUIRED_PROFILE = "VAProfileAV1Profile0"
HEVC_PROFILE = "VAProfileHEVCMain10"
REQUIRED_ENTRYPOINT = "VAEntrypointEncSlice"
LOW_POWER_ENTRYPOINT = "VAEntrypointEncSliceLP"
DRIVER_MARKER = "Driver version:"

QSV = "qsv"
VAAPI = "vaapi"
QSV_TEST_TIMEOUT = 60


class GpuStatus:
    def __init__(self, available, reason, render_node=None, profiles=None, hevc_available=False,
                 backend=None, driver=None):
        self.available = available
        self.reason = reason
        self.render_node = render_node
        self.profiles = profiles or []
        self.hevc_available = hevc_available
        self.backend = backend
        self.driver = driver

    @property
    def low_power(self):
        return {
            "av1": _low_power_only(self.profiles, REQUIRED_PROFILE),
            "hevc": _low_power_only(self.profiles, HEVC_PROFILE),
        }

    @property
    def degraded(self):
        return not self.available

    def as_dict(self):
        return {
            "available": self.available,
            "hevc_available": self.hevc_available,
            "backend": self.backend,
            "driver": self.driver,
            "degraded": self.degraded,
            "reason": self.reason,
            "render_node": self.render_node,
            "av1_encode_profiles": [p for p in self.profiles if REQUIRED_PROFILE in p],
            "hevc_encode_profiles": [p for p in self.profiles if HEVC_PROFILE in p],
        }

    def __repr__(self):
        return "<GpuStatus available=%s hevc_available=%s backend=%s reason=%r>" % (
            self.available, self.hevc_available, self.backend, self.reason,
        )


def _low_power_only(profiles, profile):
    lines = [p for p in profiles if profile in p]
    return bool(lines) and all(LOW_POWER_ENTRYPOINT in p for p in lines)


#----- vainfo
def _vainfo(render_node, timeout=30):
    log.debug("running %s --display drm --device %s", VAINFO, render_node)
    return subprocess.run(
        [VAINFO, "--display", "drm", "--device", render_node],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def parse_driver(text):
    for line in (text or "").splitlines():
        if DRIVER_MARKER in line:
            return line.split(DRIVER_MARKER, 1)[1].strip() or None
    return None


def _qsv_test(node, codec):
    encoder = "hevc_qsv" if codec == "hevc" else "av1_qsv"
    cmd = [
        media.FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error",
        "-init_hw_device", "qsv=hw:%s" % node, "-filter_hw_device", "hw",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:r=25:d=0.2",
        "-vf", "format=p010le,hwupload=extra_hw_frames=16",
        "-c:v", encoder,
    ]
    if codec == "hevc":
        cmd += ["-profile:v", "main10"]
    cmd += ["-frames:v", "2", "-f", "null", "-"]
    try:
        proc = runner.run(cmd, timeout=QSV_TEST_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, "%s test could not run: %s" % (encoder, exc)
    if proc.returncode != 0:
        return False, "%s test failed %s" % (encoder, runner.failure(proc, limit=200))
    return True, "%s test passed" % encoder


def _backend(node, driver, hevc):
    if not driver or "iHD" not in driver:
        return VAAPI, "driver is not Intel iHD"
    ok, why = _qsv_test(node, "hevc" if hevc else "av1")
    log.debug("render node %s: %s", node, why)
    return (QSV if ok else VAAPI), why


def parse_vainfo(text):
    profiles = []
    for line in (text or "").splitlines():
        line = line.strip()
        #----- AV1 decides 'available';  the HEVC Main 10 line is recorded beside it for gates 6 and 7.
        if REQUIRED_ENTRYPOINT in line and (REQUIRED_PROFILE in line or HEVC_PROFILE in line):
            profiles.append(" ".join(line.split()))
    return profiles


#----- The probe
def probe(cfg):
    status = _probe(cfg)
    if status.available:
        log.info("gpu available on %s: %s", status.render_node, status.reason)
    else:
        log.warning("gpu degraded on %s: %s", status.render_node, status.reason)
    return status


def _probe(cfg):
    node = cfg.render_node
    log.debug("probing render node %s", node)

    if not cfg.gpu_enabled:
        return GpuStatus(False, "RENDER_GID is unset, GPU support is not configured", node)

    if not os.path.exists(node):
        return GpuStatus(False, "render node %s does not exist" % node, node)

    if not os.access(node, os.R_OK | os.W_OK):
        return GpuStatus(
            False,
            "render node %s is not readable and writable by this process, check RENDER_GID" % node,
            node,
        )

    try:
        proc = _vainfo(node)
    except FileNotFoundError:
        return GpuStatus(False, "vainfo is not installed in this image", node)
    except subprocess.TimeoutExpired:
        return GpuStatus(False, "vainfo timed out against %s" % node, node)

    combined = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        return GpuStatus(
            False,
            "vainfo exited %d: %s" % (proc.returncode, combined.strip()[-300:]),
            node,
        )

    profiles = parse_vainfo(combined)
    driver = parse_driver(combined)
    log.debug("vainfo returned %d line(s), %d matching profile(s), driver %s",
              len(combined.splitlines()), len(profiles), driver)
    for line in profiles:
        log.debug("profile %s", line)
    av1 = any(REQUIRED_PROFILE in p for p in profiles)
    hevc = any(HEVC_PROFILE in p for p in profiles)
    backend = None
    via = ""
    if av1 or hevc:
        backend, why = _backend(node, driver, hevc)
        via = ", %s (%s)" % (backend, why)
    if not av1:
        return GpuStatus(
            False,
            "%s with %s not reported by the driver, AV1 hardware encode is unavailable%s%s"
            % (REQUIRED_PROFILE, REQUIRED_ENTRYPOINT,
               "; HEVC hardware encode available" if hevc else "", via),
            node, profiles, hevc_available=hevc, backend=backend, driver=driver,
        )

    return GpuStatus(
        True,
        "AV1 hardware encode available%s%s" % (", HEVC hardware encode available" if hevc else "", via),
        node, profiles, hevc_available=hevc, backend=backend, driver=driver,
    )
