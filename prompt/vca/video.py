"""1-bosqich: videoni tekshirish, sahnalarga ajratish va kalit kadrlarni olish.

Bu bosqich LLMsiz, deterministik ishlaydi (OpenCV). Sahna chegaralari rang
gistogrammalari orasidagi Bhattacharyya masofasi bo'yicha topiladi:
  * keskin kesish (cut)  -> ketma-ket ikki kadr orasidagi masofa > cut_threshold
  * sekin o'tish (fade)  -> sahna boshidagi kadrdan to'plangan masofa > drift_threshold
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field, asdict
from pathlib import Path

import cv2
import numpy as np

from .config import ALLOWED_EXTENSIONS, Settings


class VideoError(Exception):
    """Foydalanuvchiga tushunarli xato (kod + xabar)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class VideoMeta:
    path: str
    filename: str
    duration_sec: float
    fps: float
    frame_count: int
    width: int
    height: int
    size_mb: float


@dataclass
class Keyframe:
    time_sec: float
    path: str           # diskdagi JPEG
    b64: str = field(repr=False, default="")


@dataclass
class Scene:
    scene_id: str
    start_sec: float
    end_sec: float
    mean_brightness: float
    motion_score: float      # 0..1, sahna ichidagi o'rtacha kadrlararo farq
    cut_strength: float      # sahna boshidagi o'tish kuchi (0 = video boshi)
    transition: str          # "start" | "cut" | "gradual"
    keyframes: list[Keyframe] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return round(self.end_sec - self.start_sec, 2)

    @property
    def is_dark(self) -> bool:
        return self.mean_brightness < Settings().dark_brightness

    @property
    def motion_level(self) -> str:
        """motion_score -> tushunarli daraja (sintetik va real videolarda kalibrlangan)."""
        m = self.motion_score
        if m < 0.0005:
            return "static"
        if m < 0.01:
            return "low"
        if m < 0.04:
            return "medium"
        return "high"

    def public_dict(self) -> dict:
        d = asdict(self)
        d["duration_sec"] = self.duration
        d["is_dark"] = self.is_dark
        d["motion_level"] = self.motion_level
        d["keyframes"] = [{"time_sec": k.time_sec, "path": k.path} for k in self.keyframes]
        return d


def fmt_ts(sec: float) -> str:
    """12.5 -> '00:12.5' ; 75.0 -> '01:15.0'"""
    m, s = divmod(max(sec, 0.0), 60)
    return f"{int(m):02d}:{s:04.1f}"


# ---------------------------------------------------------------- tekshirish
def probe(path: str | Path, settings: Settings) -> VideoMeta:
    p = Path(path)
    if not p.exists():
        raise VideoError("FILE_NOT_FOUND", f"Fayl topilmadi: {p.name}")
    if p.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise VideoError(
            "UNSUPPORTED_FORMAT",
            f"'{p.suffix}' formati qo'llab-quvvatlanmaydi. Ruxsat etilgan: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )
    size_mb = p.stat().st_size / 1_048_576
    if size_mb == 0:
        raise VideoError("EMPTY_FILE", "Fayl bo'sh (0 bayt).")
    if size_mb > settings.max_video_mb:
        raise VideoError("FILE_TOO_LARGE", f"Fayl {size_mb:.1f} MB; ruxsat etilgan maksimum {settings.max_video_mb:.0f} MB.")

    cap = cv2.VideoCapture(str(p))
    try:
        if not cap.isOpened():
            raise VideoError("CORRUPT_VIDEO", "Videoni ochib bo'lmadi: fayl buzilgan yoki video emas.")
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        ok, _ = cap.read()
        if not ok or fps <= 0 or w == 0 or h == 0:
            raise VideoError("CORRUPT_VIDEO", "Videodan kadr o'qib bo'lmadi: fayl buzilgan yoki kodek noma'lum.")
        duration = frames / fps if frames > 0 else 0.0
        if frames <= 0:
            # Sarlavhasida davomiylik yozilmagan konteyner (brauzer/ekran yozuvi, stream WebM/MKV):
            # OpenCV kadrlar sonini manfiy yoki 0 deb beradi. Kadrlarni sanab aniqlaymiz.
            frames, duration = _count_frames(cap, fps, settings.max_duration_sec)
            if duration > 0:
                fps = frames / duration   # o'rtacha (o'zgaruvchan fps'da ham vaqt belgilari to'g'ri chiqadi)
    finally:
        cap.release()

    if duration < settings.min_duration_sec:
        raise VideoError("TOO_SHORT", f"Video juda qisqa ({duration:.2f} s). Minimum {settings.min_duration_sec} s.")
    if duration > settings.max_duration_sec:
        raise VideoError("TOO_LONG", f"Video {duration:.0f} s; ruxsat etilgan maksimum {settings.max_duration_sec:.0f} s.")
    return VideoMeta(str(p), p.name, round(duration, 2), round(fps, 3), frames, w, h, round(size_mb, 2))


def _count_frames(cap, fps: float, max_sec: float) -> tuple[int, float]:
    """Birinchi kadr o'qilgandan keyin qolganlarini sanaydi -> (kadrlar soni, davomiylik s).

    max_sec dan oshgach to'xtaydi (TOO_LONG xatosi baribir chiqadi, 15 daqiqadan ortiq dekodlanmaydi).
    """
    n, last_ms = 1, 0.0
    while cap.grab():
        n += 1
        last_ms = cap.get(cv2.CAP_PROP_POS_MSEC) or last_ms
        if last_ms / 1000 > max_sec + 1:
            break
    by_pts = last_ms / 1000 + 1 / fps if last_ms > 0 else 0.0
    return n, round(by_pts or n / fps, 3)


# ------------------------------------------------------------ sahna aniqlash
def _hist(frame: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1, 2], None, [16, 8, 8], [0, 180, 0, 256, 0, 256])
    cv2.normalize(h, h)
    return h


def _gray_small(frame: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)


def _sample_frames(meta: VideoMeta, settings: Settings):
    """(time_sec, frame) juftliklarini sample_fps chastotada qaytaradi."""
    cap = cv2.VideoCapture(meta.path)
    step = max(1, int(round(meta.fps / settings.sample_fps)))
    idx = 0
    try:
        while True:
            ok = cap.grab()
            if not ok:
                break
            if idx % step == 0:
                ok, frame = cap.retrieve()
                if ok and frame is not None:
                    yield idx / meta.fps, frame
            idx += 1
    finally:
        cap.release()


def detect_scenes(meta: VideoMeta, settings: Settings) -> list[Scene]:
    times: list[float] = []
    dists: list[float] = []         # oldingi kadrga nisbatan
    drifts: list[float] = []        # joriy sahna boshiga nisbatan
    motions: list[float] = []
    brights: list[float] = []
    cuts: list[tuple[int, float, str]] = [(0, 0.0, "start")]

    prev_h = anchor_h = None
    prev_g = None
    for i, (t, frame) in enumerate(_sample_frames(meta, settings)):
        h = _hist(frame)
        g = _gray_small(frame)
        times.append(t)
        brights.append(float(g.mean()))
        if prev_h is None:
            dists.append(0.0); drifts.append(0.0); motions.append(0.0)
            anchor_h = h
        else:
            d = float(cv2.compareHist(prev_h, h, cv2.HISTCMP_BHATTACHARYYA))
            dr = float(cv2.compareHist(anchor_h, h, cv2.HISTCMP_BHATTACHARYYA))
            dists.append(d); drifts.append(dr)
            motions.append(float(np.abs(g - prev_g).mean() / 255.0))
            since = t - times[cuts[-1][0]]
            if since >= settings.min_scene_sec:
                if d > settings.cut_threshold:
                    cuts.append((i, d, "cut")); anchor_h = h
                elif dr > settings.drift_threshold:
                    cuts.append((i, dr, "gradual")); anchor_h = h
        prev_h, prev_g = h, g

    if not times:
        raise VideoError("CORRUPT_VIDEO", "Videodan birorta ham kadr o'qilmadi.")

    scenes: list[Scene] = []
    for n, (ci, strength, kind) in enumerate(cuts):
        start = times[ci]
        end_i = cuts[n + 1][0] if n + 1 < len(cuts) else len(times)
        end = times[end_i] if end_i < len(times) else meta.duration_sec
        seg_m = motions[ci + 1:end_i] or [0.0]
        seg_b = brights[ci:end_i] or [0.0]
        scenes.append(Scene(
            scene_id="", start_sec=round(start, 2), end_sec=round(end, 2),
            mean_brightness=round(float(np.mean(seg_b)), 1),
            motion_score=round(float(np.mean(seg_m)), 4),
            cut_strength=round(strength, 3), transition=kind,
        ))

    def merge_into(a: Scene, b: Scene) -> None:
        da, db = a.duration, b.duration
        a.mean_brightness = round((a.mean_brightness * da + b.mean_brightness * db) / max(da + db, 1e-6), 1)
        a.motion_score = max(a.motion_score, b.motion_score)
        a.end_sec = b.end_sec

    # Sekin o'tish (fade/dissolve) paytida gistogramma har kadrda o'zgaradi va o'tish bir necha
    # qisqa bo'lakka bo'linib ketadi. Belgisi: bo'laklar qisqa (< 1.5 s) va ichida kadrlar uzluksiz
    # o'zgarib turadi (motion > 0.002). Bunday ketma-ket bo'laklarni bitta "gradual" sahnaga
    # birlashtiramiz (jami <= 4 s). Tez kesishlarda (statik qisqa kadrlar) motion ≈ 0 — birlashmaydi.
    def in_transition(s: Scene) -> bool:
        return s.duration < 1.5 and s.motion_score > 0.002

    k = 0
    while k + 1 < len(scenes):
        a, b = scenes[k], scenes[k + 1]
        a_ok = in_transition(a) or (a.transition == "gradual" and a.motion_score > 0.002)
        if a_ok and in_transition(b) and (b.end_sec - a.start_sec) <= 4.0:
            merge_into(a, b)
            a.transition = "gradual"
            del scenes[k + 1]
        else:
            k += 1

    # Juda ko'p sahna bo'lsa: eng qisqasini qo'shnisiga qo'shib boramiz
    while len(scenes) > settings.max_scenes:
        k = min(range(len(scenes)), key=lambda j: scenes[j].duration)
        j = k - 1 if k > 0 else k + 1
        a_i, b_i = sorted((k, j))
        merge_into(scenes[a_i], scenes[b_i])
        del scenes[b_i]

    for n, s in enumerate(scenes, 1):
        s.scene_id = f"s{n:02d}"
    return scenes


# ------------------------------------------------------------ kalit kadrlar
def extract_keyframes(meta: VideoMeta, scenes: list[Scene], out_dir: Path, settings: Settings) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    targets: list[tuple[int, Scene, float]] = []   # (kadr raqami, sahna, vaqt)
    for s in scenes:
        if s.duration >= settings.long_scene_sec:
            ts = [s.start_sec + s.duration / 3, s.start_sec + 2 * s.duration / 3]
        else:
            ts = [s.start_sec + s.duration / 2]
        targets += [(min(int(t * meta.fps), max(meta.frame_count - 1, 0)), s, t) for t in ts]

    def save(s: Scene, t: float, frame) -> None:
        h, w = frame.shape[:2]
        scale = settings.keyframe_max_side / max(h, w)
        if scale < 1:
            frame = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok:
            return
        fp = out_dir / f"{s.scene_id}_{t:07.2f}.jpg"
        fp.write_bytes(buf.tobytes())
        s.keyframes.append(Keyframe(round(t, 2), str(fp), base64.standard_b64encode(buf.tobytes()).decode()))

    missed: list[tuple[int, Scene, float]] = []
    cap = cv2.VideoCapture(meta.path)
    try:
        for idx, s, t in targets:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if ok:
                save(s, t, frame)
            else:
                missed.append((idx, s, t))
    finally:
        cap.release()
    if not missed:
        return
    # Indekssiz konteynerlarda (stream WebM/MKV) kadrga sakrab bo'lmaydi: qolganlarini ketma-ket o'qib olamiz
    want = sorted(missed, key=lambda x: x[0])
    cap = cv2.VideoCapture(meta.path)
    try:
        idx = 0
        while want and cap.grab():
            while want and want[0][0] == idx:
                ok, frame = cap.retrieve()
                _, s, t = want.pop(0)
                if ok and frame is not None:
                    save(s, t, frame)
            idx += 1
    finally:
        cap.release()
    for s in scenes:  # vaqt tartibini tiklash (fallback kadrlar oxiriga qo'shilgan bo'lishi mumkin)
        s.keyframes.sort(key=lambda k: k.time_sec)
