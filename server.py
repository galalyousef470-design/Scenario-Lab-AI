#!/usr/bin/env python3
"""Scenario Lab AI - local secure proxy and static web server."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from pathlib import Path
import json, os

ROOT = Path(__file__).resolve().parent
# Cloud platforms provide PORT and require binding to 0.0.0.0.
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", os.environ.get("SCENARIO_PORT", "8765")))
# Configure an OpenAI-compatible hosted inference provider in server-side secrets.
AI_BASE_URL = os.environ.get("AI_BASE_URL", "").rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "")
AI_API_KEY = os.environ.get("AI_API_KEY", "")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/health":
            if not AI_BASE_URL or not AI_MODEL:
                self._json(503, {"ok": False, "error": "لم يكتمل إعداد مزود الذكاء الاصطناعي على الخادم."})
                return
            try:
                req = Request(AI_BASE_URL + "/models", headers=self._headers())
                with urlopen(req, timeout=8) as response:
                    result = json.loads(response.read().decode("utf-8"))
                models = [x.get("id") for x in result.get("data", []) if x.get("id")]
                available = not models or AI_MODEL in models
                if not available:
                    self._json(503, {"ok": False, "error": "النموذج المحدد غير موجود في مزود الخدمة.", "model": AI_MODEL, "available_models": models})
                else:
                    self._json(200, {"ok": True, "model": AI_MODEL, "provider": AI_BASE_URL})
            except Exception as exc:
                self._json(503, {"ok": False, "error": "تعذر الوصول إلى مزود النموذج: " + str(exc), "model": AI_MODEL})
            return
        return super().do_GET()

    def _headers(self):
        headers = {"Accept": "application/json"}
        if AI_API_KEY:
            headers["Authorization"] = "Bearer " + AI_API_KEY
        return headers

    def do_POST(self):
        if self.path != "/api/chat":
            self._json(404, {"error": "المسار غير موجود"})
            return
        if not AI_BASE_URL or not AI_MODEL:
            self._json(503, {"error": "لم يكتمل إعداد مزود الذكاء الاصطناعي على الخادم."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 2 or length > 3_000_000:
                self._json(413, {"error": "حجم الطلب غير صالح أو يتجاوز الحد المسموح."})
                return
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            messages = payload.get("messages")
            if not isinstance(messages, list) or not messages:
                self._json(400, {"error": "لا توجد رسائل صالحة لإرسالها."})
                return
            body = json.dumps({
                "model": AI_MODEL,
                "messages": messages,
                "temperature": float(payload.get("temperature", 0.3)),
                "stream": False
            }).encode("utf-8")
            headers = self._headers()
            headers["Content-Type"] = "application/json"
            req = Request(AI_BASE_URL + "/chat/completions", data=body, headers=headers, method="POST")
            with urlopen(req, timeout=240) as response:
                result = json.loads(response.read().decode("utf-8"))
            answer = result.get("choices", [{}])[0].get("message", {}).get("content")
            if not answer:
                self._json(502, {"error": "لم يُرجع النموذج نصًا. تحقق من توافق النموذج مع Chat Completions."})
            else:
                self._json(200, {"answer": answer})
        except HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", "replace")[:1200]
            except Exception:
                detail = str(exc)
            self._json(502, {"error": "رفض مزود النموذج الطلب: " + detail})
        except (URLError, TimeoutError) as exc:
            self._json(503, {"error": "تعذر الاتصال بالنموذج. تأكد من تشغيل Ollama أو مزود الخدمة. " + str(exc)})
        except Exception as exc:
            self._json(500, {"error": "خطأ في الخادم: " + str(exc)})

    def log_message(self, fmt, *args):
        print("[ScenarioLab] " + (fmt % args))

if __name__ == "__main__":
    print(f"Scenario Lab AI: http://{HOST}:{PORT}")
    print(f"AI provider configured: {bool(AI_BASE_URL and AI_MODEL)}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
