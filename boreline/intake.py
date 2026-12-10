import base64
import binascii
import json

from .faults import Refusal
from .limits import MAX_BODY, MAX_FRAME


def request_json(request):
    if request.headers.get('Transfer-Encoding'):
        raise Refusal("request_length", "请发送具有固定长度的请求。")
    declared = request.headers.get_all('Content-Length') or []
    if len(declared) != 1 or not declared[0].isascii() or not declared[0].isdecimal():
        raise Refusal("request_length", "缺少可识别的请求长度。")
    if len(declared[0]) > 9 or int(declared[0]) > MAX_BODY:
        raise Refusal("request_limit", "请求超过接单上限。")
    length = int(declared[0])
    try:
        raw = request.rfile.read(length)
    except TimeoutError as exc:
        raise Refusal("request_timeout", "等待请求内容超时。") from exc
    if len(raw) != length:
        raise Refusal("request_length", "请求内容未收齐。")
    try:
        value = json.loads(raw, parse_constant=_invalid_number)
    except (ValueError, RecursionError) as exc:
        raise Refusal("request_json", "请求内容须为有效 JSON。") from exc
    if not isinstance(value, dict):
        raise Refusal("request_json", "请求内容须为 JSON 对象。")
    return value


def _invalid_number(value):
    raise ValueError(value)


def artifact_bytes(value):
    if not isinstance(value, str) or len(value) > ((MAX_FRAME + 2) // 3) * 4:
        raise Refusal("input_frame", "请提供接收上限以内的字片。")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise Refusal("input_frame", "字片传送内容无法还原为字节。") from exc
