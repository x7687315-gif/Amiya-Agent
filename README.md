# Amiya Agent — 轻量级本地桌面 AI 伙伴

![Python](https://img.shields.io/badge/Python-3.12+-blue.svg)
![Flet](https://img.shields.io/badge/UI-Flet%200.86.5-9cf.svg)
![DeepSeek](https://img.shields.io/badge/LLM-DeepSeek%20API-orange.svg)
![SQLite](https://img.shields.io/badge/Storage-SQLite%20v8-cyan.svg)
![Tests](https://img.shields.io/badge/tests-569%20passed-success.svg)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)

> **Amiya Agent** 是一款基于 **纯 Python + Flet** 打造的本地桌面 AI 伙伴与个人工作台。项目聚焦 **轻量单栈桌面体验**、**人机共审的可控长期记忆**、**本地语音合成与全链路优雅降级** 以及 **零黑框原生启动器（`Amiya.exe`）**，在保持低资源占用的同时提供接近原生桌面软件的流畅交互体验。
>
> **本仓库说明**：本仓库为公开镜像，以通用示例人格（`config/persona/` 与 `knowledge/` 示例语料）运行，命令行启动脚本为 `start_assistant.bat`；安全披露、第三方声明与许可分别见 `SECURITY.md`、`THIRD_PARTY_NOTICES.md`、`LICENSE`。
>
> **隐私与版权声明**：本仓库仅包含开源工程源码、单元测试与配置模板，**不包含任何个人隐私数据、API 密钥、本地数据库、第三方版权图片/壁纸或角色音频素材**。文中所有路径与配置均为脱敏示例，使用者需自行准备合规的接口密钥与本地外观/音频资源。

---

## 目录

- [核心设计理念](#核心设计理念)
- [系统整体架构](#系统整体架构)
- [核心功能与交互机制](#核心功能与交互机制)
  - [1. v3 液态磨砂玻璃桌面 UI](#1-v3-液态磨砂玻璃桌面-ui)
  - [2. 人机共审的长期记忆系统](#2-人机共审的长期记忆系统)
  - [3. Agent 运行时、任务账本与敏感操作审批](#3-agent-运行时任务账本与敏感操作审批)
  - [4. 本地语音接入与全链路优雅降级](#4-本地语音接入与全链路优雅降级)
  - [5. 零黑框原生启动器（Win32 + Pillow）](#5-零黑框原生启动器win32--pillow)
  - [6. 知识 RAG、研究会话与上下文组装（后端机制）](#6-知识-rag研究会话与上下文组装后端机制)
- [数据与迁移（schema v8）](#数据与迁移schema-v8)
- [项目目录结构](#项目目录结构)
- [技术栈与关键模块](#技术栈与关键模块)
- [快速开始](#快速开始)
- [配置项一览（.env）](#配置项一览env)
- [测试与质量保障](#测试与质量保障)
- [日志体系与故障排查](#日志体系与故障排查)
- [能力矩阵、技术债与路线图](#能力矩阵技术债与路线图)
- [安全、隐私与合规保障](#安全隐私与合规保障)
- [许可](#许可)

---

## 核心设计理念

传统桌面 AI 助手常面临三类痛点：基于 Electron 的重型壳体占用内存高、纯脚本启动会弹出多个黑框命令行窗口、记忆系统黑盒写入难以纠偏，以及外部语音模块故障容易连带拖垮主程序。Amiya Agent 围绕以下四项工程原则构建：

| 设计维度 | 工程原则 | 具体落地方式 |
| --- | --- | --- |
| **轻量单栈** | 纯 Python 桌面化，无 Node.js / Electron 负担 | 采用 Flet 构建跨组件桌面 UI，启动器基于原生 Win32 API + Pillow，零 `tkinter` 依赖 |
| **可控记忆** | 记忆透明可审，拒绝黑盒污染 | 候选记忆与行为提案需经用户在工作台「确认 / 修改 / 拒绝」后才正式写入五分类库 |
| **优雅降级** | 单点故障绝不阻塞核心对话 | 语音服务未部署、端口超时或进程早退时自动退回纯文字模式；已在线端口秒速复用 |
| **本地优先** | 数据主权归属用户本机 | 长期记忆、任务账本、运行轨迹与日志均存储在本地 SQLite 与本地目录，敏感配置严格隔离 |

在桌面体验之外，项目还坚持四条来自工程复盘的硬约束：

1. **人格 / 知识 / 记忆三柱物理隔离**：三者各有独立存储、检索与生命周期，**绝不混表、绝不互相写入**——模型不会把"设定"当成"事实"，也不会把"记忆"说成"知识"。
2. **编排与执行分离**：模型只负责生成与决策；校验、权限、执行与状态都在本地代码里。"模型自称调用成功"不算成功，必须有真实的工具 Observation。
3. **安静降级是最危险的失败**：`没检索到` 与 `检索坏了` 必须可区分；凡是降级路径，都要有可见信号（状态、日志、UI 标注）。
4. **默认关闭、可回滚，用数据裁决**：新能力都有独立开关，默认不改变既有行为；阈值、混合检索、reranker 是否启用都先出评测对照，再决定是否打开。

### 它不是什么

- **不是"接个大模型就能聊天"的壳**：状态、权限、执行与记忆全在本地代码里，模型只负责生成与决策。
- **不是向量数据库 demo**：检索有评测集、有阈值校准、有四态状态与 Trace，评测数据见 `docs/2x/EVAL_HOLD_OUT_BASELINE.md` 与 `docs/2x/STAGE_D_REPORT_2026-12-19.md`。
- **不是全自动 Agent**：任务要审批、外部内容不自动入长期记忆、人格核心不可被模型改写。

---

## 系统整体架构

```mermaid
flowchart TB
    subgraph Entry["启动与编排层"]
        EXE["Amiya.exe 启动器 (launcher.py)"]
        SPLASH["Win32 分层窗口 + Pillow 60fps 动画"]
        PROBE["轻量 HTTP 探活 (127.0.0.1:9880)"]
        EXE --> SPLASH
        EXE --> PROBE
    end

    subgraph DesktopUI["桌面表现层 (Flet v3 Liquid Glass)"]
        HEADER["顶栏 Header (状态 / 面板切换 / 静音 / 主题)"]
        LEFT["左侧角色状态栏 (实时活态 / 心境 / 外观切换)"]
        CHAT["流式对话区 (ChatArea / ThinkingOverlay / RunCard)"]
        RIGHT["右侧三态滑动工作台 (记忆 / 任务 / 状态)"]
        DIALOG["敏感工具审批弹窗 (Approval Dialog)"]
    end

    subgraph Core["核心智能体层 (core/)"]
        AGENT["对话与检索编排"]
        RUNTIME["Agent Runtime (事件流与步骤追踪)"]
        TOOLS["工具注册与权限门控 (core/tools/)"]
        MEMORY["五分类长期记忆与候选审核 (core/memory/)"]
        TASKS["本地任务账本仓库 (core/tasks/)"]
    end

    subgraph Infra["本地服务与持久化层"]
        LLM["外部大模型 API (用户自配 Key)"]
        TTS["本地 TTS 语音服务 (可选 / 优雅降级)"]
        SQLITE["本地 SQLite 数据库 (data/)"]
        LOGS["本地诊断日志 (logs/)"]
    end

    EXE -- "静默拉起 (CREATE_NO_WINDOW)" --> DesktopUI
    PROBE -. "按需唤醒或复用" .-> TTS
    DesktopUI <--> AGENT
    DesktopUI <--> RUNTIME
    AGENT <--> LLM
    AGENT <--> MEMORY
    RUNTIME <--> TOOLS
    TOOLS -- "高风险操作" --> DIALOG
    TOOLS <--> TASKS
    AGENT -. "可选语音合成" .-> TTS
    MEMORY <--> SQLITE
    TASKS <--> SQLITE
    RUNTIME <--> SQLITE
    EXE --> LOGS
    DesktopUI --> LOGS
```

**依赖方向是单向的**：`ui → application → agent/runtime → tools → storage`。反向依赖一律不允许（`core/tools` 不知道 UI 存在，`runtime` 不 import `ui`）。

### 两条刻意分开的路径

| | 快路径（聊天） | 任务路径（行动） |
|---|---|---|
| 入口 | 直接输入 | ⚡ 任务模式（需 `RUNTIME_ENABLED=1`） |
| 调用 | 流式 `stream_chat` / 带工具 `chat_with_tools` | Runtime 状态机 |
| 工具 | 只读工具（时间/计算/记忆查询） | 读写工具（建任务、提醒），需审批 |
| 状态 | 无持久 Run | `agent_run` + `agent_run_step` |
| 失败 | 降级为纯文本回答 | 状态机进入 failed，事件可追溯 |

分开的原因：陪聊要低延迟、不能因为"审批弹窗"卡住；行动要可审计、可取消、可回滚。把两者混成一条链，最后一定会在某个地方互相拖累。

---

## 核心功能与交互机制

### 1. v3 液态磨砂玻璃桌面 UI

界面采用半透明磨砂层级（Liquid Glass）与统一字体体系（`Microsoft YaHei UI`），兼顾沉浸式陪伴与清晰的信息可读性：

- **四套外观模式**：支持日间暖白磨砂、夜间暗金烟熏、暖白极简纯色、深炭极简纯色一键切换；用户可按需挂载本地自定义壁纸，无壁纸时自动呈现柔和纯色主题。
- **丝滑动效体系**：左侧角色面板与右侧工作台均支持平滑滑入与滑出过渡；工作台顶部「记忆 / 任务 / 状态」导航采用胶囊指示条滑动切换。
- **三 Tab 右工作台**：
  - **记忆**：搜索、手动新增、整理候选；待审区聚合「记忆候选（待确认 / 修改 / 拒绝）」与 Tier 2 行为提案；已确认记忆按五分类落入独立玻璃卡片。
  - **任务**：快捷新增、勾选完成、取消/删除（对接真实 `TaskRepository`，`RUNTIME_ENABLED=0` 时给出明确提示而非假数据）。
  - **状态**：真实检索健康度（正常 / 降级 / 失败）与 `MonotonicSessionGuard` 不可逆单调收紧记录，零假数据占位。
- **活态状态投影**：系统内部阶段实时映射至顶栏与左侧状态条，拒绝静态假数据占位：

| 内部运行阶段 | UI 状态级别 | 界面实时反馈 |
| --- | --- | --- |
| 检索记忆与知识 | `active` | 状态点切换思考色，显示检索进度与命中追踪 |
| 推理与流式生成 | `active` | `ThinkingOverlay` 逐项勾选阶段进度，支持随时中断 |
| 工具调用执行 | `active` | 实时展示当前工具名称与 `RunCard` 执行卡片 |
| 检索降级 / 待审批 | `degraded` | 高亮提示降级原因或弹出审批确认窗口 |
| 模块异常 / 失败 | `error` | 清晰标注异常来源与日志入口，不中断主界面 |
| 等待输入 | `idle` | 恢复平静待命态（「在线待命」） |

待输入态下，顶栏与角色状态栏会同步显示「在线待命」；顶栏同时承载静音开关（会话级，区别于 `.env` 的 `TTS_ENABLED` 持久开关）、外观主题切换与待审角标。

---

### 2. 人机共审的长期记忆系统

为避免 AI 擅自记录错误信息或隐私碎片，项目将长期记忆拆分为 **候选区（Candidate）** 与 **已确认记忆库（Confirmed Memory）**，并按「事实 / 偏好 / 目标 / 经历 / 关系」五分类组织：

```mermaid
sequenceDiagram
    actor User as 用户
    participant UI as 桌面端与工作台
    participant Mem as MemoryManager (core/memory)
    participant DB as 本地 SQLite

    User->>UI: 日常对话交流
    UI->>Mem: 提取潜在记忆线索
    Mem->>DB: 写入 memory_candidate (待审阅)
    UI-->>User: 右侧工作台展示候选角标

    User->>UI: 打开「记忆」页审阅候选
    alt 点击「确认」或「修改后确认」
        UI->>Mem: 提交审核通过
        Mem->>DB: 写入五分类 memory 表
    else 点击「拒绝」
        UI->>Mem: 丢弃该候选
        Mem->>DB: 标记/移除候选记录
    end

    User->>UI: 后续发起新对话
    UI->>Mem: 检索已确认记忆
    Mem->>DB: 参数化查询并更新命中计数
    Mem-->>UI: 注入上下文并展示引用痕迹
```

**写入闸门**：自动抽取默认关闭（`EXTRACT_AUTO=0`），"手动整理记忆"优先；任何抽取结果只经 `propose` 进入 `memory_candidate`，**绝不直写正表**（有源码守卫测试）。候选转正前经过类型判定、去重（同类型 + 相似内容合并并提升 confidence）、黑名单过滤与重要性阈值。

**检索打分（五通道）**：

```
score = 0.40·vector + 0.20·keyword + 0.15·recency + 0.15·importance + 0.10·confidence
```

| 通道 | 解决什么 |
|---|---|
| vector | 语义相近（"准备考试" ↔ "复习"） |
| keyword | 专名、项目名（小模型最容易糊掉的部分） |
| recency | 最近发生的事自然浮上来 |
| importance | 重要事实优先被想起 |
| confidence | 用户确认过的更可信 |

**相关性闸门（关键修复）**：`recency / importance / confidence` 是"记忆自身属性"而非"与问题的相关性"，曾给每条记忆垫底分导致 `top_k` 永远被填满。校准后采用证据闸门——**`vector ≥ 0.50` 或 `keyword ≥ 0.20` 才进入候选**，先验通道只做排序微调。效果：命中数 184 → 63，无关查询 0 条，相关查询仍 4–5 条。

**防注入**：记忆块注入提示词时只给正文与出处，**不给分数**。

---

### 3. Agent 运行时、任务账本与敏感操作审批

项目将普通流式聊天与工具任务执行解耦，确保复杂任务可追踪、可中断、可安全审批：

```mermaid
flowchart LR
    REQ["用户输入指令"] --> ROUTE{"任务路由"}
    ROUTE -- "纯对话" --> STREAM["流式生成 (支持随时中断)"]
    ROUTE -- "工具/任务" --> RUN["Agent Runtime 创建 Run"]
    RUN --> STEP["执行步骤并推送 AgentEvent"]
    STEP --> PERM{"权限分级检查"}
    PERM -- "只读 / 低风险" --> EXEC["工具执行器运行"]
    PERM -- "变更 / 删除类" --> APPR["弹出审批窗口 (确认/拒绝)"]
    APPR -- "批准" --> EXEC
    APPR -- "拒绝 / 关闭弹窗" --> REJ["立即返回 REJECTED 并清理遮罩"]
    EXEC --> STORE["更新任务账本与 RunCard"]
    STORE --> DONE["推送 RUN_COMPLETED 并回到空闲态"]
```

**工具协议**：工具声明为 `ToolSpec(name, description, parameters, permission, handler)`；调用经过四道关——**Schema 校验 → 参数校验 → 权限判定 → 执行**。任何一道失败都返回结构化错误，不抛异常给模型（模型需要看到"为什么失败"才能改正）。

**权限分级（fail-closed）**：

| 级别 | 含义 | 行为 |
|---|---|---|
| L0 | 纯读、无副作用（时间、计算） | 直接放行 |
| L1 | 白名单内的低风险写 | 注册即授权 |
| L2 | 有副作用（建任务、改提醒） | **必须审批**，没有审批器时默认拒绝 |
| L3 | 高危（删除、外部写） | 首版一律拒绝 |

**任务账本与预算**：

- `assistant_task`：标题、描述、到期时间、优先级、状态、`notified_at`；取消是状态变更而非物理删除（审计需要）。
- 到期提醒用 `notified_at` 实现**至多一次**投递：领到即写库，重启不会重复打扰。
- Runtime 硬预算：`AGENT_MAX_STEPS=8`（模型请求轮数）、`AGENT_MAX_TIMEOUT_SECONDS=120`（墙钟时间）、`AGENT_MAX_TOTAL_TOKENS=60000`（累计 token，0=不限）；任一触顶即熔断，`agent_run_step.stop_reason` 记 `budget_steps / budget_tokens / budget_timeout`。
- 每一步都写 `agent_run_step`——**"模型可见 ⟺ 已记录"**，事后可完整复盘模型看到了什么、做了什么、拿到了什么。

**优雅关停回收**：关闭应用时 `shutdown()` 按序安全关闭审批桥（`approval_bridge`）、工具执行器（`executor`）与后台调度器（`scheduler`），防止僵尸线程残留。

---

### 4. 本地语音接入与全链路优雅降级

本地语音模块（默认对接 GPT-SoVITS HTTP API `127.0.0.1:9880`）作为可插拔增强能力运行，启动器与主程序均贯彻 **「语音可增强、绝不阻塞主流程」** 的容错策略：

```mermaid
flowchart TD
    START["双击 Amiya.exe"] --> ENV{"检查 .venv 与 main.py"}
    ENV -- "缺失" --> ERR_UI["启动页显示错误 + 查看启动日志"]
    ENV -- "正常" --> PROBE{"探活 127.0.0.1:9880"}

    PROBE -- "已在线" --> FAST["路径 A：秒速复用现有语音端口"]
    PROBE -- "未在线" --> HAS_TTS{"本地语音引擎目录是否完整"}

    HAS_TTS -- "未部署 / 缺失" --> DEG["路径 C：优雅降级为纯文字模式"]
    HAS_TTS -- "存在" --> SPAWN["静默拉起语音服务 (CREATE_NO_WINDOW)"]
    SPAWN --> WAIT{"轮询探活 (默认 60s 内)"}

    WAIT -- "端口就绪" --> READY_TTS["路径 B：语音就绪"]
    WAIT -- "用户点击跳过语音" --> SKIP["立即进入主界面 (语音后台继续预热)"]
    WAIT -- "超时或进程早退" --> DEG

    FAST --> LAUNCH_APP["静默拉起 .venv pythonw.exe main.py"]
    READY_TTS --> LAUNCH_APP
    SKIP --> LAUNCH_APP
    DEG --> LAUNCH_APP

    LAUNCH_APP --> DETECT{"检测主窗口可见 / 进程存活"}
    DETECT -- "异常退出" --> ERR_UI
    DETECT -- "主窗口就绪" --> FADE["启动动画平滑淡出并无缝交接"]
```

- 语音档案位于 `core/tts/voice_profiles/<name>.yaml`（声音、语速、`api.host/port` 均在档案中，换声音不改代码）；`TTS_ENABLED=0` 为持久总开关，顶栏 🔊/🔇 为会话级静音。
- 语音不可用时，聊天、记忆、任务、联网等全部文字功能照常工作，界面只给出明确的状态提示，不会静默失败。

---

### 5. 零黑框原生启动器（Win32 + Pillow）

为了在 Windows 上获得与原生软件一致的启动观感，同时兼容不含 `tkinter` 的精简 Python 环境，项目专门设计了 `launcher.py` 并通过 `tools/build_launcher.py` 打包为轻量单文件 `Amiya.exe`：

| 对比维度 | 传统 `.bat` 批处理 | `tkinter` 启动窗 | **本方案（Win32 `UpdateLayeredWindow` + Pillow）** |
| --- | --- | --- | --- |
| 命令行黑框 | 弹出 2–3 个黑框窗口 | 0 黑框 | **0 黑框**（`--noconsole` + `CREATE_NO_WINDOW`） |
| 精简 Python 兼容性 | 高 | 依赖 Tcl/Tk（部分精简环境缺失报错） | **零 `tkinter` 依赖**，仅依赖标准库 `ctypes` + `Pillow` |
| 圆角与阴影观感 | 无启动界面 | `transparentcolor` 易出现锯齿边缘 | **真 32 位预乘 Alpha（`RGBa -> BGRa`）**，2× 超采样抗锯齿 + 高斯投影 |
| 动画性能 | 无 | 受单线程重绘影响 | 静态底图预渲染缓存，**60fps 轻量帧更新**（`SetTimer` 16ms；双层呼吸光环 + 轨道弧 + 流光进度条） |
| 打包体积与速度 | 无需打包 | 需打入 Tcl/Tk 运行库 | 显式排除 `torch`/`flet`/`numpy` 等重型库，启动器轻巧且秒级打包 |

启动器同时提供 `--preview --day` / `--preview --night` 供离线预览动画，所有配置解析、探活、子进程 PID 与异常栈都会写入 `logs/launcher.log`。

---

### 6. 知识 RAG、研究会话与上下文组装（后端机制）

#### 6.1 上下文组装（九段提示词）

`ContextAssembler` 是认知系统的**唯一出口**，只做组装：不调工具、不请求模型、不碰 UI。九段顺序由测试锁死（`test_system_prompt_byte_equivalent`）：

```
① 身份      ② 关系      ③ 行为准则
④ 情绪      ⑤ 记忆块    ⑥ 知识块
⑦ 技能目录  ⑧ 当前时间  ⑨ 输出约束
```

- **Persona 固定注入，不参与检索排序**——人格不能被"相关性"决定。
- 记忆与知识分别成块、互不混入（`【相关用户记忆】` / `【角色知识】`）。
- 块内只给正文与出处，**不给分数**，防注入也防模型"照着分数编"。
- 静态前缀冻结（`PROMPT_PREFIX_FREEZE=1`，默认开）：system 逐字节稳定，动态内容进 user 前缀，为前缀缓存命中提供前提。

#### 6.2 知识 RAG 与评测结论

- **语料**：`knowledge/*.md`（角色设定与世界观）＋可选 `KNOWLEDGE_EXTRA_DIRS`（如 `docs/2x`，不复制文件、直接读原目录），并自动纳入根目录 `README.md` / `ROADMAP.md`。
- **切块**：按 Markdown 标题边界，一块 = 一个标题到下一个标题；chunk id 稳定（`文件::序号`），出处随块走。
- **检索**：默认向量余弦 + 朴素关键词加权；`KNOWLEDGE_HYBRID=1` 时可切换为向量 + BM25 经 RRF 融合。
- **混合检索评测结论是"暂不启用"**（诚实记录）：在 24 条查询 / 152 块语料上，hybrid 的 R@10 +4.2pp 但 MRR/ndcg 略降，属噪声范围；本机缺少 jieba 时退化为字符二元组。代码保留，装上 jieba 即可生效。
- **知识侧没有证据闸门**：同法校准发现正负例不可分（正例 top-1 最低 0.363，负例最高 0.590，间隔 −0.227）；提升精度要靠 cross-encoder（reranker），而 reranker 在 dev 上的对照实验为负结果（误召回 1.0→0.2，但 Recall 0.9→0.7），因此代码在库、未接线。
- **评测口径**（详见 `docs/2x/EVAL_HOLD_OUT_BASELINE.md`、`docs/2x/STAGE_D_REPORT_2026-12-19.md`）：

| 指标 | 数值 | 说明 |
|---|---|---|
| Holdout 知识 R@5 | 0.615 → **0.923** | 修复根文档未入索引的语料缺口（块数 24 → 768），**属语料修复而非算法提升** |
| Dev 知识 R@5 | 0.900 → 0.933 | 35 条查询 |
| 无答案拒答 | 7 / 7 | 非法引用 0 |
| Holdout 配对任务（无偏口径） | accuracy **0.600** | 旧口径 0.933 因把"可行任务被拒答"也判对而虚高 +33.3pp；真实虚假完成 0/6，`pass^3=0.533` |

评测运行器 `docs/2x/lab/eval_runner.py` 支持 dev / holdout 两套题目，全部可复跑。

#### 6.3 研究会话（schema v6）与服务端工具硬约束

实测（不是文档推测）服务端工具的两条硬约束：

| 约束 | 证据 |
|---|---|
| 带服务端工具的请求，**首条非 system 消息必须是 user** | 同样序列：普通请求 200，带工具 400 |
| 页面正文不在 `data` 里，加密在 `signature` 中 | `data` 恒为空串；不回传则页面内容丢失 |

第一条由 `Agent._window()` 归一化 + `core/protocol_guard.py` 兜底；第二条由**研究会话**解决：

```mermaid
stateDiagram-v2
    [*] --> continued: 有会话且完整性检查通过
    [*] --> restarted: 有会话但不可用
    [*] --> blocked: 不可用且关闭自动重启
    continued --> [*]
    restarted --> [*]
    blocked --> [*]
```

- `continued`：消息序列 = `[user(上轮), assistant(含 server_tool_calls), user(本轮)]`。
- `restarted`：不塞无协议历史，重新检索，卡片标注"已重新检索"。
- `blocked`：不发起请求，提示用户重新提问（仅 `RESEARCH_SESSION_AUTO_RESTART=0`）。
- 为什么值得一张状态机：丢 `signature` 不会让答案变错，而是让模型**静默重搜**——成本翻倍、来源可能漂移，用户完全看不出来，这比报错更危险。

#### 6.4 检索状态（四态 + 低置信）、Trace 与启动探针

历史教训：`sentence-transformers` 因依赖漂移无法导入，`_embed_all()` 捕获异常返回 `[]` → 知识检索恒为空，界面只显示"没有参考"，潜伏数天。现在有两层防线：

1. **启动探针**：`embedder.probe()` 真实跑一次 `encode`（不是"包能不能 import"），失败时在界面明确提示"检索不可用"；健康时静默，只提示一次。
2. **检索状态机 + Trace**：基础四态为 `SUCCESS / NO_RELEVANT_RESULTS / DEGRADED / FAILED`，重排负结果阶段新增 `LOW_CONFIDENCE`（有候选但 Top-1 低于阈值），枚举值共 5 个：

| 状态 | 含义 |
|---|---|
| `SUCCESS` | 正常且有命中 |
| `NO_RELEVANT_RESULTS` | 链路正常，但没内容过门槛（**正常结果**） |
| `LOW_CONFIDENCE` | 有候选但置信不足（Top-1 低于阈值） |
| `DEGRADED` | 部分可用（如嵌入挂了，只剩关键词路；仍可携带 hits） |
| `FAILED` | 检索本身出错，拿不到结果 |

`RetrievalTrace` 只记 `status / hits / candidates / top_score / duration_ms`，**不记 query 原文、不记正文、不落盘**；`degraded_ratio()` 可直接回答"最近是不是经常降级"。状态同时投影到右侧工作台「状态」页。

#### 6.5 观测与评测工具

- OTel GenAI 风格 span 追加写入 `logs/otel_genai.jsonl`（`agent_span` / `tool_span` / `llm_usage`，只含长度与哈希，不含原文）。
- 评测、校准、协议冒烟脚本位于 `docs/2x/lab/`，与主程序解耦。
- 真实 API 测试不进 CI：它花钱、受外部波动影响；放在 `docs/2x/lab/protocol/live_smoke.py` 手动执行。

---

## 数据与迁移（schema v8）

单文件 SQLite（WAL），schema 当前 **v8**：

| 版本 | 内容 |
|---|---|
| v1 | conversation / memory / user_profile / persona_state / blacklist |
| v2 | memory_candidate（候选记忆） |
| v3 | 记忆条目扩展字段 |
| v4 | agent_run / agent_run_step / assistant_task |
| v5 | `assistant_task.notified_at`（提醒至多一次） |
| v6 | research_session（研究会话协议状态） |
| v7 | LLM 调用可观测字段（tokens / cache_hit / latency / stop_reason） |
| v8 | evolution_proposals（跨会话演化候选，Tier 2 提案） |

迁移策略：

- **逐版本推进**，每步单独提交并写 `user_version`——中途失败不会停在"表建了一半但版本已最新"。
- **升级前备份**（仅当库里已有表；空库不产生垃圾备份——这是测试发现的）。
- `tests/test_migration_chain.py` 用**真实 v1 库**验证 v1 → v8：数据行数、关键字段、每一版新增的表与列都检查。

---

## 项目目录结构

```text
amiya-agent/
├── main.py                      # 桌面应用主入口（ft.run(main)）
├── launcher.py                  # Amiya.exe 无边框启动器源码（Win32 + Pillow）
├── build_exe.bat                # 一键安装 PyInstaller（多镜像回退）并打包 Amiya.exe
├── start_assistant.bat          # 命令行启动脚本（保留用于前台排查调试）
├── config.py                    # 全局配置读取与默认值管理
├── .env.example                 # 脱敏环境变量模板
├── requirements.txt             # Python 依赖清单
├── pytest.ini                   # 测试框架配置
├── LICENSE / SECURITY.md / THIRD_PARTY_NOTICES.md  # 许可、安全披露与第三方声明
├── examples/                    # 配置示例（config / memory / persona）
├── scripts/                     # 公开镜像脱敏同步工具（sanitize_public.py）
├── config/persona/              # 静态人格层（identity.yaml 等，人工维护）
├── knowledge/                   # 角色知识语料（*.md，Knowledge RAG）
├── core/                        # 核心业务逻辑层
│   ├── agent.py / context.py / prompt_builder.py   # 编排与九段上下文组装
│   ├── memory/                  # SQLite 五分类长期记忆存储与候选审核
│   ├── knowledge/               # 语料加载/切块/检索/BM25/rerank（可选）
│   ├── tasks/                   # 本地任务账本仓库
│   ├── runtime/                 # Agent 运行时、事件流（AgentEvent）与步骤持久化
│   ├── tools/                   # 工具注册表、校验、权限模型与执行器
│   ├── application/             # Facade / Router / Runner / 审批桥
│   ├── persona/                 # 人格、关系、情绪与行为规则
│   ├── tts/                     # 本地语音 HTTP 客户端、健康检查与声音档案
│   └── ...                      # retrieval_status / retrieval_trace / protocol_guard / research_session 等
├── ui/                          # Flet 桌面表现层
│   ├── app.py                   # 主窗口编排、事件绑定与优雅关停
│   ├── theme.py                 # v3 液态磨砂玻璃配色、圆角与字体 Token
│   ├── design/                  # 头像提供器与皮肤管理器
│   └── components/              # 顶栏、聊天区、气泡、输入框、工作台、角色栏、审批与状态组件
├── tools/                       # 开发与构建辅助脚本
│   ├── build_launcher.py        # 圆形图标生成与 PyInstaller 轻量打包脚本
│   ├── tts_health.py            # 独立语音端口健康探测工具
│   ├── diagnose_voice.py        # 语音链路诊断辅助脚本
│   └── memory_inspector.py      # 本地记忆库巡检工具
├── resources/                   # 静态资源目录（默认头像、示例皮肤）
├── docs/2x/                     # 阶段报告、设计文档、评测数据与交接文档
└── tests/                       # 离线单元测试套件（72 个测试文件）
    ├── test_ui_components.py    # UI 组件构造、审批弹窗、状态投影、关停回收测试
    ├── test_ui_redesign_1.py    # v3 磨砂玻璃 UI 回归测试
    ├── test_launcher.py         # 启动器路径解析、TTS 探活与优雅降级测试
    └── ...                      # 记忆/检索/协议/迁移/运行时/治理等测试
```

---

## 技术栈与关键模块

| 层级 | 技术选型 | 核心职责 |
| --- | --- | --- |
| **桌面框架** | Python 3.12+（本机 3.13）+ Flet 0.86.5 | 单栈构建现代化桌面端，承载流式对话、抽屉动效与三态工作台 |
| **原生启动器** | `ctypes` (Win32 API) + Pillow + PyInstaller | 无边框抗锯齿圆角启动窗、60fps 动画、子进程静默编排 |
| **大模型接入** | DeepSeek OpenAI 兼容 API（Chat / Agent / Research 三 Profile，默认 `deepseek-flash`） | 对话生成、工具调用决策、联网研究；选型依据见 `docs/2x/MODEL_SELECTION.md` |
| **本地嵌入** | `sentence-transformers`（`BAAI/bge-small-zh-v1.5`，CPU）＋纯 stdlib 哈希回退 | 记忆/知识向量检索，不占显存；模型缺失自动降级且可探测 |
| **持久化存储** | SQLite3（全参数化查询，WAL，schema v8） | 本地存储长期记忆、候选队列、任务账本、Agent 运行步骤与研究会话 |
| **语音增强（可选）** | 本地 HTTP 语音接口（如 GPT-SoVITS） | 本地低延迟语音合成，支持端口复用与失败降级 |
| **自动化测试** | Pytest（离线单测 + 评测脚本） | 覆盖 UI 组件、记忆工作流、审批机制、迁移链、协议守卫与启动器容错 |

---

## 快速开始

### 1. 环境要求

- **操作系统**：Windows 10 / 11（64 位；启动器为 Windows 原生方案）
- **Python 版本**：Python 3.12+（推荐 3.13，使用独立虚拟环境 `.venv`）

### 2. 安装依赖

在项目根目录打开终端：

```bat
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt
```

### 3. 配置环境变量

复制 `.env.example` 为 `.env`，按需填入你的配置（切勿将 `.env` 提交至代码仓库）：

| 配置项 | 是否必填 | 默认值 / 示例 | 说明 |
| --- | --- | --- | --- |
| 模型 API Key（`DEEPSEEK_API_KEY`） | 必填 | `sk-...` | 对话大模型访问凭证（缺失时启动显式报错，不伪装故障） |
| 模型名（`DEEPSEEK_MODEL` / `*_MODEL`） | 可选 | `deepseek-flash` | 默认 Flash；`CHAT_/AGENT_/RESEARCH_MODEL` 可分别覆盖三 Profile |
| `GPT_SOVITS_DIR` | 可选 | `<path-to-GPT-SoVITS>` | 本地语音引擎根目录；未配置或目录不存在时自动降级为纯文字模式 |
| `TTS_HOST` | 可选 | `127.0.0.1` | 本地语音服务监听地址（仅限本机回环） |
| `TTS_PORT` | 可选 | `9880` | 本地语音服务端口（需与声音档案 yaml 一致） |
| `AMIYA_TTS_WAIT_SEC` | 可选 | `60` | 启动器等待语音冷启动的最长秒数（期间随时可手动跳过） |
| `AMIYA_AGENT_DIR` | 可选 | 自动识别 | 手动指定项目根目录（默认自动定位） |

> 上述启动器 5 个变量已在 `.env.example` 中以**注释模板**给出（默认不启用）；取消注释写入 `.env`，或直接设为系统环境变量（环境变量优先）即可生效。

### 4. 一键打包并启动 `Amiya.exe`（推荐）

1. 在项目根目录双击运行 **`build_exe.bat`**，脚本会自动检测并安装 PyInstaller（内置多镜像源自动回退），生成应用图标并产出 **`Amiya.exe`**。
2. 右键 **`Amiya.exe`** → **发送到 → 桌面快捷方式**，之后双击即可体验无黑框启动动画与桌面端无缝衔接。

### 5. 开发调试与动画预览

```bat
REM 直接启动桌面端（纯文字模式，或自动复用已在线的本地语音端口）
.venv\Scripts\python.exe main.py

REM 仅预览启动动画（不拉起真实语音与主窗口，支持 --day / --night 强制配色）
.venv\Scripts\python.exe launcher.py --preview --day
.venv\Scripts\python.exe launcher.py --preview --night
```

首次启动会在 `data/assistant.db` 建库并自动迁移到 schema v8；`knowledge/` 放你的知识库 Markdown，`config/persona/` 放静态人格配置。

---

## 配置项一览（.env）

```env
# 模型（默认 deepseek-flash；旧名 deepseek-chat 已退役但仍被接受）
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_MODEL=deepseek-flash
CHAT_MODEL=deepseek-flash
CHAT_THINKING=disabled            # 必须 disabled，否则 temperature 静默失效
AGENT_MODEL=deepseek-flash
AGENT_THINKING=enabled
RESEARCH_MODEL=deepseek-flash
RESEARCH_THINKING=enabled

# 能力开关（默认保守；按需打开）
RUNTIME_ENABLED=0                 # ⚡ 任务模式 / Agent Runtime
WEB_TOOLS_ENABLED=0               # 🌐 联网（服务端工具，与本地工具互斥）
SCHEDULER_ENABLED=0               # ⏰ 到期提醒
SKILLS_ENABLED=0                  # 技能目录
ENABLE_STRICT_TRUTHFULNESS_GUARD=0  # 真实性护栏（预检 / 熔断 / 终态）
ENABLE_CRAG_REQUERY=0             # 受控单次重查
ENABLE_HYDE_REQUERY=0             # HyDE 假设答案重查（负结果，默认关）
ENABLE_OUTPUT_GUARD=0             # Tier0 输出护栏
ENABLE_MONOTONIC_GUARD=0          # Tier1 会话单调收紧
ENABLE_EVOLUTION_PROPOSALS=0      # Tier2 长期规则提案（schema v8）
PROMPT_PREFIX_FREEZE=1            # 静态前缀冻结（默认开）
OTEL_ENABLED=1                    # OTel GenAI JSONL 轨迹

# Runtime 预算
AGENT_MAX_STEPS=8
AGENT_MAX_TIMEOUT_SECONDS=120
AGENT_MAX_TOTAL_TOKENS=60000

# 记忆
MEMORY_ENABLED=1
MEMORY_TOP_K=5
MEMORY_MIN_VECTOR=0.50            # 相关性闸门（向量）
MEMORY_MIN_KEYWORD=0.20           # 相关性闸门（关键词）
EXTRACT_AUTO=0                    # 自动抽取默认关，手动整理优先

# 知识
KNOWLEDGE_DIR=knowledge
KNOWLEDGE_TOP_K=4
KNOWLEDGE_HYBRID=0                # 混合检索（评测无净收益，默认关）
KNOWLEDGE_EXTRA_DIRS=             # 例：docs/2x

# 研究会话
RESEARCH_SESSION_ENABLED=1
RESEARCH_SESSION_TTL_HOURS=24
RESEARCH_SESSION_AUTO_RESTART=1

# 语音 / UI
TTS_ENABLED=1
TTS_VOICE=assistant               # 对应 core/tts/voice_profiles/<name>.yaml
UI_SKIN=auto
UI_LAYOUT=new
```

完整注释见 `.env.example`。

---

## 测试与质量保障

项目提供离线单元测试套件（无需联网或打开真实桌面窗口即可验证核心逻辑）：

```bat
REM 运行全部单元测试
.venv\Scripts\pytest.exe

REM 仅运行启动器或 UI 专项回归测试
.venv\Scripts\pytest.exe tests\test_launcher.py tests\test_ui_components.py
```

**测试重点覆盖**：

- UI 组件离线构造、候选记忆「确认 / 修改 / 拒绝」三动作完整性；
- 敏感工具审批弹窗关闭时的幂等性回调与遮罩清理；
- 检索/推理/工具事件向左侧活态状态条的准确投影；
- `shutdown()` 对审批桥、执行器、调度器的有序资源回收；
- 启动器目录自动发现、端口探活与语音缺失时的优雅降级行为；
- 后端：五分类记忆与候选闸门、知识 RAG 与四态检索、九段提示词字节等价、协议守卫与研究会话三态、前缀冻结、Tier0/1/2 治理、真实性护栏、v1→v8 迁移链。

**当前测试状态（2026-12-23）**：

- **公开 CI**（GitHub Actions，Python 3.12）：装依赖 → `pip check` → 离线后端子集 **569 passed / 1 skipped**（`EMBEDDING_BACKEND=hashing` 嵌入，不下载模型、不调真实 API）。
- Windows 本地完整套件另含 UI / 启动器测试；其中 6 条为 **v3 界面重构前的旧 UI 控件断言**（输入栏停止键图标、Header 静音/任务按钮属性、DateNav/InputField 背景色、皮肤入口按钮属性），不代表运行时回归，已列入技术债随 UI 测试同步更新；后端、检索、协议、迁移、治理与启动器测试全绿。
- **真实 API 协议冒烟**不进 CI（需要真实 Key，手动本地执行）；评测脚本见 `docs/2x/lab/eval_runner.py`。

---

## 日志体系与故障排查

静默运行模式下，所有关键诊断信息均自动落盘，便于快速定位问题：

| 日志路径 | 记录内容 | 常见排查场景 |
| --- | --- | --- |
| `logs/launcher.log` | 启动器配置解析、TTS 探活、子进程 PID、Win32 窗口状态与异常栈 | 启动动画未弹出、语音未自动拉起、环境路径异常 |
| `logs/amiya_gui.log` | 桌面主程序标准输出与未捕获异常 | 主窗口闪退、Flet 依赖缺失、界面运行异常 |
| `<TTS_DIR>/logs/tts_api.log` | 本地语音服务启动与推理输出 | 语音端口 `9880` 长时间未就绪或启动报错 |
| `logs/otel_genai.jsonl` | OTel GenAI 风格 span（只含长度/哈希/耗时） | 排查 LLM 调用、工具执行与缓存命中 |
| `logs/metrics.jsonl` | 调用用量与协议事件指标 | 联网/工具计费与失败统计 |

**常见现象速查**：

- **界面提示「语音服务未启动」**：检查 `.env` 中 `GPT_SOVITS_DIR` 是否正确，或查看语音日志；文字聊天功能完全不受影响。
- **打包 `Amiya.exe` 时安装 PyInstaller 失败**：`build_exe.bat` 会自动依次尝试国内镜像源与官方源；若仍受网络影响，检查系统代理设置后重试即可。
- **启动页显示错误摘要**：点击「查看启动日志」直接定位 `logs/launcher.log` / `logs/amiya_gui.log`，启动器绝不会静默消失。
- **检索看起来"没有参考"**：查看右侧工作台「状态」页的检索健康度（正常 / 降级 / 失败）；若为降级，通常是本地嵌入模型未安装或加载失败。

### 失败矩阵

| 故障 | 表现 | 系统行为 |
|---|---|---|
| 嵌入模型坏了 | 向量检索为空 | 启动提示 + 四态标 `DEGRADED`，关键词路兜底 |
| 知识库目录缺失 | 无知识块 | 静默关闭知识检索，不影响聊天 |
| 检索超时 | 无参考 | 降级为空块，本轮继续 |
| 联网 400（序列非法） | 请求失败 | 错误分类文案；序列在本地已归一化 |
| 模型不调工具 | 卡片空白 | 卡片明确写"模型未调用搜索"，不假装成功 |
| 工具审批无人处理 | L2 卡住 | fail-closed：直接拒绝，不默认放行 |
| 任务执行中崩溃 | Run 中断 | 状态置 failed，step 可复盘 |
| 会话过期 | 无法延续 | `restarted`，卡片标注"已重新检索" |
| 语音服务未部署/早退 | 无语音输出 | 自动降级纯文字模式，不阻塞主界面 |

---

## 能力矩阵、技术债与路线图

明确写出来，不藏。分三档：**主链路生效** / **已实现但开关关闭** / **明确延后**。

### 能力矩阵（2026-12-23）

| 能力 | 状态 | 开关 | 评测 / 测试依据 |
|---|---|---|---|
| v3 磨砂玻璃 UI + 三 Tab 工作台 + 审批弹窗 | 主链路生效 | — | `test_ui_redesign_1`、`test_ui_components` |
| 桌面启动器 `Amiya.exe`（Win32 + Pillow + 降级） | 可用（源码 + `build_exe.bat` 打包） | — | `test_launcher` 4 项 |
| 检索状态（四态 + LOW_CONFIDENCE）+ Trace + 启动探针 | 主链路生效 | — | 状态拆分、状态投影至工作台「状态」页 |
| 研究会话（schema v6） | 主链路生效 | `RESEARCH_SESSION_ENABLED`（默认开） | 协议实验 3 组 |
| 静态前缀冻结 | 主链路生效 | `PROMPT_PREFIX_FREEZE`（默认**开**） | 纯对话缓存命中 **82.5%**（工具集恒定时） |
| 记忆相关性闸门 | 主链路生效 | 常量 0.50 / 0.20 | 命中 184→63，无关查询 0 条 |
| 三 Profile 模型分离 | 主链路生效 | `CHAT_/AGENT_/RESEARCH_MODEL` | 选型见 `MODEL_SELECTION.md` |
| 真实性护栏（预检 / 熔断 / 终态六态） | 已实现，**默认关** | `ENABLE_STRICT_TRUTHFULNESS_GUARD` | 单测 4 条；holdout 未跑 |
| 证据卡 + 状态警示 | 已实现，**默认关** | `evidence_cards` 构造参数 | 单测 8 条 |
| CRAG 单次重查 | 已实现，**默认关** | `ENABLE_CRAG_REQUERY` | 单测 5 条（含流式零变化） |
| HyDE 假设答案重查 | 已实现，**默认关** | `ENABLE_HYDE_REQUERY` | 实验为负结果，默认不启用 |
| 精排（只重排 + low_confidence） | 代码在库，**未接线** | — | dev 负结果：误召回 1.0→0.2 但 Recall 0.9→0.7 |
| Tier0 输出护栏 | 已实现，**默认关** | `ENABLE_OUTPUT_GUARD` | 单测 2 条 |
| Tier1 单调收紧 | 已实现，**默认关** | `ENABLE_MONOTONIC_GUARD` | 单测 2 条；状态页可查看收紧记录 |
| Tier2 演化候选（v8） | 已实现，**默认关** | `ENABLE_EVOLUTION_PROPOSALS` | pending 不进检索；工作台「记忆」待审区可审批 |
| 混合召回 RRF | 代码在库，**未接线** | — | 无净收益（负结果） |
| 语音 ASR / 双轨输出 | **明确延后** | — | 仅 TTS |
| MCP / Files API | **明确延后** | — | 仅完成设计，未实现 |
| emowave 情绪引擎 | **明确延后** | — | 适配器不在本仓库 |

### 已知技术债

**界面与交互**

| 位置 | 现状 | 影响 | 计划 |
|---|---|---|---|
| 知识库管理 | 无界面，只能改目录与 `.env` | 非技术用户无法维护语料 | 设置页加"知识库"面板 |
| 研究会话三态 | 卡片只加文字后缀（"延续/已重新检索"），**没有"重新检索"按钮** | `blocked` 状态无法自助恢复 | 卡片补交互按钮 |
| 旧 UI 测试断言 | 6 条 v3 之前的控件断言仍失败 | CI 统计出现"6 failed"噪音 | 随 UI 测试同步更新 |
| 后端特性开关 | 部分能力仍默认关闭，界面不会替用户打开开关 | 用户以为功能缺失 | 设置页展示开关状态 |

**其他**

1. **研究会话不跨重启续接**：`_active_id` 在内存里；重启后从新会话开始（协议仍在库中，但不自动拾取）。
2. **知识侧没有证据闸门**：校准证明当前信号不可分，需 reranker（已有 dev 负结果，待离线验证可分性后再接线）。
3. **语音只有 TTS 半边**：ASR 适配层未接，全双工未做。
4. **MCP 未接**：工具来源仍是内置注册表；Adapter 设计已完成，未实现。
5. **Files API 未做**：本地文档分析需要先定隐私边界（用户主动选择、只读、不自动入记忆）。
6. **启动器变量未默认开启**：`GPT_SOVITS_DIR` 等仅在 `.env.example` 以注释模板给出，需用户按需启用。

### 路线图

| 阶段 | 内容 |
|---|---|
| 近期 | 同步 6 条旧 UI 断言、知识库设置面板、研究会话 `blocked` 交互、启动器变量模板说明固化 |
| 中期 | R2 reranker（先离线验证可分性）、ContextCandidate + Query Planner、Files API |
| 长期 | 全双工语音、受控主动性（Standing Intent）、跨来源上下文协调 |

---

## 安全、隐私与合规保障

1. **零硬编码凭证**：所有 API 密钥均通过本地 `.env` 注入，代码仓库中不含任何明文密钥或个人配置。
2. **严格的 `.gitignore` 隔离**：`.env`、`.env.bak*`、`data/`、`logs/`、`models/`、`voices/`、`core/tts/voice_profiles/*/*.wav`、`build/`、`dist/`、`Amiya.exe`、`Amiya.spec` 等敏感数据、模型、音频及二进制产物均已默认忽略，避免误提交。
3. **安全编码实践**：SQLite 读写均使用 `?` 参数化占位符绑定值；不启用 `shell=True`、`eval`/`exec` 或不安全反序列化；高风险工具调用受可视化审批门控约束（fail-closed）。
4. **本地数据主权**：对话、记忆、任务账本、运行轨迹与日志均保存在本机 `data/` 与 `logs/`；只有生成与联网请求会发往用户自行配置的模型 API。可观测日志只记长度/哈希/耗时，不落盘对话原文。
5. **第三方素材免责声明**：本仓库仅提供软件工程框架与通用实现，不随库分发任何受版权保护的角色立绘、壁纸、配音原声或参考音频；使用者自行替换或配置的任何外观与声音素材须遵守相应版权方规定，仅限个人合法合规使用。

---

## 许可

MIT。角色与世界观素材版权归原作者所有，仓库内不含语音模型与参考音频。
