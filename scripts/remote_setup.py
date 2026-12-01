#!/usr/bin/env python3
"""Set up remote access (run from the project folder with the studio's Python: .venv/bin/python scripts/remote_setup.py ...).

  certs      make your private certificate authority and the studio's certificate for its WireGuard address
  wireguard  make the WireGuard keys and configuration for this computer and your devices (+ a QR code for a phone)
  service    write a launchd job that starts the studio at login and keeps the computer awake (you install it yourself)

Nothing here changes your system or opens a port: it writes files under workspace/remote/ (mode 600) and prints what to do next.
See docs/REMOTE_SETUP.md.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import remote, remote_setup  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("certs")
    c.add_argument("--address", default=f"{remote_setup.TUNNEL}.1", help="the studio's WireGuard address")
    c.add_argument("--name", action="append", default=[], help="extra host name for the certificate")
    w = sub.add_parser("wireguard")
    w.add_argument("--endpoint", required=True, help="this computer's public IPv6 address or dynamic-DNS name, as seen from outside")
    w.add_argument("--port", type=int, default=51820)
    w.add_argument("--devices", type=int, default=1)
    sub.add_parser("service")
    a = ap.parse_args()

    if a.cmd == "certs":
        f = remote_setup.make_certificates([a.address], a.name)
        remote.save_config(host=a.address, cert=f["cert"], key=f["key"])
        print(f"Made your private CA and the studio's certificate for {a.address}.\n"
              f"1. Install this file on each device as a trusted CA certificate:  {f['ca']}\n"
              "   Android: Settings → Security → Encryption & credentials → Install a certificate → CA certificate.\n"
              f"2. Keep {Path(f['ca']).with_name('ca.key')} somewhere safe (it can issue certificates); you can move it off this computer.")
    elif a.cmd == "wireguard":
        f = remote_setup.wireguard_configs(a.endpoint, a.port, a.devices)
        print("WireGuard files written:")
        for k, v in f.items():
            print(f"  {k}: {v}")
        print("\nOn this computer:  brew install wireguard-tools  then  sudo wg-quick up " + f["studio"] +
              f"\nIn your router: allow inbound UDP {a.port} to this computer's IPv6 address (and nothing else).")
        if shutil.which("qrencode"):
            print("\nScan this with the WireGuard app on your phone (device 1):")
            subprocess.run(["qrencode", "-t", "ansiutf8", "-r", f["device1"]], check=False)
        else:
            print(f"\nInstall qrencode (brew install qrencode) to show a QR code, or copy {f['device1']} to the phone.")
    elif a.cmd == "service":
        project = Path(__file__).resolve().parents[1]
        out = remote.DIR / "local.hindi-video-studio.plist"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(remote_setup.launchd_plist(project), encoding="utf-8")
        print(f"Wrote {out}\nTo install it:  cp '{out}' ~/Library/LaunchAgents/ && launchctl load ~/Library/LaunchAgents/local.hindi-video-studio.plist\n"
              "It starts the studio at login, restarts it if it stops, and keeps the computer awake while it runs (power must be connected).")


if __name__ == "__main__":
    main()
