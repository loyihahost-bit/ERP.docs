"""Veb-ilova: video tashlanadi -> darhol yuklanadi va to'liq AI tahlili boshlanadi -> natija sahifasi + JSON API.

    .venv/bin/python web/app.py        # http://127.0.0.1:5000
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, abort, jsonify, redirect, render_template, request, send_from_directory, url_for
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vca.config import ALLOWED_EXTENSIONS, ALLOWED_TRANSCRIPT_EXTENSIONS, SUPPORTED_LANGUAGES, Settings  # noqa: E402
from vca.llm import LLMError  # noqa: E402
from vca.pipeline import analyze  # noqa: E402
from vca.transcript import parse_transcript  # noqa: E402
from vca.video import VideoError, fmt_ts  # noqa: E402

RUNS = ROOT / "results" / "web"
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(Settings().max_video_mb * 1_048_576) + 5_000_000
app.jinja_env.filters["ts"] = fmt_ts
JOBS: dict[str, dict] = {}
_LAUNCH_LOCK = threading.Lock()
# Bir vaqtda nechta AI tahlili ishlaydi. Bepul Groq tarifining minutlik limitlari umumiy: parallel
# tahlillar bir-birini kuttirib, limit xatosiga olib keladi. Qolganlari "Navbatda" turadi.
AI_SLOTS = threading.BoundedSemaphore(max(1, int(os.getenv("VCA_WEB_PARALLEL", "1"))))
SPEECH_LANGS = ("uz", "ru", "en", "auto")


def _safe_name(filename: str, default_stem: str) -> str:
    """Xavfsiz fayl nomi, kengaytma saqlanadi.

    secure_filename lotin bo'lmagan harflarni olib tashlaydi: 'видео.mp4' -> 'mp4' (kengaytma
    yo'qolib, video "qo'llab-quvvatlanmaydigan format" deb rad etilardi). Shuning uchun nom va
    kengaytma alohida tozalanadi: 'видео.mp4' -> 'video.mp4'.
    """
    p = Path(filename.replace("\\", "/")).name
    stem, ext = Path(p).stem, Path(p).suffix
    ext = secure_filename(ext.lstrip(".")).lower()
    stem = secure_filename(stem) or default_stem
    return f"{stem}.{ext}" if ext else stem


def _save_uploads(job_dir: Path):
    v = request.files.get("video")
    if not v or not v.filename:
        raise VideoError("NO_FILE", "Video fayl tanlanmagan.")
    vname = _safe_name(v.filename, "video")
    if Path(vname).suffix not in ALLOWED_EXTENSIONS:
        raise VideoError("UNSUPPORTED_FORMAT", f"'{Path(v.filename).suffix}' formati qo'llab-quvvatlanmaydi.")
    spath, s = None, request.files.get("srt")
    sname = _safe_name(s.filename, "subtitle") if s and s.filename else None
    if sname and Path(sname).suffix not in ALLOWED_TRANSCRIPT_EXTENSIONS:
        raise VideoError("UNSUPPORTED_TRANSCRIPT", "Subtitr faqat .srt yoki .vtt bo'lishi mumkin.")
    (job_dir / "input").mkdir(parents=True, exist_ok=True)
    vpath = job_dir / "input" / vname
    v.save(vpath)
    if sname:
        if sname == vname:  # bir xil nom bo'lib qolsa video ustidan yozilmasin
            sname = "subtitle" + Path(sname).suffix
        spath = job_dir / "input" / sname
        s.save(spath)
    lang = request.form.get("lang", "uz")
    if lang not in SUPPORTED_LANGUAGES:
        lang = "uz"
    speech = request.form.get("speech_lang", "uz")
    offline = request.form.get("offline", "").lower() in ("on", "1", "true", "yes")
    return vpath, spath, lang, offline, speech if speech in SPEECH_LANGS else "uz"


def _save_params(job_dir: Path, lang: str, speech_lang: str, offline: bool) -> None:
    (job_dir / "input" / "params.json").write_text(json.dumps(
        {"lang": lang, "speech_lang": speech_lang, "offline": offline}), encoding="utf-8")


def _wants_json() -> bool:
    return request.headers.get("X-Requested-With") == "fetch" or request.path.startswith("/api/")


@app.before_request
def _same_origin_only():
    """Boshqa saytdan yuborilgan POST'ni rad etish (CSRF).

    Ilova lokal va autentifikatsiyasiz: istalgan ochiq veb-sahifa brauzer orqali
    127.0.0.1:5000/analyze yoki /retry ga forma yuborib, API kvotasini sarflatishi mumkin edi.
    Brauzerlar POST'da Origin sarlavhasini yuboradi; u shu server bo'lmasa — 403.
    curl va skriptlar Origin yubormaydi, ular uchun hech narsa o'zgarmaydi.
    """
    if request.method != "POST":
        return None
    origin = request.headers.get("Origin")
    if origin is None or urlparse(origin).netloc == request.host:
        return None
    msg = "So'rov boshqa saytdan yuborilgan — rad etildi."
    if _wants_json():
        return jsonify({"error": {"code": "FORBIDDEN_ORIGIN", "message": msg}}), 403
    return _index(f"FORBIDDEN_ORIGIN: {msg}", 403)


def _index(error: str | None = None, status: int = 200):
    return render_template("index.html", langs=SUPPORTED_LANGUAGES, exts=sorted(ALLOWED_EXTENSIONS),
                           max_mb=int(Settings().max_video_mb), history=_history(), error=error), status


def _input_files(job_dir: Path) -> tuple[Path | None, Path | None]:
    """Natija papkasidagi yuklangan video va subtitr (qayta tahlil va pleer uchun)."""
    inp = job_dir / "input"
    if not inp.is_dir():
        return None, None
    files = sorted(f for f in inp.iterdir() if f.is_file())
    video = next((f for f in files if f.suffix.lower() in ALLOWED_EXTENSIONS), None)
    srt = next((f for f in files if f.suffix.lower() in ALLOWED_TRANSCRIPT_EXTENSIONS), None)
    return video, srt


def _first_keyframe(rep: dict) -> str | None:
    for s in rep.get("scenes") or []:
        if s.get("keyframes") and not s.get("is_dark"):
            return s["keyframes"][0]["path"].split("/")[-1]
    return None


def _history(limit: int = 12) -> list[dict]:
    out = []
    if not RUNS.is_dir():
        return out
    for d in sorted(RUNS.iterdir(), reverse=True):
        rp = d / "report.json"
        if not rp.is_file():
            continue
        try:
            r = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        sm = r.get("summary") or {}
        out.append({"job_id": d.name, "title": sm.get("title") or r["video"]["filename"],
                    "filename": r["video"]["filename"], "duration": r["video"]["duration_sec"],
                    "scenes": len(r.get("scenes") or []), "has_notes": bool(sm.get("notes")),
                    "passed": (r.get("verification") or {}).get("passed"), "thumb": _first_keyframe(r),
                    "created": (r.get("created_at") or "")[:16].replace("T", " ")})
        if len(out) >= limit:
            break
    return out


def _launch(job_id: str, vpath: Path, spath: Path | None, lang: str, offline: bool, speech_lang: str) -> bool:
    """Tahlilni fon oqimida boshlaydi. Shu tahlil allaqachon ishlayotgan bo'lsa — False.

    Tekshiruv va yozish bitta qulf ostida: ikki marta bosilgan "Qayta urinish" ikkita oqimni
    bitta papkaga yozdirib qo'ymasligi uchun.
    """
    with _LAUNCH_LOCK:
        if JOBS.get(job_id, {}).get("status") == "running":
            return False
        JOBS[job_id] = {"status": "running", "progress": "Navbatda…", "started": time.time(),
                        "offline": offline, "filename": vpath.name}
    threading.Thread(target=_worker, args=(job_id, vpath, spath, lang, offline, speech_lang), daemon=True).start()
    return True


def _run_analysis(job_dir: Path, vpath, spath, lang, offline, speech_lang, progress=None) -> dict:
    """analyze() ni chaqiradi; AI tahlillari AI_SLOTS navbati orqali (tezkor rejim navbatsiz)."""
    st = Settings()
    st.asr_language = speech_lang
    if offline:
        return analyze(vpath, spath, lang, st, job_dir, offline=True, progress=progress)
    if not AI_SLOTS.acquire(blocking=False):
        if progress:
            progress("Navbatda: oldingi tahlil tugashini kutmoqda…")
        AI_SLOTS.acquire()
    try:
        return analyze(vpath, spath, lang, st, job_dir, offline=False, progress=progress)
    finally:
        AI_SLOTS.release()


def _worker(job_id: str, vpath, spath, lang, offline, speech_lang):
    job = JOBS[job_id]
    try:
        _run_analysis(RUNS / job_id, vpath, spath, lang, offline, speech_lang,
                      progress=lambda m: job.update(progress=m))
        job.update(status="done", progress="Tayyor")   # hisobot diskda (report.json), xotirada saqlanmaydi
    except (VideoError, LLMError) as e:
        job.update(status="error", error={"code": e.code, "message": e.message})
    except Exception as e:  # kutilmagan xato: foydalanuvchiga ko'rsatiladi va server logiga to'liq yoziladi
        app.logger.exception("job %s failed", job_id)
        job.update(status="error", error={"code": "UNEXPECTED", "message": f"{type(e).__name__}: {e}"})


@app.get("/")
def index():
    return _index()


@app.post("/analyze")
def start():
    """Video tashlangan zahoti shu yerga keladi: saqlaydi va tahlilni darhol boshlaydi."""
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    job_dir = RUNS / job_id
    try:
        vpath, spath, lang, offline, speech_lang = _save_uploads(job_dir)
    except VideoError as e:
        shutil.rmtree(job_dir, ignore_errors=True)
        if _wants_json():
            return jsonify({"error": {"code": e.code, "message": e.message}}), 400
        return _index(f"{e.code}: {e.message}", 400)
    _save_params(job_dir, lang, speech_lang, offline)
    _launch(job_id, vpath, spath, lang, offline, speech_lang)
    url = url_for("job_page", job_id=job_id)
    return jsonify({"job_id": job_id, "url": url}) if _wants_json() else redirect(url)


@app.post("/retry/<job_id>")
def retry(job_id):
    """Yuklangan videoni qayta yuklamasdan qayta tahlil qilish (masalan, offline natijadan to'liq AI tahliliga)."""
    job_id = secure_filename(job_id)
    job_dir = RUNS / job_id
    vpath, spath = _input_files(job_dir) if job_id else (None, None)
    if not vpath:
        return _index("NOT_FOUND: bu tahlilning video fayli topilmadi, videoni qaytadan yuklang.", 404)
    params = {"lang": "uz", "speech_lang": "uz"}
    try:
        params |= json.loads((job_dir / "input" / "params.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    lang = params["lang"] if params["lang"] in SUPPORTED_LANGUAGES else "uz"
    speech = params["speech_lang"] if params["speech_lang"] in SPEECH_LANGS else "uz"
    offline = request.form.get("mode") == "offline"
    # Eski report.json o'chirilmaydi: yangi tahlil muvaffaqiyatsiz bo'lsa ham oldingi natija yo'qolmasin.
    # Tahlil davomida /result baribir jarayon sahifasiga yo'naltiradi; muvaffaqiyatli tugasa fayl yangilanadi.
    _launch(job_id, vpath, spath, lang, offline, speech)   # allaqachon ishlayotgan bo'lsa — shunchaki o'sha sahifa
    return redirect(url_for("job_page", job_id=job_id))


@app.get("/job/<job_id>")
def job_page(job_id):
    job_id = secure_filename(job_id)
    vpath, _ = _input_files(RUNS / job_id) if job_id else (None, None)
    has_report = bool(job_id) and (RUNS / job_id / "report.json").is_file()
    if job_id not in JOBS:
        if has_report:
            return redirect(url_for("result", job_id=job_id))
        if not vpath:
            return _index("NOT_FOUND: bunday tahlil topilmadi.", 404)
        # Video bor, natija yo'q va jarayon xotirada yo'q: tahlil server qayta ishga tushganda uzilgan.
        # Cheksiz "kutish" o'rniga xato holatini va "Qayta urinish" tugmasini ko'rsatamiz.
        with _LAUNCH_LOCK:
            JOBS.setdefault(job_id, {"status": "error", "started": time.time(), "offline": False,
                                     "filename": vpath.name, "error": {
                                         "code": "INTERRUPTED",
                                         "message": "Tahlil server qayta ishga tushirilganda to'xtab qolgan."}})
    return render_template("job.html", job_id=job_id, job=JOBS[job_id], has_report=has_report,
                           video_url=f"/runs/{job_id}/input/{vpath.name}" if vpath else None)


@app.get("/api/job/<job_id>")
def job_status(job_id):
    job = JOBS.get(job_id)
    if not job:
        abort(404)
    return jsonify({k: v for k, v in job.items() if k != "report"} |
                   {"elapsed": round(time.time() - job["started"], 1)})


@app.get("/result/<job_id>")
def result(job_id):
    job_id = secure_filename(job_id)
    job = JOBS.get(job_id, {})
    rp = RUNS / job_id / "report.json"
    # Tahlil ketayotgan bo'lsa — jarayon sahifasi. Xato bo'lgan bo'lsa-yu, oldingi natija saqlangan
    # bo'lsa — o'sha natija ko'rsatiladi (masalan, AI qayta tahlili limitga urilganda tezkor natija).
    if job.get("status") == "running" or (job.get("status") == "error" and not rp.is_file()):
        return redirect(url_for("job_page", job_id=job_id))
    if not job_id or not rp.is_file():
        abort(404)
    try:
        rep = json.loads(rp.read_text(encoding="utf-8"))
    except ValueError:
        return _index("BROKEN_REPORT: bu tahlilning report.json fayli buzilgan.", 500)
    vpath, spath = _input_files(RUNS / job_id)
    asr = RUNS / job_id / "transcript_asr.srt"
    src = spath or (asr if asr.exists() else None)
    cues = []
    if src:
        try:
            cues = parse_transcript(src)[0]
        except Exception:  # noqa: BLE001 — subtitr ko'rsatilmasa ham natija ochilishi kerak
            cues = []
    return render_template("result.html", r=rep, job_id=job_id, cues=cues,
                           transcript_file=f"/runs/{job_id}/{src.relative_to(RUNS / job_id)}" if src else None,
                           video_url=f"/runs/{job_id}/input/{vpath.name}" if vpath else None)


@app.get("/runs/<job_id>/<path:fname>")
def run_file(job_id, fname):
    # faqat natija papkasidagi fayllar (path traversal'dan himoya send_from_directory'da)
    return send_from_directory(RUNS / secure_filename(job_id), fname)


@app.post("/api/analyze")
def api_analyze():
    """Sinxron JSON API: multipart/form-data (video, srt?, lang?, offline?) -> report JSON."""
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    job_dir = RUNS / job_id
    try:
        vpath, spath, lang, offline, speech_lang = _save_uploads(job_dir)
    except VideoError as e:
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({"error": {"code": e.code, "message": e.message}}), 400
    _save_params(job_dir, lang, speech_lang, offline)   # veb-sahifadagi "Qayta urinish" ham ishlashi uchun
    try:
        return jsonify(_run_analysis(job_dir, vpath, spath, lang, offline, speech_lang))
    except (VideoError, LLMError) as e:
        return jsonify({"error": {"code": e.code, "message": e.message}}), 400
    except Exception as e:  # noqa: BLE001 — JSON API HTML sahifa qaytarmasligi kerak; to'liq traceback logda
        app.logger.exception("api_analyze %s failed", job_id)
        return jsonify({"error": {"code": "UNEXPECTED", "message": f"{type(e).__name__}: {e}"}}), 500


@app.errorhandler(413)
def too_large(_):
    msg = f"Fayl hajmi {int(Settings().max_video_mb)} MB dan katta."
    if _wants_json():
        return jsonify({"error": {"code": "FILE_TOO_LARGE", "message": msg}}), 413
    return _index(f"FILE_TOO_LARGE: {msg}", 413)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
