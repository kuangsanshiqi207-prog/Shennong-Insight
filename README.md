# 神农智鉴 · 后端骨架

FastAPI 单体，按 `services/` 切业务模块，模块内统一 `protocol + service + mock` 三件套
（接口定义 + 真实现 + 假实现，跑同一组契约测试）。
分层为 `api → services → repositories`，当前处于**骨架阶段**：
通用件、识别模块、鉴权依赖、全局异常与装配已建，其余模块待填。

## 目录

```
Shengnong-Isight/
├── app/                        运行时代码
│   ├── main.py                 入口：中间件 / 全局异常 / 健康检查 / 路由挂载
│   ├── api/                    接口层
│   │   ├── deps.py             JWT 鉴权依赖：require_login / require_admin / optional_auth
│   │   └── routes/             路由
│   │       ├── user/           终端接口：识别、图谱、问答、账号
│   │       ├── admin/          管理端：药材录入、索引重建
│   │       └── internal/       服务间接口（预留）
│   ├── core/                   通用件，每个关注点一个模块
│   │   ├── config.py           配置（SN_* 环境变量）
│   │   ├── constants.py        RedisKey 模板、JWT claims、提示文案
│   │   ├── context.py          ContextVar：request_id / user_id / role
│   │   ├── enums.py            错误码 ErrorCode + 数字 code + HTTP 状态映射
│   │   ├── exceptions.py       异常基类 AppError + 按场景命名的业务异常
│   │   ├── security.py         JWT 签发、解析、吊销
│   │   ├── json.py             中文不转义的 JSON 响应
│   │   └── result.py           Result / PageResult / ok / fail
│   ├── models/                 表映射（SQLAlchemy ORM 模型）
│   ├── schemas/                入参 / 出参（Pydantic）
│   ├── repositories/           数据访问（一次查询、一次写入）
│   ├── services/               业务层
│   │   ├── recognition/        识别（已建，见下）
│   │   │   ├── protocol.py     接口 + 数据结构
│   │   │   ├── engine.py       模型加载、并发守卫
│   │   │   ├── service.py      真实现（TODO 骨架）
│   │   │   └── mock.py         假实现（可运行）
│   │   ├── kg/                 图谱：卡片、方剂、禁忌
│   │   ├── rag/                问答：意图路由、融合、生成
│   │   ├── vector/             向量检索
│   │   ├── users/              账号与历史
│   │   └── admin/              管理端业务
│   └── integration/            外部系统客户端：Neo4j、LLM、Redis、OSS
├── ops/                        仓库周边（不进镜像）
│   ├── contracts/              契约文件
│   ├── deploy/                 compose、Dockerfile、nginx
│   ├── scripts/                建表、种子、索引
│   └── tools/                  画图、docx 提取
├── web/                        Vue 3 前端
├── requirements.txt            依赖清单
├── .python-version             Python 版本（3.13）
└── README.md
```

> `docs/`（需求、接口、架构）与 `tests/` 目前**不入库**，保留在本地。

## 已完成

**`app/core/`（8 个模块，每个关注点一个文件）**

| 模块 | 职责 |
|---|---|
| `config.py` | 配置，全部来自 `SN_*` 环境变量 |
| `constants.py` | RedisKey 模板、JWT claims、提示文案 |
| `context.py` | `ContextVar`：request_id / user_id / role |
| `enums.py` | 错误码 `ErrorCode` + 数字 `CODE` + HTTP 状态映射 |
| `exceptions.py` | `AppError` 基类 + 按场景命名的业务异常 |
| `security.py` | JWT 签发、解析、吊销（游客 / 用户 / 管理员） |
| `result.py` | `Result` / `PageResult` / `ok` / `fail`（统一响应体） |
| `json.py` | 中文不转义的 JSON 响应 |

**`app/` 装配层**

| 位置 | 状态 | 内容 |
|---|---|---|
| `main.py` | 完整 | 中间件 + 全局异常 + 健康检查；已挂载问答路由 |
| `api/deps.py` | 完整 | `require_login` / `require_admin` / `optional_auth` |
| `api/routes/{user,admin,internal}/` | 部分完成 | 用户问答已挂载，其他入口待接入 |

**`app/services/recognition/`（接口 + 实现 + 引擎）**

| 文件 | 状态 | 内容 |
|---|---|---|
| `protocol.py` | 完整 | `Candidate` / `PerImage` / `RecognizeResult` + 服务接口 |
| `engine.py` | 骨架 | 并发守卫（信号量 + 线程池 + 双超时）、模型加载 |
| `service.py` | 骨架 | `OnnxRecognitionService`：预处理 → 推理 → 后处理 → 阈值判定 |
| `mock.py` | **可运行** | `MockRecognitionService`：固定返回薄荷 0.93 / 留兰香 0.04 |

## 快速开始

```powershell
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
uvicorn app.main:app --reload
```

## 课程版 RAG 联调约定

本阶段优先跑通单机问答。负责识别、图谱和前端的同学可以沿用上面的基础环境。
本地古籍检索无需启动 PostgreSQL、pgvector 或 Redis。其他模块沿用各自的配置。

| 环节 | 方案 | 进度 |
|---|---|---|
| 古籍预处理 | 七书原文 → 结构化 JSONL → 语义切片 → 去重和转引筛查 | 脚本可在本地运行 |
| 文本向量 | BAAI/bge-base-zh-v1.5，768 维，CPU 推理，文档和查询共用模型 | 本地构建脚本已提供 |
| 检索 | NumPy 余弦相似度与 BM25 分别召回，RRF 按名次融合 | 本地候选检索已实现 |
| 会话与历史 | 课程版用 Python 内置 SQLite，后续可接共享数据库 | 本地已接入 |
| 问答 | KG / VECTOR / HYBRID / REFUSE 动态路由，DeepSeek 生成并校验出处 | 已接入 POST /v1/qa/ask，真实模型待联调 |

### 模块分工

- 前端只提交一次提问。后端按 `RagService.ask(context_id, question)` 处理，返回回答、引用、拒答原因、路由和证据数量。独立古籍检索页面后续再做。
- 识别模块提供 `plant_id`，图谱模块提供药材映射和可核验出处。一个植物可能对应多个药材，映射缺失时保留空值，不能按名称强行合并。
- 图谱沿用 `KGService` 的卡片、方剂和禁忌接口。文本向量维度仅约束 RAG 检索，不影响图像特征和 Neo4j。
- RAG 通过 `VectorService.search(query, top_k=5)` 取向量候选，在问答层融合关键词和图谱证据。证据不足时拒答，正常回答至少附一条可追溯原文。

### 同步后直接检索古籍

在项目根目录使用 Python 3.12 虚拟环境。已有虚拟环境可跳过第一行。

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m ops.scripts.rag_console "甘草有哪些别名？"
.venv/Scripts/python -m ops.scripts.check_qa_corpus
```

第三行直接检索，去掉问题可进入交互模式。第四行通过临时会话验证真实问答接口。两者均不需要 API Key、图谱或识别模型。未配置 BGE 且本地没有默认权重时使用 BM25 关键词检索，配置好 BGE 则使用混合检索。若显式设置了失效的 SN_BGE_DIR，请修正路径或执行 `Remove-Item Env:SN_BGE_DIR`。常驻后端默认使用模拟数据，真实问答配置见下文。

### 本地准备语料（仅重建时需要）

仓库已包含 7,663 条候选片段、配套的 768 维向量矩阵和 `manifest.json`。首次拉取后可跳过本节。当前片段均为 `pending`，默认在真实问答中提供本地摘录。

在仓库根目录运行。以下命令需要本地已有 `ops/scripts/validate_corpus.py`、`ops/data/sources.csv` 及对应的七本 TXT。仅使用 Python 标准库，不需要模型或 API Key。

```powershell
# 重新构建本地生成文件并校验
.venv\Scripts\python.exe ops/scripts/validate_corpus.py --build
# 仅复核已有数据
.venv\Scripts\python.exe ops/scripts/validate_corpus.py
```

后续检索以 `ops/data/chunks/retrieval_candidates.jsonl` 为候选集。检查
`ops/data/cleaned/validation.md` 和 `excluded.csv`，核实版本、授权及植物映射后再选入正式知识库。
切片数量以本地校验结果为准。

### 可选的 BGE 混合检索依赖

```powershell
.venv\Scripts\python.exe -m pip install "sentence-transformers>=3,<7"
```

### BGE 本地索引和检索测试（可选）

准备 BAAI/bge-base-zh-v1.5 的 PyTorch 权重和 tokenizer 文件，保存在仓库外。
本地测试使用 Python 3.12、PyTorch 2.13 CPU、Transformers 5.15。
`SN_BGE_DIR` 指向含 `pytorch_model.bin`、`config.json`、`tokenizer.json`、
`tokenizer_config.json`、`vocab.txt` 的目录。加载时不联网。

```powershell
$env:SN_BGE_DIR = 'D:/CodexData/models/bge-base-zh-v1.5'
.venv/Scripts/python -m ops.scripts.check_retrieval
```

如更换模型文件或修改候选语料，运行 `.venv/Scripts/python -m ops.scripts.build_vectors` 重建索引，再执行检索测试。共享新版索引时，同步更新 `.gitignore` 中的矩阵文件名，移除旧矩阵并一同提交候选文件和清单。

构建器以动态 INT8 模型计算归一化的 768 维浮点向量，默认 5 个 CPU 线程，
可用 `SN_BGE_THREADS` 调整。中断后重新执行相同命令可续跑。
向量和清单在 `ops/data/embeddings/`，矩阵行顺序与候选 JSONL 一致。
更新权重、分词器或候选文本后重新构建。BM25 在进程启动时从原文初始化。

开发测试显式使用 `preview=True` 检查待核语料，只在本机输出。
裸检索器默认仅返回公版或授权记录。问答接口按下文的 SN_RAG_MODE 选择语料。
可通过 `HybridRetriever.search` 传入已核对的篇名列表 `entries` 和书名 `book`。
融合分数用于排序，不能作回答可信度。问答服务通过受保护的 HTTP 接口调用，预览数据不会送往大模型。

药典原件、识别清单、密钥、模型和生成数据均留在本地。请勿将其加入提交。
当前课程版先验证查询流程，正式验收前需核对持久化和向量库要求。

### Windows 本机保存 DeepSeek 密钥

在虚拟环境运行 `python -m ops.scripts.deepseek_key set`，按提示隐藏输入。使用 `status` 检查是否保存，`delete` 删除；再次运行 `set` 可更新。凭据名为 Shennong-Insight/DeepSeek，仅供当前 Windows 用户在本机使用。同一用户运行的其他程序也可能读取它。更新或删除后重启服务。

官方接口优先读取 SN_LLM_API_KEY、DEEPSEEK_API_KEY，其次读取本机凭据。自定义接口仅使用显式的 SN_LLM_API_KEY。Web 设置 SN_RAG_MODE=course-llm 后启动即可使用官方接口。保存本身不会发起请求，真实调用可能计费。

### 看最终回答和引用

在项目根目录运行，默认使用甘草篇。终端按指定篇名检索古籍，不调用图谱或识别服务。自定义问题请与篇名保持一致。

```powershell
# 真实检索，固定模拟回答，演示跨书引用格式
.venv/Scripts/python -m ops.scripts.qa_console
# 离线摘录，自定义篇名和问题
.venv/Scripts/python -m ops.scripts.qa_console --local --entry 人参 "《神农本草经》怎么描述它的性味？"
# 真实生成，每次提问会向 DeepSeek 发送问题和检索片段（含待核语料），可能计费
.venv/Scripts/python -m ops.scripts.qa_console --live --entry 甘草
```

`--live` 依次读取 SN_LLM_API_KEY、DEEPSEEK_API_KEY、本机凭据或提示隐藏输入，固定使用 DeepSeek 官方接口。可通过 SN_LLM_MODEL 选择模型。两种自定义模式省略问题即可连续提问，输入 /quit 退出。引用编号对应下方书名、篇章和原文。

### 本地古籍检索调试台

在仓库根目录运行以下命令。连续提问复用已加载的索引。

```powershell
.venv/Scripts/python -m ops.scripts.rag_console
```

在提示符中逐行输入：

```text
/entry 甘草
/book 本草纲目
/top 2
它有哪些别名？
/show 1
《神农本草经》里怎么记载它？
/reset
/quit
```

篇名须与索引中的条目对应。用 /entry * 或 /book * 单独清除筛选。
问题中指定书名时只覆盖当轮。未指定篇名时检索全部篇章，后排结果可能与问题无关。
也可以在启动命令后追加一个带引号的问题，查询一次即退出。

调试台仅本地预览候选原文，包括 pending 资料，不调用外部模型、不写会话历史。
按来源展示切片编号、向量余弦、BM25 和含标题加权的融合分数。各项分数尺度不同，
仅作排序诊断。总耗时包含筛选和显示，不含启动加载时间。

## 问答接口联调

在仓库根目录用同一 PowerShell 窗口生成临时游客会话，再启动服务。模拟模式只演示指定问题，不需要 Redis 服务、向量文件或模型密钥。

```powershell
$env:SN_MOCK_MODE = "true"
$env:SN_JWT_SECRET = .venv/Scripts/python -c "import secrets; print(secrets.token_urlsafe(48))"
$demo = .venv/Scripts/python -m ops.scripts.qa_demo | ConvertFrom-Json
$demo.token | Set-Clipboard
$demo.context_id
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 http://127.0.0.1:8000/docs，在 Authorize 中粘贴刚复制的游客令牌。
在 POST /v1/qa/ask 中将 context_id 替换为终端打印的值，然后执行：

```json
{"context_id":"替换为实际值","question":"甘草有哪些别名？"}
```

前端使用 Authorization: Bearer <token>。问题长度 1–200 字。HTTP 200 时检查 data.refused 和 data.citations。
401 表示令牌无效，409 表示上下文已过期或不属于当前主体，422 表示参数错误，503 表示服务不可用，504 表示问答超时。
游客会话默认 30 分钟，示例令牌不要提交或分享。

真实模式设置 SN_MOCK_MODE=false、独立随机 SN_JWT_SECRET（至少 32 字节），按需配置 SN_BGE_DIR。图谱问答直接读取真实 KG 服务（`app/services/kg/service.py`），不再使用旧快照目录。默认的模拟模式仍使用示例数据。

| SN_RAG_MODE | 真实问答行为 |
|---|---|
| local（默认） | 古籍问答从含 pending 的候选中抽取带出处的原文，无需 API Key。支持别名、性味、产地、形态、功效及原文等问题。图谱单独问答仍需模型。 |
| course-llm | 允许将问题、药材名和命中的待核古籍片段发送到配置的模型服务生成回答，可能计费。仅在允许外发时启用。 |
| strict | 仅使用公版或已授权的证据调用模型。证据不足时拒答。 |

模型生成时先用白话综合回答，通常为一段，复杂问题最多三段。每段可以引用多份证据。后端核对原文和来源后在段末添加 [1][2] 等标记，编号对应 citations 数组中的顺序。原文匹配不能保证模型解释准确。

调用模型时另行设置 SN_LLM_API_BASE、SN_LLM_MODEL、SN_LLM_API_KEY。以上模式均不修改原始授权标记。
识别成功后由后端用 contexts(owner).create(scope) 创建真实上下文，owner 使用 guest:会话ID 或 user:用户ID。
SN_CONTEXT_DATA_DIR 默认 ops/data/runtime，模拟和真实会话分库存储。过期后停止访问，历史仍保存在本机。

### 验证问答与模型接口

在项目根目录执行，默认只使用本机回环地址、临时 SQLite 数据库和自编样例。
FastAPI 使用进程内测试客户端，模型请求通过项目的 LLMClient 走真实 HTTP。
不需要启动 Uvicorn。测试包含正常回答、安全拒答、证据不足、伪造引文、上游故障、异常响应和超时。

```powershell
.venv/Scripts/python -m ops.scripts.check_qa
```

要检查问答接口和真实本地索引的衔接，单独运行：

```powershell
.venv/Scripts/python -m ops.scripts.check_qa_corpus
```

该命令使用临时游客会话和独立 SQLite 库，加载 BM25 和可选的 BGE，按预设篇名核验单书、跨书及异名检索。
脚本验证本地摘录和引用、预览拒答以及严格过滤。模型调用由本地测试替身模拟，不发送语料。
它不测试识别模块自动映射，也不代表真实模型回答质量。

可选的 `--live` 会向 DeepSeek 发起 **一次可能计费的请求**。仅发送系统提示词和自编的甘草别名示例。
脚本默认使用 https://api.deepseek.com 和 deepseek-flash，可用 SN_LLM_API_BASE 和 SN_LLM_MODEL 覆盖。
依次读取 SN_LLM_API_KEY、DEEPSEEK_API_KEY、本机凭据，未配置时在交互终端隐藏输入。本次输入只在脚本进程中有效。
这些默认值只用于联调脚本，不会修改正式服务配置。不要将密钥写进代码或提交到仓库。

```powershell
.venv/Scripts/python -m ops.scripts.check_qa --live
```

此检查只验证模型服务能否返回符合约定的回答及引用，不验证真实图谱和古籍的覆盖率。
正常服务仍遵循 SN_MOCK_MODE 与文献授权过滤设置。

## 分层职责

| 目录 | 只做什么 | 不做什么 |
|---|---|---|
| `app/api/` | 接 HTTP、校验、调 service、包响应 | 不查库、不写业务 |
| `app/services/` | 业务规则、编排、降级判定 | 不接 HTTP、不写 SQL |
| `app/repositories/` | 一次查询、一次写入 | 不判断该不该降级 |
| `app/models/` / `app/schemas/` | 表映射 / 入参出参 | 不放业务方法 |
| `app/integration/` | Neo4j、LLM、Redis、OSS 客户端 | 不写业务规则 |
| `app/core/` | 配置、常量、枚举、异常、Result、JWT、工具 | 不 import 业务模块 |

## 放置约定

1. 代码只进 `app/`、`web/`；非代码资产进 `ops/`；
2. `api/` 不碰 `repositories/`，必须经 `services/`；
3. `services/` 不把 ORM 模型直接返回，一律转 schema；
4. `repositories/` 只管 PostgreSQL；Neo4j / Redis / LLM 一律走 `integration/`；
5. `core/` 不 import 任何业务模块；
6. 鉴权在 `api/deps.py`，异常统一在 `main.py`，装配在 `main.py`。

## 待填

| 位置 | 交付物 |
|---|---|
| `app/api/routes/user/` | 识别、图谱、问答、账号接口 |
| `app/api/routes/admin/` | 药材录入、索引重建 |
| `app/services/kg/` | Neo4j 检索器 + mock |
| `app/services/rag/` | 真实数据联调、流式输出 |
| `app/services/vector/` | 本地 NumPy 向量检索，预留 pgvector |
| `app/services/users/` | 注册、登录、历史 |
| `app/services/admin/` | 药材录入、索引重建 |
| `app/repositories/` | 8 张 PG 表的仓库 |
| `app/integration/` | redis / neo4j / llm / oss 客户端 |
| `web/` | Vue 前端 |

## 版本要求

Python **≥ 3.11**（当前 3.13）。`requirements.txt` 里基础依赖按快速开始安装，RAG 模型依赖按需安装。
