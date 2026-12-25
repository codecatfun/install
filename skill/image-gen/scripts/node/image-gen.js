#!/usr/bin/env node
/* eslint-disable @typescript-eslint/no-var-requires */
const os = require("node:os");
const { mkdir, readFile, writeFile } = require("node:fs/promises");
const path = require("node:path");

const DEFAULT_BASE_URL = "https://api.catgw.com/v1";
const DEFAULT_FALLBACK_BASE_URL = "";
const DEFAULT_IMAGE_PROMPT = "根据参考图片生成一张新图片，保留主体与主要构图。";
let activeApiKey = "";

class UserError extends Error {
  constructor(code, message, detail = {}) {
    super(message);
    this.code = code;
    this.detail = detail;
  }
}

function addArg(args, key, value) {
  if (args[key] === undefined) args[key] = value;
  else if (Array.isArray(args[key])) args[key].push(value);
  else args[key] = [args[key], value];
}

function parseArgs(argv = process.argv.slice(2)) {
  const args = {};
  for (let i = 0; i < argv.length; i += 1) {
    const item = argv[i];
    if (!item.startsWith("--")) continue;
    const equalAt = item.indexOf("=");
    if (equalAt > 2) {
      addArg(args, item.slice(2, equalAt), item.slice(equalAt + 1));
      continue;
    }
    const key = item.slice(2);
    const next = argv[i + 1];
    if (!next || next.startsWith("--")) addArg(args, key, "true");
    else {
      addArg(args, key, next);
      i += 1;
    }
  }
  return args;
}

function firstArg(args, key, fallback = "") {
  const value = args[key];
  return Array.isArray(value) ? value[0] || fallback : value || fallback;
}

function imageArgs(args) {
  const values = [];
  const direct = args.image;
  if (Array.isArray(direct)) values.push(...direct);
  else if (direct) values.push(direct);
  const commaSeparated = args.images;
  const imageList = Array.isArray(commaSeparated) ? commaSeparated : [commaSeparated];
  for (const value of imageList) {
    if (value) values.push(...value.split(","));
  }
  return values.map((value) => value.trim()).filter(Boolean);
}

function usage() {
  return [
    "用法：node scripts/node/image-gen.js --mode text|image|image-prompt --prompt <提示词> [参数]",
    "",
    "模式：",
    "  text                  文生图：只传提示词，调用 /v1/images/generations",
    "  image                 图生图：传一张或多张图片，提示词可省略",
    "  image-prompt          文+图生图：传一张或多张图片和提示词",
    "  edit                  image-prompt 的旧兼容别名",
    "",
    "通用参数：",
    "  --api-key <key>       优先级最高；其次 IMAGE_GEN_API_KEY 环境变量或 .env",
    "  --env-file <path>     指定 dotenv 文件，默认查找当前目录 .env 和用户配置文件",
    "  --base-url <url>      默认 https://api.catgw.com/v1，兼容不带 /v1",
    "  --fallback-base-url   可选备用地址，仅在主地址网络不可达或超时才使用；默认不使用",
    "  --prompt <text>       text 和 image-prompt 必填；image 省略时使用默认提示词",
    "  --image <url>         可重复传入公网 HTTPS 图片 URL，image/image-prompt 必填",
    "  --images <url,url,...>以逗号分隔的公网图片 URL（也可重复传入）",
    "  --model <model>       默认读取 IMAGE_GEN_MODEL，未设置时为 gpt-image-2.6-sunburst（也支持 seedream-5-5、grok-imagine-image-quality 等）",
    "  --transparent         透明背景 PNG，仅限 Seedream 5.5（未配置模型时选用 seedream-5-5）",
    "  --n <number>          生成数量，默认 1",
    "  --out <path|dir>      保存位置，默认 generated-image.png",
    "  --size <size>         默认 1024x1024，可用 1536x1024、1024x1536；Seedream 还支持 2K、16:9 等",
    "  --quality <quality>   gpt-image 系列默认 auto；其他模型默认不传",
    "  --timeout <seconds>   默认 900",
  ].join("\n");
}

function intArg(args, key, fallback) {
  const raw = firstArg(args, key, String(fallback));
  const value = Number.parseInt(raw, 10);
  if (!Number.isFinite(value) || value < 1) {
    throw new UserError("invalid_argument", `--${key} 必须是正整数`, { key, value: raw });
  }
  return value;
}

function normalizeMode(mode) {
  const value = String(mode || "text").toLowerCase();
  const aliases = {
    "image-to-image": "image",
    "image_to_image": "image",
    "text-image": "image-prompt",
    "text_image": "image-prompt",
    vision: "image-prompt",
    edit: "image-prompt",
  };
  const normalized = aliases[value] || value;
  if (!["text", "image", "image-prompt"].includes(normalized)) {
    throw new UserError("invalid_mode", "--mode 只能是 text、image 或 image-prompt", { mode });
  }
  return normalized;
}

function buildApiUrl(baseUrl, pathWithV1) {
  const base = (baseUrl || DEFAULT_BASE_URL).replace(/\/+$/, "");
  const apiPath = pathWithV1.startsWith("/") ? pathWithV1 : `/${pathWithV1}`;
  if (base.endsWith("/v1") && apiPath.startsWith("/v1/")) return `${base}${apiPath.slice(3)}`;
  return `${base}${apiPath}`;
}

function contentTypeFromPath(filePath) {
  const ext = path.extname(filePath).toLowerCase();
  if (ext === ".jpg" || ext === ".jpeg") return "image/jpeg";
  if (ext === ".webp") return "image/webp";
  if (ext === ".gif") return "image/gif";
  return "image/png";
}

function parseDotEnv(text) {
  const values = {};
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const match = line.match(/^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/);
    if (!match) continue;
    let value = match[2].trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    values[match[1]] = value;
  }
  return values;
}

function userEnvPaths() {
  const home = os.homedir();
  if (process.platform === "win32") {
    const appData = process.env.APPDATA || path.join(home, "AppData", "Roaming");
    return [path.join(appData, "codecat", ".env"), path.join(home, ".env")];
  }
  const configHome = process.env.XDG_CONFIG_HOME || path.join(home, ".config");
  return [path.join(configHome, "codecat", ".env"), path.join(home, ".env")];
}

async function loadDotEnv(args) {
  const explicit = firstArg(args, "env-file", process.env.IMAGE_GEN_ENV_FILE || "");
  const candidates = explicit ? [explicit] : [path.join(process.cwd(), ".env"), ...userEnvPaths()];
  const values = {};
  for (const candidate of [...new Set(candidates)]) {
    try {
      const loaded = parseDotEnv(await readFile(candidate, "utf8"));
      if (loaded.IMAGE_GEN_API_KEY) return loaded;
    } catch (error) {
      if (explicit && error.code === "ENOENT") {
        throw new UserError("env_file_not_found", "指定的 .env 文件不存在", { envFile: candidate });
      }
      if (explicit) {
        throw new UserError("env_file_unreadable", "指定的 .env 文件无法读取", { envFile: candidate });
      }
    }
  }
  return values;
}

async function resolveApiKey(args, envFile) {
  // Never fall back to OPENAI_API_KEY: it is usually a real OpenAI key and must not be sent here.
  const apiKey = firstArg(args, "api-key") || process.env.IMAGE_GEN_API_KEY || envFile.IMAGE_GEN_API_KEY || "";
  if (!apiKey) {
    throw new UserError(
      "missing_api_key",
      "缺少生图 API Key。请打开 https://codecat.fun/keys，按图片模型创建对应分组（如「Codex Pro（外接版）」「Seedream（官方直供）」「Grok 企业版」）的密钥，然后设置 IMAGE_GEN_API_KEY 环境变量或 .env 文件。该密钥仅用于本机调用 api.catgw.com 图片接口。",
      { key: "IMAGE_GEN_API_KEY", setupUrl: "https://codecat.fun/keys", group: "Codex Pro（外接版）" },
    );
  }
  return apiKey;
}

async function fetchImageUrl(url, timeoutSeconds) {
  let response;
  try {
    response = await fetch(url, { signal: AbortSignal.timeout(timeoutSeconds * 1000) });
  } catch (error) {
    throw new UserError("image_url_fetch_failed", "图片链接无法打开", { image: url, reason: error.message });
  }
  if (!response.ok) {
    throw new UserError("image_url_http_error", "图片链接返回非成功状态码", { image: url, status: response.status });
  }
  const contentType = response.headers.get("content-type")?.split(";")[0] || "image/png";
  if (!contentType.startsWith("image/")) {
    throw new UserError("image_url_not_image", "图片链接返回的内容不是图片", { image: url, contentType });
  }
  return { bytes: await response.arrayBuffer(), contentType, name: path.basename(new URL(url).pathname) || "source.png" };
}

function dataUrlToFile(value) {
  const match = value.match(/^data:([^;,]+)?;base64,([\s\S]+)$/i);
  if (!match) {
    throw new UserError("invalid_image_data_url", "图片 data URL 无效，必须使用 data:image/...;base64,... 格式");
  }
  const contentType = match[1] || "image/png";
  if (!contentType.toLowerCase().startsWith("image/")) {
    throw new UserError("image_data_url_not_image", "图片 data URL 的 MIME 类型不是 image/*");
  }
  const extension = contentType.split("/")[1].split("+")[0] || "png";
  return { bytes: Buffer.from(match[2], "base64"), contentType, name: `source.${extension}` };
}

async function imageToMultipartFile(image, timeoutSeconds) {
  if (/^https?:\/\//i.test(image)) return fetchImageUrl(image, timeoutSeconds);
  if (/^data:/i.test(image)) return dataUrlToFile(image);
  try {
    const bytes = await readFile(image);
    return { bytes, contentType: contentTypeFromPath(image), name: path.basename(image) || "source.png" };
  } catch {
    throw new UserError("image_path_not_found", "本地图片路径不存在或不可读取", { image });
  }
}

function buildMultipartForm(fields, files) {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) form.append(key, String(value));
  for (const file of files) {
    form.append("image", new Blob([file.bytes], { type: file.contentType }), file.name);
  }
  return form;
}

function timeoutSignal(seconds) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), seconds * 1000);
  return { signal: controller.signal, clear: () => clearTimeout(timer) };
}

async function fetchWithTimeout(url, options, timeoutSeconds) {
  const timeout = timeoutSignal(timeoutSeconds);
  try {
    const response = await fetch(url, { ...options, signal: timeout.signal });
    return { response, ...timeout };
  } catch (error) {
    timeout.clear();
    if (error.name === "AbortError") throw new UserError("request_timeout", "接口请求超时", { timeout: timeoutSeconds, url });
    throw new UserError("network_error", "接口请求网络失败", { url, reason: error.message });
  }
}

async function requestWithFallback(request, args) {
  const primaryUrl = request.url;
  try {
    return await fetchWithTimeout(primaryUrl, request.optionsFactory(), request.timeout);
  } catch (error) {
    if (!["network_error", "request_timeout"].includes(error.code)) throw error;
    const fallbackBase = firstArg(args, "fallback-base-url", DEFAULT_FALLBACK_BASE_URL);
    if (!fallbackBase) throw error;
    const fallbackUrl = buildApiUrl(fallbackBase, request.path);
    if (fallbackUrl === primaryUrl) throw error;
    try {
      const result = await fetchWithTimeout(fallbackUrl, request.optionsFactory(), request.timeout);
      request.url = fallbackUrl;
      return result;
    } catch (fallbackError) {
      throw new UserError(error.code, `${error.message}；备用地址也无法连接`, {
        primary: error.detail,
        fallback: fallbackError.detail || { url: fallbackUrl },
      });
    }
  }
}

async function ensureOkResponse(response, url) {
  if (response.ok) return;
  throw new UserError("api_http_error", "生图接口返回非成功状态码", {
    url,
    status: response.status,
    body: await response.text().catch(() => ""),
  });
}

async function* readSseJson(response) {
  if (!response.body) throw new UserError("stream_unreadable", "响应没有可读取的 SSE 流");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const parseFrame = (frame) => {
    // 个别接口会把一条事件的 JSON 分成多行输出（续行没有 data: 前缀），这里一并接上
    const lines = [];
    let inData = false;
    for (const line of frame.split(/\r?\n/)) {
      if (line.startsWith("data:")) {
        lines.push(line.slice(5).trimStart());
        inData = true;
      } else if (inData && line && !/^(event:|id:|retry:|:)/.test(line)) {
        lines.push(line);
      } else {
        inData = false;
      }
    }
    const data = lines.join("\n").trim();
    if (!data) return null;
    if (data === "[DONE]") return data;
    try {
      return JSON.parse(data);
    } catch (error) {
      throw new UserError("sse_json_parse_error", "SSE data 不是合法 JSON", { data, reason: error.message });
    }
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() || "";
      for (const frame of frames) {
        const event = parseFrame(frame);
        if (event === "[DONE]") return;
        if (event) yield event;
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) {
      const event = parseFrame(buffer);
      if (event === "[DONE]") return;
      if (event) yield event;
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

async function* readImageEvents(response) {
  const contentType = (response.headers.get("content-type") || "").toLowerCase();
  if (contentType.includes("application/json")) {
    try {
      yield await response.json();
      return;
    } catch (error) {
      throw new UserError("json_parse_error", "图片接口返回的 JSON 无法解析", { reason: error.message });
    }
  }
  yield* readSseJson(response);
}

function isPartialImageEvent(event) {
  return ["image_generation.partial_image", "image_edit.partial_image", "response.image_generation_call.partial_image"].includes(event?.type);
}

function throwIfErrorEvent(event) {
  if (event?.type !== "error" && event?.type !== "response.failed") return;
  throw new UserError("api_stream_error", "生图接口在流式事件中返回错误", {
    type: event.type,
    message: event.response?.error?.message || event.error?.message || "",
  });
}

function collectImages(event, images = []) {
  if (!event || typeof event !== "object") return images;
  if (["image_generation_call", "response.image_generation_call.completed"].includes(event.type) && typeof event.result === "string") images.push(event.result);
  for (const key of ["b64_json", "base64", "image_base64", "partial_image_b64"]) {
    if (typeof event[key] === "string" && event[key]) images.push(event[key]);
  }
  for (const item of event.data || []) collectImages(item, images);
  for (const item of event.images || []) collectImages(item, images);
  for (const item of event.output || []) collectImages(item, images);
  for (const item of event.response?.output || []) collectImages(item, images);
  collectImages(event.item, images);
  return images;
}

// 有的模型（如 Grok 图片编辑）只返回临时图片链接 data[].url，没有 b64_json，这时下载链接里的图片
function collectImageUrls(event, urls = []) {
  if (!event || typeof event !== "object") return urls;
  for (const item of [...(event.data || []), ...(event.images || [])]) {
    if (item && typeof item.url === "string" && /^https?:\/\//i.test(item.url)) urls.push(item.url);
  }
  return urls;
}

function outputPathFor(out, index, total, defaultName) {
  const target = out || defaultName;
  const ext = path.extname(target);
  const isDirectory = target.endsWith("/") || target.endsWith("\\") || !ext;
  if (isDirectory) {
    const name = total > 1 ? defaultName.replace(/(\.[^.]+)$/, `-${index + 1}$1`) : defaultName;
    return path.resolve(target, name);
  }
  if (total === 1) return path.resolve(target);
  return path.resolve(path.dirname(target), `${path.basename(target, ext)}-${index + 1}${ext}`);
}

async function saveImages(base64Images, out, defaultName) {
  const paths = [];
  for (let i = 0; i < base64Images.length; i += 1) {
    const filePath = outputPathFor(out, i, base64Images.length, defaultName);
    await mkdir(path.dirname(filePath), { recursive: true });
    await writeFile(filePath, Buffer.from(base64Images[i], "base64"));
    paths.push(filePath);
  }
  return paths;
}

async function buildRequest(args, mode, apiKey) {
  const timeout = intArg(args, "timeout", 900);
  const n = intArg(args, "n", 1);
  const prompt = firstArg(args, "prompt");
  const baseUrl = firstArg(args, "base-url", DEFAULT_BASE_URL);
  const model = firstArg(args, "model");
  const fields = { model, n, size: firstArg(args, "size", "1024x1024"), stream: true, response_format: "b64_json" };
  const quality = firstArg(args, "quality", model.startsWith("gpt-image") ? "auto" : "");
  if (quality) fields.quality = quality;
  if (args.transparent) {
    if (!/^(?:(?:doubao|dola)-)?seedream-5[.-]5(?:-\d+)?$/i.test(model)) {
      throw new UserError("invalid_argument", "--transparent 仅支持 Seedream 5.5，请使用对应分组的密钥和 --model seedream-5-5");
    }
    fields.background = "transparent";
    fields.output_format = "png";
  }
  if (mode === "text") {
    if (!prompt) throw new UserError("missing_argument", "text 模式必须传入 --prompt", { key: "prompt" });
    return {
      path: "/v1/images/generations",
      url: buildApiUrl(baseUrl, "/v1/images/generations"),
      defaultOut: "generated-image.png",
      timeout,
      optionsFactory: () => ({
        method: "POST",
        headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ ...fields, prompt }),
      }),
    };
  }
  const images = imageArgs(args);
  if (!images.length) throw new UserError("missing_argument", `${mode} 模式至少传入一个 --image`, { key: "image", mode });
  if (mode === "image-prompt" && !prompt) throw new UserError("missing_argument", "image-prompt 模式必须传入 --prompt", { key: "prompt" });
  const files = [];
  for (const image of images) files.push(await imageToMultipartFile(image, timeout));
  return {
    path: "/v1/images/edits",
    url: buildApiUrl(baseUrl, "/v1/images/edits"),
    defaultOut: "generated-image.png",
    timeout,
    optionsFactory: () => ({
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}`, Accept: "text/event-stream" },
      body: buildMultipartForm({ ...fields, prompt: prompt || DEFAULT_IMAGE_PROMPT }, files),
    }),
  };
}

async function main() {
  const args = parseArgs();
  if (args.help) {
    process.stdout.write(`${usage()}\n`);
    return;
  }
  const mode = normalizeMode(firstArg(args, "mode", "text"));
  const envFile = await loadDotEnv(args);
  const apiKey = await resolveApiKey(args, envFile);
  if (args.transparent !== undefined && args.transparent !== "true") throw new UserError("invalid_argument", "--transparent 无需参数");
  if (!firstArg(args, "model")) args.model = process.env.IMAGE_GEN_MODEL || envFile.IMAGE_GEN_MODEL || (args.transparent ? "seedream-5-5" : "gpt-image-2.6-sunburst");
  activeApiKey = apiKey;
  const request = await buildRequest(args, mode, apiKey);
  const { response, signal, clear } = await requestWithFallback(request, args);
  try {
    await ensureOkResponse(response, request.url);
    const images = [];
    const count = intArg(args, "n", 1);
    for await (const event of readImageEvents(response)) {
      throwIfErrorEvent(event);
      if (isPartialImageEvent(event)) continue;
      const eventImages = collectImages(event);
      if (!eventImages.length) {
        const urls = collectImageUrls(event).slice(0, count - images.length);
        for (const url of urls) {
          const file = await fetchImageUrl(url, intArg(args, "timeout", 900));
          eventImages.push(Buffer.from(file.bytes).toString("base64"));
        }
      }
      images.push(...eventImages);
      if (images.length >= count) break;
    }
    if (!images.length) throw new UserError("no_image_result", "流结束前没有收到图片结果数据", { mode, url: request.url });
    const paths = await saveImages(images.slice(0, count), firstArg(args, "out"), request.defaultOut);
    if (paths.length < count) throw new UserError("incomplete_image_result", "返回图片数量不足，已保存收到的图片", { paths, requested: count });
    process.stdout.write(`${JSON.stringify({ ok: true, mode, paths, baseUrl: new URL(request.url).origin }, null, 2)}\n`);
  } catch (error) {
    if (signal.aborted) throw new UserError("request_timeout", "接口请求超时", { timeout: request.timeout });
    throw error;
  } finally {
    clear();
    if (!response.body?.locked) await response.body?.cancel().catch(() => {});
  }
}

main().catch((error) => {
  let output = JSON.stringify({ ok: false, code: error.code || "unexpected_error", message: error.message || String(error), detail: error.detail || {} }, null, 2);
  if (activeApiKey) output = output.replaceAll(activeApiKey, "[redacted]");
  process.stderr.write(`${output}\n`);
  process.exitCode = 1;
});
