# PC File Server

Turn this Windows PC into a personal file VPS you can reach from anywhere.

## What you get

- **Password-protected web app** to browse, download, upload, and delete files on this PC
- **Control panel** with **Start Server** / **Shutdown Server** buttons
- Optional **Cloudflare quick tunnel** so you get a public `https://….trycloudflare.com` link without opening router ports

## Quick start (Windows)

1. Double-click **`Start Control Panel.bat`**
2. First run creates a virtualenv, installs packages, and generates `config.json` with a random password
3. Click **Start Server**
4. Use **Open in Browser**, or copy the **Public URL** shown in the panel
5. Sign in with the password from the control panel

To stop remote access, click **Shutdown Server**.

## Manual start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python control_app.py
```

Or run the API alone:

```bash
python -m server.run --tunnel
```

## Security notes

- Sign-in is **2-step**: your **Gmail + password**, then a **Google Authenticator** code
- Optionally add a **Gmail App Password** so codes can also be emailed to you
- Change the password in the control panel; never commit `config.json`
- Anyone with Gmail, password, and a valid 2FA code can access configured folders
- Prefer shutting the server down when you are not using it

## Config

`config.json` (auto-created from `config.example.json`):

| Key | Meaning |
|-----|---------|
| `gmail` | Your @gmail.com login identity |
| `password` | Step-1 password |
| `gmail_app_password` | Optional Google App Password for email codes |
| `totp_secret` | Secret for Google Authenticator (auto-generated) |
| `port` | Local port (default `8787`) |
| `roots` | Folders/drives that are visible |
| `enable_tunnel` | Create a public Cloudflare URL when starting |

## Requirements

- Python 3.10+
- Internet access on first tunnel start (downloads `cloudflared` into `tools/`)
