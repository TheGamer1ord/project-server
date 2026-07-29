from __future__ import annotations

import hashlib
import hmac
import mimetypes
import os
import secrets
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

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
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask
from starlette.middleware.sessions import SessionMiddleware

from server.config import load_config, reload_config
from server.files import (
    human_size,
    is_within_roots,
    natural_key,
    normalize_roots,
    safe_join,
)
from server.tunnel import tunnel_manager

BASE = Path(__file__).resolve().parent
cfg = load_config()
ROOTS = normalize_roots(cfg.get("roots", []))
ARCHIVE_SUFFIXES = {".zip", ".cbz"}
ARCHIVE_MIMES = {"application/zip", "application/x-zip-compressed"}
MAX_ARCHIVE_ENTRIES = 5000
MAX_ARCHIVE_MEMBER_BYTES = 50 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200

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


def _asset_version() -> str:
    """Fingerprint static assets so browsers never serve a stale UI."""
    stamps = []
    for name in ("static/app.js", "static/styles.css"):
        try:
            stamps.append(str((BASE / name).stat().st_mtime_ns))
        except OSError:
            stamps.append("0")
    return hashlib.sha256("|".join(stamps).encode("utf-8")).hexdigest()[:12]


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


def _password_ok(provided: str) -> bool:
    expected = str(_cfg().get("password") or "")
    return hmac.compare_digest(
        hashlib.sha256(provided.encode("utf-8")).digest(),
        hashlib.sha256(expected.encode("utf-8")).digest(),
    )


def _looks_like_archive(name: str) -> bool:
    suffix = Path(name).suffix.lower()
    if suffix in ARCHIVE_SUFFIXES:
        return True
    return (mimetypes.guess_type(name)[0] or "") in ARCHIVE_MIMES


def _archive_path(root_id: int, relative: str) -> Path:
    target = _resolve(root_id, relative)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Archive not found")
    if not _looks_like_archive(target.name) or not zipfile.is_zipfile(target):
        raise HTTPException(status_code=415, detail="This is not a valid ZIP archive")
    return target


def _safe_archive_member(name: str) -> bool:
    normalized = name.replace("\\", "/")
    member = PurePosixPath(normalized)
    return bool(normalized) and not member.is_absolute() and ".." not in member.parts


def _archive_member_is_safe(info: zipfile.ZipInfo) -> bool:
    if not _safe_archive_member(info.filename) or info.is_dir():
        return False
    if info.flag_bits & 0x1:
        return False
    if info.file_size > MAX_ARCHIVE_MEMBER_BYTES:
        return False
    if info.file_size and info.compress_size == 0:
        return False
    if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
        return False
    return True


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if request.session.get("authed"):
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse(
        "login.html",
        {"request": request, "error": None},
    )


@app.post("/login")
async def login(request: Request, password: str = Form(...)):
    if _password_ok(password):
        request.session.clear()
        request.session["authed"] = True
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse(
        "login.html",
        {"request": request, "error": "Incorrect password"},
        status_code=401,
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
        {
            "request": request,
            "roots": roots,
            "asset_version": _asset_version(),
        },
        headers={"Cache-Control": "no-store"},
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
            mime = "" if is_dir else (
                mimetypes.guess_type(child.name)[0] or "application/octet-stream"
            )
            entries.append(
                {
                    "name": child.name,
                    "is_dir": is_dir,
                    "is_archive": not is_dir and _looks_like_archive(child.name),
                    "mime": mime,
                    "editable": (
                        not is_dir
                        and (
                            mime.startswith("text/")
                            or mime in ("application/json", "application/javascript")
                            or child.suffix.lower()
                            in {
                                ".cfg", ".conf", ".env", ".ini", ".log", ".md",
                                ".py", ".toml", ".ts", ".tsx", ".yaml", ".yml",
                            }
                        )
                    ),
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

    entries.sort(key=lambda e: (not e["is_dir"], natural_key(e["name"])))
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


@app.get("/api/archive/list")
def api_archive_list(
    request: Request,
    root: int = 0,
    path: str = "",
    _: None = Depends(require_auth),
):
    target = _archive_path(root, path)
    try:
        with zipfile.ZipFile(target) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Archive has more than {MAX_ARCHIVE_ENTRIES} entries",
                )
            entries = []
            for info in infos:
                if info.is_dir() or not _safe_archive_member(info.filename):
                    continue
                display_path = info.filename.replace("\\", "/")
                mime = mimetypes.guess_type(display_path)[0] or "application/octet-stream"
                downloadable = _archive_member_is_safe(info)
                entries.append(
                    {
                        "name": PurePosixPath(display_path).name,
                        "member": info.filename,
                        "path": display_path,
                        "mime": mime,
                        "is_image": mime.startswith("image/"),
                        "viewable": (
                            mime.startswith("image/") and downloadable
                        ),
                        "downloadable": downloadable,
                        "size": info.file_size,
                        "size_h": human_size(info.file_size),
                    }
                )
    except zipfile.BadZipFile:
        raise HTTPException(status_code=415, detail="Invalid or damaged ZIP archive") from None
    entries.sort(key=lambda entry: natural_key(entry["path"]))
    return {
        "name": target.name,
        "path": path,
        "entries": entries,
        "count": len(entries),
        "image_count": sum(1 for entry in entries if entry["viewable"]),
    }


@app.get("/api/archive/file")
def api_archive_file(
    request: Request,
    root: int = 0,
    path: str = "",
    member: str = "",
    download: bool = False,
    _: None = Depends(require_auth),
):
    target = _archive_path(root, path)
    if not _safe_archive_member(member):
        raise HTTPException(status_code=400, detail="Invalid archive member")
    try:
        with zipfile.ZipFile(target) as archive:
            try:
                info = archive.getinfo(member)
            except KeyError:
                raise HTTPException(status_code=404, detail="File not found in archive") from None
            if not _archive_member_is_safe(info):
                raise HTTPException(
                    status_code=413,
                    detail="This archived file is encrypted, too large, or unsafe to open",
                )
            content = archive.read(info)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=415, detail="Invalid or damaged ZIP archive") from None
    if len(content) > MAX_ARCHIVE_MEMBER_BYTES:
        raise HTTPException(status_code=413, detail="Archived file is too large")

    filename = PurePosixPath(member.replace("\\", "/")).name or "file"
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    disposition = "attachment" if download else "inline"
    return Response(
        content=content,
        media_type=mime,
        headers={
            "Content-Disposition": (
                f"{disposition}; filename*=UTF-8''{quote(filename)}"
            )
        },
    )


@app.get("/api/download-folder")
def api_download_folder(
    request: Request,
    root: int = 0,
    path: str = "",
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    if not target.exists() or not target.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")

    folder_name = target.name or target.drive.rstrip(":\\") or "folder"
    safe_name = "".join(
        char if char.isalnum() or char in " ._-" else "_"
        for char in folder_name
    ).strip() or "folder"
    handle = tempfile.NamedTemporaryFile(
        prefix="pc-file-server-",
        suffix=".zip",
        delete=False,
    )
    archive_path = Path(handle.name)
    handle.close()

    try:
        with zipfile.ZipFile(
            archive_path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            allowZip64=True,
        ) as archive:
            for current, directories, files in os.walk(
                target,
                topdown=True,
                followlinks=False,
                onerror=lambda _error: None,
            ):
                current_path = Path(current)
                directories[:] = [
                    name
                    for name in directories
                    if not (current_path / name).is_symlink()
                ]
                relative_dir = current_path.relative_to(target)
                archive_dir = Path(safe_name) / relative_dir
                if not directories and not files:
                    archive.writestr(
                        archive_dir.as_posix().rstrip("/") + "/",
                        b"",
                    )
                for filename in files:
                    file_path = current_path / filename
                    try:
                        if file_path.is_symlink():
                            continue
                        if file_path.resolve() == archive_path.resolve():
                            continue
                        if not is_within_roots(file_path, _roots()):
                            continue
                        archive.write(
                            file_path,
                            arcname=(archive_dir / filename).as_posix(),
                        )
                    except OSError:
                        continue
    except Exception:
        archive_path.unlink(missing_ok=True)
        raise

    return FileResponse(
        path=str(archive_path),
        filename=f"{safe_name}.zip",
        media_type="application/zip",
        background=BackgroundTask(archive_path.unlink, missing_ok=True),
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


@app.post("/api/touch")
async def api_touch(
    request: Request,
    root: int = Form(0),
    path: str = Form(""),
    name: str = Form(...),
    _: None = Depends(require_auth),
):
    folder = _resolve(root, path)
    if not folder.is_dir():
        raise HTTPException(status_code=400, detail="Target is not a folder")
    name = Path(name).name.strip()
    if not name or name in {".", ".."}:
        raise HTTPException(status_code=400, detail="Valid file name required")
    dest = folder / name
    if not is_within_roots(dest, _roots()):
        raise HTTPException(status_code=403, detail="Invalid path")
    try:
        dest.touch(exist_ok=False)
    except FileExistsError:
        raise HTTPException(status_code=409, detail="A file with that name already exists") from None
    return {"ok": True, "name": name}


@app.post("/api/rename")
async def api_rename(
    request: Request,
    root: int = Form(0),
    path: str = Form(...),
    name: str = Form(...),
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    if target == _root_by_id(root):
        raise HTTPException(status_code=400, detail="Cannot rename a root")
    if not target.exists():
        raise HTTPException(status_code=404, detail="Not found")
    name = Path(name).name.strip()
    if not name or name in {".", ".."}:
        raise HTTPException(status_code=400, detail="Valid name required")
    dest = target.parent / name
    if not is_within_roots(dest, _roots()):
        raise HTTPException(status_code=403, detail="Invalid destination")
    if dest.exists():
        raise HTTPException(status_code=409, detail="That name is already in use")
    target.rename(dest)
    return {"ok": True, "name": name}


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


@app.get("/api/file")
async def api_read_file(
    request: Request,
    root: int = 0,
    path: str = "",
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    if target.stat().st_size > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Text editor supports files up to 2 MB")
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=415, detail="This is not a UTF-8 text file") from None
    return {
        "name": target.name,
        "path": path,
        "content": content,
        "size": target.stat().st_size,
    }


@app.post("/api/file")
async def api_write_file(
    request: Request,
    root: int = Form(0),
    path: str = Form(...),
    content: str = Form(""),
    _: None = Depends(require_auth),
):
    target = _resolve(root, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    encoded = content.encode("utf-8")
    if len(encoded) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Text editor supports files up to 2 MB")
    temp = target.with_name(f".{target.name}.saving")
    if not is_within_roots(temp, _roots()):
        raise HTTPException(status_code=403, detail="Invalid path")
    try:
        temp.write_bytes(encoded)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return {"ok": True, "size": len(encoded)}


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
