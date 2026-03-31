# claude-audit-proxy

一个基于 Python 3.14 + uv 的本地代理服务，用来转发 Claude Code 的请求到你的内部网关，并尽量完整记录请求与响应，方便排查问题。

## 功能

- 透明转发 HTTP 请求到上游网关
- 支持普通响应和流式响应透传
- 审计日志同时输出到 stdout 和本地 JSONL 文件
- 大请求体、二进制响应、流式响应内容单独落盘
- 使用 `config.toml` 配置

## 环境要求

- `uv`
- Python 3.14（可直接用 `uv` 安装）

## 安装依赖

```bash
cd /data/claude-audit-proxy
uv python install 3.14
uv sync --python 3.14
```

## 配置

编辑 `config.toml`：

```toml
listen_host = "127.0.0.1"
listen_port = 8787
upstream_base_url = "http://127.0.0.1:9000"
audit_file_path = "var/audit/audit.jsonl"
audit_body_dir = "var/audit/bodies"
request_timeout = 600.0
connect_timeout = 10.0
log_request_body = true
log_response_body = true
inline_body_max_bytes = 32768
```

关键项：

- `upstream_base_url`：你的内部网关地址
- `audit_file_path`：审计 JSONL 文件路径
- `audit_body_dir`：大 body 和流式 body 的落盘目录
- `inline_body_max_bytes`：小于这个大小的 body 会直接写进 JSONL

## 启动

```bash
cd /data/claude-audit-proxy
uv run --python 3.14 claude-audit-proxy
```

默认监听：

- `127.0.0.1:8787`

健康检查：

```bash
curl http://127.0.0.1:8787/healthz
```

## 审计输出

启动后，审计数据会写到：

- stdout
- `var/audit/audit.jsonl`
- `var/audit/bodies/`

`audit.jsonl` 每行一条 JSON，包含：

- `request_id`
- `method`
- `path`
- `upstream_url`
- `request_headers`
- `response_headers`
- `request_body`
- `response_body`
- `status_code`
- `is_stream`
- `duration_ms`
- `error`

如果 body 太大或是流式响应，JSONL 中会记录文件路径，实际内容保存在 `var/audit/bodies/`。

## 运行测试

```bash
cd /data/claude-audit-proxy
uv run --python 3.14 pytest -q
```

## 接入 Claude Code

你需要让 Claude Code 的请求走这个代理地址：

- `http://127.0.0.1:8787`

具体接入方式取决于你当前如何给 Claude Code 配置上游地址或 HTTP 代理。如果你告诉我你现在的 Claude Code 配置方式，我可以继续帮你改到可直接接入。

## 注意

这个项目当前按你的要求，偏向“尽量完整记录”，不会默认脱敏。

因此请注意：

- 审计文件里可能包含 token、cookie、请求体和响应体敏感内容
- `config.toml` 已加入 `.gitignore`
- `var/audit/` 已加入 `.gitignore`
- 只建议在你自己的本地排障环境中使用
