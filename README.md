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
| `main.py` | 完整 | 中间件 + 全局异常 + 健康检查；业务路由待挂 |
| `api/deps.py` | 完整 | `require_login` / `require_admin` / `optional_auth` |
| `api/routes/{user,admin,internal}/` | 空 | 三个入口层，路由待挂 |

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
| `app/services/rag/` | 意图路由、融合、生成、流式 |
| `app/services/vector/` | pgvector 检索 |
| `app/services/users/` | 注册、登录、历史 |
| `app/services/admin/` | 药材录入、索引重建 |
| `app/repositories/` | 8 张 PG 表的仓库 |
| `app/integration/` | redis / neo4j / llm / oss 客户端 |
| `web/` | Vue 前端 |

## 版本要求

Python **≥ 3.11**（当前 3.13）。`requirements.txt` 里真模型/真存储的依赖默认注释，mock 模式不需要安装。
