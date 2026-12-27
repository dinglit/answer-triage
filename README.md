# AnswerTriage

**把 LLM 的不确定性分数，变成可执行的复核流程。**

AnswerTriage is an independent, local-first review workbench built on top of
[UQLM](https://github.com/cvs-health/uqlm). It turns black-box uncertainty
scores into accept / review / hold decisions, evaluates the policy on a
holdout split, and records human reviews with an audit trail.

> 这是一个小规模、可复现的**试点作品**，不是生产风控系统，也不是模型排行榜。默认数据全部虚构、合成；页面和文档中的指标来自一次真实运行，没有编造或包装。

![AnswerTriage 总览](docs/screenshots/overview.png)

## 为什么做这个项目

“模型很自信”不等于“回答正确”。即便有一个不确定性分数，团队仍需要回答三个工程问题：

1. 分数超过多少才可以直接放行？
2. 哪些回答应该进入人工复核，哪些应该暂缓发布？
3. 这样做到底减少了多少复核量，又放过了多少错误？

UQLM 已经提供了多种不确定性评分器。这个仓库**不重复实现它们**，而是在其之上补齐：

- **策略层**：只用开发集拟合“自动通过 / 人工复核 / 暂缓放行”的两个阈值；
- **评测层**：在留出集上计算风险—覆盖率、选择性风险、错误拦截率、AUROC、ECE，并与随机放行基线比较；
- **工作流**：证据优先的复核队列、参考标准答案延迟揭示、修订记录与审计日志；
- **展示层**：无前端构建依赖的中文工作台，以及可交互的“策略实验室”。

## 真实试点结果

以下结果来自本仓库当前打包的 `pilot-qwen2.5-1.5b-20261227T102628Z` 运行。
硬件为 Windows 主机 + RTX 4060 Laptop 8GB；Qwen 推理走 Ollama GPU，UQLM 的
NLI 与嵌入计算在 CPU 上完成。

| 项目 | 配置 |
|---|---|
| 生成模型 | Qwen2.5 1.5B（`qwen2.5:1.5b`，Ollama 0.40.26，temperature=1.0） |
| 不确定性评分 | UQLM 0.6.9：`semantic_negentropy`、`noncontradiction`、`cosine_sim` |
| 采样 | 每题 5 个采样回答；关闭 `use_best`，评估原始回答 |
| NLI / 嵌入模型 | `microsoft/deberta-large-mnli` / `sentence-transformers/all-MiniLM-L6-v2` |
| 数据 | 青禾学院学生事务手册 MiniQA：30 道合成题，15 开发 / 15 留出 |
| 综合置信度 | 三个 UQLM 分数的等权均值（工程聚合，非新评分算法） |
| 开发集拟合 | 自动通过目标 60%，暂缓目标 10% → 阈值 0.93125913 / 0.71877611 |

### 留出集（n=15）实际指标

| 指标 | 结果 | 解释 |
|---|---:|---|
| 模型准确率 | 66.7%（10/15） | 开发集为 86.7%（13/15） |
| 自动通过覆盖率 | 53.3%（8/15） | 开发集目标是 60%，留出集上并未恰好覆盖 60% |
| 人工复核 | 1 条（6.7%） | 位于两个阈值之间 |
| 暂缓放行 | 6 条（40.0%） | 开发集目标是 10%；小样本下分布明显偏移 |
| 未自动放行合计（复核负载） | 46.7%（7/15） | 1 条人工复核 + 6 条暂缓 |
| 自动放行错误数 | 0 / 8 | 5 个错误回答全部被拦在自动放行之外 |
| 错误放行率（选择性风险） | 0.0% | 自动放行的回答中实际错误的占比 |
| 错误拦截率 | 100%（5/5） | 所有错误回答进入复核或暂缓 |
| 排序 AUROC | 0.900 | 以综合分区分正确/错误回答的排序能力 |
| ECE（5 个等宽分箱） | 0.236 | 原始分数不是校准概率；数值偏高，仅作试点描述 |

同一自动通过覆盖率（53.3%）下，**随机放行**的期望错误放行率是 33.3%（约漏掉
2.67 条错误），而本次不确定性分流的实际错误放行率是 0.0%（0 条）。这说明了排序
信号在这组样本上的价值，但样本只有 15 道留出题、只跑了 1 次，不能外推为稳定收益。

各单个评分器在留出集上的 AUROC：语义负熵 0.920、非矛盾概率 0.900、余弦一致性 0.820；
三个分数等权平均后的综合置信度 AUROC 为 0.900。完整数字见
[`docs/pilot-summary.json`](docs/pilot-summary.json)。

**重要限制：**

- 只有 15 道留出题、5 个错误样本。0/8 的错误放行数并不能证明系统“安全”。
- 开发集目标与实际留出表现不一致：目标 60%/10%，实测自动通过 53.3%、暂缓 40%。
  分位数阈值不能保证跨分布预算，这正是需要在工作台里持续观察的原因。
- ECE 0.236 表明原始综合分**校准较差**；本项目没有声称新的校准算法，也没有把原始分
  当作可信概率。
- 只有一次采样运行，未报告置信区间或多次重复方差。

## 界面

| 复核队列：看证据、提交判断，再揭示参考答案 | 策略实验室：拖动预算，立刻看到留出代价 |
|---|---|
| ![复核队列](docs/screenshots/review-queue.png) | ![策略实验室](docs/screenshots/policy-lab.png) |

### 总览

- 展示留出集的核心指标、风险—覆盖率曲线与三种做法的对照；
- 所有百分比都来自当前激活策略；切换策略后实时重算；
- 标注试次、模型、数据来源和小样本限制。

### 复核队列

- 暂缓放行优先，其次人工复核；同层按置信度从低到高；
- 原资料、模型回答、各评分器得分与综合分同屏对照；
- 参考标准答案**只在提交复核后显示**，避免复核员被金标锚定；
- 支持正确 / 错误 / 不确定、修正答案、备注、复核人与更新记录；
- 每次创建或修改复核都会写入审计事件，可在条目中查看。

### 策略实验室

- 调整自动通过目标和暂缓目标，查看阈值如何由开发集分位数决定；
- 实时预览留出集上的覆盖率、错误放行率、错误拦截率与人工负载；
- 与“全部放行”“同覆盖率随机放行”对照；
- **模拟不会修改任何数据**；只有点击“应用这套策略”才会重新分诊工作区，已保存的复核记录不受影响。

## 快速开始

需要 Python 3.11 或更高版本（本次在 Python 3.13.5 上验证）。

**不需要模型 API、不需要 GPU、不需要先运行模型**：仓库自带一份已经评测好的
2026 年 12 月试点产物，启动时会自动载入 SQLite，生成可操作的演示数据与复核队列。

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m app.cli serve --host 127.0.0.1 --port 8000
```

### macOS / Linux

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m app.cli serve --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000>。第一次启动会从
`data/runs/pilot_uqlm_qwen25.json` 初始化 `data/answertriage.sqlite3`。

重置本地演示（清除你写下的复核记录）：

```powershell
.\.venv\Scripts\python.exe -m app.cli reset --yes
```

> 这个应用默认是**单用户、本地演示**，没有登录与权限控制。不要把带有写接口的版本直接暴露到公网。

## 重新跑真实模型评测

评测脚本调用 UQLM 的 `BlackBoxUQ`，并使用仓库自己的策略与确定性判分。需要：

1. 安装并启动 [Ollama](https://ollama.com/)；
2. 拉取模型：`ollama pull qwen2.5:1.5b`；
3. 首次运行时，Transformers 会下载 `microsoft/deberta-large-mnli` 与
   `sentence-transformers/all-MiniLM-L6-v2`。

```powershell
ollama pull qwen2.5:1.5b

.\.venv\Scripts\python.exe -m app.cli evaluate `
  --model qwen2.5:1.5b `
  --dataset data\datasets\qinghe_handbook_miniqa.jsonl `
  --output data\runs\pilot_uqlm_qwen25.json `
  --scorers semantic_negentropy,noncontradiction,cosine_sim `
  --num-responses 5 `
  --device cpu `
  --accept-budget 0.6 `
  --quarantine-budget 0.1
```

`--nli-model` 默认是 `microsoft/deberta-large-mnli`。如果你已经有一份本地模型目录
（含同一模型的 tokenizer 与 `pytorch_model.bin`），也可以传给 `--nli-model <目录>`。
本地模型目录只影响加载来源，不改变模型标签顺序。

**依赖兼容性说明（实际踩坑）：** UQLM 0.6.9 的 DeBERTa-large NLI 路径需要
`torch.jit.script` 与 `DebertaForSequenceClassification`。当前 PyTorch 2.16 已不再提供
该 JIT 入口，新版本 Transformers 的默认加载也会因此失败。因此本项目在
[`requirements.txt`](requirements.txt) 中固定了 `torch==2.7.1` 与
`transformers==4.46.3`。这属于可复现环境的一部分，而不是随意降级。

运行结束后会把每个问题的原始回答、5 个采样回答、三个 UQLM 分数、综合分、确定性
判分结果和数据集 SHA-256 写入 JSON 产物。重跑结果会因采样随机性而变化，记得同步更新
README 中的数字。

## 方法与评测口径

详细公式、判分规则、随机基线含义和失败案例分析见
[`docs/METHODOLOGY.md`](docs/METHODOLOGY.md)。核心流程如下：

```mermaid
flowchart LR
    D["合成问答集<br/>15 dev / 15 test"] --> U["UQLM BlackBoxUQ<br/>3 个评分器 × 5 次采样"]
    U --> C["综合置信度<br/>三个分数等权均值"]
    C --> P["开发集分位数<br/>拟合两个阈值"]
    P --> T["auto_accept / review / hold"]
    P --> H["留出集评测<br/>风险—覆盖率 / AUROC / ECE"]
    T --> R["人工复核<br/>判断 / 修正 / 备注"]
    R --> A["SQLite 审计事件"]
    H --> V["总览与策略实验室"]
```

阈值定义（`confidence` 为综合分）：

- `accept_threshold = Quantile(dev_confidence, 1 - accept_budget)`
- `hold_threshold = Quantile(dev_confidence, quarantine_budget)`；暂缓预算为 0 时设为 `-1`
- `confidence >= accept_threshold` → 自动通过
- `confidence < hold_threshold` → 暂缓放行
- 其余 → 人工复核

开发集只用于拟合阈值；留出集只用于报告结果。策略实验室中的模拟同样只用开发集
重算阈值，再用留出集显示代价。综合分是明确的工程聚合，不是 UQLM 的原生不确定性
算法，也不是校准概率。

### 判分器

本轮使用 `deterministic_answer_alias_v2`：

- 先去掉“答案：”“【最终答案】”等标签、标点、全半角差异；
- 规范化后等于/开头/结尾匹配预设答案或别名；
- 数字答案在句中出现时，要求该句中没有其他数字 token；常见否定说法会被保守拦截。

它不调用 LLM judge，优点是完全可审计；缺点是只能识别预先写好的别名，不能可靠处理
自由改写。本轮 30 条输出已逐条目检，并在冻结前补齐了 `qh-009` 的一个同义表达别名后重跑。
这不是通用 NLU 判分器。

## API

FastAPI 自带交互文档：<http://127.0.0.1:8000/docs>。

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/health` | 健康检查与当前试次信息 |
| GET | `/api/overview` | 当前策略、留出指标、曲线、对照与待复核摘要 |
| GET | `/api/items` | 按状态、层级、关键词筛选复核项 |
| GET | `/api/items/{id}` | 条目详情、评分、采样回答与复核历史 |
| POST | `/api/items/{id}/review` | 创建或更新复核；写入审计事件 |
| POST | `/api/policy/simulate` | 在开发集拟合、留出集预览，不修改状态 |
| POST | `/api/policy/apply` | 应用新策略并重新分诊工作区 |

提交复核前，条目详情不会返回 `gold_answer`、标准答案别名或自动判分结果；提交后才能
看到参考信息。这一约束在 API 测试中有覆盖。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

当前共 **47** 个测试，覆盖：

- 答案规范化、数字边界、否定表达与标签剥离；
- 分位数阈值拟合、边界预算、风险—覆盖率曲线、AUROC/ECE、随机基线；
- SQLite 初始化幂等、筛选、复核创建/更新/审计、策略模拟不写入、策略应用落库；
- 合成数据集的 30 题、15/15 切分与 5 类均衡；
- 打包试点产物的一致性（每条 5 个采样回答、分数范围、综合分、数据哈希、无本机路径）。

## 项目结构

```text
answer-triage/
├── app/
│   ├── cli.py            # evaluate / serve / reset
│   ├── config.py
│   ├── db.py             # SQLite schema 与示例产物导入
│   ├── grading.py        # 透明、可审计的答案匹配 v2
│   ├── main.py           # FastAPI 路由与静态页面
│   ├── metrics.py        # 选择性风险、AUROC、ECE、随机基线
│   ├── policy.py         # 阈值拟合、综合分、分诊层级
│   ├── service.py        # 复核、审计与策略模拟/应用
│   └── uqlm_runner.py    # UQLM BlackBoxUQ -> 可复现产物
├── data/
│   ├── datasets/qinghe_handbook_miniqa.jsonl
│   └── runs/pilot_uqlm_qwen25.json
├── docs/
│   ├── METHODOLOGY.md
│   ├── pilot-summary.json
│   └── screenshots/
├── static/               # 无构建依赖的 HTML / CSS / JS
├── tests/
├── requirements.txt
├── LICENSE
└── THIRD_PARTY_NOTICES.md
```

## 上游与我的改动

本项目使用 [UQLM](https://github.com/cvs-health/uqlm) 作为依赖，不内嵌或重新授权其源码。
UQLM 的评分器、采样、NLI 模型和 `semantic_negentropy` / `noncontradiction` /
`cosine_sim` 方法属于上游工作，**不是我发明的**。

本仓库独立实现的部分：

- 阈值策略、开发/留出切分与风险—覆盖率评测；
- 与随机放行、全量放行的同覆盖率对照；
- SQLite 数据模型、复核队列、反馈闭环、审计事件与策略版本切换；
- 完整前端工作台与策略实验室；
- 30 道题、5 类均衡的合成试点集、确定性判分器和可复现产物；
- 依赖兼容性修复（Pin）与 47 个自动化测试。

## 已知限制与后续方向

- 合成题只有 30 道，分布与真实业务差距很大；下一步应换成经授权的真实任务集，并扩大到
  至少数百条、多次运行后报告区间。
- 当前只使用 black-box 评分器。白盒 token 概率、LLM judge、成本/延迟统计和更强的
  分数校准（UQLM 已提供相应能力）可以继续接入。
- 判分器是别名匹配而非语义判分；可以评估更强的事实性 judge，并保留与确定性规则的对照。
- 应用无登录与多租户隔离，仅适合本地演示；上线需要身份认证、权限控制、防重放与 CSRF 防护。
- 数据库只有一个激活运行；后续可以支持多运行、多个模型与运行间比较。
- 本轮指标没有统计显著性检验；0% 错误放行率是一个小样本观察，不是安全保证。

## License

项目代码与合成数据采用 [MIT License](LICENSE)。上游依赖与模型的许可信息见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
