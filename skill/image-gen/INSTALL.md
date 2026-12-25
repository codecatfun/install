# 安装 Codecat 生图技能包

## 安装完整目录

校验完整仓库后，将 `skill/image-gen` 目录放到客户端的技能目录。也可解压 [本地技能包](../image-gen.zip)，保留以下结构：

- [SKILL.md](SKILL.md)
- [INSTALL.md](INSTALL.md)
- [scripts/node/image-gen.js](scripts/node/image-gen.js)
- [scripts/python/image_gen.py](scripts/python/image_gen.py)
- [references/api-recipes.md](references/api-recipes.md)
- [agents/openai.yaml](agents/openai.yaml)
- [package.json](package.json)

脚本无第三方依赖，任选 Node.js 18+ 或 Python 3.8+；无需运行 npm install。已有同名 skill 时先备份，避免覆盖其他服务的配置。

常见安装位置：Codex 使用 `~/.codex/skills/image-gen`；Claude Code 使用 `~/.claude/skills/image-gen`；WorkBuddy 可下载上方完整 ZIP 包，在「添加技能 → 上传技能」导入；OpenClaw、Hermes、OpenCode 使用各自设置中支持的 skill/rule/knowledge 目录。目录结构应保持不变。

## 创建生图密钥

1. 打开 [https://codecat.fun/keys](https://codecat.fun/keys)。
2. 按要使用的图片模型选择分组（如 **「ChatGPT 图像专线」**、**「Seedream · 官方专线」** 或 **「Grok · 旗舰专线」**）创建密钥，并复制一次完整值。
3. 将密钥配置为 `IMAGE_GEN_API_KEY`；使用 Seedream 或 Grok 分组时，可同时设置 `IMAGE_GEN_MODEL`（例如 `IMAGE_GEN_MODEL=seedream-5-5`）或在命令行传入 `--model`，然后让客户端调用脚本。

默认向 `api.catgw.com` 发送图片 API 请求。显式设置 `--base-url` 或备用地址时，密钥会发送到所指定的地址。不要把密钥粘贴到聊天记录、脚本源码或 Git 仓库。

## 跨平台配置

推荐临时环境变量，不会写入磁盘：

```bash
# macOS/Linux
export IMAGE_GEN_API_KEY='你的密钥'
```

```powershell
# Windows PowerShell
$env:IMAGE_GEN_API_KEY = '你的密钥'
```

```bat
:: Windows cmd（仅当前窗口）
set IMAGE_GEN_API_KEY=你的密钥
```

需要长期复用时，在用户配置文件中保存一行 `IMAGE_GEN_API_KEY=你的密钥`：

- macOS/Linux：`~/.config/codecat/.env`（也兼容 `~/.env`）。
- Windows：`%APPDATA%\\codecat\\.env`（也兼容 `%USERPROFILE%\\.env`）。

macOS/Linux 示例：

```bash
mkdir -p ~/.config/codecat
printf 'IMAGE_GEN_API_KEY=%s\n' '你的密钥' > ~/.config/codecat/.env
chmod 600 ~/.config/codecat/.env
```

Windows PowerShell 示例：

```powershell
$dir = Join-Path $env:APPDATA 'codecat'
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Content -Path (Join-Path $dir '.env') -Value 'IMAGE_GEN_API_KEY=你的密钥'
```

脚本只读取已有 `.env`，不会自动创建、覆盖或上传它。项目目录中的 `.env` 也支持，但必须加入 `.gitignore`。

## 非 Codex 客户端

Hermes、OpenClaw、Claude Code、OpenCode 等客户端只需让运行脚本的进程继承 `IMAGE_GEN_API_KEY`。如果客户端有 provider/environment 设置，添加同名变量。脚本不读取 `OPENAI_API_KEY`，避免把真实 OpenAI 密钥发到本站。不要依赖 `.codex` 目录，脚本已不再扫描该目录。

## 运行示例

用户要求透明背景或去背时，AI 应使用「Seedream · 官方专线」密钥，调用脚本时加 `--model seedream-5-5 --transparent` 并保存为 `.png`。有参考图时用 `--mode image-prompt --image <路径>` 并说明保留的主体。仅指定 PNG 格式时无需加 `--transparent`。

```bash
node scripts/node/image-gen.js --mode text --prompt "生成一张太空猫" --out ./cat.png
node scripts/node/image-gen.js --mode text --model seedream-5-5 --transparent --prompt "一杯冰抹茶拿铁贴纸" --out ./sticker.png
python3 scripts/python/image_gen.py --mode image-prompt --model seedream-5-5 --transparent --image ./reference.png --prompt "只保留杯子，去掉背景" --out ./cup.png
node scripts/node/image-gen.js --mode text --model seedream-5-5 --size 16:9 --prompt "一张电影感横幅图" --out ./banner.png
node scripts/node/image-gen.js --mode image --image https://example.com/reference.png --out ./variation.png
node scripts/node/image-gen.js --mode image-prompt --prompt "融合两张参考图" --image https://example.com/a.png --image https://example.com/b.png --out ./result.png
python3 scripts/python/image_gen.py --mode image-prompt --prompt "融合两张参考图" --images https://example.com/a.png,https://example.com/b.png --out ./result.png
```

未指定 `--model` 且未配置 `IMAGE_GEN_MODEL` 时，普通请求默认使用 `gpt-image-2.6-sunburst`，`--transparent` 默认使用 `seedream-5-5`。也可通过 `--model gpt-image-2.5-sunburst`、`--model seedream-5-5`（`doubao-seedream-5-5-261028`）、`--model grok-imagine-image-quality` 或 `--model grok-imagine-image` 传入其他网关支持的图片模型。文生图调用 `/v1/images/generations`；图生图和文+图生图调用 `/v1/images/edits` 的 multipart 接口，通过重复 `image` 字段传入一张或多张本地文件、远程图片或 data URL。所有请求使用 `stream: true`。

模型参数会原样透传，但必须是当前密钥分组已经配置的模型。若接口返回 `model_not_found`，请在 [https://codecat.fun/keys](https://codecat.fun/keys) 检查分组权限；这不是脚本故障。

## 备用地址

默认只使用 `https://api.catgw.com/v1`，不设备用地址。如需备用地址，可用 `--fallback-base-url` 指定；只有主地址出现 DNS 失败、连接失败或超时才会使用，HTTP 4xx/5xx、鉴权失败、参数错误和审核错误不会切换。可用 `--base-url` 覆盖主地址。
