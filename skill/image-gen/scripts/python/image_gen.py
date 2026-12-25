#!/usr/bin/env python3
import argparse
import base64
import codecs
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path


DEFAULT_BASE_URL = "https://api.catgw.com/v1"
DEFAULT_FALLBACK_BASE_URL = ""
DEFAULT_IMAGE_PROMPT = "根据参考图片生成一张新图片，保留主体与主要构图。"
active_api_key = ""


class UserError(Exception):
    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.detail = detail or {}


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise UserError("invalid_argument", message, {"usage": self.format_usage()})


def parse_positive_int(value, key):
    try:
        parsed = int(value)
    except (TypeError, ValueError) as error:
        raise UserError("invalid_argument", f"--{key} 必须是正整数", {"key": key, "value": value}) from error
    if parsed < 1:
        raise UserError("invalid_argument", f"--{key} 必须是正整数", {"key": key, "value": value})
    return parsed


def parse_args():
    parser = JsonArgumentParser(description="api.catgw.com 流式生图统一脚本")
    parser.add_argument("--mode", default="text", help="text=文生图，image=图生图，image-prompt=文+图生图，edit 为旧别名")
    parser.add_argument("--api-key", default="", help="优先使用；也可设置 IMAGE_GEN_API_KEY")
    parser.add_argument("--env-file", default=os.environ.get("IMAGE_GEN_ENV_FILE", ""), help="指定 dotenv 文件")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="主 API 地址")
    parser.add_argument("--fallback-base-url", default=DEFAULT_FALLBACK_BASE_URL, help="可选备用地址，仅在主地址网络不可达或超时才使用；默认不使用")
    parser.add_argument("--prompt", default="", help="text/image-prompt 必填；image 可省略")
    parser.add_argument("--image", action="append", default=[], help="图片路径或 URL，可重复传入")
    parser.add_argument("--images", action="append", default=[], help="逗号分隔的图片路径或 URL，可重复传入")
    parser.add_argument("--model", default="", help="图片模型，默认读取 IMAGE_GEN_MODEL，未设置时为 gpt-image-2.6-sunburst（也支持 seedream-5-5、grok-imagine-image-quality 等）")
    parser.add_argument("--transparent", action="store_true", help="透明背景 PNG，仅限 Seedream 5.5（未配置模型时选用 seedream-5-5）")
    parser.add_argument("--n", default="1", help="生成数量")
    parser.add_argument("--out", default="", help="保存文件或目录")
    parser.add_argument("--size", default="1024x1024", help="图片尺寸；Seedream 还支持 2K、16:9 等")
    parser.add_argument("--quality", default=None, help="图片质量；gpt-image 系列默认 auto，其他模型默认不传")
    parser.add_argument("--timeout", default="900", help="超时秒数")
    args = parser.parse_args()
    args.mode = normalize_mode(args.mode)
    args.n = parse_positive_int(args.n, "n")
    args.timeout = parse_positive_int(args.timeout, "timeout")
    return args


def normalize_mode(mode):
    aliases = {
        "image-to-image": "image",
        "image_to_image": "image",
        "text-image": "image-prompt",
        "text_image": "image-prompt",
        "vision": "image-prompt",
        "edit": "image-prompt",
    }
    normalized = aliases.get(str(mode or "text").lower(), str(mode or "text").lower())
    if normalized not in ("text", "image", "image-prompt"):
        raise UserError("invalid_mode", "--mode 只能是 text、image 或 image-prompt", {"mode": mode})
    return normalized


def image_args(args):
    values = list(args.image or [])
    for item in args.images or []:
        values.extend(item.split(","))
    return [value.strip() for value in values if value and value.strip()]


def build_api_url(base_url, path_with_v1):
    base = (base_url or DEFAULT_BASE_URL).rstrip("/")
    api_path = path_with_v1 if path_with_v1.startswith("/") else f"/{path_with_v1}"
    if base.endswith("/v1") and api_path.startswith("/v1/"):
        return f"{base}{api_path[3:]}"
    return f"{base}{api_path}"


def parse_dotenv(text):
    values = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key.replace("_", "").isalnum() or not (key[0].isalpha() or key[0] == "_"):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def user_env_paths():
    home = Path.home()
    if os.name == "nt":
        app_data = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        return [app_data / "codecat" / ".env", home / ".env"]
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    return [config_home / "codecat" / ".env", home / ".env"]


def load_dotenv(env_file):
    candidates = [Path(env_file)] if env_file else [Path.cwd() / ".env", *user_env_paths()]
    values = {}
    for candidate in dict.fromkeys(candidates):
        try:
            loaded = parse_dotenv(candidate.read_text(encoding="utf-8"))
            if loaded.get("IMAGE_GEN_API_KEY"):
                return loaded
        except FileNotFoundError:
            if env_file:
                raise UserError("env_file_not_found", "指定的 .env 文件不存在", {"envFile": str(candidate)})
        except OSError as error:
            if env_file:
                raise UserError("env_file_unreadable", "指定的 .env 文件无法读取", {"envFile": str(candidate), "reason": str(error)})
    return values


def resolve_api_key(args, env_file):
    # Never fall back to OPENAI_API_KEY: it is usually a real OpenAI key and must not be sent here.
    api_key = args.api_key or os.environ.get("IMAGE_GEN_API_KEY") or env_file.get("IMAGE_GEN_API_KEY") or ""
    if not api_key:
        raise UserError(
            "missing_api_key",
            "缺少生图 API Key。请打开 https://codecat.fun/keys，按图片模型创建对应分组（如「Codex Pro（外接版）」「Seedream（官方直供）」「Grok 企业版」）的密钥，然后设置 IMAGE_GEN_API_KEY 环境变量或 .env 文件。该密钥仅用于本机调用 api.catgw.com 图片接口。",
            {"key": "IMAGE_GEN_API_KEY", "setupUrl": "https://codecat.fun/keys", "group": "Codex Pro（外接版）"},
        )
    return api_key


def is_url(value):
    return value.startswith("http://") or value.startswith("https://")


def fetch_image_url(url, timeout):
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "codecat-image-gen/2.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if status < 200 or status >= 300:
                raise UserError("image_url_http_error", "图片链接返回非成功状态码", {"image": url, "status": status})
            content_type = response.headers.get("content-type", "image/png").split(";")[0]
            if not content_type.startswith("image/"):
                raise UserError("image_url_not_image", "图片链接返回的内容不是图片", {"image": url, "contentType": content_type})
            return response.read(), content_type, Path(urllib.parse.urlparse(url).path).name or "source.png"
    except urllib.error.HTTPError as error:
        raise UserError("image_url_http_error", "图片链接返回非成功状态码", {"image": url, "status": error.code}) from error
    except (urllib.error.URLError, socket.timeout, TimeoutError) as error:
        raise UserError("image_url_fetch_failed", "图片链接无法打开", {"image": url, "reason": str(error)}) from error


def data_url_to_file(value):
    header, separator, encoded = value.partition(",")
    if not separator or ";base64" not in header.lower():
        raise UserError("invalid_image_data_url", "图片 data URL 无效，必须使用 data:image/...;base64,... 格式")
    content_type = header[5:].split(";", 1)[0].strip() or "image/png"
    if not content_type.lower().startswith("image/"):
        raise UserError("image_data_url_not_image", "图片 data URL 的 MIME 类型不是 image/*")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as error:
        raise UserError("invalid_image_data_url", "图片 data URL 的 base64 内容无效") from error
    extension = content_type.split("/", 1)[1].split("+", 1)[0] or "png"
    return data, content_type, f"source.{extension}"


def image_to_multipart_file(image, timeout):
    if is_url(image):
        return fetch_image_url(image, timeout)
    if image.startswith("data:"):
        return data_url_to_file(image)
    path = Path(image)
    if not path.is_file():
        raise UserError("image_path_not_found", "本地图片路径不存在或不是文件", {"image": image})
    try:
        content_type = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
        }.get(path.suffix.lower(), "image/png")
        return path.read_bytes(), content_type, path.name
    except OSError as error:
        raise UserError("image_path_unreadable", "本地图片不可读取", {"image": image, "reason": str(error)}) from error


def json_request(url, api_key, body, timeout):
    payload = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=payload, method="POST", headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    })
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        body_text = error.read().decode("utf-8", errors="replace")
        raise UserError("api_http_error", "生图接口返回非成功状态码", {"url": url, "status": error.code, "body": body_text}) from error
    except (urllib.error.URLError, socket.timeout, TimeoutError) as error:
        reason = getattr(error, "reason", error)
        code = "request_timeout" if isinstance(error, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower() else "network_error"
        raise UserError(code, "接口请求超时" if code == "request_timeout" else "接口请求网络失败", {"url": url, "timeout": timeout, "reason": str(reason)}) from error


def multipart_request(url, api_key, fields, files, timeout):
    boundary = f"----codecat{uuid.uuid4().hex}"
    body = bytearray()
    for name, value in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(str(value).encode())
        body.extend(b"\r\n")
    for name, file_info in files.items():
        data, content_type, filename = file_info
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode())
        body.extend(f"Content-Type: {content_type}\r\n\r\n".encode())
        body.extend(data)
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    request = urllib.request.Request(url, data=bytes(body), method="POST", headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Accept": "text/event-stream",
    })
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        body_text = error.read().decode("utf-8", errors="replace")
        raise UserError("api_http_error", "生图接口返回非成功状态码", {"url": url, "status": error.code, "body": body_text}) from error
    except (urllib.error.URLError, socket.timeout, TimeoutError) as error:
        reason = getattr(error, "reason", error)
        code = "request_timeout" if isinstance(error, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower() else "network_error"
        raise UserError(code, "接口请求超时" if code == "request_timeout" else "接口请求网络失败", {"url": url, "timeout": timeout, "reason": str(reason)}) from error


def request_with_fallback(request, args, api_key):
    try:
        response = request["open"](request["url"])
        return response, request["url"]
    except UserError as error:
        if error.code not in ("network_error", "request_timeout"):
            raise
        if not args.fallback_base_url:
            raise
        fallback_url = build_api_url(args.fallback_base_url, request["path"])
        if fallback_url == request["url"]:
            raise
        try:
            return request["open"](fallback_url), fallback_url
        except UserError as fallback_error:
            raise UserError(error.code, f"{error}；备用地址也无法连接", {"primary": error.detail, "fallback": fallback_error.detail}) from fallback_error


def read_api_chunk(response, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise UserError("request_timeout", "接口请求超时")
    if response.fp is None:
        return b""
    # urllib's HTTPResponse exposes the active connection through its raw reader.
    # Bound each read by the remaining total budget, including SSE heartbeats.
    response.fp.raw._sock.settimeout(remaining)
    return response.read1(4096)


def iter_sse_json(response, deadline):
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    buffer = ""
    while True:
        chunk = read_api_chunk(response, deadline)
        if not chunk:
            break
        buffer += decoder.decode(chunk)
        frames = re.split(r'\r?\n\r?\n', buffer)
        buffer = frames.pop()
        for frame in frames:
            event = parse_sse_frame(frame)
            if event == "[DONE]":
                return
            if event is not None:
                yield event
    event = parse_sse_frame(buffer + decoder.decode(b'', final=True))
    if event == "[DONE]":
        return
    if event is not None:
        yield event


def iter_image_events(response, deadline):
    content_type = response.headers.get("content-type", "").lower()
    if "application/json" in content_type:
        try:
            chunks = []
            while True:
                chunk = read_api_chunk(response, deadline)
                if not chunk:
                    break
                chunks.append(chunk)
            yield json.loads(b"".join(chunks).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise UserError("json_parse_error", "图片接口返回的 JSON 无法解析", {"reason": str(error)}) from error
        return
    yield from iter_sse_json(response, deadline)


def parse_sse_frame(frame):
    # 个别接口会把一条事件的 JSON 分成多行输出（续行没有 data: 前缀），这里一并接上
    lines, in_data = [], False
    for line in frame.splitlines():
        if line.startswith("data:"):
            lines.append(line[5:].lstrip())
            in_data = True
        elif in_data and line and not line.startswith(("event:", "id:", "retry:", ":")):
            lines.append(line)
        else:
            in_data = False
    data = "\n".join(lines).strip()
    if not data:
        return None
    if data == "[DONE]":
        return data
    try:
        return json.loads(data)
    except json.JSONDecodeError as error:
        raise UserError("sse_json_parse_error", "SSE data 不是合法 JSON", {"data": data, "reason": str(error)}) from error


def raise_if_error_event(event):
    if event.get("type") not in ("error", "response.failed"):
        return
    message = ((event.get("response") or {}).get("error") or {}).get("message") or (event.get("error") or {}).get("message") or ""
    raise UserError("api_stream_error", "生图接口在流式事件中返回错误", {"type": event.get("type"), "message": message})


def collect_images(event, images=None):
    images = images if images is not None else []
    if not isinstance(event, dict):
        return images
    if event.get("type") in ("image_generation_call", "response.image_generation_call.completed") and isinstance(event.get("result"), str):
        images.append(event["result"])
    for key in ("b64_json", "base64", "image_base64", "partial_image_b64"):
        value = event.get(key)
        if isinstance(value, str) and value:
            images.append(value)
    for key in ("data", "images", "output"):
        for item in event.get(key) or []:
            collect_images(item, images)
    for item in ((event.get("response") or {}).get("output") or []):
        collect_images(item, images)
    collect_images(event.get("item"), images)
    return images


def output_path_for(out, index, total, default_name):
    target = Path(out or default_name)
    is_directory = str(out or "").endswith(("/", "\\")) or target.suffix == ""
    if is_directory:
        name = default_name if total == 1 else f"{Path(default_name).stem}-{index + 1}{Path(default_name).suffix}"
        return target / name
    if total == 1:
        return target
    return target.with_name(f"{target.stem}-{index + 1}{target.suffix}")


def collect_image_urls(event):
    # 有的模型（如 Grok 图片编辑）只返回临时图片链接 data[].url，没有 b64_json，这时下载链接里的图片
    urls = []
    if isinstance(event, dict):
        for item in (event.get("data") or []) + (event.get("images") or []):
            url = item.get("url") if isinstance(item, dict) else None
            if isinstance(url, str) and is_url(url):
                urls.append(url)
    return urls


def save_images(images, out, default_name):
    paths = []
    for index, image in enumerate(images):
        file_path = output_path_for(out, index, len(images), default_name).resolve()
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(base64.b64decode(image))
        paths.append(str(file_path))
    return paths


def build_request(args, mode, api_key):
    fields = {
        "model": args.model, "prompt": args.prompt or DEFAULT_IMAGE_PROMPT, "n": args.n, "size": args.size,
        "stream": True if mode == "text" else "true", "response_format": "b64_json",
    }
    quality = args.quality or ("auto" if args.model.startswith("gpt-image") else None)
    if quality:
        fields["quality"] = quality
    if args.transparent:
        if not re.fullmatch(r"(?:(?:doubao|dola)-)?seedream-5[.-]5(?:-\d+)?", args.model, re.I):
            raise UserError("invalid_argument", "--transparent 仅支持 Seedream 5.5，请使用对应分组的密钥和 --model seedream-5-5")
        fields.update(background="transparent", output_format="png")
    if mode == "text":
        if not args.prompt:
            raise UserError("missing_argument", "text 模式必须传入 --prompt", {"key": "prompt"})
        path = "/v1/images/generations"
        url = build_api_url(args.base_url, path)
        return {"path": path, "url": url, "default_name": "generated-image.png", "open": lambda target: json_request(target, api_key, fields, args.timeout)}

    images = image_args(args)
    if not images:
        raise UserError("missing_argument", f"{mode} 模式至少传入一个 --image", {"key": "image", "mode": mode})
    if mode == "image-prompt" and not args.prompt:
        raise UserError("missing_argument", "image-prompt 模式必须传入 --prompt", {"key": "prompt"})
    uploads = [image_to_multipart_file(image, args.timeout) for image in images]
    path = "/v1/images/edits"
    url = build_api_url(args.base_url, path)
    return {"path": path, "url": url, "default_name": "generated-image.png", "open": lambda target: multipart_request(target, api_key, fields, {"image": uploads[0]} if len(uploads) == 1 else {f"image[{index}]": upload for index, upload in enumerate(uploads)}, args.timeout)}


def main():
    global active_api_key
    args = parse_args()
    if any(flag in sys.argv[1:] for flag in ("--help", "-h")):
        print("用法：python3 scripts/python/image_gen.py --mode text|image|image-prompt --prompt <提示词> [参数]")
        return
    env_file = load_dotenv(args.env_file)
    api_key = resolve_api_key(args, env_file)
    default_model = "seedream-5-5" if args.transparent else "gpt-image-2.6-sunburst"
    args.model = args.model or os.environ.get("IMAGE_GEN_MODEL") or env_file.get("IMAGE_GEN_MODEL") or default_model
    active_api_key = api_key
    request = build_request(args, args.mode, api_key)
    deadline = time.monotonic() + args.timeout
    response, actual_url = request_with_fallback(request, args, api_key)
    with response:
        images = []
        for event in iter_image_events(response, deadline):
            raise_if_error_event(event)
            if event.get("type") in ("image_generation.partial_image", "image_edit.partial_image", "response.image_generation_call.partial_image"):
                continue
            event_images = collect_images(event)
            if not event_images:
                for url in collect_image_urls(event)[:args.n - len(images)]:
                    data, _content_type, _name = fetch_image_url(url, args.timeout)
                    event_images.append(base64.b64encode(data).decode("ascii"))
            images.extend(event_images)
            if len(images) >= args.n:
                break
    if not images:
        raise UserError("no_image_result", "流结束前没有收到图片结果数据", {"mode": args.mode, "url": actual_url})
    paths = save_images(images[:args.n], args.out, request["default_name"])
    if len(paths) < args.n:
        raise UserError("incomplete_image_result", "返回图片数量不足，已保存收到的图片", {"paths": paths, "requested": args.n})
    print(json.dumps({"ok": True, "mode": args.mode, "paths": paths, "baseUrl": urllib.parse.urlparse(actual_url).scheme + "://" + urllib.parse.urlparse(actual_url).netloc}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except UserError as error:
        output = json.dumps({"ok": False, "code": error.code, "message": str(error), "detail": error.detail}, ensure_ascii=False, indent=2)
        print(output.replace(active_api_key, "[redacted]") if active_api_key else output, file=sys.stderr)
        raise SystemExit(1)
    except Exception as error:
        output = json.dumps({"ok": False, "code": "request_timeout" if isinstance(error, (socket.timeout, TimeoutError)) else "unexpected_error", "message": str(error), "detail": {}}, ensure_ascii=False, indent=2)
        print(output.replace(active_api_key, "[redacted]") if active_api_key else output, file=sys.stderr)
        raise SystemExit(1)
