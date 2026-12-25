# Codecat 图片 API

优先运行包内 Node.js 或 Python CLI；它们负责 multipart、流式读取、图片保存和错误处理。下面用于接入其他语言。

| 用途 | 请求 |
| --- | --- |
| 文生图 | `POST https://api.catgw.com/v1/images/generations`，JSON |
| 图生图、文+图生图 | `POST https://api.catgw.com/v1/images/edits`，multipart |

请求头：`Authorization: Bearer <IMAGE_GEN_API_KEY>`，`Accept: text/event-stream`。

文生图请求示例：

```json
{
  "model": "gpt-image-2.6-sunburst",
  "prompt": "一只太空猫",
  "n": 1,
  "size": "1024x1024",
  "quality": "auto",
  "stream": true,
  "response_format": "b64_json"
}
```

编辑请求将同样字段写为 multipart 文本字段，图片写入 `image` 文件字段；多图可重复 `image`。不要手动设置 multipart 的 Content-Type 边界，由 HTTP 客户端生成。Seedream、Grok 等非 gpt-image 模型默认省略 `quality`，除非该模型明确支持。Seedream 5.5 可用 `"model": "seedream-5-5"`，`size` 还支持 `2K`、`16:9` 等写法；网关会为 `/v1/images/*` 封装流式事件并默认关闭水印。

响应可能是 JSON 或 SSE。JSON 从 `data[].b64_json` 读取；SSE 按空行分帧，读取 `data:` JSON，跳过 `image_generation.partial_image`、`image_edit.partial_image` 和 `response.image_generation_call.partial_image`，只保存最终图片。兼容 `response.image_generation_call.completed.result` 和 `image_generation_call.result`。`[DONE]` 表示流结束。

部分模型返回 `data[].url`，需另外下载图片，下载时不要携带 API 密钥。图片数量不足时，脚本保存已收到的图片并返回 `incomplete_image_result`，不要把部分结果当作完整成功。

模型是否可用由密钥分组决定，模型 ID 不会绕过权限。鉴权、HTTP 和流内错误应直接返回；不要自动重发付费请求。脚本默认无备用地址。
