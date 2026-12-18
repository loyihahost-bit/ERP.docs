"""Veb-ilova uchun regressiya testlari (Flask test client, API'siz).

    .venv/bin/python -m unittest tests/test_web.py -v

Haqiqiy pipeline tezkor (offline) rejimda ishlaydi — OpenCV bilan haqiqiy video tahlil qilinadi;
faqat AI xatosi yoki kutilmagan xato kerak bo'lgan testlarda analyze() almashtiriladi.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "tests" / "data"

import sys  # noqa: E402
sys.path.insert(0, str(ROOT))
import web.app as webapp  # noqa: E402
from vca.llm import LLMError  # noqa: E402

VIDEO = (D / "ball_collision.mp4").read_bytes()
SRT = (D / "lecture.srt").read_bytes()


class WebTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p_runs = patch.object(webapp, "RUNS", self.tmp)
        self.p_runs.start()
        webapp.JOBS.clear()
        webapp.app.testing = True
        self.c = webapp.app.test_client()

    def tearDown(self):
        self.p_runs.stop()
        webapp.JOBS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def upload(self, name="video.mp4", data=VIDEO, srt=None, offline=True, headers=None, url="/analyze"):
        form = {"video": (BytesIO(data), name), "lang": "uz", "speech_lang": "uz"}
        if offline:
            form["offline"] = "on"
        if srt:
            form["srt"] = (BytesIO(srt[1]), srt[0])
        h = {"X-Requested-With": "fetch"} | (headers or {})
        return self.c.post(url, data=form, headers=h, content_type="multipart/form-data")

    def wait(self, job_id, timeout=30.0):
        t0 = time.time()
        while webapp.JOBS.get(job_id, {}).get("status") == "running":
            if time.time() - t0 > timeout:
                self.fail("tahlil tugamadi")
            time.sleep(0.05)
        return webapp.JOBS[job_id]

    def make_input(self, job_id="20260101-000000-abcdef"):
        inp = self.tmp / job_id / "input"
        inp.mkdir(parents=True)
        (inp / "video.mp4").write_bytes(VIDEO)
        return job_id


class TestUploadNames(WebTestBase):
    def test_safe_name_keeps_extension_for_non_latin_names(self):
        self.assertEqual(webapp._safe_name("видео.mp4", "video"), "video.mp4")
        self.assertEqual(webapp._safe_name("Ma'ruza 1.MOV", "video"), "Maruza_1.mov")
        self.assertEqual(webapp._safe_name("субтитры.srt", "subtitle"), "subtitle.srt")
        self.assertEqual(webapp._safe_name("../../etc/passwd.mp4", "video"), "passwd.mp4")
        self.assertEqual(webapp._safe_name("C:\\Users\\a\\клип.webm", "video"), "video.webm")
        self.assertEqual(webapp._safe_name("noext", "video"), "noext")

    def test_cyrillic_video_and_subtitle_names_are_accepted(self):
        """Oldin: 'видео.mp4' -> secure_filename -> 'mp4' -> UNSUPPORTED_FORMAT (400)."""
        r = self.upload("видео.mp4", srt=("субтитры.srt", SRT))
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        job_id = r.get_json()["job_id"]
        self.assertEqual(self.wait(job_id)["status"], "done")
        names = sorted(f.name for f in (self.tmp / job_id / "input").iterdir())
        self.assertEqual(names, ["params.json", "subtitle.srt", "video.mp4"])
        page = self.c.get(f"/result/{job_id}")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Nutq matni", page.get_data(as_text=True))   # subtitr o'qilgan va ko'rsatilgan

    def test_unsupported_format_is_rejected_and_nothing_is_left(self):
        r = self.upload("notes.txt", data=b"hello")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"]["code"], "UNSUPPORTED_FORMAT")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_bad_subtitle_extension_does_not_save_video(self):
        r = self.upload("video.mp4", srt=("sub.docx", b"x"))
        self.assertEqual(r.get_json()["error"]["code"], "UNSUPPORTED_TRANSCRIPT")
        self.assertEqual(list(self.tmp.iterdir()), [])


class TestCrossOrigin(WebTestBase):
    def test_post_from_other_site_is_rejected(self):
        r = self.upload(headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json()["error"]["code"], "FORBIDDEN_ORIGIN")
        self.assertEqual(list(self.tmp.iterdir()), [])
        job_id = self.make_input()
        r = self.c.post(f"/retry/{job_id}", headers={"Origin": "null"})
        self.assertEqual(r.status_code, 403)
        self.assertNotIn(job_id, webapp.JOBS)

    def test_same_origin_and_scripts_are_allowed(self):
        self.assertEqual(self.upload(headers={"Origin": "http://localhost"}).status_code, 200)
        self.assertEqual(self.upload().status_code, 200)   # curl: Origin yo'q


class TestRetry(WebTestBase):
    def test_double_retry_starts_only_one_analysis(self):
        job_id = self.make_input()
        started, gate = [], threading.Event()

        def slow_worker(jid, *a):
            started.append(jid)
            gate.wait(5)
            webapp.JOBS[jid].update(status="done")

        with patch.object(webapp, "_worker", slow_worker):
            ths = [threading.Thread(target=lambda: self.c.post(f"/retry/{job_id}")) for _ in range(4)]
            [t.start() for t in ths]
            [t.join() for t in ths]
            time.sleep(0.1)
            gate.set()
            self.wait(job_id)
        self.assertEqual(started, [job_id])

    def test_failed_retry_keeps_previous_result(self):
        """Oldin: retry avval report.json ni o'chirardi -> AI limitga urilsa tezkor natija ham yo'qolardi."""
        job_id = self.upload().get_json()["job_id"]
        self.wait(job_id)
        old = (self.tmp / job_id / "report.json").read_text()

        def fail(*a, **k):
            raise LLMError("DAILY_LIMIT", "limit")

        with patch.object(webapp, "analyze", fail):
            r = self.c.post(f"/retry/{job_id}")
            self.assertEqual(r.status_code, 302)
            self.assertEqual(self.wait(job_id)["error"]["code"], "DAILY_LIMIT")
        self.assertEqual((self.tmp / job_id / "report.json").read_text(), old)
        job_page = self.c.get(f"/job/{job_id}").get_data(as_text=True)
        self.assertIn("Oldingi natijani ko'rish", job_page)
        self.assertEqual(self.c.get(f"/result/{job_id}").status_code, 200)

    def test_retry_unknown_job_is_404(self):
        self.assertEqual(self.c.post("/retry/20990101-000000-ffffff").status_code, 404)
        self.assertEqual(self.c.post("/retry/..").status_code, 404)


class TestInterrupted(WebTestBase):
    def test_job_lost_on_restart_offers_retry_instead_of_endless_wait(self):
        job_id = self.make_input()
        r = self.c.get(f"/job/{job_id}")
        self.assertEqual(r.status_code, 200)
        self.assertIn(f'action="/retry/{job_id}"', r.get_data(as_text=True))
        j = self.c.get(f"/api/job/{job_id}").get_json()
        self.assertEqual((j["status"], j["error"]["code"]), ("error", "INTERRUPTED"))

    def test_unknown_job_is_404(self):
        self.assertEqual(self.c.get("/job/20990101-000000-ffffff").status_code, 404)
        self.assertEqual(self.c.get("/api/job/20990101-000000-ffffff").status_code, 404)
        self.assertEqual(self.c.get("/result/20990101-000000-ffffff").status_code, 404)


class TestApi(WebTestBase):
    def test_api_offline_accepts_common_true_values_and_saves_params(self):
        form = {"video": (BytesIO(VIDEO), "v.mp4"), "offline": "1"}
        r = self.c.post("/api/analyze", data=form, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        rep = r.get_json()
        self.assertIn("offline", rep["mode"])
        self.assertEqual(len(rep["scenes"]), 3)
        job_dir = Path(rep["output_dir"])
        self.assertTrue(json.loads((job_dir / "input" / "params.json").read_text())["offline"])

    def test_api_unexpected_error_is_json_500(self):
        def boom(*a, **k):
            raise RuntimeError("kutilmagan")
        with patch.object(webapp, "analyze", boom), patch.object(webapp.app.logger, "exception"):
            r = self.c.post("/api/analyze", data={"video": (BytesIO(VIDEO), "v.mp4")},
                            content_type="multipart/form-data")
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.get_json()["error"]["code"], "UNEXPECTED")

    def test_too_large_upload_is_json_413(self):
        with patch.dict(webapp.app.config, {"MAX_CONTENT_LENGTH": 10_000}):
            r = self.upload()
        self.assertEqual(r.status_code, 413)
        self.assertEqual(r.get_json()["error"]["code"], "FILE_TOO_LARGE")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_api_input_error_is_json_400(self):
        r = self.c.post("/api/analyze", data={"video": (BytesIO(b"\x00" * 100), "v.mp4"), "offline": "on"},
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"]["code"], "CORRUPT_VIDEO")


class TestQueue(WebTestBase):
    def test_ai_jobs_wait_for_a_free_slot(self):
        msgs, done = [], threading.Event()
        with patch.object(webapp, "analyze", lambda *a, **k: done.set() or {}):
            self.assertTrue(webapp.AI_SLOTS.acquire(blocking=False))   # boshqa tahlil ishlayapti
            t = threading.Thread(target=webapp._run_analysis,
                                 args=(self.tmp, "v", None, "uz", False, "uz", msgs.append))
            t.start()
            time.sleep(0.2)
            self.assertFalse(done.is_set())
            self.assertIn("Navbatda", msgs[0])
            webapp.AI_SLOTS.release()
            t.join(2)
        self.assertTrue(done.is_set())

    def test_offline_jobs_do_not_wait(self):
        with patch.object(webapp, "analyze", lambda *a, **k: {"ok": 1}):
            self.assertTrue(webapp.AI_SLOTS.acquire(blocking=False))
            try:
                self.assertEqual(webapp._run_analysis(self.tmp, "v", None, "uz", True, "uz"), {"ok": 1})
            finally:
                webapp.AI_SLOTS.release()


class TestFiles(WebTestBase):
    def test_path_traversal_is_blocked(self):
        job_id = self.make_input()
        for url in (f"/runs/{job_id}/../../vca/config.py", f"/runs/{job_id}/..%2F..%2Fvca%2Fconfig.py",
                    "/runs/../vca/config.py", f"/runs/{job_id}/input/../../../.env"):
            self.assertEqual(self.c.get(url).status_code, 404, url)
        r = self.c.get(f"/runs/{job_id}/input/video.mp4")
        self.assertEqual(r.status_code, 200)
        r.close()

    def test_index_lists_history(self):
        job_id = self.upload().get_json()["job_id"]
        self.wait(job_id)
        page = self.c.get("/").get_data(as_text=True)
        self.assertIn(f"/result/{job_id}", page)
        self.assertIn("Faqat sahnalar", page)


if __name__ == "__main__":
    unittest.main()
