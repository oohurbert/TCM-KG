# 中医智能查询系统 · 本地知识图谱

一个**纯本地运行**的中医知识图谱查询工具：左边输入症状（可带舌象、脉象），右边实时画出相关的证候、方剂、中药子图，每一跳都能顺着点下去追。

- 图数据库：[Kuzu](https://kuzudb.com/)（嵌入式，单文件，无需安装服务端）
- 后端：Python 3 标准库 `http.server`，无 Web 框架
- 前端：原生 JS + [Cytoscape.js](https://js.cytoscape.org/)（本地打包，无 CDN、无 npm）
- 目标平台：Windows（双击 `start.bat` 即用），Linux / macOS 同理

![总览](docs/screenshot-p11-5-columns.png)

---

## 1. 主要功能

### 1.1 按症状辨证（核心）
输入 `咳嗽 黄痰 发热 脉浮` 这类组合，系统给出：

- **命中的症状**（含别名归一，`干咳 / 嗽 / 咳逆上气` 都归到「咳嗽」）
- **候选证候 + 匹配度**：病机原子命中率 + 舌脉相符 + 症状→证候证据边 + 方证相符，综合打分排序
- **每个证候下的方剂**：标明该方出自原书条文还是《方剂学》教材口径
- 右侧同步画子图：`症状 → 病位/病性 → 病机原子 → 证候 → 方剂 → 方附注 / 中药`，以及 `证候 → 典型舌脉`

![辨证](docs/screenshot-p11-3-evidence.png)

### 1.2 直接按方名、药名、证候名、条文查
输入框对四类对象都做直查兜底：`桂枝汤`、`甘草`、`风热犯肺证`、`太阳中风` 都能直接进；别名也认（`云珠` → 云母，`风邪犯肺之咳嗽证` → 风邪犯肺证）。

![方剂卡](docs/screenshot-p10-formula.png)

### 1.3 方剂详情卡
功用、主治（教材口径）、**组成（含原文剂量与折算、炮制）**、证治机理、方解、配伍特点、运用、鉴别、方歌、医案、方论、煎服法、服后反应、禁忌、所用饮片规格。

### 1.4 图交互
| 操作 | 说明 |
|---|---|
| 单击节点 | 右侧抽屉显示详情 |
| 双击 / 抽屉「展开邻居」 | 把下一跳对象铺到图上 |
| 「定位」 | 以该节点为**视图中心**取景，字号优先（10px 下限），装不下就裁、靠拖动 |
| 「只看相关」 | 只保留当前节点及其一跳邻居，**隐藏后重新分列排版**，再以当前节点居中；再点恢复全图 |
| 图例 | 按类型开关显示，点一次隐藏该类节点 |
| 「重排」「适应」 | 重新按列布局 / 真·全图缩放 |
| 「导出 PNG」 | 导出当前画布 |

![只看相关](docs/screenshot-p12-1-only-relayout.png)

### 1.5 数据管理（不写代码也能改）
右上「数据管理」：按表浏览 / 新增 / 修改 / 删除节点与关系，改动**写回 `data/*.csv`**，然后自动重建库。也可以直接改 CSV 再执行 `python tcm.py import --dir data`。

### 1.6 命令行
```bash
python tcm.py init                       # 建表 + 本体种子
python tcm.py import --dir data          # 从 CSV 全量导入（幂等，可反复跑）
python tcm.py ask 咳嗽 黄痰 脉浮          # 终端里辨证，输出证候/方剂
python tcm.py graph 咳嗽 --out g.json     # 导出某个症状的共现子图 JSON
python tcm.py stats                      # 各类型节点/关系计数
```

---

## 2. 设计架构

```
data/*.csv ──import──> Kuzu (tcm.kuzu 单文件)
                          │
                          ├─ tcm.py    领域算法：解析 / 辨证打分 / 导入 / CLI
                          ├─ api.py    只读查询层：bootstrap / ask / detail / neighbors / find / admin
                          ├─ serve.py  stdlib http.server，:8848，托管 web/ 与 /api/*
                          └─ admin.py  写操作：CSV 校验 → 落盘 → 重建库
                          │
web/ (原生 JS + Cytoscape.js) ── /api/ask 等 ──> 左侧结果列表 + 右侧子图
```

设计取舍：

- **不用 Neo4j**：Neo4j 官方下载源有地域限制，Windows 侧还要装 JDK + 服务端，偏重。Kuzu 是嵌入式单文件库，`pip install kuzu` 即用，查询语法接近 Cypher，迁移成本低。
- **不用 Web 框架 / 不用 npm**：`http.server` + 原生 JS，用户机器上只需 Python 和浏览器；`cytoscape.min.js` 已随仓库打包在 `web/` 内，离线可用。
- **CSV 是唯一事实来源**：图库随时可 `rm -f tcm.kuzu*` 后重建；数据可 diff、可版本管理、可人工审校。
- **算法只写一份**：`ask_data()` 同时服务 CLI 与前端，改评分只改一处。
- **布局自己写**：`layeredRun()` 按本体类型严格分列，空列自动塌缩，列距/行距按实际节点数与画布尺寸自适应。

### 分层布局（从左到右）
```
症状/症状修饰 → 脉象/舌象 → 病位/病性 → 病机原子 → 病 → 证候/治法 → 方剂 → 中药 → 方附注(煎服·服后·禁忌) → 条文
```
节点形状也按类型区分：证候=圆角方块、方剂=六边形、方附注=菱形、其余=圆形。

列序按领域语义排：**病在证候左侧**（`IN_DISEASE` 数据方向是「证→病」，渲染层翻箭头成「病→常见证型」）；
**附注排在药之后**（因在前果在后、主在前从在后）；**条文留最右当引证区**（`PRESCRIBES` 渲染成「方→出处条文」，箭头向右）。

---

## 3. 图谱 Schema

### 3.1 总体结构

```mermaid
graph LR
  subgraph 原文层
    Book --> Chapter --> Clause
    Clause -- PRESCRIBES --> Formula
    Clause -- MENTIONS_PULSE / MENTIONS_TONGUE --> Pulse
    Symptom -- APPEARS_IN --> Clause
  end
  subgraph 本体层
    Symptom -- S_LOC --> Location
    Symptom -- S_NAT --> Nature
    Symptom -- HAS_Q --> SymptomQualifier -- Q_NAT --> Nature
    Syndrome -- MANIFESTS --> Pathogenesis -- P_LOC --> Location
    Pathogenesis -- P_NAT --> Nature
    Syndrome -- IN_DISEASE --> Disease -- D_MANIFESTS --> Pathogenesis
    Syndrome -- SYN_IS_A --> Syndrome
  end
  subgraph 辨证层
    Symptom -- EVIDENCE --> Syndrome
    Syndrome -- HAS_PULSE --> Pulse
    Syndrome -- HAS_TONGUE --> Tongue
    Pulse -- PU_NAT / PU_LOC --> Nature
    Tongue -- T_NAT / T_LOC --> Nature
  end
  subgraph 方药层
    Formula -- CONTAINS --> Herb
    Formula -- TREATS --> Syndrome
    Formula -- IND_S --> Symptom
    Formula -- IND_D --> Disease
    Formula -- HAS_DECOCTION --> Decoction
    Formula -- F_AFTERCARE --> Aftercare
    Formula -- F_REACTION --> Reaction
    Formula -- CONTRA --> Contraindication
    Herb -- PAOZHI --> Herb
    Herb -- H_MERIDIAN --> Location
  end
```

### 3.2 节点（19 类，括号内为当前库条数）

| 节点 | 含义 | 条数 | 关键属性 |
|---|---|---|---|
| `Book` / `Chapter` / `Clause` | 书名 / 篇 / 条文 | 3 / 14 / 1158 | 底本、篇次、原文、字数 |
| `Formula` | 方剂 | 654 | 功用、主治、组成原文、方歌、方解、煎服、`source_type`（原书条文 / 教材） |
| `Herb` | 中药 / 饮片 | 549 | 性味、归经、三品、毒性、本经原文、`aliases`；饮片以 `PAOZHI` 指回基原药 |
| `Symptom` | 症状 | 111 | 部位、`aliases` |
| `Syndrome` | 证候 | 497 | `system`（六经 / 脏腑 / 国家标准 / 教材 / 内科病证）、`std_code`（GB/T 16751.2 代码）、标准定义原文；内科病证另带 `grp`（常证/变证）、`manifestations`（临床表现）、`mechanism_text`（证机概要）、`treatment`（治法） |
| `Pathogenesis` | 病机原子（病位·病性） | 163 | 如「肺·热」「脾·气虚」 |
| `Location` / `Nature` | 病位 / 病性 | 53 / 30 | 部位层级、病性分组 |
| `Disease` | 病名 | 84 | `std_code`（GB/T 15657）；内科病另带 `category`（病类）、`overview`/`cause`/`pathogenesis`/`location_text`/`path_factor`/`principle`（概述·病因·病机·病位·病理因素·治则） |
| `Pulse` / `PulsePart` / `Tongue` / `TongueArea` | 脉象 / 寸关尺 / 舌象 / 舌部位 | 28 / 6 / 68 / 5 | 体象、至数、观察轴、所候脏腑 |
| `SymptomQualifier` | 症状修饰（黄、清稀、剧烈…） | 26 | 维度 + 值 |
| `Decoction` / `Aftercare` / `Reaction` / `Contraindication` | 煎服法 / 服后护理 / 服后反应 / 禁忌 | 16 / 11 / 9 / 7 | 用水、火候、取汁、每服量、注意事项 |

> `Alias` 表在 DDL 中保留但**已弃用**：别名不再建节点，统一落在目标节点的 `aliases` 属性里（形如 `|咳|咳逆上气|干咳|`），仍可被检索。

### 3.3 关系（40+ 类，摘主要）

| 关系 | 从 → 到 | 说明 |
|---|---|---|
| `PRESCRIBES` | 条文 → 方 | 原书条文所出之方（图上渲染为「方→出处条文」，条文列在最右当引证区） |
| `CONTAINS` | 方 → 药 | 原文组成，带序号、原文剂量、折算克数、炮制、`prep_id`（原文写「生甘草」时指向饮片节点） |
| `TB_HERB` | 方 → 药 | 《方剂学》教材组成（带原文药名与剂量） |
| `F_PREP` | 方 → 药 | 方所用饮片规格 |
| `PAOZHI` | 饮片 → 基原药 | 炮制关系（生甘草 → 甘草） |
| `H_MERIDIAN` | 药 → 病位 | 归经 |
| `HERB_SAME_AS` | 药 → 药 | **同物异名**（白芍→芍药）：同一味药的不同写法 |
| **`SUBSTITUTE`** | **药 → 药** | **今用代用 / 法定替换**（人参→党参、犀角→水牛角、木通→川木通 / 关木通），带 `kind`、`scope`、`limit_text`、`basis`；**不是同一物，不合并、不改原文指向**，只在方剂详情里给"今天该用什么"的提示 |
| `TREATS` | 方 → 证 | 所治证候，`source_type` 区分原书 / 标准证 / 教材证 |
| `IND_S` / `IND_D` | 方 → 症状 / 病 | 主治症状、主治病（只用于打分，**图上不画**症状↔方的直连） |
| `MANIFESTS` / `P_LOC` / `P_NAT` | 证 → 病机 → 病位/病性 | 证候的病机分解 |
| `D_MANIFESTS` | 病 → 病机 | 病的病机分解 |
| `S_LOC` / `S_NAT` | 症状 → 病位 / 病性 | 症状的定位定性 |
| **`EVIDENCE`** | **症状 → 证候** | **证候证据**：从标准定义原文抽出的「该证常见症」，带 `source_type`（出处代码） |
| `HAS_PULSE` / `HAS_TONGUE` | 证 → 脉 / 舌 | 典型舌脉 |
| `PU_NAT` / `PU_LOC` / `T_NAT` / `T_LOC` | 脉舌 → 病性 / 病位 | 舌脉的定性定位 |
| `IN_DISEASE` | 证 → 病 | 数据方向是证→病；图上渲染为「病→常见证型」（箭头翻向）。金匮病与《中医内科学》53 病两套并存 |
| `SYN_IS_A` | 证 → 证 | 教材证细化自标准证（`level`、`basis`） |
| `MENTIONS_PULSE` / `MENTIONS_TONGUE` | 条文 → 脉 / 舌 | 原文点名 |
| `APPEARS_IN` | 症状 → 条文 | 症状出现在哪些条文 |

### 3.4 三条建模原则

1. **症状 ⇒ 证候 ⇒ 方剂，唯一路径**。症状不直连方剂；`IND_S` 只在打分里当「方证相符」的信号用。
2. **证候分轨不混**：六经证 15、脏腑证 25、国家标准证 80（带 GB/T 16751.2 代码）、教材证 48（虚线圈并标「教材（待校）」）。同名合并、异名降为别名，细化关系用 `SYN_IS_A` 表达。
3. **方里写什么就连什么**：原文写「生甘草」「炮附子」就建独立饮片节点并直连方，饮片再用 `PAOZHI` 指回基原药；古方口径与现代药典规格分开，不硬改指向。
4. **古方药与今用代用分开**：党参不是人参（桔梗科 vs 五加科、《本经》无党参），只能建 `SUBSTITUTE`「今用代用」；犀角→水牛角是法定替换，关木通标「禁用勿代」。同一物异名才用 `HERB_SAME_AS`，绝不用它归并代用药，否则查党参会翻出人参的方。

---

## 4. 数据来源与规模

| 数据 | 来源 | 规模 | 口径 |
|---|---|---|---|
| 《伤寒论》条文 | 赵开美刻宋本 | 全部条文入 `Clause` | 原文录入，不改写 |
| 《金匮要略》条文 | 明赵开美本 | 同上 | 原文录入 |
| 《温病条辨》条文 | 问心堂本 | 部分（有方有文者入） | 原文录入 |
| 《神农本草经》 | 本经药条 | 358 味 | 原文入 `Herb.bc_text`，三品 / 性味 / 主治分列 |
| 《方剂学》教材 | 教材（自备 PDF） | 405 方（233 正方 + 172 附方）、2715 条组成 | 归纳类内容一律标「教材（待校）」 |
| 证候术语 | GB/T 16751.2—2021《中医临床诊疗术语·证候》 | 2013 条术语，抽取 80 证 + 120 证的定义原文 | 证名与代码照标准，异名归一为别名 |
| 病名术语 | GB/T 15657《中医病证分类与代码》 | 31 个病名 | 单列病层，不塞进证候层 |
| 证候证据 | 由上述标准证定义原文自动抽取 | 391 条（覆盖 120 证） | 带 `source_type` 标注出处代码，**自动抽取待校** |
| 舌象 / 脉象 | 教材 + 标准定义 | 舌 68、脉 28、舌脉关系 150 + 48 | 权重 0.8~1.0，标「待校」 |
| 《中医内科学》病证 | 教材（自备，53 病 · 方证星图数据） | 53 病（8 病类）/ 299 证型 / 276 个代表方名 | 病与证型全部独立建节点（`DIS:NK:` / `SYN:NK:`），教材证名与原库证候不合并；只有方名的方建 `F:NK:` 并标「组成待补」 |
| 内科证证据 | 由教材「临床表现」原文机械抽取 | EVIDENCE 1024 条（覆盖 281 证）/ 舌 454 / 脉 643 | 权重折半（症状 0.6、舌脉 0.5），标「中医内科学·待校」，不进经方证排名，单列「内科病证」段 |

| 今用代用 | 药典 2020 + 国家药监局文件 | 4 条（人参→党参、犀角→水牛角、木通→川木通、木通→关木通） | 带 `kind`（今用代用 / 法定替换 / 禁用勿代）、适用范围与不宜代的情形，标「待校」 |
| 补录药 | 药典 2020 · 中药学 | 5 味（党参、水牛角、木通、川木通、关木通） | 性味、归经、毒性、功效，来源单列 |

库内合计：**条文 1158 · 方 654 · 药 549 · 症状 111 · 证候 497 · 病机原子 163 · 病名 84 · 脉 28 · 舌 68**，关系 1.2 万余条。

方名对不上的部分（教材写「千金苇茎汤」而库内是「苇茎汤」这类）不另建重复节点，落成别名：千金苇茎汤、桃仁承气汤、葛根芩连汤、镇肝息风汤、生脉饮、五皮饮、附子理中汤、十全大补丸、龟鹿二仙膏。

**尚未导入**：《黄帝内经》（素问 / 灵枢）——在路线图里，没做就不写。

### 数据红线
- 条文、脉案、炮制、剂量**一律原文录入**，不凭记忆补写；查不到就写查不到。
- 教材归纳、自动抽取的内容必须带来源与「待校」标记，界面上可区分。

---

## 5. 安装

### 依赖
- Python **3.10+**（实测 3.12）
- `pip install kuzu`（实测 0.11.3）
- 浏览器：Chrome / Edge / Firefox 任一新版
- 内存 ≥ 4 GB（Kuzu 缓冲池可用环境变量调）
- **不需要** JDK、Node、npm、数据库服务端

### Windows
```bat
git clone <repo> tcm
cd tcm
pip install kuzu
start.bat
```
`start.bat` 首次运行会自动 `init` + `import` 建库（约 3 分钟），之后直接起服务并打开浏览器。

### Linux / macOS
```bash
pip install kuzu
python tcm.py init
TCM_BUFFER=1610612736 TCM_THREADS=1 python tcm.py import --dir data   # 约 3 分钟
TCM_BUFFER=2147483648 python serve.py                                  # http://127.0.0.1:8848/
```

> `TCM_BUFFER` 是 Kuzu 缓冲池字节数，默认 512MB；16G 内存机器建议 2GB。
> 建库期间把 `TCM_THREADS` 设为 1，可避开小内存机器上的换页卡死。

---

## 6. 使用

1. 启动后浏览器打开 `http://127.0.0.1:8848/`
2. 输入框键入症状，**空格分隔**：`咳嗽 黄痰 发热 脉浮`、`胃脘痛 嗳气 脉弦`
3. 左侧看候选证候排名与各方，右侧看图；点节点看详情，双击展开下一跳
4. 常用操作：`定位` 把节点放正中、`只看相关` 收敛到一跳、图例开关类型、`导出 PNG`
5. 要改数据：右上 `数据管理` → 选表 → 改 → 保存即写回 CSV 并重建库
6. 关闭：命令行窗口 `Ctrl+C`，或直接关窗口

---

## 7. 目录结构

```
.
├─ start.bat               Windows 一键启动（纯 ASCII + CRLF，避免 cmd 乱码）
├─ serve.py                静态文件 + /api/* 的 http.server
├─ api.py                  只读查询层（bootstrap / ask / detail / neighbors / find / admin）
├─ tcm.py                  DDL、CSV 导入、症状解析、辨证打分、CLI
├─ admin.py                数据管理写操作（校验 → 写 CSV → 重建库）
├─ data/                   全部数据源（60+ 个 CSV）
├─ web/                    index.html / app.js / style.css / cytoscape.min.js / favicon.svg
├─ docs/                   截图与开发日志（CHANGELOG.md）
└─ tcm.kuzu                图库文件（不入版本库，可随时重建）
```

---

## 8. 已知局限

- **评分是启发式的**，不是大模型推理：病位与病性若分别来自不同症状，仍可能拼出虚高的证（如「胃热气逆证」由「咳嗽→气逆」+「口渴→胃热」凑成）。可选修法是加交叉惩罚，尚未启用。
- `EVIDENCE` 只覆盖有标准定义原文的 120 个证；48 个教材证没有证据边。
- 13 个标准证（暑湿、亡阳、气血两虚等）定义过于概括，抽不出症状，证据边为 0。
- 舌象 / 脉象的自动抽取、教材证名的对齐结果都标了「待校」，需人工复核。
- 《黄帝内经》未导入；本地 3B 模型接入未做（当前是纯规则 + 图查询）。

---

## 9. 版权与免责

- **代码**：可自由使用、修改、分发（如需正式协议请自行添加 LICENSE，例如 MIT）。
- **数据**：`data/` 内含《伤寒论》《金匮要略》《神农本草经》等古籍原文（公有领域），以及《方剂学》教材的归纳性内容与 GB/T 国家标准术语。**教材与标准文本的著作权归原权利人**，本仓库仅作个人学习与研究用途，请勿用于商业分发；公开部署前建议剥离或替换教材归纳字段（功用 / 方解 / 方歌 / 医案等）。
- **医疗免责**：本系统是知识检索工具，输出不构成任何诊疗建议。方剂、剂量、炮制请以现行药典与执业医师意见为准。
