# web 前端

神农智鉴的 web 页面，**原生 HTML/CSS/JS**，无构建步骤、无 npm 依赖。

## 文件

| 文件 | 说明 |
|---|---|
| `index.html` | 页面结构（五个页签 + 详情弹层） |
| `style.css` | 淘宝风格样式（主色 `#ff5000`） |
| `app.js` | 交互逻辑（fetch + 渲染） |
| `dev_server.py` | **本地开发服务器**（加载图谱与古籍检索服务） |
| `README.md` | 本文件 |

## 本地跑起来

```bash
# 在项目根目录执行
python -m pip install -r requirements.txt
python web/dev_server.py            # → http://127.0.0.1:8091
```

或指定端口：

```bash
python web/dev_server.py --port 9000
```

> `dev_server.py` 只用于开发预览。它会托管本目录静态文件，并用
> `app/services/kg` 的 `SnapshotKGService` 提供 `/api/*` 数据。

## 页面功能

| 页签 | 功能 | 依赖接口 |
|---|---|---|
| 📷 拍照识药 | 上传图片 → 候选 → 自动挂知识卡 | `POST /api/recognize` |
| 🌿 药材库 | 614 味，按名称/毒性筛选、分页 | `GET /api/herbs` |
| 💊 方剂 | 802 个，搜索、查看组成 | `GET /api/formulas` |
| 💬 智能问答 | 追问药材，带出处 | `POST /api/qa` |
| 详情弹层 | 性味归经/功效/主治/禁忌/炮制/贮藏/鉴别/关联方剂 | `GET /api/herb/{id}` |

## 接口清单

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/stats` | 药材数 / 方剂数 |
| GET | `/api/herbs?q=&page=&size=&tox=` | 药材列表 |
| GET | `/api/herb/{herb_id}` | 药材详情（含 `related_formulas`） |
| GET | `/api/formulas?q=&page=&size=` | 方剂列表 |
| GET | `/api/formula/{formula_id}` | 方剂详情（含 `herb_list`） |
| POST | `/api/recognize` | 识别（`dev_server.py` 转发到后端真模型） |
| POST | `/api/qa` | 问答，传 question 和可选的上轮 entry，返回 answer 与 citations |

## 切换到 FastAPI 后端

前端默认请求 `/api`。接真实后端时有两种方式：

**方式一**：在 `index.html` 的 `<head>` 里、`app.js` 之前加一行：

```html
<script>window.__API_BASE__ = "/v1";</script>
```

**方式二**：直接改 `app.js` 第 3 行：

```js
const API = "/v1";
```

> ⚠️ 注意：FastAPI 后端目前只有 `/v1/recognize` 和 `/v1/qa/ask`，
> **还没有** `/v1/herbs`、`/v1/herb/{id}`、`/v1/formulas` 这些图谱路由，
> 需要先在 `app/api/routes/user/` 里补一个 `kg.py`。

## 生产部署

前端是纯静态文件，把 `index.html` / `style.css` / `app.js` 三个文件丢给
nginx 或 FastAPI 的 `StaticFiles` 即可，`dev_server.py` 不需要部署。

```python
# FastAPI 托管示例
from fastapi.staticfiles import StaticFiles
app.mount("/", StaticFiles(directory="web", html=True), name="web")
```

## 已知限制

| 项 | 说明 |
|---|---|
| 识别转发 | `dev_server.py` 将 `/api/recognize`、`/api/auth/*` 转发到 FastAPI 后端真识别/登录 |
| 问答 | 直接复用 Python RAG 服务，不依赖另一个 FastAPI 进程 |
| 无鉴权 | 开发服务器不校验 token，生产需接 JWT |

## 数据规模

614 药材 / 802 方剂 / 5808 节点 / 14442 边，来源《中国药典》2020 年版·一部。

### 智能问答联调

默认在本地用 BM25 和可选 BGE 检索古籍，展示原文、书名和章节。示例依次输入“甘草有哪些别名？”“人参的别名”“《神农本草经》怎么描述它的性味？”。打开药材卡片或输入新药名会切换范围。药典卡片与古籍证据分开展示；未指定对比维度时，古今对照默认从性味入手。

若允许向模型服务发送待核片段，可在启动前设置 SN_RAG_MODE=course-llm 和 SN_LLM_API_BASE、SN_LLM_API_KEY、SN_LLM_MODEL。可能产生费用，仅用于本地开发。默认 local 不发送片段。

### 古籍知识库

点击书封限定书目，再次点击取消。空搜索按原顺序浏览，输入“甘草 蜜草”匹配同时出现两个词的片段。按篇名和词频排序，每页 10 条。可展开查看完整切片和编号。接口 `GET /api/classics?q=甘草&book=本草纲目&page=0`，页码从 0 开始。复用 RAG 的候选语料，无需外部模型。

### 问答意图识别

网页先检查安全限制和明确的意图。仅在 course-llm 模式配置模型密钥后，含糊的提问才会额外发送问题、当前药材或方剂名称及选项进行分类，可能多产生一次调用。模型只能从预设标签中选择，不能提供药名或修改检索语料。分类超时（8 秒）、无效或未配置时保留已有来源约束，无法确定的问题会请求澄清。离线模式不会调用模型。

### 古籍别名核对

在项目根目录运行 `.venv/Scripts/python -m ops.scripts.review_aliases`，生成仅供检查的 `ops/data/cleaned/alias_review.csv`（重新运行会覆盖）。候选只说明文本中存在相关标记，可能涉及其他植物。核对上下文后，在 `ops/data/alias_sources.csv` 中按切片编号、篇名和空格分隔的别名记录，再重新启动网页。加载时检查原文匹配；严格模式仍过滤待核授权的切片。文本核对不代表现代物种鉴定。可试问“甘草的别名”“国老是什么药材？”以及“《本草纲目》中甘草的别名”。

### 别名批处理

默认运行 `python -m ops.scripts.alias_batch` 离线演练 100 条。模拟标签不用于评价，结果存入 ops/data/cleaned/alias_batch/offline。确认可以向 DeepSeek 发送待核片段后，使用 `python -m ops.scripts.alias_batch --live --allow-pending`，每批 10 条，交互输入密钥。检查 live/report_100.json 的 controls 和逐条证据后，追加 --all 可继续剩余批次。仅在允许额外费用时加 --retry，每批至多多试一次。请求失败时用相同命令续跑，不要同时启动多个实例。

脚本只使用 deepseek-flash。预算按每百万输入 2 元、输出 8 元保守估算，忽略缓存和时段折扣，单独为本脚本的 live/progress.sqlite3 累计预留 5 元。接口无用量时保留预估值。估算不等于平台硬限额，价格变化时需更新脚本。不要删除进度库，否则去重与预算记录都会重置。输出不会自动写入正式索引。

### 独立会话

自由问答、每个药材名称、每个方剂 ID 分开保存问答和引用。打开详情会切换对象，点击“清除 ×”返回自由问答。“清空本会话”只删除当前对象的浏览器记录。选择药材后，若后端识别出新的药材，该轮问答归入新药材会话。自由问答中的药名只用于本会话追问。

记录存储在浏览器 localStorage，按站点和端口隔离，不在设备之间同步。共用电脑时请注意隐私。浏览器禁用存储或空间不足时仅在当前页面保留新记录。历史全文不会自动发送给模型。
