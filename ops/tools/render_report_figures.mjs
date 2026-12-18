// 批量渲染《系统架构实验报告》的 Mermaid 配图到 docs/06-系统架构实验报告/figures/
// 用法: node ops/tools/render_report_figures.mjs
// 说明: 沙箱内无法启动浏览器（mmdc 需要 puppeteer），这里用 Kroki 的 mermaid/png 接口。
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(here, '..', '..');
const OUT = path.join(ROOT, 'docs', '06-系统架构实验报告', 'figures');
const SRC = path.join(OUT, 'mmd');
fs.mkdirSync(SRC, { recursive: true });

const F = {};

F['图2-1-系统分层包图'] = `
flowchart TB
  subgraph PRES["表现层"]
    direction LR
    WEB["web/ 静态页面<br/>7 个页签"]
    MOB["mobile/ H5 单页"]
  end
  subgraph API["入口层 app/api"]
    direction LR
    ROUTES["routes/user<br/>auth · recognize · qa · kg · kg_admin"]
    DEPS["deps.py<br/>JWT 鉴权依赖"]
  end
  subgraph SVC["业务层 app/services"]
    direction LR
    REC["recognition"]
    KGS["kg"]
    RAGS["rag"]
    VEC["vector"]
    USR["users"]
    CTX["context"]
  end
  subgraph DATA["数据层"]
    direction LR
    REPO["repositories/"]
    MODEL["models/<br/>9 张表映射"]
    SCH["schemas/"]
  end
  subgraph INFRA["基础设施"]
    direction LR
    CORE["core/<br/>配置·异常·JWT·上下文"]
    INTEG["integration/<br/>SQLite·Redis·LLM·BGE"]
  end
  PRES --> API
  API --> SVC
  SVC --> DATA
  SVC --> INFRA
  API -. "Depends" .-> CORE
  REPO --> INTEG
`;

F['图2-2-设计约束关系图'] = `
flowchart LR
  RULE1["api 不碰 repositories<br/>经 services 调用"] --> RULE2["services 不写 SQL<br/>只调 repositories 与 integration"]
  RULE2 --> RULE3["repositories 只做<br/>查询与写入<br/>不做业务判断"]
  RULE3 --> RULE4["core 不 import<br/>任何业务模块"]
  RULE4 --> RULE5["跨模块只依赖<br/>protocol 接口"]
  RULE5 --> RULE6["装配集中在<br/>main.py lifespan"]
`;

F['图2-3-代码目录结构图'] = `
flowchart LR
  ROOT["Shengnong-Isight/"] --> APP["app/"]
  ROOT --> OPS["ops/"]
  ROOT --> WEB["web/"]
  ROOT --> MOB["mobile/"]
  ROOT --> TESTS["tests/"]
  ROOT --> DOCS["docs/"]
  ROOT --> FILES["README · requirements.txt<br/>.python-version · start_all.bat"]
  APP --> MAIN["main.py"]
  APP --> API2["api/"]
  APP --> CORE2["core/"]
  APP --> MODELS2["models/"]
  APP --> SCHEMAS2["schemas/"]
  APP --> REPO2["repositories/"]
  APP --> SVC2["services/"]
  APP --> INTEG2["integration/"]
  API2 --> ROUTES2["routes/user · admin · internal<br/>deps.py"]
  SVC2 --> REC2["recognition/"]
  SVC2 --> KG2["kg/"]
  SVC2 --> RAG2["rag/"]
  SVC2 --> VEC2["vector/"]
  SVC2 --> USR2["users/"]
  SVC2 --> CTX2["context/"]
  RAG2 --> RAGSUB["dialogue · understanding · search<br/>evidence · generation · validation<br/>observability"]
  RAG2 --> RAGFILE["contracts · service · pipeline · runtime"]
  OPS --> DATA2["data/"]
  OPS --> SCRIPTS2["scripts/"]
  OPS --> TOOLS2["tools/"]
`;

F['图2-4-运行时装配图'] = `
flowchart LR
  LS["lifespan"] --> JWT["ensure_jwt_secret()"]
  LS --> QA["QaRuntime<br/>RetrievalCoordinator + LLM"]
  LS --> KG["get_service()<br/>SnapshotKGService"]
  LS --> MODE{"SN_MOCK_MODE"}
  MODE -- "true" --> MK["MockRecognitionService"]
  MODE -- "false" --> ONNX["InferenceEngine.load()<br/>OnnxRecognitionService"]
  ONNX -. "失败回退" .-> MK
  MK --> RT["RecognitionRuntime"]
  ONNX --> RT
  LLM["VlmRecognitionService<br/>有 LLM 密钥时启用"] --> RT
  KG --> RT
  RT --> STATE["app.state"]
  QA --> STATE
  KG --> STATE
`;

F['图2-5-系统功能结构图'] = `
flowchart TB
  SYS["神农智鉴系统"]
  SYS --> M1["多模态识别"]
  SYS --> M2["知识图谱"]
  SYS --> M3["RAG 问答"]
  SYS --> M4["账号与鉴权"]
  SYS --> M5["Web / 移动端"]
  SYS --> M6["公共支撑"]
  M1 --> M11["拍照识别<br/>单图/多图融合"]
  M1 --> M12["结果判定与拒识"]
  M1 --> M13["识别挂接<br/>解析·上下文·卡片"]
  M1 --> M14["VLM 兜底"]
  M2 --> M21["药材知识卡片"]
  M2 --> M22["方剂推荐"]
  M2 --> M23["配伍禁忌"]
  M2 --> M24["三元库管理"]
  M3 --> M31["意图与实体理解"]
  M3 --> M32["混合检索<br/>BM25 + BGE"]
  M3 --> M33["证据融合与生成"]
  M3 --> M34["引用校验与安全"]
  M4 --> M41["注册/登录/登出"]
  M4 --> M42["JWT 鉴权与锁定"]
  M4 --> M43["游客/用户/管理员"]
  M5 --> M51["拍照识药 · 智能问答"]
  M5 --> M52["药材库 / 方剂"]
  M5 --> M53["知识库 / 知识图谱 / 图谱管理"]
  M6 --> M61["配置与异常"]
  M6 --> M62["数据访问与集成"]
  M6 --> M63["语料与离线脚本"]
`;

F['图2-6-进程部署与数据流图'] = `
flowchart LR
  PC["PC 浏览器"] --> WEB["web/dev_server.py :8091"]
  PHONE["手机浏览器<br/>局域网"] --> MOB["mobile/server.py :8092"]
  WEB -- "静态页面 / 本地图谱与古籍接口" --> WEB
  WEB -- "/api/recognize · qa · kg · auth" --> API["FastAPI :8000<br/>uvicorn workers=1"]
  MOB -- "/v1/*" --> API
  API --> ONNX["ONNX 识别模型<br/>可选"]
  API --> VLM["视觉大模型<br/>可选"]
  API --> BGE["BGE 向量模型<br/>可选"]
  API --> LLM["DeepSeek 生成<br/>可选"]
  API --> KGDB[("kg.db 三元库")]
  API --> UDB[("users.sqlite3")]
  API --> QDB[("qa.sqlite3")]
  API --> IDX[("ops/data/embeddings")]
`;

F['图2-7-HTTP请求处理时序图'] = `
sequenceDiagram
  participant C as 客户端
  participant MW as 中间件
  participant D as api/deps
  participant R as 路由
  participant S as 业务 Service
  participant DB as 存储/集成
  C->>MW: HTTP 请求（Bearer token）
  MW->>MW: set_request_id（ContextVar）
  MW->>D: 解析 Authorization
  D->>D: decode_token → Principal
  D->>D: bind_principal（ContextVar）
  D-->>R: Principal
  R->>R: Pydantic 参数校验
  R->>S: 调用业务方法
  S->>DB: repositories / integration
  DB-->>S: 数据
  S-->>R: 业务结果
  R-->>C: {code, message, data, request_id}
  Note over R,MW: 抛出 AppError 时由全局异常处理器统一转 JSON
`;

F['图2-8-拍照识别业务活动图'] = `
flowchart TD
  START(["POST /v1/recognize"]) --> AUTH["JWT 鉴权<br/>owner = user:/guest:"]
  AUTH --> VALID["图片校验<br/>格式/大小/总数/分辨率/解码"]
  VALID --> PRE["预处理<br/>EXIF→RGB→短边缩放→裁剪224→标准化→CHW"]
  PRE --> INF["InferenceEngine.infer<br/>ConcurrencyGuard 排队+线程池"]
  INF --> Q{"排队超时(150ms)?"}
  Q -- "是" --> BUSY["429 RECOGNIZE_BUSY"]
  Q -- "否" --> RUN{"推理超时(5s)?"}
  RUN -- "是" --> TMO["504 RECOGNIZE_TIMEOUT"]
  RUN -- "否" --> SOFT["softmax → 多图加权融合<br/>分歧劣于最佳单图则回退"]
  SOFT --> TOP["Top-K 过滤 → 阈值判定(0.55)"]
  TOP --> REF{"refused?"}
  REF -- "否" --> RESOLVE["kg.resolve_herb 补 herb_id/part"]
  REF -- "是" --> FALLBACK{"VLM 兜底可用?"}
  FALLBACK -- "是" --> VLM["视觉大模型候选<br/>成功则替换结果"]
  FALLBACK -- "否/失败" --> OUT1["返回拒识结果<br/>reason + suggestion_key"]
  VLM --> VLMOK{"仍未拒识?"}
  VLMOK -- "否" --> OUT1
  VLMOK -- "是" --> RESOLVE
  RESOLVE --> CTX["contexts.create/update_scope<br/>SQLite · TTL 30min"]
  CTX --> CARD["kg.get_card + related_formulas"]
  CARD --> OUT2["组装响应<br/>context_id / card / degraded"]
  OUT1 --> END(["返回统一响应"])
  OUT2 --> END
  BUSY --> END
  TMO --> END
`;

F['图2-9-追问业务活动图'] = `
flowchart TD
  START(["POST /v1/qa/ask"]) --> AUTH["鉴权 + owner<br/>runtime.service(owner)"]
  AUTH --> VALID["run_turn 参数校验<br/>问题≤200字 · 开启超时预算"]
  VALID --> LOAD["加载 Turn 上下文与历史<br/>rag_context / rag_history"]
  LOAD --> SAFE{"安全限制<br/>医疗建议/剂量?"}
  SAFE -- "是" --> REF1["拒答 MEDICAL_ADVICE"]
  SAFE -- "否" --> UNDER["理解<br/>指代/实体/字段/意图"]
  UNDER --> PLAN["任务规划与路由<br/>KG / VECTOR / HYBRID / REFUSE"]
  PLAN --> RET["RetrievalCoordinator<br/>图谱 + BM25/BGE + RRF"]
  RET --> EV["证据池 · 冲突检查 · 覆盖检查"]
  EV --> ENOUGH{"证据足够?"}
  ENOUGH -- "否" --> WEB{"允许联网补充?"}
  WEB -- "是" --> SUP["联网补充<br/>仅确认药名/字段"]
  WEB -- "否" --> REF2["拒答 EVIDENCE_NOT_FOUND"]
  SUP --> GEN
  ENOUGH -- "是" --> GEN["本地摘录 或 LLM 生成"]
  GEN --> CHECK["引用/依据校验"]
  CHECK --> SAVE["Turn.finish<br/>保存历史与状态"]
  REF1 --> SAVE
  REF2 --> SAVE
  SAVE --> END(["返回 answer / citations / refused / route"])
`;

F['图2-10-知识图谱查询与管理流程图'] = `
flowchart LR
  subgraph Q["查询（游客可）"]
    direction TB
    A1["GET /v1/herbs<br/>列表分页"] --> R1["list_herbs"]
    A2["GET /v1/herb/{id}<br/>知识卡片"] --> R2["get_card → 21 字段<br/>缺失→missing_fields"]
    A3["GET /v1/herb/{id}/formulas"] --> R3["get_formulas<br/>按 CONTAINS 边"]
    A4["POST /v1/herb/taboo"] --> R4["check_taboo<br/>INCOMPATIBLE_WITH → rule_text"]
    A5["GET /v1/formulas · formula/{id}"] --> R5["list_formulas · get_formula"]
  end
  subgraph M["管理（写需登录）"]
    direction TB
    B1["/v1/kg/triples<br/>增删改查"] --> T1["repositories/triple.py<br/>triples 表"]
    B2["/v1/kg/nodes/{id}<br/>节点编辑"] --> T2["nodes 表"]
    B3["/v1/kg/changelog"] --> T3["change_log 表"]
  end
  R1 --> REPO["KnowledgeGraphRepository<br/>kg.db 读取 + JSON 回退"]
  R2 --> REPO
  R3 --> REPO
  R4 --> REPO
  R5 --> REPO
  T1 --> RELOAD["reload() 刷新内存索引"]
  T2 --> RELOAD
  RELOAD --> REPO
`;

F['图2-11-注册登录时序图'] = `
sequenceDiagram
  participant U as 用户
  participant A as api/routes/user/auth.py
  participant S as SqliteUserService
  participant ST as UserStore<br/>users.sqlite3
  U->>A: POST /v1/auth/register
  A->>S: register(account, password, nickname)
  S->>S: 校验账号/密码规则
  S->>S: PBKDF2-HMAC-SHA256 加盐哈希
  S->>ST: insert_account
  ST-->>S: 成功 / IntegrityError
  S-->>A: token + expires_in + user
  A-->>U: 统一响应
  U->>A: POST /v1/auth/login
  A->>S: login(account, password)
  S->>S: 锁定检查（5 次 / 10 分钟）
  S->>ST: get_by_account
  ST-->>S: 用户行
  S->>S: 校验密码 → 失败计数/重置
  S-->>A: token + expires_in + user
  A-->>U: 统一响应
`;

F['图2-12-识别并发控制时序图'] = `
sequenceDiagram
  participant A as 请求A
  participant B as 请求B
  participant G as ConcurrencyGuard
  participant P as 线程池(2)
  participant E as 事件循环
  A->>E: POST /recognize
  E->>G: acquire（wait_for 150ms）
  G-->>E: 拿到名额
  E->>P: submit(infer)
  Note over P: 推理约 1.5s（CPU 密集）
  B->>E: POST /recognize
  E->>G: acquire
  G-->>E: 名额已满且等待超时 → 429
  P-->>E: 推理完成（future done）
  E->>G: done_callback: release()
  Note over G: 名额在线程真正结束时归还
`;

F['图2-13-识别子系统类图'] = `
classDiagram
  class RecognitionService {
    <<abstract>>
    +extract(images, text, top_k) RecognizeResult
  }
  class OnnxRecognitionService {
    +extract(images, text, top_k) RecognizeResult
    -_preprocess(images) ndarray
    -_fuse(probs) tuple
    -_top_k(probs, top_k, min_confidence) list
    -_decide(results) tuple
    -_per_image(probs, weights, top_k) list
  }
  class MockRecognitionService {
    +extract(images, text, top_k) RecognizeResult
  }
  class VlmRecognitionService {
    +extract(images, text, top_k) RecognizeResult
  }
  class InferenceEngine {
    -model_version
    -_session
    -_guard
    +load()
    +infer(tensor) ndarray
    +ready() bool
    +inflight() int
    +close()
  }
  class ConcurrencyGuard {
    -_sem
    -_pool
    -_queue_wait_s
    -_timeout_s
    +run(fn, args) Any
    +inflight() int
    +shutdown()
  }
  class RecognitionRuntime {
    -recognizer
    -kg
    -fallback
    +service(owner) RecognitionOrchestrator
  }
  class RecognitionOrchestrator {
    +recognize_and_attach(images, text, top_k, context_id) dict
  }
  RecognitionService <|-- OnnxRecognitionService
  RecognitionService <|-- MockRecognitionService
  RecognitionService <|-- VlmRecognitionService
  OnnxRecognitionService --> InferenceEngine
  InferenceEngine --> ConcurrencyGuard
  RecognitionRuntime --> RecognitionOrchestrator
  RecognitionOrchestrator --> RecognitionService
  RecognitionOrchestrator --> KGService
  RecognitionOrchestrator --> LocalContexts
`;

F['图2-14-图谱子系统类图'] = `
classDiagram
  class KGService {
    <<abstract>>
    +get_card(herb_id) dict
    +get_formulas(herb_id, top_k) list
    +check_taboo(herb_ids) list
  }
  class SnapshotKGService {
    +get_card(herb_id) dict
    +get_formulas(herb_id, top_k) list
    +check_taboo(herb_ids) list
    +resolve_herb(name, part) dict
    +list_candidates(name) list
    +list_herbs(query, page, size, tox) dict
    +list_formulas(query, page, size) dict
    +get_formula(formula_id) dict
    +add_triple(subject, predicate, object) dict
    +update_triple(triple_id) dict
    +delete_triple(triple_id) bool
    +update_node(node_id) dict
    +reload()
    +export_graph() dict
  }
  class KnowledgeGraphRepository {
    +kg
    +herb_by_id
    +formula_by_id
    +_resolve_herb(name, part)
    +herbs_of_plant(name)
    +_herb_card(herb)
    +reload()
  }
  class TripleStore {
    +ensure_schema()
    +list_triples()
    +list_nodes()
    +get_node(node_id)
    +neighbors(node_id)
    +add_triple(subject, predicate, object)
    +update_triple(triple_id)
    +delete_triple(triple_id)
    +changelog()
    +stats()
  }
  class KGStoreError
  KGService <|-- SnapshotKGService
  SnapshotKGService --> KnowledgeGraphRepository
  SnapshotKGService --> TripleStore
  SnapshotKGService ..> KGStoreError
`;

F['图2-15-RAG子系统类图'] = `
classDiagram
  class RagService {
    <<abstract>>
    +ask(context_id, question, entry, web_mode) dict
  }
  class GroundedRagService {
    +ask(context_id, question, entry, web_mode) dict
    +answer_scope(scope, question) dict
    -_answer_request(request) dict
  }
  class QaRuntime {
    +coordinator
    +llm
    +service(owner) GroundedRagService
  }
  class RetrievalCoordinator {
    +retrieve(question, scope)
    +resolve_for_query(scope)
  }
  class HybridRetriever {
    +retrieve()
    +search(query, top_k, filters) list
  }
  class LocalVectorService {
    +search(query, top_k) list
  }
  class ContextStore {
    <<interface>>
    +resolve(context_id) Scope
    +record(context_id, question, result)
  }
  class LocalContexts {
    +create(scope) str
    +resolve(context_id) Scope
    +record(context_id, question, result)
    +update_scope(context_id, scope)
    +history(context_id)
  }
  class Plan {
    +route
    +books
    +formulas
    +compat
    +targets
  }
  class QueryPlan {
    +question
    +scope
    +decision
    +fields
    +exclude_chunks
    +focus
  }
  class Turn {
    +load(coordinator)
    +finish(result)
    +clarify(kind, options)
  }
  RagService <|-- GroundedRagService
  QaRuntime --> GroundedRagService
  QaRuntime --> RetrievalCoordinator
  GroundedRagService --> ContextStore
  ContextStore <|.. LocalContexts
  GroundedRagService --> RetrievalCoordinator
  RetrievalCoordinator --> HybridRetriever
  RetrievalCoordinator --> KGService
  HybridRetriever --> LocalVectorService
  GroundedRagService ..> Plan
  GroundedRagService ..> QueryPlan
  GroundedRagService --> Turn
`;

F['图2-16-RAG子系统数据流图'] = `
flowchart LR
  QA["api/routes/user/qa.py"] --> SVC["GroundedRagService"]
  SVC --> PIPE["pipeline.run_turn"]
  PIPE --> DIA["dialogue/<br/>会话·追问·指代"]
  PIPE --> UND["understanding/<br/>意图·实体·字段"]
  UND --> PLAN["search/planner + router"]
  PLAN --> COORD["RetrievalCoordinator"]
  COORD --> KG["KGService<br/>知识卡片/方剂"]
  COORD --> RET["HybridRetriever<br/>BM25 + BGE + RRF"]
  RET --> VEC["LocalVectorService"]
  COORD --> EVID["evidence/<br/>证据池·冲突"]
  EVID --> GEN["generation/<br/>本地摘录·LLM"]
  GEN --> VAL["validation/<br/>引用·依据·安全"]
  VAL --> FIN["Turn.finish<br/>写回 SQLite"]
  PIPE --> OBS["observability/trace"]
`;

F['图2-17-账号与鉴权类图'] = `
classDiagram
  class UserService {
    <<abstract>>
    +register(account, password, nickname) dict
    +login(account, password) dict
    +profile(user_id) dict
    +add_history(user_id, item)
    +history(user_id, limit) list
  }
  class SqliteUserService {
    +register(account, password, nickname) dict
    +login(account, password) dict
    +profile(user_id) dict
    +add_history(user_id, item)
    +history(user_id, limit) list
    -_locked(account) bool
    -_record_failure(account)
    -_clear_failures(account)
  }
  class UserStore {
    +insert_account(user_id, account, password_hash, nickname)
    +get_by_account(account)
    +get_by_id(user_id)
    +update_last_login(user_id)
    +insert_history(user_id, item)
    +list_history(user_id, limit)
  }
  class Principal {
    +role
    +user_id
    +session_id
    +jti
    +exp
    +logged_in() bool
  }
  class Security {
    <<module>>
    +issue_token(role, user_id, session_id, ttl) tuple
    +decode_token(token) Principal
    +revoke(principal)
    +is_revoked(jti) bool
    +ensure_jwt_secret()
  }
  class Deps {
    <<module>>
    +require_login(request) Principal
    +require_admin(request) Principal
    +optional_auth(request) Principal
  }
  UserService <|-- SqliteUserService
  SqliteUserService --> UserStore
  SqliteUserService --> Security
  Deps --> Security
  Security --> Principal
`;

F['图2-18-前端页面结构与接口关系图'] = `
flowchart LR
  subgraph WEBPAGE["web/index.html（7 个页签）"]
    T1["拍照识药<br/>含智能问答"]
    T2["辨证"]
    T3["药材库"]
    T4["方剂"]
    T5["知识库"]
    T6["知识图谱"]
    T7["图谱管理"]
  end
  subgraph DEV["web/dev_server.py :8091"]
    STATIC["静态托管"]
    FWD["转发 /api/recognize · qa · kg · auth"]
    LOCAL["本地实现 /api/herbs · herb · formulas · classics"]
  end
  subgraph APIS["FastAPI :8000 /v1"]
    R1["/recognize"]
    R2["/qa/ask"]
    R3["/auth/*"]
    R4["/kg/* · /herbs · /herb/*"]
  end
  T1 --> FWD
  T3 --> LOCAL
  T4 --> LOCAL
  T5 --> LOCAL
  T6 --> R4
  T7 --> FWD
  FWD --> R1
  FWD --> R2
  FWD --> R3
  FWD --> R4
  FWD --> STATIC
`;

F['图2-19-存储与集成层类图'] = `
classDiagram
  class BaseRepository {
    +session
    +get(pk)
    +create(obj)
    +delete(obj)
    +list(limit, offset)
  }
  class UserRepository
  class HerbRepository
  class RecognizeRecordRepository
  class LocalContexts
  class UserStore
  class TripleStore
  class LLMClient {
    +chat(messages, model, temperature, max_tokens) str
    +vision(images, prompt, system) str
  }
  class RedisClient {
    +set_context(context_id, value, ttl)
    +get_context(context_id) str
    +incr_login_fail(account, window) int
    +blacklist_jwt(jti, ttl)
    +incr_rate_limit(scope, key, window) int
  }
  class Embedding {
    <<module>>
    +model_available() bool
    +model_dir() Path
    +BGE
  }
  class SQLiteIntegration {
    <<module>>
    +connect(path, timeout, row_factory, pragmas)
  }
  class TripleStoreIntegration {
    <<module>>
    +connect() Connection
    +thread_conn() Connection
    +is_available() bool
  }
  BaseRepository <|-- UserRepository
  BaseRepository <|-- HerbRepository
  BaseRepository <|-- RecognizeRecordRepository
  LocalContexts --> SQLiteIntegration
  UserStore --> SQLiteIntegration
  TripleStore --> TripleStoreIntegration
`;

F['图3-1-目标关系模型ER图'] = `
erDiagram
  PLANT ||--o{ HERB : "FROM_PLANT / HAS_PART"
  HERB }o--o{ FORMULA : "CONTAINS"
  HERB }o--o{ HERB : "INCOMPATIBLE_WITH"
  HERB }o--o{ SYMPTOM : "TREATS"
  HERB }o--o{ EFFICACY : "HAS_EFFICACY"
  HERB }o--o{ SEASON : "HARVEST_SEASON"
  PLANT }o--o{ PLANT : "SAME_ORIGIN / CONFUSABLE_WITH"
  USER ||--o{ RECOGNIZE_RECORD : "user_id"
  USER ||--o{ QA_RECORD : "user_id"
  RECOGNIZE_RECORD ||--o| SESSION_CONTEXT : "record_id 1:1"
  SESSION_CONTEXT ||--o{ QA_RECORD : "context_id"
  QA_RECORD }o--o{ CORPUS_CHUNK : "citations"
  PLANT {
    string plant_id PK
    string name_zh
    string name_latin
    string tier
  }
  HERB {
    string herb_id PK
    string name
    string latin
    bool toxic
    string nature
    json meridians
    json efficacy
    json indications
    json contraindications
    string source
  }
  FORMULA {
    string formula_id PK
    string name
    string source
    string indications
  }
  CORPUS_CHUNK {
    string chunk_id PK
    string doc_id
    string title
    string license
    string text
    vector embedding
  }
  QA_RECORD {
    string qa_id PK
    string user_id FK
    string context_id FK
    string question
    string answer
    json citations
    bool refused
  }
  RECOGNIZE_RECORD {
    string record_id PK
    string user_id FK
    string context_id
    json image_hashes
    string plant_id
    float confidence
    bool refused
    string model_version
  }
  SESSION_CONTEXT {
    string context_id PK
    string record_id FK
    string plant_id
    json card_snapshot
    bool degraded
    datetime expires_at
  }
  USER {
    string user_id PK
    string account
    string password_hash
    string role
    string status
  }
`;

F['图3-2-课程版SQLite实际表关系图'] = `
erDiagram
  NODES ||--o{ TRIPLES : "subject / object"
  NODES ||--o{ CHANGE_LOG : "target"
  ACCOUNT ||--o{ USER_HISTORY : "user_id"
  RAG_CONTEXT ||--o{ RAG_HISTORY : "context_id"
  RAG_CONTEXT ||--o| RAG_SESSION_STATE : "context_id"
  NODES {
    text id PK
    text type
    text name
    text attrs
  }
  TRIPLES {
    int id PK
    text subject
    text predicate
    text object
    text source
    text props
  }
  CHANGE_LOG {
    int id PK
    text ts
    text action
    text target
    text before
    text after
    text actor
  }
  ACCOUNT {
    text user_id PK
    text account
    text password_hash
    text role
    text status
  }
  USER_HISTORY {
    int id PK
    text user_id
    text item
  }
  RAG_CONTEXT {
    text id PK
    text owner
    text scope
    float expires
  }
  RAG_HISTORY {
    int id PK
    text context_id
    text question
    text result
  }
  RAG_SESSION_STATE {
    text context_id PK
    int history_id
    text body
  }
`;

F['图3-3-数据库文件与数据文件分布图'] = `
flowchart TB
  ROOT["Shengnong-Isight"] --> RT["ops/data/runtime/"]
  ROOT --> KGD["app/services/kg/data/"]
  ROOT --> EMB["ops/data/embeddings/"]
  ROOT --> CHK["ops/data/chunks/"]
  RT --> USERS["users.sqlite3<br/>account · user_history"]
  RT --> QADB["qa.sqlite3 / demo.sqlite3<br/>rag_context · rag_history · rag_session_state"]
  RT --> WEBC["qa_web.sqlite3<br/>cache · quota"]
  KGD --> KGDB["kg.db<br/>nodes · triples · change_log"]
  KGD --> KGJSON["knowledge_graph.json<br/>播种/回退"]
  KGD --> VECJSON["vector_corpus_clean.jsonl<br/>plant_part_index.json · herb_images.json"]
  EMB --> NPY["*.npy（768 维，约 22.5 MB）<br/>manifest.json"]
  CHK --> JSONL["retrieval_candidates.jsonl<br/>7663 条候选片段"]
`;

F['图3-4-词表与标签数据图'] = `
flowchart LR
  LABEL["labels.json<br/>类名映射 plant_id/herb_id/name/part"] --> ONNX["OnnxRecognitionService<br/>Top-K 映射"]
  SPECIES["species.yaml<br/>已上线词表（预留）"] --> VOCAB["vocab 集合<br/>NOT_IN_VOCAB 判定"]
  KGIDX["plant_part_index.json<br/>212 个植物名"] --> RESOLVE["kg.resolve_herb / list_candidates"]
  TERMS["ops/data/terms.json"] --> TERM["RAG 术语识别"]
`;

F['图4-1-拍照识药页面线框图'] = `
flowchart TB
  subgraph NAV["顶部页签"]
    N1["拍照识药"] --- N2["辨证"] --- N3["药材库"] --- N4["方剂"] --- N5["知识库"] --- N6["知识图谱"] --- N7["图谱管理"]
  end
  subgraph MAIN["主区域"]
    direction LR
    subgraph LEFT["左：识别区"]
      L1["欢迎使用神农智鉴"] --> L2["输入框：今天想了解哪味药材？"]
      L2 --> L3["上传图片(≤4) / 摄像头 / 发送"]
      L3 --> L4["Top-1 卡片 · Top-3 候选 · 置信度 · 风险横幅"]
    end
    subgraph RIGHT["右：问答区"]
      R1["答案正文 + 引用 [1][2]（可展开原文）"]
      R2["会话历史侧栏 / 新建对话"]
      R3["清空本会话 / 清除识别上下文"]
    end
  end
  NAV --> MAIN
`;

F['图4-2-辨证页面线框图'] = `
flowchart TB
  H["辨证 · 由症寻方"] --> S1["症状关键词输入框"]
  S1 --> B1["查找症状"]
  B1 --> R["匹配症状 → 对应方剂/药材列表"]
  R --> D["点击查看详情 / 关联"]
`;

F['图4-3-药材库页面线框图'] = `
flowchart TB
  H["药材库"] --> F["搜索：名称/拉丁名 · 毒性筛选(toxic/safe)"]
  F --> L["药材卡片列表（每页 24 张：名称·部位·功效·图片）"]
  L --> P["上一页 / 下一页"]
  L --> M["点击 → 详情弹层"]
  M --> D1["性味归经 · 功效 · 主治 · 禁忌 · 炮制"]
  M --> D2["贮藏 · 鉴别 · 关联方剂 · 采收季节 · 来源"]
`;

F['图4-4-方剂页面线框图'] = `
flowchart TB
  H["方剂"] --> S["搜索框（按方名）"]
  S --> L["方剂列表（每页 24：方名·组成·禁忌标记）"]
  L --> P["上一页 / 下一页"]
  L --> D["方剂详情：方名·组成·出处·主治·注意"]
  D --> W["命中禁忌 → has_taboo 高亮"]
`;

F['图4-5-知识库页面线框图'] = `
flowchart TB
  H["知识库 · 古籍检索"] --> B["书名封面筛选（再次点击取消）"]
  H --> Q["关键词输入（支持多词：甘草 蜜草）"]
  Q --> R["检索结果：按篇名与词频排序，每页 10 条"]
  R --> E["展开完整切片 · 显示书名/篇名/编号"]
  R --> P["上一页 / 下一页"]
`;

F['图4-6-知识图谱页面线框图'] = `
flowchart TB
  H["知识图谱（3D 力导向图）"] --> G["节点：药材 · 方剂 · 功效 · 症状 · 植物 · 部位 · 产季"]
  G --> E["边：TREATS · CONTAINS · HAS_EFFICACY · FROM_PLANT · HAS_PART · INCOMPATIBLE_WITH …"]
  G --> P["点击节点 → 属性与相邻关系"]
  P --> D["跳转药材详情 / 方剂详情"]
`;

F['图4-7-图谱管理页面线框图'] = `
flowchart TB
  H["图谱管理"] --> L["左：节点/三元组列表（分页·筛选）"]
  L --> D["中：详情与编辑表单（subject/predicate/object/source/props）"]
  D --> B1["新增 / 保存 / 删除（需登录）"]
  B1 --> LOG["右：变更日志（操作人·时间·前后值）"]
  H --> ST["统计：节点数/边数/各类型数量"]
`;

F['图4-8-移动端H5页面线框图'] = `
flowchart TB
  subgraph MOBILE["mobile/index.html（手机浏览器 · 局域网 :8092）"]
    N["导航：拍照识药 · 知识查询 · 追问"]
    N --> U["拍照/相册上传 1~4 张"]
    U --> R["识别结果卡片 + 候选"]
    R --> Q["追问输入 → 带出处回答"]
  end
  MOBILE --> PROXY["mobile/server.py<br/>同源代理 /v1/* → :8000<br/>注入游客令牌"]
`;

F['图附-1-设计决策关系图'] = `
flowchart LR
  D1["课程版以 SQLite 为主<br/>不用 Neo4j/PG/Redis"] --> D2["kg.db · users.sqlite3 · qa.sqlite3"]
  D3["识别同进程推理<br/>workers=1 · 线程池 · 信号量"] --> D4["模型缺失→桩 / 初始化失败→mock"]
  D5["可替换设计<br/>ABC 接口 + mock + 实现"] --> D6["调用方只依赖 protocol"]
  D7["问答多级回退"] --> D8["BGE 缺失→BM25<br/>LLM 不可用→本地摘录<br/>证据不足→拒答"]
  D9["与旧设计文档差异"] --> D10["docs/ 中仍写 PG+Neo4j<br/>README 部分仍写骨架阶段<br/>本报告以代码为准"]
`;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function render(name, code, attempt = 1) {
  const r = await fetch('https://kroki.io/mermaid/png', {
    method: 'POST',
    headers: { 'Content-Type': 'text/plain' },
    body: code.trim() + '\n',
  });
  if (!r.ok) {
    const msg = (await r.text()).slice(0, 300);
    if (attempt < 3) {
      await sleep(1500 * attempt);
      return render(name, code, attempt + 1);
    }
    throw new Error(`HTTP ${r.status} ${msg}`);
  }
  const buf = Buffer.from(await r.arrayBuffer());
  fs.writeFileSync(path.join(OUT, name + '.png'), buf);
  return buf.length;
}

const lines = [];
let okCount = 0;
const failed = [];
for (const [name, code] of Object.entries(F)) {
  fs.writeFileSync(path.join(SRC, name + '.mmd'), code.trim() + '\n', 'utf8');
  try {
    const size = await render(name, code);
    okCount += 1;
    lines.push(`| ${name} | [${name}.png](./${name}.png) | ${(size / 1024).toFixed(1)} |`);
    console.log('OK ', name, size);
  } catch (e) {
    failed.push({ name, error: e.message });
    lines.push(`| ${name} | 失败 | - |`);
    console.error('FAIL', name, e.message);
  }
  await sleep(400);
}

const index = `# 系统架构实验报告配图

共 ${okCount}/${Object.keys(F).length} 张，由 \`ops/tools/render_report_figures.mjs\` 通过 Kroki Mermaid 渲染。
源文件在 \`mmd/\`，可重新渲染。

| 图名 | PNG | KB |
|---|---|---|
${lines.join('\n')}
`;
fs.writeFileSync(path.join(OUT, 'README.md'), index, 'utf8');
console.log(`\nDONE ok=${okCount} failed=${failed.length}`);
if (failed.length) {
  console.log(JSON.stringify(failed, null, 2));
  process.exit(1);
}
