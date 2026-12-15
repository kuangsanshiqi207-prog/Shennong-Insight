# RAG 问答模块

## 目录分工

| 目录 | 负责内容 |
| --- | --- |
| 根目录 | 服务入口、流程编排、依赖装配、问答接口和查询数据结构 |
| `dialogue/` | 会话读写、追问、指代和候选确认 |
| `understanding/` | 实体、字段、比较、通用对话和描述识药 |
| `search/` | 任务规划、图谱与古籍检索调度、术语、覆盖检查和联网补充 |
| `evidence/` | 证据转换、筛选、分组和冲突检查 |
| `generation/` | 提示词、摘录、生成、融合和输出格式 |
| `validation/` | 输入输出安全检查、引用匹配、事实依据校验 |
| `observability/` | 单轮诊断日志和阶段耗时 |

`contracts.py` 统一定义服务契约、路由决策和查询计划。`understanding/aliases.py` 统一读取别名索引，图谱别名只合并到实体解析使用的副本。`search/retrieval.py` 负责向量与关键词召回，`generation/local.py` 处理本地证据和回答回退，`generation/fusion.py` 负责多任务合并和综合生成。

## 一次提问经过哪些文件

1. `runtime.py` 按登录身份创建服务，`service.py` 的 `ask` 进入 `pipeline.run_turn`。
2. `dialogue/state.py` 加载本轮的 `Turn` 和跨轮保留的 `SessionState`。
3. `pipeline.py` 先检查原始输入。若用户正在确认候选项，`dialogue/pending.py` 恢复查询。指代、序号和纠正由 `dialogue/resolver.py` 处理。改写后的问题再次经过安全检查。
4. `understanding/entities.py` 匹配标准名和别名。`understanding/fields.py` 识别字段并拆分问题。`dialogue/followup.py` 限定可继承的字段。`understanding/intent.py` 在规则不能确定字段时按配置调用模型。
5. `understanding/standalone.py` 处理术语、描述识药等独立问题。药材检索由 `search/planner.py` 拆分任务，结合 `search/router.py` 为每个实体和可一起查询的字段生成一份 `QueryPlan`。`search/coordinator.py` 执行本地检索，多个请求各自保存缺失书目。`search/coverage.py` 核对图谱字段覆盖情况。允许联网时，`search/web_search.py` 只对允许补充的缺失字段生成公开检索主题。
6. `evidence/pool.py` 在多任务的本地摘录生成前收集原始资料，按药材、字段和渠道分组。经验证的网页概述、性状卡片单独加入。模型只接收选中的文本和编号。若全部分组无法放入当前提示词预算，则保留分项回答。`generation/fusion.py` 验证引文、药材归属和分组覆盖。`evidence/conflicts.py` 仅检查同味药明确相反的寒热记载。
7. `Turn.finish` 统一保存已完成的问答。分支只返回结果，不自行写入会话。

## 联网补充

网页端和移动端的文字问答自动联网补充，不再显示模式选择器。接口调用需传 `web_mode="auto"` 或 `"on"`，且运行模式为 `course-llm`。关闭联网、图片问答、预览和“还有呢”连续翻阅不自动发起网页检索。联网请求使用服务端确认的药名、字段和书名，不附加原始聊天记录或图片。

- 本地资料完整时直接回答。无可用记录、检索服务超时或失败时，尝试按已确认的药名和查询字段联网补充。多本书或图谱字段部分命中时，优先保留本地引用，只查询缺少的内容。
- 只展示搜索工具标注且网址通过来源检查的概述。指定书目时还检查书名。网页标注无法证明原文内容，页面明确区分联网文献概述和本地古籍原文。
- 未确认的药名、个人诊疗与剂量、配伍安全判定和组方等不由网页补答。没有可靠结果时保留已有证据，并告知缺口。
- 单次补充最多等待 15 秒，受本轮剩余时间限制。已验证的公开主题缓存 6 小时。运行 `python -m ops.scripts.check_web_qa` 可用模拟 HTTP 响应验证路由和引用。

## 换药和改问法

`understanding/semantic.py` 复用本地 BGE 编码器，把去除药名和来源后的问题同 `understanding/intent_examples.json` 中的通用例句比较。每一类取最相似的例句。当前采用试验阈值 0.86，且前两类的余弦分数差至少为 0.025。分数不代表正确率。明确的字段和多轮继承优先。向量不可用或分数不足时，课程模式可以调用已配置的意图模型，离线模式保留原问题。模型只能返回允许的字段，不能更换药名或指定书籍。

`QueryPlan.focus` 保存本次古籍筛选目标，供检索、证据筛选和摘录共同使用。对人群禁忌、配伍关系和一般禁忌分别选择原文。关系对象使用已收录篇名核对，生僻称谓可能漏检。未发现原文不能解释为没有禁忌。

在仓库根目录运行 `python -m ops.scripts.check_intent_transfer` 可以检查跨药材提问、近义问法和指定书目继承。需要本地 BGE 和语料，不调用付费接口。

## 修改问答风格

提示词位于 `generation/prompts/`。修改后重启问答进程。保留 JSON 返回结构和逐字引文要求，否则校验可能失败。

| 文件 | 用途 |
| --- | --- |
| `answer.md` | 单药问答及融合共用的回答风格、证据约束 |
| `fusion.md` | 多药、多来源回答的额外要求 |
| `intent.md` | 复杂问题的意图识别，字段白名单由代码附加 |
| `conversation.md` | 独立通用问答及领域分流 |

### 按问题定位代码

| 需要调整的内容 | 文件 |
| --- | --- |
| 图谱字段、古籍许可过滤、配伍条文和引用元数据 | `evidence/records.py` |
| 问题、证据和回答共用的风险文本检查 | `validation/safety.py` |
| 模型可见的证据编号、优先级和单条截断长度 | `generation/messages.py` |
| 生成请求、紧凑重试和本地摘录回退 | `generation/generator.py` |
| 回答结构、篇幅限制、引用编号与原文匹配 | `validation/citation.py` |
| 断言和引文上下文检查 | `validation/grounding.py` |

重试的证据从 1 重新编号，引文只能取自本次模型可见的文本。模型返回合规的 Markdown JSON 代码块时直接校验，无须重试。

`generation/formatter.py` 控制本地模式和模型失败时的展示，修改提示词不会改变这部分输出。每条本地摘录先绑定引用，再生成正文。原文查询保留摘录。单问别名时只处理原文中能定位的名称，引用仍保留完整的对应原句。严格模式模型服务不可用或超时时返回 503 或 504，课程模式有可靠引文时可以回退到本地回答。

## 融合与回退

- 单药的本地图谱与古籍混合查询直接使用检索证据。多个子问题或需要网页补齐的图谱查询在资料齐备后进行综合生成。安全提示、资料缺失或来源有明确分歧时保留分项说明。
- 每组先分配一条资料，再补充其余候选。同一来源的排版变体只保留一条，不同书目的相近记载仍可分别引用。针对别名查询，优先截取释名所在原句。
- 模型不能指定链接或书名元数据。网页资料始终按模型概述处理。分组覆盖校验只说明引用齐全，无法证明每句话在语义上都正确。
- `ops.scripts.check_evidence_pool` 使用合成资料验证冲突和联网补齐，`ops.scripts.check_fusion` 使用本地真实图谱与古籍、模拟模型与网页，验证三来源融合与回退。

## SQLite 会话数据

| 表 | 用途 |
| --- | --- |
| rag_context | 与识别共用的会话归属、过期时间和当前单药 Scope |
| rag_history | 用户原始问题、回答、引用及恢复状态所需的内部字段 |
| rag_session_state | 每个上下文一行，保存最新语义状态及对应历史记录 ID |

`dialogue/memory.py` 定义状态。连续追问同一组药材只更新最近一组，最多保留八组。成功的药材问答更新查询字段和引用 ID。澄清保留待选项，拒答不把错误药名写进历史。文字描述识药单独保留观察特征。

`dialogue/store.py` 在读写前核验会话归属和有效期。已有快照时直接读取状态。旧会话没有快照时按顺序读取历史，在下一次成功写入时保存快照。历史记录、状态快照和已有会话的实体更新在同一事务内完成。单药古籍查询后直接追问“还有呢”时，复用上次查询的药材和书目，并排除这一轮连续追问中已经引用的古籍片段 ID。显式发起新查询时重新开始。这一机制按片段 ID 去重，无法识别不同片段里语义相近的文字。

## 排查检索和生成

默认关闭诊断。在 PowerShell 中运行以下命令可观察离线测试的调用路径。

```powershell
$env:SN_QA_TRACE = "1"
python -m ops.scripts.check_comparison
Remove-Item Env:SN_QA_TRACE
```

要检查实际问答，在同一窗口设置变量后启动服务。每轮结束时，标准错误输出一行 `qa_trace`，包含随机轮次编号和按顺序排列的阶段事件。`ms` 是从本轮开始计算的累计毫秒数。结合路由、数量和状态标记判断问题出现在哪一步。该日志不包含问题原文、回答、证据正文、会话标识或密钥。

## 本地验证

在仓库根目录，使用已安装项目依赖的 Python 运行以下离线检查。

```powershell
python -m ops.scripts.check_answering
python -m ops.scripts.check_evidence_pool
python -m ops.scripts.check_fusion
python -m ops.scripts.check_query_plan
python -m ops.scripts.check_qa_memory
python -m ops.scripts.check_comparison
python -m ops.scripts.check_qa_paths
python -m ops.scripts.check_qa_integration
python -m ops.scripts.evaluate_qa
```

依次覆盖回答格式和引文绑定、证据筛选、综合生成、检索计划与缺失字段处理、会话存储、多轮对话、网页与移动端接口、检索异常与超时及配伍引用和并发日志隔离，以及本地问答基准题。
