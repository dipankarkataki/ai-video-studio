# Remote access plan: control the studio from your own app, safely, with free and open-source parts only

Status: **BUILT (2 Dec 2026), browser-first.** You chose: the MacBook as the host, WireGuard over IPv6 as the link, and the same web page in a browser as the client (no native app). The server side, the browser signing, the pairing and the tests are done; follow [REMOTE_SETUP.md](REMOTE_SETUP.md). Not built yet: the Tor fallback, the weekly media backup (phase 0), and passkey/fingerprint unlock (the write passphrase is used instead). Written 2 Dec 2026. Revised the same day for: an Android phone, a MacBook M4 as
the host, no paid services, open source only.

## 1. Goal and the honest limits
**Goal:** the studio keeps running on your MacBook. You give instructions from an Android app, anywhere with internet,
and videos keep being made. Only you can reach it. No stranger, and nobody pretending to be you, can read or change
anything. Your data is not lost.

- No system can be called unhackable. The aim is to make an attack impractical: nothing useful to find on the public
  internet, a key that never leaves your phone, a very small remote surface, and fast shutdown.
- **The MacBook must be on, awake and online.** If it sleeps, loses power or loses internet, nothing is generated until
  it is back. The same design works unchanged on an always-on mini PC later.
- The Gemini key stays on the MacBook and goes only to Google, as now. The app never sees it.

## 2. What exists today, and what we found on this MacBook
The studio listens on `127.0.0.1` only, refuses requests addressed to any other host, and refuses cross-site changes
([SECURITY.md](../SECURITY.md)). It has no login, because only you can reach it. SECURITY.md says not to put it on a
network without login, HTTPS, CSRF protection, per-user budgets and a container sandbox. That list is the base of this plan.

Checked on this MacBook (nothing was sent anywhere):
- It has a **global IPv6 address** (it starts `2405:201:`, which looks like an Indian ISP range).
- The second hop out of the router is a private address (`10.x`), which suggests your IPv4 connection is behind
  carrier-grade NAT. If so, opening an IPv4 router port can never work. IPv6 has no such problem.
- WireGuard and Tor are not installed yet.

## 3. The free, open-source stack
| Job | Tool | Open source? | Cost |
|---|---|---|---|
| Encrypted private link | **WireGuard** (Linux kernel, the official Android app, `wireguard-tools` on macOS) | yes | free |
| Fallback link that works behind any NAT | **Tor onion service** with client authorization (Tor and Orbot/tor-android) | yes | free |
| Changing IPv6 address | a free dynamic-DNS name (DuckDNS), or the onion link itself as the notice board | the service is free, not open; it only learns your IP, never your content | free |
| The app | Android WebView shell (Kotlin) or Capacitor, both open source | yes | free |
| Signing keys | Android Keystore (hardware-backed where the phone has it) | part of Android | free |
| Alerts to the phone | the app's own connection (no push server) | yes | free |
| Backups | **restic** (encrypted, deduplicated) and **rclone** | yes | free |
| Service that restarts the studio | macOS `launchd`, `caffeinate` | built in | free |

Not chosen: Tailscale, Cloudflare Tunnel and Zerotier. They are good, but their servers are not open source, and their
free plans are limits you do not control.

## 4. Architecture

```
Android phone                                              MacBook M4
┌───────────────────────────┐   WireGuard over IPv6 (UDP)   ┌──────────────────────────────┐
│ The app (same UI)         │ ───────────────────────────►  │ Remote listener (own port)   │
│ • device key (Keystore)   │   fallback: Tor onion service │ • signature check            │
│ • signs every request     │   (only it can even resolve)  │ • read / write / admin rules │
│ • biometric unlock        │                               │ • audit log                  │
└───────────────────────────┘                               │ Local listener 127.0.0.1     │
                                                            │ (full access, as today)      │
                                                            └──────────────────────────────┘
```

### 4.1 Layer 1: the link
**Primary: WireGuard over IPv6.**
- The MacBook has a public IPv6 address and no NAT in the way. WireGuard answers only packets signed by a known
  key; to anyone else the port looks silent, so scanners get nothing.
- The studio's remote listener is bound **only** to the WireGuard address, never to the Wi-Fi address.
- The home router's IPv6 firewall must allow one inbound UDP port to the MacBook. Many routers block inbound IPv6 by
  default and it is a setting to change (the router's name decides where). If your router cannot allow it, use the fallback.
- The phone needs IPv6 on its network. Mobile data usually has it; some Wi-Fi networks do not, so the fallback matters.

**Fallback: a Tor onion service with client authorization.**
- Works from behind any NAT, needs no open port, no account and no server of anyone else's.
- With client authorization the onion address is unusable without a key that only your phone holds, so nobody else can
  even connect. Slower than WireGuard, fine for the screens, so large downloads are limited to previews.
- Tor is run for this, not abused: the final video is fetched over WireGuard or at home, not over Tor.

**Rejected:** opening an IPv4 router port and relying on a login (it would sit on the public internet, and you are
likely behind carrier NAT anyway).

### 4.2 Layer 2: the app proves it is you, in a way that cannot be copied
Even if someone got onto the link, they could not act as you.
- **Device key.** At enrollment the app makes a key pair in the Android Keystore (hardware-backed where the phone
  supports it, non-exportable). The MacBook stores only the public key. Use ECDSA P-256, which every Android phone
  supports; Ed25519 depends on the Android version.
- **Every request is signed** (HTTP Message Signatures style): method, path, a hash of the body, a timestamp and a
  one-time nonce. The MacBook rejects a bad signature, a time more than ±60 seconds off, or a nonce it has seen. If it cannot
  check nonces for any reason, it refuses (fail closed).
- There are no cookies or tokens, so nothing to steal and no cross-site request forgery.
- **Enrollment needs you at the MacBook.** The local screen shows a one-time pairing code (2 minutes, used once) and the
  WireGuard configuration as a QR code. Nobody can enroll a device from the internet.
- **Revoke** any device from the MacBook in one click. A lost phone is cut off.

### 4.3 Layer 3: what a remote device may do
Every request is classified by the server, not by the app.

| Class | Examples | Remote rule |
|---|---|---|
| Read | projects, status, previews, downloads of your own files | signed device |
| Write | start a step, approve, edit a script, chat with BHIM | signed device, plus an **unlocked write session** (fingerprint in the app, expires after 15 minutes) |
| Spend | paid pictures beyond a limit you set, extra long videos | write session, and a confirmation shown on the phone |
| Destructive | delete a project, empty trash, remove files | write session and a second confirmation; deleted items still go to the 30-day trash |
| Admin | settings, API keys, guidelines hard rules, installing packages, BHIM running code, device list | **not available remotely at all**: only from the MacBook |

Also: file requests use the existing strict id checks; the remote API never returns keys, `.env`, logs or tracebacks;
rate limits and a lockout after repeated bad signatures; the Host name must match.

### 4.4 Layer 4: watch, alert, shut off
- An **append-only audit log** of every remote write (device, time, action, result), readable on a page.
- **Alerts on the phone** without a push server: the app keeps a light connection over the link and raises a local
  notification for a new device, repeated failures, a job needing approval, a finished job, or the MacBook going silent.
- **Kill switch:** one command on the MacBook stops the remote listener and the WireGuard link; the local studio keeps working.

### 4.5 Layer 5: the MacBook itself
FileVault on, firewall on with stealth mode, automatic security updates, screen lock, no remote login or file sharing,
a separate macOS user for the studio, the studio started by `launchd` so it restarts after a reboot, and the MacBook kept
awake while plugged in (`caffeinate`; the lid must stay open or an external display and power must be connected).

## 5. The Android app
- **Same UI, no copy.** A thin shell loads the studio's existing screens over the link, so every feature that exists
  today appears in the app, and every new feature does too, with no second version to maintain.
- The shell adds only what a browser cannot: the hardware-backed key, the signing, fingerprint unlock, the WireGuard
  connection (using the official open-source WireGuard library), the pairing screen and local notifications.
- On the MacBook itself you keep using the studio as now; nothing changes there.

## 6. Keeping your data
Remote write access raises the chance of a mistaken or hostile change, so data protection comes first.
- **Today:** daily backups of all text data and records, atomic saves, a 30-day trash, one studio per projects folder.
- **Add before remote access opens:**
  1. Media backup. Pictures, voices and videos are not in the daily backup. Add a weekly encrypted backup with restic to
     an external drive, and keep a second copy off-site (an encrypted restic repository on a second drive kept elsewhere,
     or rclone to a free cloud quota, encrypted on your side so the host sees only noise).
  2. A restore test, once and then monthly. An untested backup is a hope.
  3. Remote deletes never remove files immediately (trash only), and the audit log shows who did what.
  4. Disk-space and MacBook-offline alerts.
- Versions of the Guidelines are already kept, so a bad instruction change can be undone.

## 7. Build order
| Phase | What | Result |
|---|---|---|
| 0 | Media backup + restore test, `launchd` service, keep-awake, offline alerts | the MacBook is safe to leave running |
| 1 | WireGuard link over IPv6 (and the router rule); remote listener on a second port, off by default, bound to the WireGuard address; signature check, nonces, audit log; **the local port is unchanged** | a signed request works from the phone; everything else is refused |
| 2 | Action classes, write sessions, spend and destructive confirmations, Admin blocked remotely; secrets never in a response | safe write access |
| 3 | The Android app: pairing, Keystore key, fingerprint unlock, WireGuard, local notifications | the same UI on your phone |
| 4 | Tor onion fallback with client authorization | works on networks without IPv6 |
| 5 | Hardening: rate limits, kill switch, a written pen-test checklist, dependency audit | ready to rely on |
| 6 | Optional: move the studio to an always-on mini PC | no dependency on the MacBook |

## 8. Tests that must pass before it is switched on
Unsigned request refused · wrong signature · tampered body · replayed nonce · timestamp too old or too new · unknown
device · revoked device · write without an unlocked session · spend without confirmation · every Admin route refused
remotely · path traversal through a remote file request · wrong Host name · secrets never in any response or error ·
rate limit and lockout · listener bound only to the WireGuard address · kill switch really stops it · an audit entry for
every write.

## 9. What I still need to know
1. Is your phone's mobile data IPv6? (Open any "what is my IP" page on mobile data and see whether it shows an address with colons.)
2. Can your router allow an inbound IPv6 UDP port? (Router name and model.) If not, we start with the Tor fallback.
3. Will the MacBook stay plugged in, awake and online?
4. Which actions need a confirmation on the phone, and what spending limit?
5. Should Admin stay MacBook-only? (Recommended: yes.)
