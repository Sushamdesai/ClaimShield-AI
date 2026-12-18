import hashlib
import io
import logging
import os
import threading
import warnings
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import soundfile
from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import Headers

from . import elevenlabs, graph as graph_store, media, semantic, workflow
from .concierge import router as concierge_router
from .auth import current_user, demo_enabled, password_hash, require_staff, session_info, signing_key, user_info, verify_password
from .db import DATA_DIR, Base, engine, ensure_claim_title_column, get_db, normalized_text, phone_digits
from .media import MAX_DURATION, MAX_PIXELS
from .models import AnalysisSnapshot, Claim, Event, Evidence, Note, User, identifier, now
from .schemas import Assignment, ClaimInput, Decision, Login, NoteInput, Register

log = logging.getLogger(__name__)
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_BYTES", str(12 * 1024**2)))
MAX_VIDEO_UPLOAD = 200_000_000
VIDEO_EXTENSIONS = {
    ".avi": "video/x-msvideo",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}
seed_lock = threading.Lock()
analysis_progress_lock = threading.Lock()
analysis_progress: dict[str, dict] = {}
ANALYSIS_PROGRESS_AGENTS = {
    "intake": workflow.INTAKE,
    "evidence": workflow.EVIDENCE,
    "voice": workflow.VOICE,
    "fraud": workflow.FRAUD,
    "network": workflow.NETWORK,
    "risk": workflow.RISK,
    "evaluate": workflow.LOOP,
    "continuity": workflow.CONTINUITY,
    "decision": workflow.DECISION,
}
CLAIM_FIELDS = ("id", "customer_id", "claim_title", "claimant", "phone", "address", "vehicle", "repair_shop", "incident_type",
                "location", "amount", "description", "injury", "status", "assigned_to", "demo", "created_at", "updated_at")
DECISIONS = {"Approve": "closed", "Escalate": "escalated", "SIU Investigation": "investigating", "Manual Review": "manual_review"}


def _record_analysis_event(run: dict, message: str, *, agent: str | None = None, state: str) -> None:
    run["events"].append({
        "id": identifier(),
        "created_at": datetime.now(UTC).isoformat(),
        "agent": agent,
        "state": state,
        "message": message,
    })
    del run["events"][:-80]


def _begin_analysis_progress(claim_id: str) -> str:
    run_id = identifier()
    run = {
        "run_id": run_id,
        "status": "running",
        "current_agent": None,
        "failed_agent": None,
        "completed_agents": [],
        "events": [],
    }
    _record_analysis_event(run, "Analysis request accepted; preparing claim context.", state="info")
    with analysis_progress_lock:
        analysis_progress[claim_id] = run
        if len(analysis_progress) > 200:
            oldest = next(iter(analysis_progress))
            if oldest != claim_id:
                del analysis_progress[oldest]
    return run_id


def _update_analysis_progress(claim_id: str, run_id: str, step: str, state: str) -> None:
    agent = ANALYSIS_PROGRESS_AGENTS.get(step)
    if agent is None:
        return
    with analysis_progress_lock:
        run = analysis_progress.get(claim_id)
        if not run or run["run_id"] != run_id or run["status"] != "running":
            return
        if state == "started":
            run["current_agent"] = agent
            message = f"{agent} started."
        elif state == "completed":
            run["current_agent"] = None
            if agent not in run["completed_agents"]:
                run["completed_agents"].append(agent)
            message = f"{agent} completed."
        else:
            return
        _record_analysis_event(run, message, agent=agent, state=state)


def _finish_analysis_progress(claim_id: str, run_id: str, status: str, message: str) -> None:
    with analysis_progress_lock:
        run = analysis_progress.get(claim_id)
        if not run or run["run_id"] != run_id:
            return
        run["status"] = status
        run["failed_agent"] = run["current_agent"] if status == "failed" else None
        run["current_agent"] = None
        _record_analysis_event(
            run,
            message,
            agent=run["failed_agent"],
            state=status,
        )


def _analysis_progress_snapshot(claim_id: str) -> dict:
    with analysis_progress_lock:
        run = analysis_progress.get(claim_id)
        if not run:
            return {
                "status": "idle",
                "current_agent": None,
                "failed_agent": None,
                "completed_agents": [],
                "events": [],
            }
        return {
            "status": run["status"],
            "current_agent": run["current_agent"],
            "failed_agent": run["failed_agent"],
            "completed_agents": list(run["completed_agents"]),
            "events": [dict(event) for event in run["events"]],
        }


class RequestSize:
    """Bound streamed requests before the multipart parser can spool oversized bodies."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        is_video_upload = scope["path"].startswith("/api/claims/") and scope["path"].endswith("/video")
        cap = (MAX_VIDEO_UPLOAD if is_video_upload else MAX_UPLOAD) + 64 * 1024
        length = Headers(scope=scope).get("content-length", "")
        if length.isdigit() and int(length) > cap:
            return await JSONResponse({"detail": "Request is too large"}, 413)(scope, receive, send)
        consumed = 0

        async def bounded():
            nonlocal consumed
            msg = await receive()
            consumed += len(msg.get("body", b""))
            if consumed > cap:
                raise HTTPException(413, "Request is too large")
            return msg

        return await self.app(scope, bounded, send)


@asynccontextmanager
async def lifespan(_):
    Base.metadata.create_all(engine)
    ensure_claim_title_column(engine)
    signing_key()
    yield


app = FastAPI(title="ClaimShield AI", version="1.0.0", lifespan=lifespan)
app.include_router(concierge_router)
app.add_middleware(RequestSize)
app.add_middleware(CORSMiddleware,
                   allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"],
                   expose_headers=["X-Total-Count"])


@app.exception_handler(RequestValidationError)
async def validation_error(_request, exc):
    # FastAPI's full input field can contain an entire password or uploaded claim narrative.
    errors = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


def fields(row, keys):
    values = {k: getattr(row, k) for k in keys}
    return {k: v.replace(tzinfo=UTC).isoformat() if isinstance(v, datetime) and v.tzinfo is None else v
            for k, v in values.items()}


def public_evidence(row):
    return fields(row, ("id", "name", "mime", "size", "sha256", "created_at"))


def portfolio(user):
    filters = [Claim.demo == user.demo]
    if user.role == "customer":
        filters.append(Claim.customer_id == user.id)
    return filters


def graph_records(db, user):
    claims = db.scalars(
        select(Claim).where(*portfolio(user)).order_by(Claim.created_at, Claim.id)
    ).all()
    user_ids = {claim.customer_id for claim in claims}
    user_ids.update(claim.assigned_to for claim in claims if claim.assigned_to)
    users = {}
    if user_ids:
        users = {
            row.id: row
            for row in db.scalars(select(User).where(User.id.in_(user_ids))).all()
        }
    return claims, users


def graph_scope(user):
    return "demo" if user.demo else "operations"


def lookup(db, user, claim_id):
    row = db.scalar(select(Claim).where(Claim.id == claim_id, *portfolio(user)))
    if row is None:
        raise HTTPException(404, "Claim not found")
    return row


def child_rows(db, model, claim_id):
    return db.scalars(select(model).where(model.claim_id == claim_id).order_by(model.created_at, model.id)).all()


def claim_row(row, user):
    result = (row.analysis or {}) if user.role != "customer" else {}
    return {**fields(row, CLAIM_FIELDS), **{key: result.get(key) for key in ("score", "level", "recommendation")}}


def claim_detail(db, row, user):
    staff = user.role != "customer"
    events = child_rows(db, Event, row.id)
    history = [fields(e, ("id", "created_at", "actor", "action", "detail")) for e in events] if staff else [
        {**fields(e, ("id", "created_at", "action")), "actor": "Claims team", "detail": ""}
        for e in events if e.action in {"submitted", "evidence_uploaded", "decision"}]
    if staff:
        ids = set(db.scalars(select(AnalysisSnapshot.id).where(AnalysisSnapshot.claim_id == row.id)))
        for item in history:
            if item["id"] in ids:
                item["report_id"] = item["id"]
    return {**claim_row(row, user), "analysis": row.analysis if staff else None,
            "evidence": [public_evidence(e) for e in child_rows(db, Evidence, row.id)],
            "history": history, "notes": [fields(n, ("id", "author", "body", "created_at"))
                                          for n in child_rows(db, Note, row.id)] if staff else []}


def add_event(db, row, user, action, detail):
    row.updated_at = now()
    db.add(Event(claim_id=row.id, actor=user.name, action=action, detail=detail))


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/auth/register", status_code=201)
def register(payload: Register, db: Session = Depends(get_db)):
    # Reserve the synthetic namespace so public sign-up cannot claim a demo identity.
    if payload.email.endswith(".invalid"):
        raise HTTPException(422, "This email domain is reserved for the demo")
    user = User(name=payload.name, email=payload.email, password_hash=password_hash(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, "Account already exists") from None
    return session_info(user)


@app.post("/api/auth/login")
def login(payload: Login, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or user.demo or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Invalid credentials")
    return session_info(user)


def project_safely():
    from .seed import project_demo
    try:
        project_demo()
    except Exception:
        log.exception("Demo projection unavailable; authorized claim reads can retry projection")


@app.post("/api/auth/demo")
def demo(tasks: BackgroundTasks, db: Session = Depends(get_db)):
    if not demo_enabled():
        raise HTTPException(403, "Demo mode is disabled")
    from .seed import seed_demo
    with seed_lock:
        seed_demo(db)
        user = db.get(User, "demo-workspace-manager")
        if user is None:
            user = User(id="demo-workspace-manager", name="Demo Manager", email="demo-manager@claimshield.invalid",
                        role="manager", password_hash="!", demo=True)
            db.add(user)
            db.commit()
    tasks.add_task(project_safely)
    return session_info(user)


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return user_info(user)


@app.get("/api/investigators")
def investigators(user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return [user_info(u) for u in db.scalars(select(User).where(User.demo == user.demo, User.role == "investigator")
                                              .order_by(User.name))]


@app.post("/api/claims", status_code=201)
def create_claim(payload: ClaimInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role == "customer":
        if payload.customer_email is not None:
            raise HTTPException(403, "Customers can file only for their own account")
        customer_id = user.id
    elif payload.customer_email:
        customer_id = db.scalar(select(User.id).where(User.email == payload.customer_email,
                                User.role == "customer", User.demo == user.demo))
        if customer_id is None:
            raise HTTPException(422, "Customer email was not found in this workspace")
    else:
        # Distinct people can share a name. Create an unclaimed contact unless staff identify a specific account.
        customer_id = identifier()
        db.add(User(id=customer_id, email=f"contact-{customer_id}@claimshield.invalid", name=payload.claimant,
                    role="customer", password_hash="!", demo=user.demo))
        db.flush()
    row = Claim(**payload.model_dump(exclude={"customer_email"}), customer_id=customer_id, demo=user.demo)
    db.add(row)
    db.flush()
    add_event(db, row, user, "submitted", "Claim submitted for intake.")
    db.commit()
    try:
        sync_claim(db, row)
    except Exception:
        log.warning("Claim %s saved. Projection will retry on graph/search access.", row.id, exc_info=True)
    return claim_detail(db, row, user)


def list_rows(db, user, filters, q, offset, limit, prioritize_images=False):
    stmt = select(Claim).where(*portfolio(user), *filters)
    if q and q.strip():
        stmt = stmt.where(or_(*(col.icontains(q.strip(), autoescape=True) for col in
                               (Claim.id, Claim.claim_title, Claim.claimant, Claim.incident_type,
                                Claim.location, Claim.vehicle))))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    ordering = [Claim.updated_at.desc(), Claim.id]
    if prioritize_images:
        has_image = exists(
            select(Evidence.id).where(
                Evidence.claim_id == Claim.id,
                Evidence.mime.like("image/%"),
            )
        )
        ordering.insert(0, has_image.desc())
    rows = db.scalars(stmt.order_by(*ordering).offset(offset).limit(limit))
    return JSONResponse([claim_row(r, user) for r in rows], headers={"X-Total-Count": str(total)})


def selection(status, level, assigned_to, user):
    filters = []
    if status:
        filters.append(Claim.status != "closed" if status == "open" else Claim.status == status)
    if level:
        if user.role == "customer":
            raise HTTPException(403, "Staff access required")
        filters.append(Claim.analysis["level"].as_string() == level)
    if assigned_to:
        filters.append(Claim.assigned_to == assigned_to)
    return filters


@app.get("/api/claims")
def claims(q: str = Query("", max_length=250), status: str = "", level: str = "", assigned_to: str = "",
           offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    return list_rows(db, user, selection(status, level, assigned_to, user), q, offset, limit,
                     prioritize_images=True)


@app.get("/api/claims/{claim_id}")
def detail(claim_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return claim_detail(db, lookup(db, user, claim_id), user)


@app.delete("/api/claims/{claim_id}", status_code=204)
def delete_claim(claim_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = lookup(db, user, claim_id)
    if user.role == "customer" and (row.status != "submitted" or row.analysis):
        raise HTTPException(409, "Customers can delete only their unreviewed submitted claims")

    evidence = db.scalars(select(Evidence).where(Evidence.claim_id == row.id)).all()
    upload_root = (DATA_DIR / "uploads").resolve()
    files = []
    for item in evidence:
        path = Path(item.path).resolve()
        if path.parent != upload_root:
            continue
        references = db.scalar(
            select(func.count()).select_from(Evidence).where(Evidence.path == item.path)
        )
        if references == 1:
            files.append(path)

    try:
        semantic.delete_claim(row.id)
    except Exception as exc:
        log.exception("Could not remove projections for claim %s", row.id)
        raise HTTPException(503, "Claim could not be deleted because its search or graph index is unavailable") from exc

    try:
        for model in (AnalysisSnapshot, Evidence, Note, Event):
            db.execute(delete(model).where(model.claim_id == row.id))
        db.delete(row)
        db.commit()
    except Exception:
        db.rollback()
        raise

    failures = 0
    for path in files:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            failures += 1
            log.exception("Could not remove an uploaded file for claim %s", row.id)
    if failures:
        raise HTTPException(500, "Claim was deleted, but some uploaded evidence files could not be removed")
    return Response(status_code=204)


def validate_file(raw, supplied_mime):
    if not raw:
        raise HTTPException(422, "File is empty")
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "File exceeds the upload limit")
    mime = supplied_mime.split(";")[0].lower()
    try:
        if mime in {"image/png", "image/jpeg", "image/webp"}:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as img:
                    if (img.width * img.height > MAX_PIXELS or Image.MIME.get(img.format) != mime
                            or getattr(img, "n_frames", 1) != 1):
                        raise ValueError
                    img.verify()
            return mime
        if mime in {"audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/flac", "audio/x-flac"}:
            info = soundfile.info(io.BytesIO(raw))
            formats = {"WAV": "audio/wav", "WAVEX": "audio/wav", "MP3": "audio/mpeg", "FLAC": "audio/flac"}
            actual = formats.get(info.format)
            expected = {"audio/x-wav": "audio/wav", "audio/wave": "audio/wav", "audio/x-flac": "audio/flac"}.get(mime, mime)
            if actual != expected or not 0 < info.duration <= MAX_DURATION:
                raise ValueError
            return actual
        if mime == "application/pdf":
            doc = PdfReader(io.BytesIO(raw), strict=True)
            if doc.is_encrypted or not 1 <= len(doc.pages) <= 50:
                raise ValueError
            return mime
        if mime == "text/plain":
            decoded = raw.decode("utf-8-sig")
            if not decoded.strip() or any(ord(c) < 32 and c not in "\n\t\r" for c in decoded):
                raise ValueError
            return mime
    except Exception:
        raise HTTPException(422, "File contents are invalid for this type or exceed processing limits") from None
    raise HTTPException(415, "Upload JPEG, PNG, WebP, PDF, UTF-8 text, WAV, FLAC or MP3")


@app.post("/api/claims/{claim_id}/evidence", status_code=201)
@app.post("/api/evidence/{claim_id}", status_code=201, include_in_schema=False)
def upload(claim_id: str, file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = lookup(db, user, claim_id)
    raw = file.file.read(MAX_UPLOAD + 1)
    mime = validate_file(raw, file.content_type or "")
    name = Path((file.filename or "evidence").replace("\\", "/")).name
    name = "".join(c for c in name if c.isprintable()).strip()[:200] or "evidence"
    eid = identifier()
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "text/plain": ".txt",
           "application/pdf": ".pdf", "audio/wav": ".wav", "audio/flac": ".flac", "audio/mpeg": ".mp3"}[mime]
    folder = DATA_DIR / "uploads"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / (eid + ext)
    obj = Evidence(id=eid, claim_id=row.id, name=name, path=str(path), mime=mime,
                   sha256=hashlib.sha256(raw).hexdigest(), size=len(raw))
    try:
        with path.open("xb") as fd:
            fd.write(raw)
        db.add(obj)
        add_event(db, row, user, "evidence_uploaded", f"Uploaded {name}.")
        db.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return public_evidence(obj)


@app.post("/api/claims/{claim_id}/video", status_code=201)
async def upload_video(
    claim_id: str,
    request: Request,
    filename: str = Query(min_length=1, max_length=200),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    row = lookup(db, user, claim_id)
    safe_name = Path(filename.replace("\\", "/")).name
    mime = VIDEO_EXTENSIONS.get(Path(safe_name).suffix.lower())
    if not mime:
        raise HTTPException(415, "Upload an MP4, M4V, MOV, WebM, AVI, or MKV video")
    supplied_mime = request.headers.get("content-type", "").split(";", 1)[0].lower()
    allowed_mimes = {
        "video/mp4": {"video/mp4", "video/x-m4v"},
        "video/quicktime": {"video/quicktime"},
        "video/webm": {"video/webm"},
        "video/x-msvideo": {"video/x-msvideo", "video/avi"},
        "video/x-matroska": {"video/x-matroska", "application/x-matroska"},
    }
    if supplied_mime not in {"", "application/octet-stream", *allowed_mimes[mime]}:
        raise HTTPException(415, "Video file type does not match its filename")

    safe_name = "".join(char for char in safe_name if char.isprintable()).strip()[:200]
    if not safe_name:
        raise HTTPException(422, "A video filename is required")
    eid = identifier()
    folder = DATA_DIR / "uploads"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / (eid + Path(safe_name).suffix.lower())
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("xb") as target:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_VIDEO_UPLOAD:
                    raise HTTPException(413, "Video exceeds the 200 MB upload limit")
                digest.update(chunk)
                target.write(chunk)
        if not size:
            raise HTTPException(422, "Video file is empty")
        try:
            media.validate_video(path)
        except Exception as exc:
            raise HTTPException(
                422,
                "Video must contain a readable video track, be at least 360x360 pixels, and be no longer than two hours",
            ) from exc
        obj = Evidence(
            id=eid,
            claim_id=row.id,
            name=safe_name,
            path=str(path),
            mime=mime,
            sha256=digest.hexdigest(),
            size=size,
        )
        db.add(obj)
        add_event(db, row, user, "evidence_uploaded", f"Uploaded video {safe_name}.")
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    return public_evidence(obj)


@app.get("/api/evidence/{evidence_id}/content")
def evidence_file(evidence_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    obj = db.get(Evidence, evidence_id)
    if obj is None:
        raise HTTPException(404, "Evidence not found")
    lookup(db, user, obj.claim_id)
    if not Path(obj.path).is_file():
        raise HTTPException(404, "Evidence file unavailable")
    return FileResponse(obj.path, media_type=obj.mime, filename=obj.name, headers={"X-Content-Type-Options": "nosniff",
                                                                                 "Cache-Control": "private, no-store"})


@app.get("/api/evidence/{evidence_id}/preview")
def evidence_preview(
    evidence_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    obj = db.get(Evidence, evidence_id)
    if obj is None:
        raise HTTPException(404, "Evidence not found")
    lookup(db, user, obj.claim_id)
    if not Path(obj.path).is_file():
        raise HTTPException(404, "Evidence file unavailable")
    if not (obj.mime.startswith("image/") or obj.mime.startswith("video/")):
        raise HTTPException(415, "Only image and video evidence has a visual preview")
    try:
        thumbnail = media.create_preview(Path(obj.path), obj.mime)
    except (OSError, ValueError, media.av.FFmpegError) as exc:
        log.warning("Evidence %s preview failed (%s)", evidence_id, type(exc).__name__)
        raise HTTPException(422, "A visual preview could not be generated for this evidence") from exc
    return Response(
        content=thumbnail,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


def claim_docs(db, row):
    docs = [{"id": n.id, "text": n.body, "kind": "note"} for n in child_rows(db, Note, row.id)]
    docs.extend({"id": e.id, "text": e.detail, "kind": "history"}
                for e in child_rows(db, Event, row.id) if e.action in {"assigned", "decision"})
    for a in (row.analysis or {}).get("artifacts", []):
        if a.get("text"):
            docs.append({"id": a["id"], "text": a["text"], "kind": a.get("kind") or "document"})
    return docs


def projection_row(row):
    return {**fields(row, CLAIM_FIELDS), "analysis": row.analysis}


def sync_claim(db, row):
    body = projection_row(row)
    semantic.index_claim(body, claim_docs(db, row))
    if semantic.neo4j_enabled():
        semantic.sync_graph(body, row.assigned_to or "")


@app.get("/api/graph", tags=["graph"])
def full_graph(fraud_only: bool = False, limit: int = Query(default=300, ge=1, le=5000),
               user: User = Depends(require_staff), db: Session = Depends(get_db)):
    claims, users = graph_records(db, user)
    return graph_store.build_graph(
        claims, users, graph_scope(user), fraud_only=fraud_only, limit=limit
    )


@app.get("/api/graph/rings", tags=["graph"])
def graph_rings(user: User = Depends(require_staff), db: Session = Depends(get_db)):
    claims, users = graph_records(db, user)
    return graph_store.detect_fraud_rings(claims, users, graph_scope(user))


@app.get("/api/graph/ring/{ring_id}", tags=["graph"])
def graph_ring(ring_id: str, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    claims, users = graph_records(db, user)
    result = graph_store.build_graph(claims, users, graph_scope(user), ring_id=ring_id)
    if result is None:
        raise HTTPException(404, "Fraud ring not found")
    return result


@app.get("/api/graph/claim/{claim_id}", tags=["graph"])
def graph_claim(claim_id: str, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    row = lookup(db, user, claim_id)
    claims, users = graph_records(db, user)
    result = graph_store.graph_for_claim(claims, users, graph_scope(user), row.id)
    if result is None:
        raise HTTPException(404, "Claim graph not found")
    return result


@app.get("/api/claims/{claim_id}/graph")
@app.get("/api/graph/{claim_id}", tags=["graph"])
def graph(claim_id: str, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return graph_claim(claim_id, user, db)


@app.get("/api/claims/{claim_id}/search")
@app.get("/api/copilot/{claim_id}/search", tags=["copilot"])
def search(claim_id: str, q: str = Query(min_length=1, max_length=1000),
           user: User = Depends(require_staff), db: Session = Depends(get_db)):
    row = lookup(db, user, claim_id)
    if not q.strip():
        raise HTTPException(422, "Enter a search query")
    try:
        semantic.index_claim(projection_row(row), claim_docs(db, row))
        return semantic.search_claim(row.id, q)
    except Exception:
        log.exception("Semantic search failed for %s", claim_id)
        raise HTTPException(503, "Semantic search unavailable. Retry after the index is ready.") from None


def related_context(db, row, evidence):
    conditions = [Claim.customer_id == row.customer_id]
    if phone := phone_digits(row.phone):
        conditions.append(func.phone_digits(Claim.phone) == phone)
    for key in ["address", "vehicle", "repair_shop"]:
        if value := normalized_text(getattr(row, key)):
            conditions.append(func.normalized_text(getattr(Claim, key)) == value)
    candidates = db.scalars(select(Claim).where(Claim.id != row.id, Claim.demo == row.demo, or_(*conditions)))
    previous = [fields(c, ("id", "customer_id", "vehicle", "phone", "address", "repair_shop",
                           "amount", "incident_type", "description")) for c in candidates]
    matches = defaultdict(set)
    for digest, other_id in db.execute(select(Evidence.sha256, Claim.id).join(Claim).where(
            Claim.demo == row.demo, Claim.id != row.id, Evidence.sha256.in_([e["sha256"] for e in evidence]))):
        matches[digest].add(other_id)
    duplicates = [f"{e['sha256']} · {e['name']} also attached to {', '.join(sorted(matches[e['sha256']]))}"
                  for e in evidence if e["sha256"] in matches]
    return {"previous_claims": previous, "duplicate_evidence": duplicates,
            "notes": [n.body for n in child_rows(db, Note, row.id)],
            "history": [f"{e.created_at.date()} · {e.action}: {e.detail}" for e in child_rows(db, Event, row.id)]}


@app.get("/api/claims/{claim_id}/analysis-progress")
def get_analysis_progress(
    claim_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    lookup(db, user, claim_id)
    return _analysis_progress_snapshot(claim_id)


@app.post("/api/claims/{claim_id}/analyze")
def analyze(claim_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = lookup(db, user, claim_id)
    evidence = [fields(e, ("id", "name", "path", "mime", "sha256")) for e in child_rows(db, Evidence, row.id)]
    context = related_context(db, row, evidence)
    context["cached_video_artifacts"] = {
        artifact["id"]: artifact
        for artifact in (row.analysis or {}).get("artifacts", [])
        if artifact.get("kind") == "video" and artifact.get("ready") and artifact.get("sha256")
    }
    body, documents, revision = projection_row(row), claim_docs(db, row), row.updated_at
    # Release the SQLite read transaction during model calls. Reject stale writes on return.
    db.commit()
    graph_claims, graph_users = graph_records(db, user)
    context["graph"] = graph_store.graph_for_claim(
        graph_claims, graph_users, graph_scope(user), claim_id
    )
    if semantic.neo4j_enabled():
        try:
            semantic.sync_graph(body, body["assigned_to"] or "")
        except Exception:
            log.warning("Neo4j projection unavailable for %s.", claim_id, exc_info=True)
    try:
        semantic.index_claim(body, documents)
        context["semantic_matches"] = semantic.search_claim(claim_id, body["description"][:1000])
    except Exception:
        log.warning("Retrieval unavailable for %s. Using the source file.", claim_id, exc_info=True)
    run_id = _begin_analysis_progress(claim_id)
    try:
        result = workflow.analyze(
            body,
            evidence,
            context,
            lambda step, state: _update_analysis_progress(claim_id, run_id, step, state),
        )
        saved = db.execute(update(Claim).where(Claim.id == claim_id, Claim.updated_at == revision)
                           .values(analysis=result, updated_at=now()))
        if saved.rowcount != 1:
            db.rollback()
            raise HTTPException(409, "The file changed during analysis. Run again to use its latest evidence.")
        if body.get("analysis") and not db.scalar(select(AnalysisSnapshot.id).where(
                AnalysisSnapshot.claim_id == claim_id).limit(1)):
            # Preserve the last available report when upgrading an existing SQLite portfolio.
            archived = identifier()
            db.add(Event(id=archived, claim_id=claim_id, actor="ClaimShield", action="analysis_archived",
                         detail="Preserved the previous analysis before re-evaluation.", created_at=revision))
            db.add(AnalysisSnapshot(id=archived, claim_id=claim_id, result=body["analysis"], created_at=revision))
        event_id = identifier()
        db.add(Event(id=event_id, claim_id=claim_id, actor=user.name, action="analysis_complete",
                     detail=f"Risk {result['score']}/100 ({result['level']}); recommendation: {result['recommendation']}."))
        db.add(AnalysisSnapshot(id=event_id, claim_id=claim_id, result=result))
        db.commit()
    except HTTPException as exc:
        db.rollback()
        _finish_analysis_progress(
            claim_id,
            run_id,
            "failed",
            "Claim changed during analysis; rerun against the latest evidence."
            if exc.status_code == 409
            else "Analysis stopped; claim data was preserved.",
        )
        raise
    except Exception:
        db.rollback()
        log.exception("Claim analysis failed for %s", row.id)
        _finish_analysis_progress(
            claim_id, run_id, "failed", "Analysis failed; existing claim evidence was preserved."
        )
        raise HTTPException(503, "Analysis is unavailable. Your evidence and claim have been preserved.") from None
    _finish_analysis_progress(claim_id, run_id, "completed", "Analysis results saved to the claim.")
    try:
        semantic.index_claim({**body, "analysis": result}, claim_docs(db, row))
    except Exception:
        log.warning("Analysis saved; semantic indexing will retry on search.", exc_info=True)
    return result if user.role != "customer" else {"claim_id": claim_id, "status": "analysis_complete"}


@app.post("/api/claims/{claim_id}/speech")
def claim_speech(
    claim_id: str,
    user: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    row = lookup(db, user, claim_id)
    summary = (row.analysis or {}).get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise HTTPException(409, "Run claim analysis before generating spoken summary")
    try:
        audio = elevenlabs.synthesize_speech(summary)
    except elevenlabs.ElevenLabsError as exc:
        log.warning("ElevenLabs summary speech failed for claim %s: %s", claim_id, exc)
        raise HTTPException(503, str(exc)) from exc
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/claims/{claim_id}/notes", status_code=201)
@app.post("/api/investigation/{claim_id}/notes", status_code=201, tags=["investigation"])
def note(claim_id: str, payload: NoteInput, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    row = lookup(db, user, claim_id)
    entry = Note(claim_id=row.id, author=user.name, body=payload.body)
    db.add(entry)
    add_event(db, row, user, "note_added", payload.body)
    db.commit()
    try:
        semantic.index_claim(projection_row(row), claim_docs(db, row))
    except Exception:
        log.warning("Note saved; semantic indexing will retry on search.", exc_info=True)
    return fields(entry, ("id", "body", "author", "created_at"))


@app.post("/api/claims/{claim_id}/assign")
def assign(claim_id: str, payload: Assignment, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    if user.role not in {"adjuster", "manager"}:
        raise HTTPException(403, "Only adjusters and managers may assign investigations")
    row = lookup(db, user, claim_id)
    target = db.get(User, payload.investigator_id)
    if target is None or target.demo != user.demo or target.role != "investigator":
        raise HTTPException(422, "Choose an investigator in this workspace")
    row.assigned_to = target.id
    row.status = "investigating"
    add_event(db, row, user, "assigned", f"Investigation assigned to {target.name}.")
    db.commit()
    try:
        if semantic.neo4j_enabled():
            semantic.sync_graph(projection_row(row), target.id)
    except Exception:
        log.warning("Assignment saved; graph projection will retry on access.", exc_info=True)
    return claim_row(row, user)


@app.post("/api/claims/{claim_id}/decision")
def decision(claim_id: str, payload: Decision, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    if payload.decision == "Approve" and user.role == "investigator":
        raise HTTPException(403, "Only an adjuster or manager may approve a claim")
    row = lookup(db, user, claim_id)
    row.status = DECISIONS[payload.decision]
    add_event(db, row, user, "decision", f"{payload.decision}: {payload.reason}")
    db.commit()
    return claim_row(row, user)


@app.get("/api/copilot/{claim_id}/reports/{report_id}", tags=["copilot"])
def archived_report(claim_id: str, report_id: str, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    lookup(db, user, claim_id)
    snapshot = db.get(AnalysisSnapshot, report_id)
    if snapshot is None or snapshot.claim_id != claim_id:
        raise HTTPException(404, "Saved analysis not found")
    return snapshot.result


@app.get("/api/claims/{claim_id}/report")
@app.get("/api/copilot/{claim_id}/report", tags=["copilot"])
def report(claim_id: str, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return claim_detail(db, lookup(db, user, claim_id), user)


@app.get("/api/fraud/alerts")
def alerts(q: str = Query("", max_length=250), status: str = "", level: str = "", assigned_to: str = "",
          offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
           user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return list_rows(db, user, [Claim.analysis["level"].as_string().in_(["High", "Critical"]), *selection(status, level, assigned_to, user)], q, offset, limit)


def in_queue():
    return Claim.status.in_(["in_review", "manual_review", "investigating", "escalated"])


@app.get("/api/investigation/queue")
def queue(q: str = Query("", max_length=250), status: str = "", level: str = "", assigned_to: str = "",
          offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
          user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return list_rows(db, user, [in_queue(), *selection(status, level, assigned_to, user)], q, offset, limit)


@app.get("/api/dashboard")
@app.get("/api/dashboard/overview", tags=["dashboard"])
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    staff = user.role != "customer"
    levels = {name: 0 for name in ("Low", "Medium", "High", "Critical")}
    statuses = Counter()
    today = datetime.now(UTC).date()
    days = {today - timedelta(days=i): {"submitted": 0, "closed": 0} for i in range(29, -1, -1)}
    rows = db.execute(select(Claim.created_at, Claim.status, Claim.analysis["level"].as_string()).where(*portfolio(user)))
    for created, status, level in rows:
        statuses[status] += 1
        if created.date() in days:
            days[created.date()]["submitted"] += 1
        if staff and level in levels:
            levels[level] += 1
    closures = db.execute(select(func.date(Event.created_at), func.count()).join(Claim)
                          .where(*portfolio(user), Event.action == "decision", Event.created_at >= min(days),
                                 or_(Event.detail.startswith("Approve:"), Event.detail.startswith("Closed after ")))
                          .group_by(func.date(Event.created_at)))
    for day, count in closures:
        if date.fromisoformat(day) in days:
            days[date.fromisoformat(day)]["closed"] = count
    total, closed, analyzed = sum(statuses.values()), statuses["closed"], sum(levels.values())
    return {"open_claims": total - closed, "closed_claims": closed, "total_claims": total,
            "fraud_alerts": levels["High"] + levels["Critical"], "risk_levels": levels,
            "investigation_queue": sum(statuses[s] for s in ("in_review", "manual_review", "investigating", "escalated")),
            "total_analyzed": analyzed, "unknown": total - analyzed,
            "activity": [{"date": day.isoformat(), **counts} for day, counts in days.items()]}
