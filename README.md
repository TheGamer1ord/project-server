# PC File Server

Turn this Windows PC into a personal file VPS you can reach from anywhere.

## What you get

- **Password-protected web app** to browse, read, edit, create, rename, upload, download, and delete files
- Previous/Next navigation, search, drag-and-drop uploads, image previews, and a built-in text editor
- Download individual files or complete folders as ZIP archives
- Open ZIP/CBZ files in the browser and view compressed images one by one
- **Control panel** with **Start Server** / **Shutdown Server** buttons
- A **public URL QR code** you can scan with your phone
- Optional **Cloudflare quick tunnel** so you get a public `https://….trycloudflare.com` link without opening router ports

## Quick start (Windows)

1. Double-click **`Start Control Panel.bat`**
2. First run creates a virtualenv, installs packages, and generates `config.json` with a random password
3. Click **Start Server**
4. Use **Open in Browser**, or copy the **Public URL** shown in the panel
5. Or click **Show Public QR Code** and scan it with another device
6. Sign in with the password from the control panel

To stop remote access, click **Shutdown Server**.

Text files up to 2 MB can be edited directly in the browser. Other file
types can be previewed when supported or downloaded to your device.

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

- Sign-in uses the password configured in the control panel
- Use a strong, unique password of at least 12 characters
- Never commit `config.json`
- Anyone with the public URL and password can access configured folders
- Prefer shutting the server down when you are not using it

## Config

`config.json` (auto-created from `config.example.json`):

| Key | Meaning |
|-----|---------|
| `password` | Web login password |
| `port` | Local port (default `8787`) |
| `roots` | Folders/drives that are visible |
| `enable_tunnel` | Create a public Cloudflare URL when starting |

## Requirements

- Python 3.10+
- Internet access on first tunnel start (downloads `cloudflared` into `tools/`)
