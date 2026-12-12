# 神农智鉴 · 后端骨架

FastAPI 单体，按 `service/` 切业务模块，模块内统一 `protocol + service + mock` 三件套。
当前处于**骨架阶段**：通用件与识别模块已建，其余模块待填。

## 目录

```
Shengnong-Isight/
├── app/                        运行时代码
│   ├── api/                    入口层 Controller
│   │   ├── user/               终端接口：识别、图谱、问答、账号
│   │   ├── admin/              管理端：药材录入、索引重建
│   │   └── internal/           服务间接口（预留）
│   ├── service/                业务层
│   │   ├── recognition/        识别（已建，见下）
│   │   ├── kg/                 图谱：卡片、方剂、禁忌
│   │   ├── rag/                问答：意图路由、融合、生成
│   │   ├── vector/             向量检索
│   │   ├── users/              账号与历史
│   │   └── admin/              管理端业务
│   ├── repository/             数据访问 Mapper（SQLAlchemy）
│   ├── pojo/                   数据对象
│   │   ├── dto/                入参（XxxReqDTO）
│   │   ├── vo/                 出参（XxxVO）
│   │   └── entity/             表映射（XxxEntity）
│   ├── integration/            外部系统客户端：Neo4j、LLM、Redis、OSS
│   └── common/                 通用件，每个关注点一个包
│       ├── config/             配置（SN_* 环境变量）
│       ├── constant/           RedisKey 模板、JWT claims、提示文案
│       ├── context/            ContextVar：request_id / user_id / role
│       ├── error_code/         错误码枚举 + HTTP 状态映射
│       ├── exception/          异常基类 + 业务异常
│       ├── jwt/                签发、解析、吊销
│       ├── result/             Result / PageResult
│       └── serializer/         中文不转义的 JSON 响应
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

**`app/common/`（8 个包，每个包一个关注点）**

| 包 | 职责 |
|---|---|
| `config/` | 配置，全部来自 `SN_*` 环境变量 |
| `constant/` | RedisKey 模板、JWT claims、提示文案 |
| `context/` | `ContextVar`：request_id / user_id / role |
| `error_code/` | 错误码枚举 + HTTP 状态映射 |
| `exception/` | `AppError` 基类 + 按场景命名的业务异常 |
| `jwt/` | 签发、解析、吊销（游客 / 用户 / 管理员） |
| `result/` | `Result` / `PageResult`（统一响应体） |
| `serializer/` | 中文不转义的 JSON 响应 |

**`app/service/recognition/`（4 个文件）**

| 文件 | 状态 | 内容 |
|---|---|---|
| `protocol.py` | 完整 | `Candidate` / `PerImage` / `RecognizeResult` + 服务协议 |
| `engine.py` | 骨架 | 并发守卫（信号量 + 线程池 + 双超时）、模型加载 |
| `service.py` | 骨架 | 预处理 → 推理 → 后处理 → 阈值判定 |
| `mock.py` | **可运行** | 固定返回薄荷 0.93 / 留兰香 0.04 |

## 快速开始

```powershell
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

> 尚未提供 `app/main.py`，服务暂时起不来；下一步补入口与路由后即可 `uvicorn app.main:app`。

## 分层职责（对应 Java）

| 目录 | Java 类比 | 只做什么 | 不做什么 |
|---|---|---|---|
| `app/api/` | Controller | 接 HTTP、校验、调 service、包响应 | 不查库、不写业务 |
| `app/service/` | Service | 业务规则、编排、降级判定 | 不接 HTTP、不写 SQL |
| `app/repository/` | Mapper | 一次查询、一次写入 | 不判断该不该降级 |
| `app/pojo/` | POJO | dto / vo / entity | 不放业务方法 |
| `app/integration/` | 无对应物 | Neo4j、LLM、Redis、OSS 客户端 | 不写业务规则 |
| `app/common/` | utils + config | 常量、异常、Result、JWT、工具 | 不 import 业务模块 |

## 放置约定

1. 代码只进 `app/`、`web/`；非代码资产进 `ops/`；
2. `api/` 不碰 `repository/`，必须经 `service/`；
3. `service/` 不把 `entity` 直接返回，一律转 `vo`；
4. `repository/` 只管 PostgreSQL；Neo4j / Redis / LLM 一律走 `integration/`；
5. `common/` 不 import 任何业务模块。

## 待填

| 位置 | 交付物 |
|---|---|
| `app/main.py` | 应用入口：lifespan 加载模型、挂路由、全局异常 |
| `app/api/user/` | 识别、图谱、问答、账号接口 |
| `app/api/admin/` | 药材录入、索引重建 |
| `app/service/kg/` | Neo4j 检索器 + mock |
| `app/service/rag/` | 意图路由、融合、生成、流式 |
| `app/service/vector/` | pgvector 检索 |
| `app/service/users/` | 注册、登录、历史 |
| `app/integration/` | redis / neo4j / llm / oss 客户端 |
| `app/repository/` | 8 张 PG 表的 repository |
| `web/` | Vue 前端 |

## 版本要求

Python **≥ 3.11**（当前 3.13）。`requirements.txt` 里真模型/真存储的依赖默认注释，mock 模式不需要安装。
