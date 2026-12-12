# web 前端

神农智鉴的 web 页面，**原生 HTML/CSS/JS**，无构建步骤、无 npm 依赖。

## 文件

| 文件 | 说明 |
|---|---|
| `index.html` | 页面结构（四个页签 + 详情弹层） |
| `style.css` | 淘宝风格样式（主色 `#ff5000`） |
| `app.js` | 交互逻辑（fetch + 渲染） |
| `dev_server.py` | **本地开发服务器**（零依赖，读 `app/services/kg` 的图谱） |
| `README.md` | 本文件 |

## 本地跑起来

```bash
# 在项目根目录执行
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
| POST | `/api/recognize` | 识别（当前 mock） |
| POST | `/api/qa` | 问答（基于图谱规则） |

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
| 识别是 mock | `dev_server.py` 固定返回薄荷；真模型接入后替换 `_recognize` |
| 问答是规则拼装 | 不含 LLM，接入后替换 `_qa` |
| 无鉴权 | 开发服务器不校验 token，生产需接 JWT |

## 数据规模

614 药材 / 802 方剂 / 5808 节点 / 14442 边，来源《中国药典》2020 年版·一部。
