from __future__ import annotations

import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
URL_FILE = ROOT / ".tunnel_url"
PID_FILE = ROOT / ".tunnel.pid"


def _platform_asset() -> tuple[str, str]:
    if sys.platform.startswith("win"):
        return (
            "cloudflared-windows-amd64.exe",
            "cloudflared.exe",
        )
    if sys.platform == "darwin":
        return ("cloudflared-darwin-amd64.tgz", "cloudflared")
    return ("cloudflared-linux-amd64", "cloudflared")


def cloudflared_path() -> Path:
    _, name = _platform_asset()
    return TOOLS / name


def ensure_cloudflared() -> Path:
    target = cloudflared_path()
    if target.exists():
        return target
    TOOLS.mkdir(parents=True, exist_ok=True)
    asset, _ = _platform_asset()
    url = (
        "https://github.com/cloudflare/cloudflared/releases/latest/download/"
        + asset
    )
    if asset.endswith(".tgz"):
        archive = TOOLS / asset
        with urlopen(url, timeout=120) as resp, open(archive, "wb") as out:
            shutil.copyfileobj(resp, out)
        import tarfile

        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(TOOLS)
        archive.unlink(missing_ok=True)
        extracted = TOOLS / "cloudflared"
        if extracted.exists() and extracted != target:
            extracted.rename(target)
    else:
        with urlopen(url, timeout=120) as resp, open(target, "wb") as out:
            shutil.copyfileobj(resp, out)
        if not sys.platform.startswith("win"):
            target.chmod(0o755)
    return target


class TunnelManager:
    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self.url: Optional[str] = None
        self.error: Optional[str] = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, local_port: int) -> None:
        self.stop()
        self.error = None
        self.url = None
        URL_FILE.unlink(missing_ok=True)
        try:
            binary = ensure_cloudflared()
        except Exception as exc:  # noqa: BLE001
            self.error = f"Could not download cloudflared: {exc}"
            return

        cmd = [
            str(binary),
            "tunnel",
            "--url",
            f"http://127.0.0.1:{local_port}",
            "--no-autoupdate",
        ]
        creationflags = 0
        if sys.platform.startswith("win"):
            creationflags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]

        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            creationflags=creationflags,
        )
        PID_FILE.write_text(str(self._proc.pid), encoding="utf-8")
        self._thread = threading.Thread(target=self._read_output, daemon=True)
        self._thread.start()

        # wait briefly for URL
        for _ in range(40):
            if self.url or self.error or not self.running:
                break
            time.sleep(0.25)

    def _read_output(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        pattern = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
        for line in self._proc.stdout:
            match = pattern.search(line)
            if match:
                with self._lock:
                    self.url = match.group(0)
                    URL_FILE.write_text(self.url, encoding="utf-8")
        code = self._proc.poll()
        if code not in (0, None) and not self.url:
            self.error = f"Tunnel exited with code {code}"

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
        self.url = None
        URL_FILE.unlink(missing_ok=True)
        PID_FILE.unlink(missing_ok=True)

    def status(self) -> dict:
        url = self.url
        if not url and URL_FILE.exists():
            url = URL_FILE.read_text(encoding="utf-8").strip() or None
        return {
            "running": self.running,
            "url": url,
            "error": self.error,
        }


tunnel_manager = TunnelManager()
