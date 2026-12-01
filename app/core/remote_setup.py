"""Setting up remote access: your own certificate authority, a TLS certificate for the studio's private address, and the
WireGuard keys and configuration files for this computer and one device. Used by scripts/remote_setup.py.

Everything is made here with the `cryptography` package (already installed): no `wg` or `openssl` program is needed to
generate keys. Files are written with mode 600 under workspace/remote/ and nothing is sent anywhere.
"""
import base64
import datetime as dt
import ipaddress
import os
from pathlib import Path
from typing import List, Optional

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, x25519
from cryptography.x509.oid import NameOID

from app.core import remote

TUNNEL = "10.77.0"                    # the private network inside the tunnel: this computer .1, devices .2 .3 ...
CERT_DAYS = 825


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, 0o600)


def _pem_key(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def make_certificates(addresses: List[str], names: Optional[List[str]] = None, out: Optional[Path] = None) -> dict:
    """A private CA (install ca.pem on your devices once) and a server certificate for these addresses and names."""
    out = out or remote.DIR / "tls"
    now = dt.datetime.now(dt.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Hindi Video Studio private CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
          .not_valid_after(now + dt.timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                       key_encipherment=False, data_encipherment=False, key_agreement=False,
                                       encipher_only=False, decipher_only=False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    san = [x509.IPAddress(ipaddress.ip_address(a)) for a in addresses] + [x509.DNSName(n) for n in names or []]
    leaf = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, addresses[0])]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=CERT_DAYS))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    _write_private(out / "ca.key", _pem_key(ca_key))                 # keep this away from the studio's computer if you can
    (out / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    _write_private(out / "server.key", _pem_key(key))
    (out / "server.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    return {"ca": str(out / "ca.pem"), "cert": str(out / "server.pem"), "key": str(out / "server.key")}


def wg_keypair() -> dict:
    """A WireGuard key pair in WireGuard's own text form (base64 of 32 bytes)."""
    k = x25519.X25519PrivateKey.generate()
    raw = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {"private": raw(k.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())),
            "public": raw(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))}


def wireguard_configs(endpoint: str, port: int = 51820, devices: int = 1, out: Optional[Path] = None) -> dict:
    """The configuration for this computer (10.77.0.1) and for each device (10.77.0.2, .3 ...).
    A device routes ONLY the studio's address through the tunnel, so the rest of its traffic is untouched."""
    out = out or remote.DIR / "wg"
    server = wg_keypair()
    peers = [wg_keypair() for _ in range(devices)]
    host = f"[{endpoint}]" if ":" in endpoint else endpoint
    srv = ["[Interface]", f"PrivateKey = {server['private']}", f"Address = {TUNNEL}.1/24", f"ListenPort = {port}", ""]
    for i, p in enumerate(peers, start=2):
        srv += ["[Peer]", f"PublicKey = {p['public']}", f"AllowedIPs = {TUNNEL}.{i}/32", ""]
    _write_private(out / "studio.conf", "\n".join(srv).encode())
    files = {"studio": str(out / "studio.conf")}
    for i, p in enumerate(peers, start=2):
        cfg = ["[Interface]", f"PrivateKey = {p['private']}", f"Address = {TUNNEL}.{i}/32", "",
               "[Peer]", f"PublicKey = {server['public']}", f"Endpoint = {host}:{port}", f"AllowedIPs = {TUNNEL}.1/32",
               "PersistentKeepalive = 25", ""]
        _write_private(out / f"device{i - 1}.conf", "\n".join(cfg).encode())
        files[f"device{i - 1}"] = str(out / f"device{i - 1}.conf")
    return files


def launchd_plist(project_dir: Path) -> str:
    """A launchd job that starts the studio when you log in and restarts it if it stops (install it yourself, see the docs)."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.hindi-video-studio</string>
  <key>WorkingDirectory</key><string>{project_dir}</string>
  <key>ProgramArguments</key><array><string>/usr/bin/caffeinate</string><string>-is</string><string>{project_dir}/run.sh</string></array>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>{project_dir}/logs/launchd.out</string>
  <key>StandardErrorPath</key><string>{project_dir}/logs/launchd.err</string>
</dict></plist>
"""
