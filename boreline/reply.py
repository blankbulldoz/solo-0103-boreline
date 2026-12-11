import base64
import json


def byte_payload(raw):
    return base64.b64encode(raw).decode("ascii")


def artifact_payload(artifact):
    return {"artifact": artifact.summary(), "wire": byte_payload(artifact.raw)}


def respond(request, code, body, media_type):
    request.send_response(code)
    request.send_header("Content-Type", media_type)
    request.send_header("Content-Length", str(len(body)))
    request.send_header("Cache-Control", "no-store")
    request.send_header("X-Content-Type-Options", "nosniff")
    request.end_headers()
    request.wfile.write(body)


def json_reply(request, code, payload):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    respond(request, code, body, "application/json; charset=utf-8")


def download_reply(request, code, body, filename, media_type="application/octet-stream"):
    request.send_response(code)
    request.send_header("Content-Type", media_type)
    request.send_header("Content-Length", str(len(body)))
    request.send_header("Content-Disposition", f'attachment; filename="{filename}"')
    request.send_header("Cache-Control", "no-store")
    request.send_header("X-Content-Type-Options", "nosniff")
    request.end_headers()
    request.wfile.write(body)
