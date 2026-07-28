from __future__ import annotations

import mimetypes
import secrets
import shutil
import time
from datetime import datetime
from pathlib import Path

import aiofiles
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from server.auth import (
    ensure_totp_secret,
    is_gmail,
    make_email_otp,
    normalize_gmail,
    password_ok,
    send_gmail_otp,
    email_otp_hash,
    verify_email_otp,
    verify_totp,
)
from server.config import load_config, reload_config, save_config
from server.files import human_size, is_within_roots, normalize_roots, safe_join
from server.tunnel import tunnel_manager

BASE = Path(__file__).resolve().parent
cfg = load_config()
ROOTS = normalize_roots(cfg.get("roots", []))

app = FastAPI(title="PC File Server", docs_url=None, redoc_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=cfg.get("session_secret") or secrets.token_urlsafe(32),
    same_site="lax",
    https_only=False,
    max_age=60 * 60 * 24 * 7,
)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE / "templates"))


def _cfg() -> dict:
    return reload_config()


def _roots() -> list[Path]:
    return normalize_roots(_cfg().get("roots", [])) or ROOTS


def require_auth(request: Request) -> None:
    if not request.session.get("authed"):
        raise HTTPException(status_code=401, detail="Login required")


def _root_by_id(root_id: int) -> Path:
    roots = _roots()
    if root_id < 0 or root_id >= len(roots):
        raise HTTPException(status_code=404, detail="Unknown root")
    return roots[root_id]


def _resolve(root_id: int, rel: str = "") -> Path:
    root = _root_by_id(root_id)
    roots = _roots()
    if not rel or rel in (".", "/"):
        path = root
    else:
        path = safe_join(root, rel)
        if path is None:
            raise HTTPException(status_code=400, detail="Invalid path")
    if not is_within_roots(path, roots):
        raise HTTPException(status_code=403, detail="Path outside allowed roots")
    return path


def _masked_gmail(cfg: dict) -> str:
    g = normalize_gmail(str(cfg.get("gmail") or ""))
    if not g or "@" not in g:
        return ""
    name, domain = g.split("@", 1)
    if len(name) <= 2:
        shown = name[:1] + "***"
    else:
        shown = name[:2] + "***" + name[-1]
    return f"{shown}@{domain}"


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if request.session.get("authed"):
        return RedirectResponse("/", status_code=302)
    if request.session.get("pending_2fa"):
        return RedirectResponse("/login/verify", status_code=302)
    return templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "error": None,
            "step": 1,
            "gmail_hint": _masked_gmail(_cfg()),
        },
    )


@app.post("/login")
async def login(
    request: Request,
    gmail: str = Form(...),
    password: str = Form(...),
):
    cfg = _cfg()
    configured = normalize_gmail(str(cfg.get("gmail") or ""))
    if not configured or not is_gmail(configured):
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": "Set your Gmail address in the control panel before signing in.",
                "step": 1,
                "gmail_hint": "",
            },
            status_code=400,
        )

    entered = normalize_gmail(gmail)
    if not is_gmail(entered):
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": "Use a valid @gmail.com address.",
                "step": 1,
                "gmail_hint": _masked_gmail(cfg),
            },
            status_code=400,
        )

    if entered != configured or not password_ok(password, str(cfg.get("password") or "")):
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": "Wrong Gmail or password.",
                "step": 1,
                "gmail_hint": _masked_gmail(cfg),
            },
            status_code=401,
        )

    if not cfg.get("totp_secret"):
        cfg, _ = ensure_totp_secret(cfg)
        save_config(cfg)

    request.session.clear()
    request.session["pending_2fa"] = True
    request.session["pending_gmail"] = entered
    return RedirectResponse("/login/verify", status_code=302)


@app.get("/login/verify", response_class=HTMLResponse)
async def verify_page(request: Request):
    if request.session.get("authed"):
        return RedirectResponse("/", status_code=302)
    if not request.session.get("pending_2fa"):
        return RedirectResponse("/login", status_code=302)
    cfg = _cfg()
    return templates.TemplateResponse(
        "verify.html",
        {
            "request": request,
            "error": None,
            "gmail_hint": _masked_gmail(cfg),
            "email_otp_ready": bool(cfg.get("gmail_app_password")),
        },
    )


@app.post("/login/verify")
async def verify_login(request: Request, code: str = Form(...)):
    if not request.session.get("pending_2fa"):
        return RedirectResponse("/login", status_code=302)

    cfg = _cfg()
    ok = verify_totp(cfg, code) or verify_email_otp(dict(request.session), code)
    if not ok:
        return templates.TemplateResponse(
            "verify.html",
            {
                "request": request,
                "error": "Invalid or expired verification code.",
                "gmail_hint": _masked_gmail(cfg),
                "email_otp_ready": bool(cfg.get("gmail_app_password")),
            },
            status_code=401,
        )

    request.session.clear()
    request.session["authed"] = True
    request.session["gmail"] = normalize_gmail(str(cfg.get("gmail") or ""))
    return RedirectResponse("/", status_code=302)


@app.post("/login/send-email-code")
async def send_email_code(request: Request):
    if not request.session.get("pending_2fa"):
        return RedirectResponse("/login", status_code=302)
    cfg = _cfg()
    try:
        code = make_email_otp()
        send_gmail_otp(cfg, code)
        request.session["email_otp_hash"] = email_otp_hash(code)
        request.session["email_otp_expires"] = time.time() + 600
        msg = f"A code was sent to {_masked_gmail(cfg)}."
        err = None
        status = 200
    except Exception as exc:  # noqa: BLE001
        msg = None
        err = str(exc)
        status = 400
    return templates.TemplateResponse(
        "verify.html",
        {
            "request": request,
            "error": err,
            "info": msg,
            "gmail_hint": _masked_gmail(cfg),
            "email_otp_ready": bool(cfg.get("gmail_app_password")),
        },
        status_code=status,
    )


@app.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    if not request.session.get("authed"):
        return RedirectResponse("/login", status_code=302)
    roots = [
        {"id": i, "path": str(p), "name": p.drive or p.name or str(p)}
        for i, p in enumerate(_roots())
    ]
    return templates.TemplateResponse(
        "index.html",
        {"request": request, "roots": roots},
    )


@app.get("/api/status")
async def api_status(request: Request):
    authed = bool(request.session.get("authed"))
    live = _cfg()
    tunnel = tunnel_manager.status() if authed else {"running": False, "url": None}
    return {
        "ok": True,
        "authed": authed,
        "host": live.get("host"),
        "port": live.get("port"),
        "tunnel": tunnel,
        "roots": [str(p) for p in _roots()] if authed else [],
    }


@app.get("/api/list")
async def api_list(
    request: Request,
    root: int = 0,
    path: str = "",
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Not found")
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="Not a directory")

    entries = []
    try:
        children = list(target.iterdir())
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied") from None

    for child in children:
        try:
            st = child.stat()
            is_dir = child.is_dir()
            entries.append(
                {
                    "name": child.name,
                    "is_dir": is_dir,
                    "size": 0 if is_dir else st.st_size,
                    "size_h": "" if is_dir else human_size(st.st_size),
                    "mtime": datetime.fromtimestamp(st.st_mtime).strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                    "rel": str(child.relative_to(_root_by_id(root))).replace("\\", "/"),
                }
            )
        except OSError:
            continue

    entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))
    rel = "" if target == _root_by_id(root) else str(
        target.relative_to(_root_by_id(root))
    ).replace("\\", "/")
    crumbs = []
    if rel:
        parts = rel.split("/")
        acc = []
        for part in parts:
            acc.append(part)
            crumbs.append({"name": part, "path": "/".join(acc)})

    return {
        "root": root,
        "path": rel,
        "crumbs": crumbs,
        "entries": entries,
        "count": len(entries),
    }


@app.get("/api/download")
async def api_download(
    request: Request,
    root: int = 0,
    path: str = "",
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        path=str(target),
        filename=target.name,
        media_type=mimetypes.guess_type(target.name)[0] or "application/octet-stream",
    )


@app.post("/api/upload")
async def api_upload(
    request: Request,
    root: int = Form(0),
    path: str = Form(""),
    file: UploadFile = File(...),
    _: None = Depends(require_auth),
):
    folder = _resolve(root, path)
    if not folder.is_dir():
        raise HTTPException(status_code=400, detail="Target is not a folder")
    live = _cfg()
    max_bytes = int(live.get("max_upload_mb", 512)) * 1024 * 1024
    name = Path(file.filename or "upload.bin").name
    dest = folder / name
    if not is_within_roots(dest, _roots()):
        raise HTTPException(status_code=403, detail="Invalid destination")

    written = 0
    async with aiofiles.open(dest, "wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                await out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="File too large")
            await out.write(chunk)
    return {"ok": True, "name": name, "size": written}


@app.post("/api/mkdir")
async def api_mkdir(
    request: Request,
    root: int = Form(0),
    path: str = Form(""),
    name: str = Form(...),
    _: None = Depends(require_auth),
):
    folder = _resolve(root, path)
    name = Path(name).name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name required")
    dest = folder / name
    if not is_within_roots(dest, _roots()):
        raise HTTPException(status_code=403, detail="Invalid path")
    dest.mkdir(exist_ok=False)
    return {"ok": True}


@app.post("/api/delete")
async def api_delete(
    request: Request,
    root: int = Form(0),
    path: str = Form(...),
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    root_path = _root_by_id(root)
    if target == root_path:
        raise HTTPException(status_code=400, detail="Cannot delete a root")
    if not target.exists():
        raise HTTPException(status_code=404, detail="Not found")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"ok": True}


@app.get("/api/preview")
async def api_preview(
    request: Request,
    root: int = 0,
    path: str = "",
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Not a file")
    mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if not (
        mime.startswith("text/")
        or mime.startswith("image/")
        or mime in ("application/json", "application/javascript")
    ):
        raise HTTPException(status_code=415, detail="Preview not supported")
    if target.stat().st_size > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large to preview")
    return FileResponse(str(target), media_type=mime)


def create_app() -> FastAPI:
    return app
