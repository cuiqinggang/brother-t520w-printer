#!/usr/bin/env python3
"""端到端机检与脏数据终态验真脚本（模拟 hanxi/cups-web API，绝不冒充真机 PASS）。"""
from __future__ import annotations

import http.server
import json
import os
import socketserver
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WXAPP = ROOT / "uniapp-wxapp"
VALID_API_KEY = "cw_test_brother_t520w_key_2026"
MAX_BYTES = 20 * 1024 * 1024


class MockCupsWebHandler(http.server.BaseHTTPRequestHandler):
    jobs: list[dict] = []

    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, code: int, payload: dict | list) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if auth != f"Bearer {VALID_API_KEY}":
            self._send_json(401, {"error": "unauthorized: invalid bearer token"})
            return False
        return True

    def do_GET(self) -> None:
        if self.path == "/api/printers":
            if not self._check_auth():
                return
            self._send_json(
                200,
                {
                    "printers": [
                        {
                            "name": "Brother_DCP_T520W",
                            "uri": "ipp://192.168.1.52:631/ipp/print",
                            "state": "idle",
                        },
                        {
                            "name": "Brother_DCP_T520W_Offline",
                            "uri": "ipp://192.168.1.99:631/ipp/print",
                            "state": "stopped",
                        },
                    ]
                },
            )
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/api/print":
            self._send_json(404, {"error": "not found"})
            return
        if not self._check_auth():
            return
        length = int(self.headers.get("Content-Length", "0"))
        if length > MAX_BYTES + 8192:
            self._send_json(413, {"error": "file too large"})
            return
        raw = self.rfile.read(length)
        ctype = self.headers.get("Content-Type", "")
        if "boundary=" not in ctype:
            self._send_json(400, {"error": "missing multipart boundary"})
            return
        boundary = ctype.split("boundary=", 1)[1].strip().strip('"').encode("utf-8")
        parts = raw.split(b"--" + boundary)
        fields: dict[str, str] = {}
        file_bytes: bytes | None = None
        file_name = ""
        for part in parts:
            if b"\r\n\r\n" not in part:
                continue
            head, body = part.split(b"\r\n\r\n", 1)
            if body.endswith(b"\r\n"):
                body = body[:-2]
            head_str = head.decode("utf-8", errors="replace")
            if 'name="file"' in head_str:
                file_bytes = body
                if 'filename="' in head_str:
                    file_name = head_str.split('filename="', 1)[1].split('"', 1)[0]
            elif 'name="' in head_str:
                fname = head_str.split('name="', 1)[1].split('"', 1)[0]
                fields[fname] = body.decode("utf-8", errors="replace")

        printer = fields.get("printer", "")
        if not printer:
            self._send_json(400, {"error": "missing printer"})
            return
        if not printer.startswith(("ipp://", "ipps://", "http://", "https://")):
            self._send_json(400, {"error": "printer must be a valid queue URI, not bare name"})
            return
        if "Offline" in printer:
            self._send_json(503, {"error": "printer offline"})
            return
        color_val = fields.get("color", "")
        if color_val not in ("true", "false"):
            self._send_json(400, {"error": "color must be 'true' or 'false'"})
            return
        try:
            copies = int(fields.get("copies", "1"))
        except ValueError:
            self._send_json(400, {"error": "invalid copies"})
            return
        if copies < 1 or copies > 99:
            self._send_json(400, {"error": "copies out of range"})
            return
        if file_bytes is None or len(file_bytes) == 0:
            self._send_json(400, {"error": "empty file"})
            return
        if len(file_bytes) > MAX_BYTES:
            self._send_json(413, {"error": "file exceeds 20MB"})
            return
        is_jpg = file_bytes.startswith(b"\xff\xd8\xff")
        is_png = file_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        if not (is_jpg or is_png):
            self._send_json(400, {"error": "unsupported non-image binary payload"})
            return

        job_id = len(self.jobs) + 1
        self.jobs.append(
            {
                "job_id": job_id,
                "printer": printer,
                "file_name": file_name,
                "bytes": len(file_bytes),
                "copies": copies,
                "color": color_val == "true",
                "preset_name": fields.get("preset_name", ""),
            }
        )
        self._send_json(200, {"ok": True, "jobId": job_id, "bytes": len(file_bytes)})


def build_multipart(fields: dict[str, str], file_name: str, file_bytes: bytes) -> tuple[bytes, str]:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex[:12]}"
    chunks: list[bytes] = []
    for k, v in fields.items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
        )
    chunks.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def http_call(url: str, method: str = "GET", headers: dict | None = None, data: bytes | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def run_static_checks() -> list[dict]:
    results = []
    for rel in ["package.json", "src/manifest.json", "src/pages.json"]:
        p = WXAPP / rel
        data = json.loads(p.read_text(encoding="utf-8"))
        results.append({"case": f"static_json:{rel}", "pass": isinstance(data, dict)})

    client_js = (WXAPP / "src/utils/cupsWebClient.js").read_text(encoding="utf-8")
    results.append({
        "case": "static_bearer_auth_no_cookie",
        "pass": ("Authorization: `Bearer ${token}`" in client_js) and ("Cookie" not in client_js),
    })
    index_vue = (WXAPP / "src/pages/index/index.vue").read_text(encoding="utf-8")
    results.append({
        "case": "static_page_contract_fixes",
        "pass": (
            "p.uri || ''" in index_vue
            and "fileSize: imageSize.value," in index_vue
            and "imageSize.value || undefined" not in index_vue
            and "const jobId = res.jobId" in index_vue
            and "已入队" not in index_vue
            and "const snapshot = {" in index_vue
            and "printer: snapshot.printer" in index_vue
            and "watch([baseUrl, apiKey]" in index_vue
            and "resetConnectionState()" in index_vue
            and "printers.value.length > 0 &&" not in index_vue
        ),
    })
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    results.append({
        "case": "static_compose_hanxi_cups_web",
        "pass": ("hanxi/cups-web" in compose) and ("1180:1180" in compose) and ("cups_web_data:/data" in compose) and ("/app/data" not in compose),
    })
    return results


def run_js_unit_checks() -> list[dict]:
    node_script = r"""
import assert from 'node:assert/strict';
import {
  normalizeBaseUrl,
  buildAuthHeaders,
  parsePrintersResponse,
  validatePrintRequest,
  extractValidJobId,
  isValidPrinterUri,
  fetchPrinters,
  submitImagePrint
} from './uniapp-wxapp/src/utils/cupsWebClient.js';

assert.equal(normalizeBaseUrl('http://192.168.1.100:1180///'), 'http://192.168.1.100:1180');
assert.throws(() => normalizeBaseUrl(''));
assert.throws(() => normalizeBaseUrl('192.168.1.100:1180'));
// R4 P1-02: reject query string, fragment, whitespace, bad port
assert.throws(() => normalizeBaseUrl('http://192.168.1.100:1180?x=1'));
assert.throws(() => normalizeBaseUrl('http://192.168.1.100:1180#frag'));
assert.throws(() => normalizeBaseUrl('http://192.168.1.100:99999'));
assert.throws(() => normalizeBaseUrl('http://192.168.1.101:1180/abc\u0000x'));
assert.equal(isValidPrinterUri('ipp://localhost:631/printers/Brother_DCP_T520W'), true);
assert.equal(isValidPrinterUri('ipp://localhost:631/printers/Brother bad'), false);
assert.equal(isValidPrinterUri('ipp://localhost:99999/printers/A'), false);
assert.equal(isValidPrinterUri('ipp://localhost:631/printers/A\u0000B'), false);
assert.throws(() => parsePrintersResponse([{ uri: 'ipp://localhost:631/printers/A\u0000B' }]));
assert.equal(extractValidJobId(123), '123');
assert.equal(extractValidJobId('ipp://localhost:631/jobs/123'), '123');
assert.equal(extractValidJobId('ok'), '');
assert.equal(extractValidJobId(-1), '');
assert.deepEqual(buildAuthHeaders('cw_abc'), { Authorization: 'Bearer cw_abc' });
assert.throws(() => buildAuthHeaders(''));

const parsed = parsePrintersResponse({
  printers: [
    { name: 'Brother_DCP_T520W', uri: 'ipp://192.168.1.52:631/ipp/print', state: 'idle' },
    { name: 'Brother_Offline', uri: 'ipp://192.168.1.99:631/ipp/print', state: 'stopped' }
  ]
});
assert.equal(parsed.length, 2);
assert.equal(parsed[0].online, true);
assert.equal(parsed[1].online, false);
// R2/R3 P1-01: invalid JSON / HTML / error object / malformed items must reject, valid empty list allowed
assert.deepEqual(parsePrintersResponse({ printers: [] }), []);
assert.throws(() => parsePrintersResponse('<html>login</html>'));
assert.throws(() => parsePrintersResponse({ ok: false, error: 'failed' }));
assert.throws(() => parsePrintersResponse({ hello: 'world' }));
assert.throws(() => parsePrintersResponse([null]));
assert.throws(() => parsePrintersResponse([{}]));
assert.throws(() => parsePrintersResponse([{ error: 'failed' }]));

globalThis.uni = {
  request(opts) {
    opts.success({ statusCode: 200, data: '<html>login</html>' });
  }
};
await assert.rejects(() => fetchPrinters('http://192.168.1.100:1180', 'cw_123'));

globalThis.uni = {
  request(opts) {
    opts.success({ statusCode: 200, data: { ok: false, error: 'failed' } });
  }
};
await assert.rejects(() => fetchPrinters('http://192.168.1.100:1180', 'cw_123'));

const ok = validatePrintRequest({
  baseUrl: 'http://192.168.1.100:1180',
  apiKey: 'cw_123',
  printer: 'ipp://localhost:631/printers/Brother_DCP_T520W',
  filePath: '/tmp/photo.jpg',
  fileSize: 1024,
  copies: 2
});
assert.equal(ok.copiesNum, 2);

// P0-01: bare printer name must be rejected
assert.throws(() => validatePrintRequest({ baseUrl: 'http://192.168.1.100:1180', apiKey: 'cw_123', printer: 'Brother_DCP_T520W', filePath: '/tmp/a.jpg', fileSize: 100, copies: 1 }));
// P1-01: 0-byte image must be rejected
assert.throws(() => validatePrintRequest({ baseUrl: 'http://192.168.1.100:1180', apiKey: 'cw_123', printer: 'ipp://localhost:631/printers/Brother_DCP_T520W', filePath: '/tmp/a.jpg', fileSize: 0, copies: 1 }));
assert.throws(() => validatePrintRequest({ baseUrl: 'http://192.168.1.100:1180', apiKey: 'cw_123', printer: 'ipp://localhost:631/printers/Brother_DCP_T520W', filePath: '/tmp/bad.exe', fileSize: 100, copies: 1 }));
assert.throws(() => validatePrintRequest({ baseUrl: 'http://192.168.1.100:1180', apiKey: 'cw_123', printer: 'ipp://localhost:631/printers/Brother_DCP_T520W', filePath: '/tmp/big.png', fileSize: 25 * 1024 * 1024, copies: 1 }));
assert.throws(() => validatePrintRequest({ baseUrl: 'http://192.168.1.100:1180', apiKey: 'cw_123', printer: 'ipp://localhost:631/printers/Brother_DCP_T520W', filePath: '/tmp/a.png', fileSize: 100, copies: 0 }));

// P0-02 & P0-03: verify color="true"|"false", jobId parsing, and HTTP 200 ok:false rejection
let lastForm = null;
globalThis.uni = {
  uploadFile(opts) {
    lastForm = opts.formData;
    opts.success({ statusCode: 200, data: JSON.stringify({ ok: true, jobId: 999 }) });
  }
};
const resOk = await submitImagePrint({
  baseUrl: 'http://192.168.1.100:1180',
  apiKey: 'cw_123',
  printer: 'ipp://localhost:631/printers/Brother_DCP_T520W',
  filePath: '/tmp/photo.jpg',
  fileSize: 2048,
  copies: 2,
  colorMode: 'color'
});
assert.equal(lastForm.color, 'true');
assert.equal(lastForm.color_mode, undefined);
assert.equal(resOk.jobId, '999');

// R4 P0-01: real upstream job-uri must succeed and extract 123
globalThis.uni = {
  uploadFile(opts) {
    opts.success({ statusCode: 200, data: JSON.stringify({ ok: true, jobId: 'ipp://localhost:631/jobs/123' }) });
  }
};
const resUri = await submitImagePrint({
  baseUrl: 'http://192.168.1.100:1180',
  apiKey: 'cw_123',
  printer: 'ipp://localhost:631/printers/Brother_DCP_T520W',
  filePath: '/tmp/photo.jpg',
  fileSize: 2048,
  copies: 1,
  colorMode: 'color'
});
assert.equal(resUri.jobId, '123');

// R4 P0-01: ok-without-id warns user to check queue instead of faking jobId
globalThis.uni = {
  uploadFile(opts) {
    opts.success({ statusCode: 200, data: JSON.stringify({ ok: true, jobId: 'ok' }) });
  }
};
await assert.rejects(
  () => submitImagePrint({
    baseUrl: 'http://192.168.1.100:1180',
    apiKey: 'cw_123',
    printer: 'ipp://localhost:631/printers/Brother_DCP_T520W',
    filePath: '/tmp/photo.jpg',
    fileSize: 2048,
    copies: 1
  }),
  /避免重复打印/
);

// R2/R3 P0-01/P0-02: reject missing/invalid jobId or explicit error
for (const badPayload of [
  { ok: true },
  { ok: true, jobId: null },
  { id: 7, error: 'failed' },
  { jobId: -1 },
  { jobId: {} },
  { ok: false, jobId: 1 },
  { message: 'unexpected empty ack' }
]) {
  globalThis.uni = {
    uploadFile(opts) {
      opts.success({ statusCode: 200, data: JSON.stringify(badPayload) });
    }
  };
  await assert.rejects(() => submitImagePrint({
    baseUrl: 'http://192.168.1.100:1180',
    apiKey: 'cw_123',
    printer: 'ipp://localhost:631/printers/Brother_DCP_T520W',
    filePath: '/tmp/photo.jpg',
    fileSize: 2048,
    copies: 1,
    colorMode: 'monochrome'
  }));
}
console.log('JS_UNIT_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    return [
        {
            "case": "js_client_unit_and_dirty_guards",
            "pass": proc.returncode == 0 and "JS_UNIT_OK" in proc.stdout,
            "stderr": proc.stderr.strip(),
        }
    ]


def main() -> int:
    t0 = time.perf_counter()
    results: list[dict] = []
    results.extend(run_static_checks())
    results.extend(run_js_unit_checks())

    httpd = socketserver.TCPServer(("127.0.0.1", 0), MockCupsWebHandler)
    port = httpd.server_address[1]
    base = f"http://127.0.0.1:{port}"
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()

    try:
        auth_ok = {"Authorization": f"Bearer {VALID_API_KEY}"}
        fake_jpg = b"\xff\xd8\xff\xe0" + b"JFIF_TEST_DATA" * 64
        fake_png = b"\x89PNG\r\n\x1a\n" + b"PNG_TEST_DATA" * 64

        # 1. Happy: GET /api/printers
        code, data = http_call(f"{base}/api/printers", headers=auth_ok)
        results.append({
            "case": "happy_connect_printers",
            "pass": code == 200 and len(data.get("printers", [])) == 2,
            "http": code,
        })

        # 2. Happy: POST /api/print JPG
        body, ctype = build_multipart(
            {"printer": "ipp://192.168.1.52:631/ipp/print", "copies": "2", "color": "true"},
            "photo.jpg",
            fake_jpg,
        )
        code, data = http_call(f"{base}/api/print", "POST", {**auth_ok, "Content-Type": ctype}, body)
        results.append({
            "case": "happy_print_jpg",
            "pass": code == 200 and data.get("bytes") == len(fake_jpg) and bool(data.get("jobId")),
            "http": code,
        })

        # 3. Happy: POST /api/print PNG + preset_name
        body, ctype = build_multipart(
            {"printer": "ipp://192.168.1.52:631/ipp/print", "copies": "1", "color": "false", "preset_name": "A4_Photo"},
            "shot.png",
            fake_png,
        )
        code, data = http_call(f"{base}/api/print", "POST", {**auth_ok, "Content-Type": ctype}, body)
        results.append({
            "case": "happy_print_png_preset",
            "pass": code == 200 and data.get("bytes") == len(fake_png),
            "http": code,
        })

        # 4. Dirty: unauthorized
        code, _ = http_call(f"{base}/api/printers", headers={"Authorization": "Bearer wrong_key"})
        results.append({"case": "dirty_auth_rejected", "pass": code == 401, "http": code})

        # 5. Dirty: empty file
        body, ctype = build_multipart({"printer": "ipp://192.168.1.52:631/ipp/print", "copies": "1", "color": "true"}, "empty.jpg", b"")
        code, _ = http_call(f"{base}/api/print", "POST", {**auth_ok, "Content-Type": ctype}, body)
        results.append({"case": "dirty_empty_file_rejected", "pass": code == 400, "http": code})

        # 5b. Dirty: bare printer name rejected
        body, ctype = build_multipart({"printer": "Brother_DCP_T520W", "copies": "1", "color": "true"}, "a.jpg", fake_jpg)
        code, _ = http_call(f"{base}/api/print", "POST", {**auth_ok, "Content-Type": ctype}, body)
        results.append({"case": "dirty_bare_printer_name_rejected", "pass": code == 400, "http": code})

        # 6. Dirty: non-image binary
        body, ctype = build_multipart({"printer": "ipp://192.168.1.52:631/ipp/print", "copies": "1", "color": "true"}, "bad.exe", b"MZ\x90\x00FAKEEXE")
        code, _ = http_call(f"{base}/api/print", "POST", {**auth_ok, "Content-Type": ctype}, body)
        results.append({"case": "dirty_non_image_rejected", "pass": code == 400, "http": code})

        # 7. Dirty: invalid copies
        body, ctype = build_multipart({"printer": "ipp://192.168.1.52:631/ipp/print", "copies": "100", "color": "true"}, "a.jpg", fake_jpg)
        code, _ = http_call(f"{base}/api/print", "POST", {**auth_ok, "Content-Type": ctype}, body)
        results.append({"case": "dirty_copies_rejected", "pass": code == 400, "http": code})

        # 8. Dirty: offline printer
        body, ctype = build_multipart({"printer": "ipp://192.168.1.99:631/ipp/Offline", "copies": "1", "color": "true"}, "a.jpg", fake_jpg)
        code, _ = http_call(f"{base}/api/print", "POST", {**auth_ok, "Content-Type": ctype}, body)
        results.append({"case": "dirty_offline_printer_rejected", "pass": code == 503, "http": code})

        # 9. Dirty: unreachable server
        net_err = False
        try:
            http_call("http://127.0.0.1:1/api/printers", headers=auth_ok)
        except Exception:
            net_err = True
        results.append({"case": "dirty_unreachable_network_error", "pass": net_err})
    finally:
        httpd.shutdown()
        httpd.server_close()

    passed = sum(1 for r in results if r["pass"])
    total = len(results)
    receipt = {
        "ok": passed == total,
        "scope": "MOCK_CUPS_WEB_E2E_ONLY_NOT_PHYSICAL_PRINTER_PASS",
        "passed": passed,
        "total": total,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
        "results": results,
    }
    (ROOT / "tests" / "verify_receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
