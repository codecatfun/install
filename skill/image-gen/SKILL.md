---
name: image-gen
description: 通过 api.catgw.com 的流式 OpenAI 图片接口进行文生图、图生图、文+图生图和透明背景 PNG 生成，兼容 OpenClaw、Hermes、Codex、Claude Code、OpenCode 及其他可执行 Node.js/Python 的客户端。
---

# Codecat 生图技能

本技能包包含两个无需第三方依赖的可执行脚本：

- `scripts/node/image-gen.js`：Node.js 18+。
- `scripts/python/image_gen.py`：Python 3.8+ 标准库。
- `references/api-recipes.md`：当前 `/docs/api-scripts` 接口示例。
- `INSTALL.md`：安装、密钥配置和跨平台使用说明。

优先安装完整目录，而不是只复制 `SKILL.md`。如果只能读取主文件，请再显式读取同目录下的脚本和配方文件。

## 接口和模式

所有图片请求都必须使用流式响应。默认图片模型是 `gpt-image-2.6-sunburst`（可用环境变量 `IMAGE_GEN_MODEL` 修改默认值），也可通过 `--model` 传入网关支持的其他图片模型，例如 `seedream-5-5`（Seedream 5.5，官方模型 ID `doubao-seedream-5-5-261028`）、`grok-imagine-image-quality`、`grok-imagine-image`：

1. **文生图**：`POST /v1/images/generations`，请求体包含 `prompt`。
2. **图生图**：`POST /v1/images/edits`，使用 multipart 上传一个或多个 `image` 文件；提示词省略时使用脚本默认提示词。
3. **文+图生图**：`POST /v1/images/edits`，使用 multipart 上传一个或多个 `image` 文件并提交 `prompt`。

带图请求使用 multipart；`--image` 可以传本地路径、`data:image/...;base64,...` 或远程 URL，并可重复传入多张。接口响应可能是普通 JSON 或 SSE，脚本会自动兼容。

```bash
node scripts/node/image-gen.js --mode text --prompt "生成一张太空猫" --out ./cat.png
node scripts/node/image-gen.js --mode text --model seedream-5-5 --size 16:9 --prompt "一张电影感横幅图" --out ./banner.png
node scripts/node/image-gen.js --mode image --image ./reference.png --out ./variation.png
node scripts/node/image-gen.js --mode image-prompt --prompt "改成科技风，保留主体" --image ./a.png --image ./b.png --out ./result.png
python3 scripts/python/image_gen.py --mode image-prompt --prompt "融合两张参考图" --images ./a.png,./b.png --out ./result.png
```

旧命令 `--mode edit` 仍可使用，它等价于 `image-prompt`。

## 透明背景 PNG

用户明确要求透明背景、去背或带 Alpha 通道的 PNG 时，使用「Seedream · 官方专线」密钥，传入 `--model seedream-5-5 --transparent`，输出路径使用 `.png`。仅要求 PNG 格式时保留普通模式。若当前密钥无 Seedream 权限，请用户配置对应分组密钥，避免改用其他模型重试。

```bash
node scripts/node/image-gen.js --mode text --model seedream-5-5 --transparent --prompt "一杯冰抹茶拿铁贴纸" --out ./sticker.png
python3 scripts/python/image_gen.py --mode image-prompt --model seedream-5-5 --transparent --image ./reference.png --prompt "只保留杯子，去掉背景" --out ./cup.png
```

## 参数

- `--mode text|image|image-prompt`：三种模式；`edit` 是兼容别名。
- `--api-key <key>`：显式密钥，优先级最高。
- `--env-file <path>`：指定 dotenv 文件；不传时按顺序读取当前目录 `.env`、用户配置目录 `.env`。
- `--base-url <url>`：默认 `https://api.catgw.com/v1`，也支持根地址 `https://api.catgw.com`。
- `--fallback-base-url <url>`：可选备用地址，仅在主地址网络不可达或超时才尝试；默认不使用。
- `--prompt <text>`：文生图和文+图生图必填；图生图可省略。
- `--image <path|url|data-url>`：可重复传入本地路径、远程 URL 或 `data:` Base64；图生图和文+图生图至少一张。
- `--images <a,b,...>`：逗号分隔的图片路径、URL 或 data URL，可重复传入。
- `--model <model>`：图片模型；未传时读取 `IMAGE_GEN_MODEL`，仍未设置则普通请求使用 `gpt-image-2.6-sunburst`，透明请求使用 `seedream-5-5`。也支持 `seedream-5-5`（`doubao-seedream-5-5-261028`）、`grok-imagine-image-quality`、`grok-imagine-image` 等网关模型。
- `--transparent`：仅限 Seedream 5.5，每次生成一张。文生图 JSON 和带参考图的 multipart 表单都会发送 `background=transparent` 和 `output_format=png`。
- `--n <number>`：生成数量，默认 `1`。
- `--out <path|dir>`：输出文件或目录，默认 `generated-image.png`。
- `--size <size>`：默认 `1024x1024`，也可使用 `1536x1024`、`1024x1536` 等；Seedream 还支持 `2K`、`16:9` 等档位或比例写法。
- `--quality <quality>`：gpt-image 系列默认 `auto`；Grok 等模型不支持该参数，默认不传。
- `--timeout <seconds>`：默认 `900`。

## 密钥配置

从 `IMAGE_GEN_API_KEY` 或已有 `.env` 读取密钥，不读取 `OPENAI_API_KEY`，也不扫描其他客户端凭据，避免把真实 OpenAI 密钥发到本站。缺少时请用户打开 [密钥管理](https://codecat.fun/keys)，创建对应图片模型分组的密钥。默认请求发往 `api.catgw.com`；覆盖 API 或备用地址前确认它是用户指定的可信服务。不要将密钥写入脚本、回复或版本库。

读取优先级如下：

1. `--api-key`。
2. 进程环境变量 `IMAGE_GEN_API_KEY`。
3. `--env-file` 指定的文件。
4. 当前目录 `.env`。
5. macOS/Linux 的 `~/.config/codecat/.env` 或 `~/.env`；Windows 的 `%APPDATA%\\codecat\\.env` 或 `%USERPROFILE%\\.env`。

使用 Seedream 或 Grok 分组的密钥时，建议同时设置 `IMAGE_GEN_MODEL`（例如 `IMAGE_GEN_MODEL=seedream-5-5`），或每次调用时传入 `--model`；放在 `.env` 时须与 `IMAGE_GEN_API_KEY` 写在同一个文件。

推荐使用环境变量：它不落盘，适合 CI 和所有客户端。需要长期复用时，可在上述用户配置文件中保存 `IMAGE_GEN_API_KEY=...`，并限制文件权限；不要把 `.env` 提交到 Git。脚本只读取已有文件，不会自动创建或覆盖密钥文件。

`--model` 会原样传给网关，但模型是否可用取决于当前 API Key 所属分组的渠道配置。若返回 `model_not_found`，请在密钥页面确认该分组已开通对应模型；更换脚本参数本身无法绕过分组权限。

## 工作流程

1. 判断用户要文生图、图生图还是文+图生图。
2. 确认存在 `IMAGE_GEN_API_KEY` 后再调用脚本；缺少时引导用户访问密钥页面。
3. 优先执行内置 Node.js 脚本；没有 Node.js 时使用 Python 脚本。
4. 保持 `stream: true`、`response_format: "b64_json"` 和 `Accept: text/event-stream`，并按用户需要传入 `--model`。
5. 脚本解析 SSE 或普通 JSON 的最终图片结果并保存本地文件，stdout 只输出 JSON 结果。

只有显式传入 `--fallback-base-url`，并且主地址连接失败、DNS/网络不可达或超时时，才会切换到备用地址。HTTP 4xx/5xx、鉴权失败、参数错误和内容审核错误不会切换，会直接返回主地址的错误，避免掩盖真实原因。

成功输出示例：

```json
{ "ok": true, "mode": "image-prompt", "paths": ["/绝对路径/result.png"], "baseUrl": "https://api.catgw.com" }
```

失败输出示例（stderr）：

```json
{ "ok": false, "code": "missing_api_key", "message": "缺少生图 API Key。", "detail": { "setupUrl": "https://codecat.fun/keys" } }
```

常见错误码：`missing_api_key`、`missing_argument`、`invalid_mode`、`image_path_not_found`、`image_url_fetch_failed`、`api_http_error`、`api_stream_error`、`request_timeout`、`network_error`、`no_image_result`。
