from __future__ import annotations

import io
import os
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.auth import ensure_totp_secret, is_gmail, normalize_gmail, totp_uri
from server.config import load_config, save_config

PID_FILE = ROOT / ".server.pid"
URL_FILE = ROOT / ".tunnel_url"
LOG_FILE = ROOT / "server.log"


class ControlApp:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.cfg, created = ensure_totp_secret(self.cfg)
        if created:
            save_config(self.cfg)

        self.proc: subprocess.Popen | None = None
        self.root = tk.Tk()
        self.root.title("PC File Server")
        self.root.geometry("560x620")
        self.root.minsize(520, 560)
        self.root.configure(bg="#121816")

        self.status_var = tk.StringVar(value="Server is stopped")
        self.local_var = tk.StringVar(value=f"http://127.0.0.1:{self.cfg.get('port', 8787)}")
        self.public_var = tk.StringVar(value="—")
        self.gmail_var = tk.StringVar(value=str(self.cfg.get("gmail", "")))
        self.password_var = tk.StringVar(value=str(self.cfg.get("password", "")))
        self.app_pw_var = tk.StringVar(value=str(self.cfg.get("gmail_app_password", "")))
        self.tunnel_var = tk.BooleanVar(value=bool(self.cfg.get("enable_tunnel", True)))

        self._build()
        self._recover_process()
        self._tick()

    def _build(self) -> None:
        pad = {"padx": 18, "pady": 6}
        title = tk.Label(
            self.root,
            text="PC File Server",
            fg="#3dba7c",
            bg="#121816",
            font=("Segoe UI", 18, "bold"),
        )
        title.pack(anchor="w", padx=18, pady=(18, 2))

        sub = tk.Label(
            self.root,
            text="Gmail + password, then Google Authenticator (2-step).",
            fg="#9aafa3",
            bg="#121816",
            font=("Segoe UI", 10),
        )
        sub.pack(anchor="w", **pad)

        card = tk.Frame(self.root, bg="#1a2420", highlightbackground="#314239", highlightthickness=1)
        card.pack(fill="x", padx=18, pady=10)

        tk.Label(card, textvariable=self.status_var, fg="#e7efe9", bg="#1a2420", font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=14, pady=(14, 4)
        )
        self._row(card, "Local URL", self.local_var)
        self._row(card, "Public URL", self.public_var)
        self._row(card, "Gmail", self.gmail_var)
        self._row(card, "Password", self.password_var, show="*")
        self._row(card, "Gmail App PW", self.app_pw_var, show="*")

        hint = tk.Label(
            card,
            text="App Password (optional): Google Account → Security → App passwords — used to email 2FA codes.",
            fg="#7f9488",
            bg="#1a2420",
            font=("Segoe UI", 8),
            wraplength=480,
            justify="left",
        )
        hint.pack(anchor="w", padx=14, pady=(0, 6))

        tun = tk.Checkbutton(
            card,
            text="Create public internet link (Cloudflare tunnel)",
            variable=self.tunnel_var,
            fg="#e7efe9",
            bg="#1a2420",
            activebackground="#1a2420",
            activeforeground="#e7efe9",
            selectcolor="#0f1412",
            font=("Segoe UI", 9),
            command=self._save_prefs_silent,
        )
        tun.pack(anchor="w", padx=14, pady=(4, 14))

        btns = tk.Frame(self.root, bg="#121816")
        btns.pack(fill="x", padx=18, pady=8)

        self.start_btn = tk.Button(
            btns,
            text="Start Server",
            command=self.start_server,
            bg="#3dba7c",
            fg="#062214",
            activebackground="#54d092",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            padx=16,
            pady=10,
            cursor="hand2",
        )
        self.start_btn.pack(side="left")

        self.stop_btn = tk.Button(
            btns,
            text="Shutdown Server",
            command=self.stop_server,
            bg="#2a3530",
            fg="#e7efe9",
            activebackground="#3a4741",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            padx=16,
            pady=10,
            cursor="hand2",
        )
        self.stop_btn.pack(side="left", padx=(10, 0))

        open_btn = tk.Button(
            btns,
            text="Open in Browser",
            command=self.open_browser,
            bg="#2a3530",
            fg="#e7efe9",
            relief="flat",
            padx=12,
            pady=10,
            cursor="hand2",
        )
        open_btn.pack(side="right")

        auth_row = tk.Frame(self.root, bg="#121816")
        auth_row.pack(fill="x", padx=18, pady=(4, 0))

        tk.Button(
            auth_row,
            text="Save settings",
            command=self._save_prefs,
            bg="#121816",
            fg="#d6a756",
            relief="flat",
            cursor="hand2",
        ).pack(side="left")

        tk.Button(
            auth_row,
            text="Show Authenticator QR",
            command=self.show_qr,
            bg="#2a3530",
            fg="#e7efe9",
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        ).pack(side="right")

        tip = tk.Label(
            self.root,
            text="1) Set Gmail + password  2) Scan QR in Google Authenticator  3) Start server  4) Sign in with Gmail, password, then 6-digit code.",
            fg="#7f9488",
            bg="#121816",
            font=("Segoe UI", 9),
            wraplength=500,
            justify="left",
        )
        tip.pack(anchor="w", padx=18, pady=(12, 0))

    def _row(self, parent: tk.Widget, label: str, var: tk.StringVar, show: str | None = None) -> None:
        frame = tk.Frame(parent, bg="#1a2420")
        frame.pack(fill="x", padx=14, pady=4)
        tk.Label(frame, text=label, width=12, anchor="w", fg="#9aafa3", bg="#1a2420").pack(side="left")
        entry = tk.Entry(
            frame,
            textvariable=var,
            fg="#e7efe9",
            bg="#0f1412",
            insertbackground="#e7efe9",
            relief="flat",
            show=show or "",
        )
        entry.pack(side="left", fill="x", expand=True, ipady=5)

    def _validate_and_save(self) -> bool:
        gmail = normalize_gmail(self.gmail_var.get())
        if not is_gmail(gmail):
            messagebox.showerror("Gmail required", "Enter a valid @gmail.com address.")
            return False
        self.cfg = load_config()
        self.cfg["gmail"] = gmail
        self.cfg["password"] = self.password_var.get().strip() or self.cfg.get("password")
        self.cfg["gmail_app_password"] = self.app_pw_var.get().strip()
        self.cfg["enable_tunnel"] = bool(self.tunnel_var.get())
        self.cfg, _ = ensure_totp_secret(self.cfg)
        save_config(self.cfg)
        self.gmail_var.set(gmail)
        self.password_var.set(str(self.cfg["password"]))
        return True

    def _save_prefs(self) -> None:
        if self._validate_and_save():
            messagebox.showinfo(
                "Saved",
                "Settings saved. Scan the Authenticator QR if you have not already, then restart the server.",
            )

    def _save_prefs_silent(self) -> None:
        gmail = normalize_gmail(self.gmail_var.get())
        self.cfg = load_config()
        if is_gmail(gmail):
            self.cfg["gmail"] = gmail
        self.cfg["password"] = self.password_var.get().strip() or self.cfg.get("password")
        self.cfg["gmail_app_password"] = self.app_pw_var.get().strip()
        self.cfg["enable_tunnel"] = bool(self.tunnel_var.get())
        self.cfg, _ = ensure_totp_secret(self.cfg)
        save_config(self.cfg)

    def show_qr(self) -> None:
        if not self._validate_and_save():
            return
        try:
            import qrcode
            from PIL import ImageTk
        except ImportError:
            messagebox.showerror("Missing package", "Install deps: pip install qrcode pillow pyotp")
            return

        uri = totp_uri(self.cfg)
        img = qrcode.make(uri)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)

        win = tk.Toplevel(self.root)
        win.title("Google Authenticator setup")
        win.configure(bg="#121816")
        win.geometry("360x460")

        tk.Label(
            win,
            text="Scan with Google Authenticator",
            fg="#e7efe9",
            bg="#121816",
            font=("Segoe UI", 12, "bold"),
        ).pack(pady=(16, 6))
        tk.Label(
            win,
            text=self.cfg.get("gmail", ""),
            fg="#9aafa3",
            bg="#121816",
            font=("Segoe UI", 10),
        ).pack()

        from PIL import Image

        pil = Image.open(buf).resize((260, 260))
        photo = ImageTk.PhotoImage(pil)
        label = tk.Label(win, image=photo, bg="#121816")
        label.image = photo  # type: ignore[attr-defined]
        label.pack(pady=12)

        secret = str(self.cfg.get("totp_secret") or "")
        tk.Label(
            win,
            text=f"Or enter key manually:\n{secret}",
            fg="#d6a756",
            bg="#121816",
            font=("Consolas", 9),
            justify="center",
        ).pack(pady=(0, 16))

    def _running(self) -> bool:
        if self.proc and self.proc.poll() is None:
            return True
        if PID_FILE.exists():
            try:
                pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            except ValueError:
                return False
            return _pid_alive(pid)
        return False

    def _recover_process(self) -> None:
        if PID_FILE.exists():
            try:
                pid = int(PID_FILE.read_text(encoding="utf-8").strip())
                if _pid_alive(pid):
                    self.status_var.set(f"Server is running (PID {pid})")
            except ValueError:
                pass

    def start_server(self) -> None:
        if self._running():
            messagebox.showinfo("Already running", "The server is already running.")
            return
        if not self._validate_and_save():
            return
        python = sys.executable
        args = [python, "-m", "server.run"]
        if self.tunnel_var.get():
            args.append("--tunnel")
        else:
            args.append("--no-tunnel")

        log = open(LOG_FILE, "a", encoding="utf-8")
        creationflags = 0
        if sys.platform.startswith("win"):
            creationflags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]

        self.proc = subprocess.Popen(
            args,
            cwd=str(ROOT),
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        PID_FILE.write_text(str(self.proc.pid), encoding="utf-8")
        self.status_var.set(f"Starting… (PID {self.proc.pid})")
        self.public_var.set("Waiting for tunnel…" if self.tunnel_var.get() else "Tunnel disabled")
        threading.Thread(target=self._wait_ready, daemon=True).start()

    def _wait_ready(self) -> None:
        port = int(self.cfg.get("port", 8787))
        for _ in range(60):
            if not self._running():
                self.status_var.set("Server failed to start — see server.log")
                return
            try:
                with urlopen(f"http://127.0.0.1:{port}/login", timeout=1) as resp:
                    if resp.status < 500:
                        break
            except Exception:
                time.sleep(0.5)
        self.status_var.set("Server is running")
        self._refresh_urls()

    def stop_server(self) -> None:
        stopped = False
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            stopped = True
            self.proc = None

        if PID_FILE.exists():
            try:
                pid = int(PID_FILE.read_text(encoding="utf-8").strip())
                _kill_pid(pid)
                stopped = True
            except ValueError:
                pass
            PID_FILE.unlink(missing_ok=True)

        URL_FILE.unlink(missing_ok=True)
        self.public_var.set("—")
        self.status_var.set("Server is stopped" if stopped else "Server was not running")

    def open_browser(self) -> None:
        import webbrowser

        url = self.public_var.get().strip()
        if not url or url in {"—", "Waiting for tunnel…", "Tunnel disabled"}:
            url = self.local_var.get().strip()
        webbrowser.open(url)

    def _refresh_urls(self) -> None:
        port = int(load_config().get("port", 8787))
        self.local_var.set(f"http://127.0.0.1:{port}")
        if URL_FILE.exists():
            url = URL_FILE.read_text(encoding="utf-8").strip()
            if url:
                self.public_var.set(url)
                return
        if self.tunnel_var.get() and self._running():
            if self.public_var.get() in {"—", ""}:
                self.public_var.set("Waiting for tunnel…")
        elif not self.tunnel_var.get():
            self.public_var.set("Tunnel disabled")

    def _tick(self) -> None:
        if self._running():
            if not str(self.status_var.get()).startswith("Starting"):
                self.status_var.set("Server is running")
            self._refresh_urls()
        else:
            if "running" in self.status_var.get().lower():
                self.status_var.set("Server is stopped")
                self.public_var.set("—")
        self.root.after(2000, self._tick)

    def run(self) -> None:
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.mainloop()

    def _on_close(self) -> None:
        self.root.destroy()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform.startswith("win"):
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0,  # type: ignore[attr-defined]
        )
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_pid(pid: int) -> None:
    if not _pid_alive(pid):
        return
    if sys.platform.startswith("win"):
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,  # type: ignore[attr-defined]
        )
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def main() -> None:
    ControlApp().run()


if __name__ == "__main__":
    main()
