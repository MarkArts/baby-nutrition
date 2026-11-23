"""Little Plate: nutrition check-ins for babies and young children from meal photos."""
import io
import logging
import os
import secrets
from datetime import date

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import BackgroundTasks, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageOps
from sqlalchemy import select
from starlette.middleware.sessions import SessionMiddleware

from . import ai
from .db import Analysis, Child, Photo, SessionLocal, User, init_db
from .nutrition import (
    BAND_LABELS, MACROS, MAX_AGE_MONTHS, MILK_LABELS, MIN_AGE_MONTHS, age_in_months,
    age_label, band, compare, fmt, milk_nutrients, milk_volumes, references, sum_foods,
)

log = logging.getLogger("littleplate")
logging.basicConfig(level=logging.INFO)

BASE = os.path.dirname(__file__)
APP_NAME = os.environ.get("APP_NAME", "Little Plate")
MAX_PHOTOS = 6
MAX_PHOTO_BYTES = 15 * 1024 * 1024

app = FastAPI(title=APP_NAME)
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("SECRET_KEY") or secrets.token_urlsafe(32),
    session_cookie="lp_session",
    max_age=60 * 60 * 24 * 30,
    same_site="lax",
    https_only=os.environ.get("COOKIE_SECURE", "true").lower() == "true",
)
app.mount("/static", StaticFiles(directory=os.path.join(BASE, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE, "templates"))
templates.env.globals.update(app_name=APP_NAME, age_label=age_label, band_labels=BAND_LABELS,
                             milk_labels=MILK_LABELS, macros=MACROS)
templates.env.filters["n"] = fmt
hasher = PasswordHasher()


@app.on_event("startup")
def startup() -> None:
    init_db()


# --- helpers -----------------------------------------------------------------

def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    ctx.setdefault("user_email", request.session.get("email"))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def current_user(request: Request, db) -> User | None:
    uid = request.session.get("uid")
    return db.get(User, uid) if uid else None


def own_child(db, user: User, child_id: int) -> Child | None:
    child = db.get(Child, child_id)
    return child if child and child.user_id == user.id else None


def own_analysis(db, user: User, analysis_id: int) -> Analysis | None:
    a = db.get(Analysis, analysis_id)
    return a if a and a.child.user_id == user.id else None


def login_required(request: Request):
    return redirect("/login?next=" + request.url.path)


def prepare_image(raw: bytes) -> bytes:
    """Fix rotation, shrink to max 1568 px and re-encode as JPEG (also strips EXIF/GPS)."""
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((1568, 1568))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


# --- public pages -------------------------------------------------------------

@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return render(request, "landing.html")
        today = date.today()
        children = [
            {"child": c, "months": age_in_months(c.birth_date, today),
             "last": c.analyses[0] if c.analyses else None}
            for c in user.children
        ]
        return render(request, "home.html", children=children)


@app.get("/register", response_class=HTMLResponse)
def register_form(request: Request):
    return render(request, "auth.html", mode="register")


@app.post("/register")
def register(request: Request, email: str = Form(...), password: str = Form(...)):
    email = email.strip().lower()
    if "@" not in email or len(email) > 320:
        return render(request, "auth.html", 400, mode="register", error="Please enter a valid email.", email=email)
    if len(password) < 8:
        return render(request, "auth.html", 400, mode="register",
                      error="Please use a password of at least 8 characters.", email=email)
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == email)):
            return render(request, "auth.html", 400, mode="register",
                          error="An account with this email already exists. Try logging in.", email=email)
        user = User(email=email, password_hash=hasher.hash(password))
        db.add(user)
        db.commit()
        request.session.clear()
        request.session.update(uid=user.id, email=user.email)
    return redirect("/children/new")


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/"):
    return render(request, "auth.html", mode="login", next=next)


@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), next: str = Form("/")):
    email = email.strip().lower()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        ok = False
        if user:
            try:
                ok = hasher.verify(user.password_hash, password)
            except VerifyMismatchError:
                ok = False
        if not ok:
            return render(request, "auth.html", 400, mode="login", next=next, email=email,
                          error="That email and password don't match.")
        request.session.clear()
        request.session.update(uid=user.id, email=user.email)
    if not next.startswith("/") or next.startswith("//"):
        next = "/"
    return redirect(next)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return redirect("/")


# --- children -----------------------------------------------------------------

@app.get("/children/new", response_class=HTMLResponse)
def child_form(request: Request):
    with SessionLocal() as db:
        if not current_user(request, db):
            return login_required(request)
    return render(request, "child_form.html", child=None)


def _validate_child(name: str, birth_date: str):
    name = name.strip()
    if not name:
        return None, None, "Please enter a name."
    try:
        bd = date.fromisoformat(birth_date)
    except ValueError:
        return None, None, "Please enter a valid birth date."
    if bd > date.today():
        return None, None, "The birth date can't be in the future."
    return name[:80], bd, None


@app.post("/children/new")
def child_create(request: Request, name: str = Form(...), birth_date: str = Form(...), notes: str = Form("")):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        name, bd, error = _validate_child(name, birth_date)
        if error:
            return render(request, "child_form.html", 400, child=None, error=error)
        child = Child(user_id=user.id, name=name, birth_date=bd, notes=notes.strip()[:500])
        db.add(child)
        db.commit()
        return redirect(f"/children/{child.id}")


@app.get("/children/{child_id}", response_class=HTMLResponse)
def child_page(request: Request, child_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        child = own_child(db, user, child_id)
        if not child:
            return render(request, "message.html", 404, title="Not found", text="We couldn't find that child.")
        months = age_in_months(child.birth_date, date.today())
        return render(request, "child.html", child=child, months=months,
                      in_range=MIN_AGE_MONTHS <= months <= MAX_AGE_MONTHS, analyses=child.analyses)


@app.get("/children/{child_id}/edit", response_class=HTMLResponse)
def child_edit_form(request: Request, child_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        child = own_child(db, user, child_id)
        if not child:
            return redirect("/")
        return render(request, "child_form.html", child=child)


@app.post("/children/{child_id}/edit")
def child_edit(request: Request, child_id: int, name: str = Form(...), birth_date: str = Form(...),
               notes: str = Form("")):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        child = own_child(db, user, child_id)
        if not child:
            return redirect("/")
        name, bd, error = _validate_child(name, birth_date)
        if error:
            return render(request, "child_form.html", 400, child=child, error=error)
        child.name, child.birth_date, child.notes = name, bd, notes.strip()[:500]
        db.commit()
        return redirect(f"/children/{child.id}")


@app.post("/children/{child_id}/delete")
def child_delete(request: Request, child_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        child = own_child(db, user, child_id)
        if child:
            db.delete(child)
            db.commit()
    return redirect("/")


# --- analyses -----------------------------------------------------------------

@app.get("/children/{child_id}/analyse", response_class=HTMLResponse)
def analyse_form(request: Request, child_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        child = own_child(db, user, child_id)
        if not child:
            return redirect("/")
        return render(request, "analyse.html", child=child, today=date.today().isoformat(),
                      months=age_in_months(child.birth_date, date.today()), max_photos=MAX_PHOTOS)


@app.post("/children/{child_id}/analyse")
async def analyse(request: Request, background: BackgroundTasks, child_id: int,
                  day: str = Form(...), photos: list[UploadFile] = File(...),
                  breast: str = Form("none"), formula_ml: str = Form("0"), cow_ml: str = Form("0"),
                  parent_note: str = Form("")):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        child = own_child(db, user, child_id)
        if not child:
            return redirect("/")

        def fail(msg):
            return render(request, "analyse.html", 400, child=child, today=day, error=msg,
                          months=age_in_months(child.birth_date, date.today()), max_photos=MAX_PHOTOS)

        try:
            the_day = date.fromisoformat(day)
        except ValueError:
            return fail("Please pick a valid date.")
        months = age_in_months(child.birth_date, the_day)
        if months < MIN_AGE_MONTHS or months > MAX_AGE_MONTHS:
            return fail(f"{APP_NAME} works for children from 4 months to 5 years old.")
        files = [p for p in photos if p.filename]
        if not files:
            return fail("Please add at least one photo.")
        if len(files) > MAX_PHOTOS:
            return fail(f"Please add at most {MAX_PHOTOS} photos per day.")
        images = []
        for f in files:
            raw = await f.read()
            if len(raw) > MAX_PHOTO_BYTES:
                return fail("One of the photos is too large (max 15 MB).")
            try:
                images.append(prepare_image(raw))
            except Exception:
                return fail(f"We couldn't read '{f.filename}' as a photo. Try a JPEG or PNG.")

        def to_ml(v):
            try:
                return max(0, min(3000, int(float(v or 0))))
            except ValueError:
                return 0

        milk = {"breast": breast if breast in ("none", "some", "mostly") else "none",
                "formula_ml": to_ml(formula_ml), "cow_ml": to_ml(cow_ml)}
        a = Analysis(child_id=child.id, day=the_day, age_months=months, milk=milk,
                     parent_note=parent_note.strip()[:1000], status="pending")
        a.photos = [Photo(data=img) for img in images]
        db.add(a)
        db.commit()
        background.add_task(run_analysis, a.id)
        return redirect(f"/analyses/{a.id}")


def run_analysis(analysis_id: int) -> None:
    with SessionLocal() as db:
        a = db.get(Analysis, analysis_id)
        if not a:
            return
        try:
            child = a.child
            months = a.age_months
            b = band(months)
            age_text = age_label(months)
            photos = [(p.data, p.content_type) for p in a.photos]
            rec = ai.recognise_foods(photos, age_text, child.notes, a.parent_note)
            foods = rec.get("foods", [])
            flags = rec.get("safety_flags", [])
            volumes = milk_volumes(a.milk, months)
            milk_text = ", ".join(f"{MILK_LABELS[k]} ~{v} ml" for k, v in volumes.items() if v) or "none"
            result = {"band": b, "foods": foods, "safety_flags": flags,
                      "photo_notes": rec.get("photo_notes", ""), "milk_volumes": volumes}
            if b == "first_tastes":
                result["advice"] = ai.first_tastes_advice(age_text, child.notes, foods, flags)
            else:
                food_totals = sum_foods(foods)
                milk_totals = milk_nutrients(volumes)
                totals = {k: food_totals[k] + milk_totals[k] for k in food_totals}
                rows = compare(totals, references(months))
                result.update(rows=rows, food_totals=food_totals, milk_totals=milk_totals)
                result["advice"] = ai.write_advice(age_text, BAND_LABELS[b], child.notes, foods,
                                                   rows, milk_text, flags)
            a.result, a.status, a.error = result, "done", ""
        except Exception as exc:  # show a friendly error, keep details in logs
            log.exception("analysis %s failed", analysis_id)
            a.status = "error"
            a.error = str(exc) if isinstance(exc, RuntimeError) else "Something went wrong while analysing. Please try again."
        db.commit()


@app.get("/analyses/{analysis_id}", response_class=HTMLResponse)
def analysis_page(request: Request, analysis_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        a = own_analysis(db, user, analysis_id)
        if not a:
            return render(request, "message.html", 404, title="Not found", text="We couldn't find that analysis.")
        share_url = str(request.base_url).rstrip("/") + f"/s/{a.share_token}" if a.share_token else None
        if share_url and request.headers.get("x-forwarded-proto") == "https":
            share_url = share_url.replace("http://", "https://", 1)
        return render(request, "analysis.html", a=a, child=a.child, shared=False, share_url=share_url,
                      photo_urls=[f"/photos/{p.id}" for p in a.photos])


@app.post("/analyses/{analysis_id}/retry")
def analysis_retry(request: Request, background: BackgroundTasks, analysis_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        a = own_analysis(db, user, analysis_id)
        if a and a.status == "error":
            a.status, a.error = "pending", ""
            db.commit()
            background.add_task(run_analysis, a.id)
    return redirect(f"/analyses/{analysis_id}")


@app.post("/analyses/{analysis_id}/delete")
def analysis_delete(request: Request, analysis_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        a = own_analysis(db, user, analysis_id)
        if not a:
            return redirect("/")
        child_id = a.child_id
        db.delete(a)
        db.commit()
    return redirect(f"/children/{child_id}")


@app.post("/analyses/{analysis_id}/share")
def analysis_share(request: Request, analysis_id: int, action: str = Form("on")):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        a = own_analysis(db, user, analysis_id)
        if a:
            a.share_token = secrets.token_urlsafe(16) if action == "on" else None
            db.commit()
    return redirect(f"/analyses/{analysis_id}#share")


@app.get("/photos/{photo_id}")
def photo(request: Request, photo_id: int):
    with SessionLocal() as db:
        user = current_user(request, db)
        p = db.get(Photo, photo_id)
        if not user or not p or p.analysis.child.user_id != user.id:
            return Response(status_code=404)
        return Response(p.data, media_type=p.content_type,
                        headers={"Cache-Control": "private, max-age=86400"})


# --- shared (public, read-only) ------------------------------------------------

def _shared(db, token: str) -> Analysis | None:
    if not token:
        return None
    return db.scalar(select(Analysis).where(Analysis.share_token == token))


@app.get("/s/{token}", response_class=HTMLResponse)
def shared_page(request: Request, token: str):
    with SessionLocal() as db:
        a = _shared(db, token)
        if not a or a.status != "done":
            return render(request, "message.html", 404, title="Link not available",
                          text="This shared link has been turned off or doesn't exist.")
        return render(request, "analysis.html", a=a, child=a.child, shared=True, share_url=None,
                      photo_urls=[f"/s/{token}/photos/{i}" for i in range(len(a.photos))])


@app.get("/s/{token}/photos/{index}")
def shared_photo(token: str, index: int):
    with SessionLocal() as db:
        a = _shared(db, token)
        if not a or index < 0 or index >= len(a.photos):
            return Response(status_code=404)
        p = a.photos[index]
        return Response(p.data, media_type=p.content_type, headers={"Cache-Control": "private, max-age=3600"})


# --- account --------------------------------------------------------------------

@app.get("/account", response_class=HTMLResponse)
def account(request: Request):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        return render(request, "account.html", user=user)


@app.post("/account/password")
def account_password(request: Request, current: str = Form(...), new: str = Form(...)):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        try:
            hasher.verify(user.password_hash, current)
        except VerifyMismatchError:
            return render(request, "account.html", 400, user=user, error="Your current password is not correct.")
        if len(new) < 8:
            return render(request, "account.html", 400, user=user, error="Please use at least 8 characters.")
        user.password_hash = hasher.hash(new)
        db.commit()
        return render(request, "account.html", user=user, notice="Your password has been changed.")


@app.post("/account/delete")
def account_delete(request: Request, confirm: str = Form("")):
    with SessionLocal() as db:
        user = current_user(request, db)
        if not user:
            return login_required(request)
        if confirm.strip().lower() != user.email:
            return render(request, "account.html", 400, user=user,
                          error="Type your email address exactly to confirm deleting your account.")
        db.delete(user)
        db.commit()
    request.session.clear()
    return render(request, "message.html", title="Account deleted",
                  text="Your account, children and all analyses and photos have been deleted.")


@app.get("/about", response_class=HTMLResponse)
def about(request: Request):
    return render(request, "about.html")
