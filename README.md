# 神农智鉴 · 目录框架

```
Shengnong-Isight/
├── app/                        运行时代码（进镜像）
│   ├── api/                    入口层 Controller
│   │   ├── user/               终端接口：识别、图谱、问答、账号
│   │   ├── admin/              管理端：药材录入、索引重建
│   │   └── internal/           服务间接口（预留）
│   ├── service/                业务层
│   │   ├── recognition/        识别：预处理、推理、阈值判定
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
│   └── common/                 通用件（8 个模块）
│       ├── config.py           配置（SN_* 环境变量）
│       ├── error_code.py       错误码枚举（对应接口文档 §1.5）
│       ├── exception.py        异常基类 + 业务异常
│       ├── result.py           Result / PageResult
│       ├── constant.py         RedisKey 模板、JWT claims、提示文案
│       ├── context.py          ContextVar：request_id / user_id / role
│       ├── jwt.py              签发、解析、吊销
│       └── serializer.py       中文不转义的 JSON 响应
├── ops/                        仓库周边（不进镜像）
│   ├── contracts/              契约文件
│   ├── deploy/                 compose、Dockerfile、nginx
│   ├── scripts/                建表、种子、索引
│   └── tools/                  画图、docx 提取
├── docs/                       需求 / 接口 / 架构
├── tests/
│   ├── contract/               契约测试：同一组断言跑 mock 与实现
│   └── unit/                   单元测试
├── web/                        Vue 3 前端
└── README.md
```

## 各层职责（对应 Java 概念）

| 目录 | Java 类比 | 只做什么 | 不做什么 |
|---|---|---|---|
| `app/api/` | Controller | 接 HTTP、校验、调 service、包响应 | 不查库、不写业务 |
| `app/service/` | Service | 业务规则、编排、降级判定 | 不接 HTTP、不写 SQL |
| `app/repository/` | Mapper | 一次查询、一次写入 | 不判断该不该降级 |
| `app/pojo/` | POJO | dto / vo / entity | 不放业务方法 |
| `app/integration/` | 无对应物 | Neo4j、LLM、Redis、OSS 客户端 | 不写业务规则 |
| `app/common/` | utils + config | 常量、异常、Result、JWT、工具 | 不 import service |

## 放置约定

1. 代码只进 `app/`、`web/`、`tests/`；非代码资产进 `ops/`；
2. `api/` 不碰 `repository/`，必须经 `service/`；
3. `service/` 不把 `entity` 直接返回，一律转 `vo`；
4. `repository/` 只管 PG；Neo4j / Redis / LLM 一律走 `integration/`；
5. `common/` 不 import 任何业务模块，装配放在入口。

## 待填的目录

各目录当前只有 `.gitkeep`，按认领的模块往里加文件即可。

| 目录 | 交付物 |
|---|---|
| `app/service/recognition/` | 协议、推理引擎、并发守卫、mock |
| `app/service/kg/` | Neo4j 检索器、mock |
| `app/service/rag/` | 意图路由、融合、生成、流式 |
| `app/service/vector/` | pgvector 检索 |
| `app/service/users/` | 注册、登录、历史 |
| `app/service/admin/` | 药材录入、索引重建 |
| `web/` | Vue 前端 |
