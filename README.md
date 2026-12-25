# Codecat 本地配置工具 · v1.0.2

这些工具把已安装的客户端连接到 `https://api.catgw.com`（Codex 使用 `/v1`）。只运行自己选定的工具。工具不下载安装客户端、运行时或远程脚本，不调整 PowerShell 执行策略。配置完成后，客户端会将请求和密钥发送至所配置的服务。生图 Skill 是单独的可选 API 客户端，调用时会联网。

## 下载和核对

从 GitHub 的 `v1.0.2` 标签下载完整源码 ZIP，解压后进入含 `SHA256SUMS` 的目录。先核对仓库和版本来源，再核对文件。清单用于检查一致性；同包清单本身无法证明发布者身份。任何文件缺失、校验失败或内容存疑，请停止并使用手动配置。

控制台短命令直接运行 GitHub Raw 返回的脚本，未预先校验哈希。请先查看源码；需要独立核验时按下方步骤操作。`raw/` 内的 Harness 单文件版内含本仓库的 `deepseek-harness.cjs`，运行时写入临时目录并在结束后清理。修改 Harness 后运行 `python3 tools/package_harness.py` 重新生成。

macOS 使用 `shasum -a 256 -c SHA256SUMS`，Linux 使用 `sha256sum -c SHA256SUMS`。Windows PowerShell：

```powershell
Get-Content -LiteralPath .\SHA256SUMS -ErrorAction Stop | ForEach-Object {
  if ($_ -notmatch '^([0-9a-f]{64})  (.+)$') { throw '清单格式错误' }
  $expected, $file = $Matches[1], $Matches[2]
  if ((Get-FileHash -LiteralPath $file -Algorithm SHA256 -ErrorAction Stop).Hash -ne $expected) { throw "校验失败：$file" }
}
```

## 运行一个工具

先关闭需要修改的客户端，用普通用户在本机终端操作。例：macOS/Linux 执行 `bash ./codex.sh`，Windows 执行 `.\codex.ps1`。如系统策略禁止执行，请使用手动配置。默认按提示输入 Codecat API Key。请勿把密钥放进命令行、聊天或截图。

Claude Code、Codex、Gemini CLI 和 DeepSeek Harness（Web、桌面及 `raw/` 单文件版）支持预填密钥。请由可信的本地调用程序仅为本次 Bash 脚本设置环境变量 `CODECAT_SETUP_KEY`，或在调用 PowerShell 脚本的局部作用域设置 `$CodecatSetupKey`。Gemini CLI 优先使用 PowerShell 局部变量 `$CodecatSetupModel`，其次读取环境变量 `CODECAT_INSTALL_MODEL`，默认使用 `gemini-4-neon`。

| 文件（默认有 `.sh` 和 `.ps1` 两种） | 前置条件及写入范围 |
| --- | --- |
| `codex` | 备份后**整体替换** `~/.codex/config.toml`，桌面版和 CLI 共用。原 MCP、profile 和其他提供商仅保留在备份里。缺 CLI 时显示官方指引，仍可供桌面版使用。 |
| `claude-code` | 合并 `~/.claude/settings.json` 的 `env`，设置接口、令牌和模型。Bash 合并旧配置需 Python 3。缺 CLI 时保存配置并提示自行安装。 |
| `gemini-cli` | 需 Gemini CLI，Bash 另需 Node.js 20+。更新 `~/.gemini/settings.json` 和 `.env` 的认证方式、密钥、接口和模型。支持 `GEMINI_CLI_HOME`，可先设置 `CODECAT_INSTALL_MODEL` 选择模型。 |
| `deepseek-harness` | 需 Node.js 24.9+、npm 和已全局安装的 Harness CLI。首次配置可调用本地 CLI 初始化 web profile。写入 `~/.dsh/profiles/web/cordis.patch.yml` 与 `~/.dsh/.credentials.yaml`，支持 `DSH_HOME`。 |
| `deepseek-harness-desktop` | Windows/macOS；先打开桌面版一次再退出。使用本地应用的运行时，修改 `profiles/desktop/cordis.patch.yml` 和同一份 `.credentials.yaml`。两个 Harness 工具均需同目录的 `deepseek-harness.cjs`。 |
| `openclaw` | 需 OpenClaw，Bash 另需 Python 3。合并 `openclaw config file` 返回的标准 JSON 文件，更新所选通道和默认模型。含注释的 JSON5 请手动配置。 |
| `hermes.sh` | 需 Hermes、Python 3 和 PyYAML。合并 `~/.hermes/config.yaml` 的提供商及模型设置。 |
| [生图 Skill](skill/image-gen/INSTALL.md) | 按说明手动复制 `skill/image-gen/`，或导入 `skill/image-gen.zip`，在本地设置 `IMAGE_GEN_API_KEY`。 |

## 回滚

1. 退出客户端。配置和备份可能含明文密钥，请仅允许当前用户访问。脚本创建的私有文件使用 Unix `600` 或 Windows 当前用户 ACL。
2. 对照本次运行时间，在每个被修改文件的同目录查找 `原文件名.bak.*`。先保存当前文件副本，再将对应备份复制回原路径。例：将 `config.toml.bak.实际后缀` 恢复为 `config.toml`。多文件配置逐一核对，只恢复本次变更；Harness 两个版本共用凭据，请保留后续添加的条目。
3. 首次创建且没有备份的文件，确认未被追加其他设置后移出配置目录；不要删除整个目录。若新装了 Skill，移出新目录并恢复自行备份的旧目录和原环境变量。检查权限后重启客户端。如密钥已泄露，请撤销并更换。

## 维护

从 Codecat 的 `frontend/public/install` 与 `tools/installer` 迁出并改为本地配置。沿用原项目 [LGPL-3.0](LICENSE)。

测试环境：macOS、Python 3.11+、PyYAML、Node.js 24.9+ 和 `pwsh`。运行 `python3 -m unittest discover -s tools`。已安装对应客户端时可单独运行 `python3 tools/check_real_clients.py` 验证本机回环请求和配置。变更技能后先运行 `python3 tools/package_skill.py`，再更新校验清单。
