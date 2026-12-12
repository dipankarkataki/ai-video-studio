# Remote access: setup

Use the studio from your phone or another computer, from anywhere, while it keeps running on your MacBook.
Design and reasons: [REMOTE_ACCESS_PLAN.md](REMOTE_ACCESS_PLAN.md). Everything here is free and open source.

**What stays true.** The studio still listens on `127.0.0.1` for you at the MacBook. Remote access is a second listener, off
until you switch it on, bound only to the private WireGuard address (`10.77.0.1`), inside TLS from your own certificate
authority. A device is served only if its browser signs every request with a key that never leaves the browser, and only for
what its class allows (read / write / spend / delete / settings / security). A paired device can do
what the MacBook can, with no passphrase, except the connection itself (on/off, address, port) and connecting a YouTube channel.

The MacBook must be on, awake, plugged in and online. If it sleeps, nothing is generated until it is back.

## 1. On the MacBook (about 10 minutes)

```bash
cd /Users/<you>/we-games/hindi-video-studio

# a) your private certificate authority and the studio's certificate for 10.77.0.1
.venv/bin/python scripts/remote_setup.py certs

# b) WireGuard keys and files. --endpoint is this MacBook's public IPv6 address, or a free dynamic-DNS name that points to it
.venv/bin/python scripts/remote_setup.py wireguard --endpoint 2405:xxxx:xxxx::xxxx --devices 1
```

Find the IPv6 address with `ifconfig | grep "inet6 2"` (the one that starts with a digit, not `fe80`). It can change when your
router restarts; a free dynamic-DNS name (for example DuckDNS) keeps the phone's configuration working. Put that name in
`--endpoint` instead.

Install and start WireGuard (the tunnel must be up **before** the studio so the studio can bind to `10.77.0.1`; if it is not,
the studio retries every 20 seconds):

```bash
brew install wireguard-tools
sudo wg-quick up /Users/<you>/we-games/hindi-video-studio/workspace/remote/wg/studio.conf
```

Keep the studio running and the computer awake. To start everything at login and keep the MacBook awake while plugged in:

```bash
.venv/bin/python scripts/remote_setup.py service      # writes the launchd file and prints the two commands to install it
```

## 2. In your router (once)

Allow **inbound UDP 51820 to this MacBook's IPv6 address** and nothing else. The exact place depends on the router (look for
"IPv6 firewall" or "IPv6 port forwarding"). WireGuard stays silent to anyone without your key, so a scan finds nothing.
Many routers block inbound IPv6 by default; if yours cannot open it, tell me and we add the Tor fallback.

## 3. Switch it on (MacBook, in the studio)

Open the studio at `http://127.0.0.1:8000/#remote` (🌐 Remote access):

1. **Settings:** address `10.77.0.1`, tick *Allow remote access*, set the daily AI spend limit for remote use (default $5), Save.
2. Restart the studio (`./run.sh`). The page then shows 🟢 On.

## 4. Your Android phone

1. Install the **WireGuard** app (open source, from the Play Store or F-Droid). Add a tunnel by scanning the QR code the
   `wireguard` command printed (or import `workspace/remote/wg/device1.conf`). Turn it on.
2. Install the studio's certificate authority so Chrome trusts the address: send `workspace/remote/tls/ca.pem` to the phone, then
   Settings → Security → Encryption & credentials → Install a certificate → CA certificate.
3. In Chrome open `https://10.77.0.1:8443`. The page asks for a **pairing code**.
4. On the MacBook, 🌐 Remote access → **＋ Pair a device**: a code appears for 2 minutes. Type it on the phone and name the device.
5. The studio opens with full control: there is no passphrase. Keep the phone itself locked with a PIN or fingerprint.

Add the page to the home screen from Chrome's menu for an app-like icon.

## What you can and can't do from a device

| | From a paired device |
|---|---|
| Everything the MacBook can do: make, approve and delete videos, Fix and Fix permanently, settings, guidelines, channels, agents, BHIM, pairing and revoking devices, pause | yes; AI spending stops at your daily limit |
| Remote on/off, address and port; connecting a YouTube channel; restarting the studio; API keys (`.env`) | only at the MacBook |

Anyone who has your unlocked phone has the same control as you at the MacBook. If the phone is lost, revoke it on the MacBook
under 🌐 Remote access.

## If something goes wrong

* **Pause now:** 🌐 Remote access → ⏸ *Pause now* stops every remote request instantly (the local studio keeps working).
* **Lost phone:** 🌐 Remote access → Devices → *Revoke*. It is cut off at once.
* **"This device's clock is too far"**: the phone's clock is wrong; turn on automatic time.
* **"Open the secure address"**: use `https://`, and install the certificate authority (step 4.2).
* **Audit log:** the same page lists every change made remotely, and every refusal.
* Rotate the keys by running the two `remote_setup.py` commands again and re-pairing.

## Tests

`tests/test_remote.py` plays the attacker (unsigned, forged, tampered, replayed, stale, revoked, wrong address, locked out,
admin calls, spending past the limit, secrets in answers) and checks that a request signed by a real browser key (Node's
WebCrypto, the same API the page uses) is accepted. What cannot be tested without your devices: the router rule, the phone's
WireGuard app, and Chrome's handling of the installed certificate. Try those once and check the audit log.
