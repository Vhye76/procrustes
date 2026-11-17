import ipaddress
import logging
import os
import re
import ssl
import subprocess

from . import runner

log = logging.getLogger("tls")

OPENSSL = os.environ.get("OPENSSL", "openssl")
CERT_NAME = "selfsigned.crt"
KEY_NAME = "selfsigned.key"
LIFETIME_DAYS = 397
RENEW_DAYS = 30
OPENSSL_TIMEOUT = 60
HOSTNAME = re.compile(r"^[A-Za-z0-9*]([A-Za-z0-9.-]*[A-Za-z0-9])?$")
SAN_ENTRY = re.compile(r"(DNS|IP Address):([^,\s]+)")

MOUNTED = "mounted"
SELF_SIGNED = "self-signed"


class TLSError(RuntimeError):
    pass


#----- Names
def _address(name):
    try:
        return ipaddress.ip_address(name)
    except ValueError:
        return None


def parse_hostnames(text):
    names = []
    for item in str(text or "").split(","):
        name = item.strip()
        if not name:
            continue
        if _address(name) is None and not HOSTNAME.match(name):
            raise ValueError("%r is neither a host name nor an address" % name)
        if name not in names:
            names.append(name)
    if not names:
        raise ValueError("at least one host name or address is needed")
    return names


#----- openssl prints an IPv6 address in its own form, so both sides go through 'ipaddress'.
def _canonical(names):
    out = set()
    for name in names:
        address = _address(name)
        out.add(str(address) if address is not None else name.lower())
    return out


def _san(names):
    return ",".join(("IP:%s" if _address(n) is not None else "DNS:%s") % n for n in names)


#----- Generation
def generation_args(cert, key, names):
    return [
        OPENSSL, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
        "-noenc", "-keyout", str(key), "-out", str(cert), "-days", str(LIFETIME_DAYS),
        "-subj", "/CN=%s" % names[0],
        "-addext", "subjectAltName=%s" % _san(names),
        "-addext", "extendedKeyUsage=serverAuth",
    ]


def generate(directory, names):
    os.makedirs(directory, exist_ok=True)
    cert = os.path.join(directory, CERT_NAME)
    key = os.path.join(directory, KEY_NAME)
    cert_part = cert + ".part"
    key_part = key + ".part"
    #----- created at 0600 first;  openssl writes into the existing file and the mode stays.
    os.close(os.open(key_part, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600))
    try:
        proc = runner.run(generation_args(cert_part, key_part, names), timeout=OPENSSL_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        _discard(cert_part, key_part)
        raise TLSError("openssl could not be run to generate a certificate: %s" % exc)
    if proc.returncode != 0:
        _discard(cert_part, key_part)
        raise TLSError("openssl could not generate a certificate %s" % runner.failure(proc))
    #----- key first:  a pair cut short between the two renames fails to load, which is a cause to regenerate.
    os.replace(key_part, key)
    os.replace(cert_part, cert)
    return cert, key


def _discard(*paths):
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass


#----- The stored pair
def load(cert, key):
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
    except (OSError, ssl.SSLError) as exc:
        raise TLSError("cannot load %s and %s: %s" % (cert, key, exc))
    return context


def _names(cert):
    proc = runner.run([OPENSSL, "x509", "-in", cert, "-noout", "-ext", "subjectAltName"], timeout=OPENSSL_TIMEOUT)
    return [value for _kind, value in SAN_ENTRY.findall(proc.stdout or "")]


def _stale(cert, key, names):
    if not (os.path.isfile(cert) and os.path.isfile(key)):
        return "none is stored"
    try:
        load(cert, key)
    except TLSError:
        return "the stored pair does not load"
    #----- '-checkend' exits non-zero when the certificate expires inside the window.
    ending = runner.run(
        [OPENSSL, "x509", "-in", cert, "-noout", "-checkend", str(RENEW_DAYS * 86400)],
        timeout=OPENSSL_TIMEOUT,
    )
    if ending.returncode != 0:
        return "the stored certificate expires within %d days" % RENEW_DAYS
    if _canonical(_names(cert)) != _canonical(names):
        return "the stored certificate's names differ from TLS_HOSTNAMES"
    return None


def describe(cert):
    proc = runner.run(
        [OPENSSL, "x509", "-in", cert, "-noout", "-fingerprint", "-sha256", "-enddate"],
        timeout=OPENSSL_TIMEOUT,
    )
    return "; ".join(line.strip() for line in (proc.stdout or "").splitlines() if line.strip())


#----- Resolution
def resolve(cfg, directory):
    have_cert = os.path.isfile(cfg.tls_cert)
    have_key = os.path.isfile(cfg.tls_key)
    if have_cert and have_key:
        return cfg.tls_cert, cfg.tls_key, MOUNTED
    #----- half a supplied pair is an error, never a cause to generate one.
    if have_cert or have_key:
        present, absent = (cfg.tls_cert, cfg.tls_key) if have_cert else (cfg.tls_key, cfg.tls_cert)
        raise TLSError("%s is mounted without %s; a supplied pair needs both" % (present, absent))
    cert = os.path.join(directory, CERT_NAME)
    key = os.path.join(directory, KEY_NAME)
    try:
        why = _stale(cert, key, cfg.tls_hostnames)
        if why:
            log.warning("no certificate is mounted and %s, generating a self-signed pair", why)
            generate(directory, cfg.tls_hostnames)
    except (OSError, subprocess.SubprocessError) as exc:
        raise TLSError("the self-signed certificate could not be prepared: %s" % exc)
    return cert, key, SELF_SIGNED
