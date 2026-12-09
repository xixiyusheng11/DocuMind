# DocuMind

多租户 RAG 知识库后端：文档上传 → 异步解析入库 → 混合检索 → 带引用溯源的流式问答。

基于 **FastAPI + PostgreSQL/pgvector + Redis/ARQ + DeepSeek + BGE-M3**，包含认证、租户隔离、幂等上传、混合检索、SSE 流式输出、限流、缓存与可观测性。

## 功能

- **认证与多租户**：JWT + Argon2，知识库按用户隔离，越权访问统一返回 404
- **文档入库**：PDF / Markdown / TXT 流式上传，SHA-256 幂等去重，ARQ 异步解析、递归分块、批量向量化
- **混合检索**：pgvector 语义召回 + jieba 预分词的中文全文检索（GIN 索引），RRF 融合 + Rerank 精排，Rerank 失败自动降级
- **流式问答**：DeepSeek SSE，逐 token 输出；带编号引用溯源、会话历史、token 用量与延迟落库；无检索结果时直接拒答，不调用 LLM
- **稳定性**：Redis Lua 滑动窗口限流（失败降级放行）、检索结果 TTL 缓存、上传大小限制、结构化日志、请求 ID
- **可观测性**：自定义业务指标（入库耗时、检索耗时、首 token 延迟、缓存命中、限流次数），API 与 Worker 双指标端点
- **内置网页**：登录、建库、上传文档、流式问答与引用展示，无需单独部署前端
- **工程化**：Alembic 迁移、36 个测试（单元 + 集成）、GitHub Actions、Docker Compose

## 架构

```mermaid
flowchart LR
    Client -->|JWT| API[FastAPI API]
    API --> Auth[Auth / Tenant Scope]
    API --> PG[(PostgreSQL + pgvector)]
    API --> Redis[(Redis)]
    Redis --> RL[Sliding-window Limiter]
    Redis --> Cache[Retrieval Cache]
    API -->|enqueue| Queue[ARQ Queue]
    Queue --> Worker[ARQ Worker]
    Worker --> Parse[Parse / Chunk]
    Parse --> Embed[BGE-M3 Embedding API]
    Embed --> PG
    API --> Retrieval[Hybrid Retrieval + RRF + Rerank]
    Retrieval --> PG
    API --> LLM[DeepSeek SSE]
    LLM --> API
```

**入库链路**：上传 → 流式落盘 + 校验 → `pending` → ARQ 任务 → 解析 → 分块 → 向量化 → `chunks` + `ready`

**问答链路**：Query → 向量召回 + 全文召回 → RRF → Rerank → Prompt 组装 → DeepSeek SSE → 引用 + 用量落库

## 技术栈

| 层 | 选型 |
| --- | --- |
| Web | FastAPI + Uvicorn |
| 数据库 | PostgreSQL 16 + pgvector（HNSW 可扩展） |
| ORM / 迁移 | SQLAlchemy 2.0 async + Alembic |
| 缓存 / 队列 | Redis + ARQ |
| LLM | DeepSeek `deepseek-chat`（OpenAI 兼容） |
| Embedding / Rerank | SiliconFlow：`BAAI/bge-m3` / `BAAI/bge-reranker-v2-m3` |
| 可观测性 | structlog + Prometheus |
| 测试 | pytest + pytest-asyncio + httpx |

> DeepSeek 官方 API 不提供 embedding 接口，因此向量化使用 SiliconFlow 的 BGE-M3；Provider 层已抽象，可替换为本地模型或其他供应商。

## 快速开始

### 1. 启动基础设施

**方式 A：Docker（推荐用于部署）**

```bash
docker compose up -d      # PostgreSQL(pgvector) + Redis
```

国内网络访问 Docker Hub 不稳定时，可以先从镜像站拉取并重命名：

```bash
docker pull hub.rat.dev/pgvector/pgvector:pg16
docker tag hub.rat.dev/pgvector/pgvector:pg16 pgvector/pgvector:pg16
docker pull hub.rat.dev/library/redis:7-alpine
docker tag hub.rat.dev/library/redis:7-alpine redis:7-alpine
```

**方式 B：WSL 本地服务（无需 Docker）**

首次安装（PostgreSQL 16 + pgvector + Redis）：

```bash
wsl -u root -e bash scripts/setup_wsl_db.sh
```

之后每次开发前启动（窗口会保持 WSL 常驻）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start_dev_services.ps1
```

停止：`powershell -ExecutionPolicy Bypass -File scripts/stop_dev_services.ps1`

两种方式都提供 `localhost:5432`（PostgreSQL）与 `localhost:6379`（Redis），与 `.env.example` 默认值一致。

### 2. 安装依赖

```bash
py -m venv .venv
.venv/Scripts/python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -e ".[dev]"
```

### 3. 配置环境变量

```bash
cp .env.example .env
```

至少需要填写：

```ini
JWT_SECRET=<python -c "import secrets; print(secrets.token_hex(32))">
DEEPSEEK_API_KEY=<DeepSeek 开放平台>
EMBEDDING_API_KEY=<SiliconFlow API Key>
```

默认 `USE_SYSTEM_PROXY=false`，直接连接国内模型 API；如果你的网络必须经过本地代理，改为 `true`。

### 4. 建表并启动

```bash
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m uvicorn app.main:app --reload
```

另开一个终端启动 Worker：

```bash
.venv/Scripts/python.exe -m arq app.workers.settings.WorkerSettings
```

- 网页界面：http://localhost:8000/ui/
- API 文档：http://localhost:8000/docs
- 健康检查：http://localhost:8000/healthz
- API 指标：http://localhost:8000/metrics
- Worker 指标：http://localhost:9100/metrics

### 5. 灌入演示数据

```bash
.venv/Scripts/python.exe scripts/seed_demo.py
```

脚本会注册 `demo@example.com / DemoPass123!`、创建知识库并上传 `scripts/sample_docs` 下的文档，等待状态变为 `ready`。

### 6. 使用网页

打开 http://localhost:8000/ui/：

1. 使用演示账号登录，或注册新账号
2. 创建或选择一个知识库
3. 上传 PDF / Markdown / TXT，等待状态变为「已就绪」
4. 在右侧输入问题，查看流式回答与引用来源

`/docs` 仍保留，用于调试接口。

## API 概览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/auth/register` | 注册 |
| POST | `/api/v1/auth/login` | 登录，返回 JWT |
| GET | `/api/v1/auth/me` | 当前用户 |
| POST / GET | `/api/v1/kbs` | 创建 / 列出知识库 |
| GET / PATCH / DELETE | `/api/v1/kbs/{kb_id}` | 知识库详情 / 更新 / 删除 |
| POST / GET | `/api/v1/kbs/{kb_id}/documents` | 上传 / 列出文档 |
| GET / DELETE | `/api/v1/kbs/{kb_id}/documents/{document_id}` | 文档详情 / 删除 |
| POST | `/api/v1/kbs/{kb_id}/search` | 混合检索（调试 / 压测） |
| POST | `/api/v1/kbs/{kb_id}/chat/stream` | SSE 流式问答 |
| GET | `/api/v1/kbs/{kb_id}/conversations` | 会话列表 |
| GET | `/api/v1/kbs/{kb_id}/conversations/{id}/messages` | 会话消息 |

### SSE 事件协议

```text
event: meta        data: {"conversation_id": "..."}
event: citations   data: {"citations": [{"index": 1, "filename": "...", "snippet": "..."}]}
event: delta       data: {"text": "根据"}
event: delta       data: {"text": "资料……"}
event: done        data: {"message_id": "...", "latency_ms": 1234, "usage": {...}}
event: error       data: {"message": "回答生成失败，请稍后重试"}
```

### 错误响应格式

业务错误：

```json
{"detail": "知识库不存在", "code": "not_found"}
```

参数校验错误：

```json
{
  "detail": "请求参数校验失败",
  "errors": [
    {"field": "email", "message": "邮箱格式不正确", "type": "value_error"}
  ]
}
```

接口文档、错误提示与校验错误均已中文化；Swagger UI 自带的按钮文字仍为英文。

## 目录结构

```text
app/
  api/           # 路由与依赖注入（auth/kb/documents/search/chat/conversations）
  core/          # 配置、安全、日志、统一异常
  db/            # SQLAlchemy 模型与会话
  providers/     # embedding / rerank / LLM Provider 抽象
  services/      # 认证、入库、检索、问答、限流
  workers/       # ARQ 任务与 WorkerSettings
  static/        # 内置简易网页
  main.py        # 应用工厂、生命周期、中间件
alembic/         # 数据库迁移
tests/           # 单元测试 + 可选的数据库集成测试
loadtests/       # Locust 压测脚本
scripts/         # 演示数据脚本与示例文档
```

## 测试

```bash
# 单元测试（不需要数据库与 API Key）
.venv/Scripts/python.exe -m pytest -q

# 集成测试（需要可用的 PostgreSQL 测试库）
RUN_INTEGRATION=1 .venv/Scripts/python.exe -m pytest -q
```

集成测试使用真实 PostgreSQL 测试库，但 Redis、外部 Embedding/Chat 由 Fake 或依赖覆盖，不依赖真实外部服务。

共 36 个测试。集成测试覆盖：注册/登录 → 建库 → 上传 → 幂等去重 → Fake Embedding 入库 → 检索 → SSE 问答 → 会话落库，以及跨租户隔离、登录错误提示和无上下文拒答，全程不依赖外部 API。

## 容器化部署

```bash
docker compose --profile app up -d --build
docker compose --profile app run --rm api alembic upgrade head
```

API、Worker、PostgreSQL、Redis 会在同一网络内启动；上传文件与数据库使用命名卷持久化。`deploy/prometheus.yml` 提供了 API（`:8000`）与 Worker（`:9100`）的抓取配置。

## 压测

先运行 `scripts/seed_demo.py` 准备数据，然后：

```bash
LOADTEST_EMAIL=demo@example.com \
LOADTEST_PASSWORD='DemoPass123!' \
LOADTEST_KB_ID=<seed 输出的 KB_ID> \
.venv/Scripts/python.exe -m locust -f loadtests/locustfile.py --host http://localhost:8000
```

## 评测结果

49 条中文评测问题（含语义改写），4 份示例文档，`top_k=5`：

| 检索模式 | Hit@1 | Hit@5 | MRR | 平均延迟 | P95 |
| --- | --- | --- | --- | --- | --- |
| 纯向量 | 91.8% | 100% | 0.9592 | 703ms | 1880ms |
| 混合检索 | 91.8% | 100% | 0.9592 | 769ms | 2019ms |
| 混合 + Rerank | 100% | 100% | 1.0000 | 661ms | 2311ms |

复现：

```bash
.venv/Scripts/python.exe scripts/evaluate_retrieval.py --kb-id <KB_ID>
```

- Rerank 将 Hit@1 提升 8.2pp、MRR 提升 4.1%，代价是 P95 增加约 300ms。
- 延迟为客户端观测的搜索接口全链路；检索结果缓存命中时约 25ms。
- 这是用于验证策略差异的小型自建评测集，不代表生产语料分布。

## 设计要点

- **幂等上传**：`(kb_id, checksum)` 唯一约束 + 并发竞态回查；失败文档可复用重试
- **中文全文检索**：jieba 预分词写入 `content_tokens`，GIN 表达式索引，查询侧 OR 语义提升召回
- **RRF 融合**：只依赖排名、无需分数归一化；`k=60` 抑制头部垄断
- **Rerank 降级**：外部 API 异常时回退 RRF 结果，不阻塞问答
- **拒答策略**：检索为空时直接返回“未找到相关资料”，不调用 LLM，降低幻觉与成本
- **SSE 可靠性**：独立 Session 落库、断连取消、引用与 usage 一并持久化
- **限流与缓存**：Lua 原子滑动窗口；Redis 故障限流 fail-open，缓存读写失败静默降级
- **连接复用**：Embedding / Rerank / Chat 使用进程级共享 HTTP 客户端；默认绕过本地代理，避免每次请求重复 TLS 握手（实测检索从 ~14s 降至热态 ~0.2s）
- **Provider 抽象**：Chat / Embedding / Rerank 解耦，测试使用确定性 Fake Provider

## 后续计划

- 检索评测集与 Hit Rate / MRR 报表，对比纯向量、混合、Rerank 三组
- HNSW 索引与参数调优，补充压测数据
- Refresh Token、对象存储直传、KB 级权限共享
- RAG 答案忠实度评估与拒答策略
