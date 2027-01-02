# RigStudio 产品与工程总合同（Product Contract）

> **文档状态**：v1.0（核心决策已定稿，Gate 0 就绪）  
> **基准提交**：`1f8d7be`（`origin/main`）  
> **适用仓库**：`RigStudio`（`https://github.com/Sushidesu486/RigStudio.git`）  
> **整合来源**：产品总纲、CAD/装配合同、热仿真合同、Agent/API/UX/公网验收合同，并吸收既有文档 `docs/product-goal.md`、`docs/architecture.md`、`docs/assembly-collision.md`、`docs/agent-interface.md`、`docs/research-cad-assets.md`、`docs/schema.md`、`S-entri`（`auth.shouss.top`）接入规范及当前代码库实况。

---

## 1. 产品定义与核心原则

### 1.1 产品定位

**RigStudio** 是一个面向 **Shiny Snake S300 Pro** 小型 A4 三明治机箱的**数字样机与稳态热设计工作台**。它必须同时满足四项硬性能力：

1. **真实可装机（Buildable）**：所有核心组件具备真实物理包络、明确安装基准与机箱接口（前后 I/O、PCIe 双槽挡板、主板铜柱、风扇安装孔距、电源仓与走线通道）。
2. **真实可求交（Collision-Checkable）**：基于统一几何真源，通过 **NVIDIA SMLib（`usd_brep`）** 在渲染与仿真前执行严格包容性与实体干涉检查，阻断不可装机方案进入 CFD 求解。
3. **真实可用 OpenFOAM 求解（OpenFOAM-Solvable）**：从同一设计方案自动生成可追溯的 OpenFOAM 算例，经网格划分、稳态浮力传热求解与真实场后处理输出温度场、流线、等温面与区域统计。
4. **可被 Agent 无浏览器操作（Browserless Agent-Operable）**：完整的设计读取、提案预览、装配求交、等轴测技术图渲染与求解生命周期均通过稳定 HTTP API 与零依赖 CLI 暴露，Agent 无需接管浏览器即可独立完成闭环设计与验证。

### 1.2 四条不可妥协的工程红线

| 编号 | 红线原则 | 强制约束 |
|---|---|---|
| **R1** | **单一几何真源** | 前端 Three.js 场景、SMLib 装配检查、OpenFOAM 几何/源区、Agent JSON/SVG 快照必须共享同一份参数与坐标定义，禁止多套坐标各自漂移。 |
| **R2** | **真实 CAD 与参数化重建严格区分** | 每个 3D 资产必须声明 `fidelity` 等级、原厂来源、检索日期与 SHA-256。**禁止**将参数化重建资产包装或宣称为原厂 CAD。 |
| **R3** | **禁止静态假结果冒充真实求解** | 生产模式（`THERMOITX_DEMO_MODE=0`）下，任何求解器不可用、网格失败、求解发散或后处理异常必须返回显式失败状态；**严禁**静默回退到 `synthetic-demo` 或固定温度占位值，更严禁给合成结果打上 `solver: "buoyantSimpleFoam"` 标签。 |
| **R4** | **无浏览器优先，浏览器用于视觉与人类验收** | Agent 常规读写、求交、校验与仿真全链路不得依赖 GUI/Computer Use；Web UI 与公网浏览器截图仅作为人类交互入口与视觉验收证据。 |

### 1.3 当前已验证运行基线（Baseline @ `1f8d7be`）

以下为交接时已确认的线上与仓库实况，后续一切演进不得回退此基线：

- **生产主机与运行时**：`a700`，CPython `3.12.13`（`.venv312`），`usd-brep 2.0.0`，环境变量 `THERMOITX_COLLISION_KERNEL=smlib`。
- **服务状态**：systemd 服务 `thermoitx-api` 为 `active`。
- **公网装配检查**：`GET https://rigstudio.shouss.top/api/agent/current/assembly` 返回 `kernel: "nvidia-smlib"` 且 `valid: true`。
- **自动化测试**：远程测试 `12 passed`。
- **公网页面验收**：`https://rigstudio.shouss.top/` 页面顶栏已验收显示 `ASSEMBLY VALID`。

> **现状坦诚披露**：基线证明了“服务链路 + SMLib 接入 + 基础 glTF 展示 + 公网部署”已经跑通，但代码库内仍存在若干原型期遗留捷径（如 SMLib 当前仅对包络盒做布尔求交、OpenFOAM 后处理存在静默回退到 `_synthetic` 的风险、机箱外边界仍为绝热封闭盒等）。本合同将在各章节逐一标明**当前实况（As-Is）**与**合同目标（To-Be）**，并在第 11、12 章通过 Gate 门禁与证据清单彻底消灭半成品状态。

### 1.4 已拍板的产品级决策（Locked Decisions）

1. **统一品牌命名**：对外 UI、API 标题、文档与新接口统一更名为 **RigStudio**；底层 `a700` 的 systemd 服务（`thermoitx-api`）与 `THERMOITX_*` 环境变量在过渡期保留兼容别名，避免破坏线上运行基线。
2. **无原厂 STEP 零件的 v1 保真度口径**：对暂无公开原厂 STEP 的 4 类组件（`S300 Pro`、`ASUS ROG STRIX B760-I`、`Thermalright AXP90-X53`、`SFX-L PSU`），首版采用**官方图纸 + 实测包络约束的高精参数化重建**，并在资产清单中诚实标注 `fidelity: "parametric_reconstruction"`。
3. **OpenFOAM 求解算力、内存硬约束与并行策略**：`a700` 实测硬件为 **2 × AMD EPYC 9654（96 物理核/Socket，384 MiB L3/Socket）+ 62 GiB RAM（可用 51 GiB，0 Swap）**。单次真实计算**以精度为主、不设人为短超时上限**；部署层对 OpenFOAM 容器施加**硬内存上限（`--memory 38g --memory-swap 38g`）**且生产 worker 同一时间仅允许 **1 个求解任务**运行（其余排队），杜绝无 Swap 环境下 OOM；并行优化上限绑定 **1 颗完整 CPU Socket（最多 96 物理核，严格单 NUMA 如 `0-95`，禁 SMT）**，并把求解算例目录迁至本地盘（避开已用 97% 的 NFS `/home`）。
4. **稳态热运算收敛阈值（`eps`）**：以稳态 `buoyantSimpleFoam` 残差阈值 `eps` 为核心停止准则（详见第 7.4 节），不再被过短的步数上限草率截断。
5. **公网写操作鉴权**：统一接入 **`auth.shouss.top`（Sentri IdP）**，浏览器端采用 Sentri ForwardAuth（`.shouss.top` SSO Cookie），无浏览器 Agent / CLI 端采用 Sentri Scoped Access Token（`sat_...`，`GET /auth/session` 校验，`aud="rigstudio"`），详见第 8.5 节与第 10.2 节。

---

## 2. 首版范围（v1 Scope）

### 2.1 首版固定硬件清单（Locked v1 BOM）

首版只做 **S300 Pro 单机箱完整闭环**，硬件范围严格锁定如下：

| 角色 | 首版指定型号 / 规格 | 标称外包络（mm） | 机箱兼容上限 / 约束 | 备注 |
|---|---|---|---|---|
| **机箱** | Shiny Snake S300 Pro | `310 × 134 × 205`（主体，不含外置提手与脚垫） | A4 三明治结构，中板分隔主板仓与 GPU 仓 | 主体为设计坐标系包络 |
| **主板** | Mini-ITX（具名基准：ASUS ROG STRIX B760-I GAMING WIFI） | `170 × 170`（PCB 厚约 `1.8`） | 标准 Mini-ITX 四孔安装，LGA1700 | 竖置于主板侧 |
| **显卡延长线** | PCIe x16 Riser | 跨中板通道（当前表现盒 `304 × 2 × 8`） | 连接主板侧 PCIe x16 与 GPU 侧双槽 | 后续须建模真实弯折与固定孔 |
| **电源** | SFX / SFX-L PSU（首版默认：SFX-L 600W） | `125 × 100 × 63`（SFX-L） | 支持 SFX 与 SFX-L，前置电源仓 + 后置 IEC 延长插座 | 需兼顾模组线出线净空 |
| **GPU** | Palit GeForce RTX 4060 Ti Dual OC 8GB（`NE6406TT19P1-1060D`） | `249.9 × 123.5 × 40.1`（长 × 高 × 厚，2-slot） | 机箱上限：`L ≤ 305`, `T ≤ 55`, `H ≤ 154`；TDP `160 W` | 含 1 × 8-pin 供电，双 95 mm 风扇 |
| **CPU 散热器** | Thermalright AXP90-X53 | `94.5 × 95 × 53`（下压式，92 mm 风扇） | 机箱 CPU 散热器限高 `≤ 60 mm` | 对应当前 `cpu_heatsink` 包络 `95 × 53 × 95`（按箱体轴序） |
| **顶部风扇 ×2** | Noctua NF-A12x15 PWM | `120 × 120 × 15` | 固定 2 个顶置扇位，安装孔距 `105 × 105 mm` | 94.2 m³/h，1.53 mm H₂O，4-pin PWM |
| **底部风扇 ×1** | Noctua NF-A9x14 PWM | `92 × 92 × 14`（含减震垫 `15`） | 固定 1 个底置 **92 mm** 扇位，安装孔距 `82.5 × 82.5 mm` | 50.5 m³/h，1.64 mm H₂O；**已废止旧版 90 mm 口径** |

### 2.2 明确的非目标（Out of Scope for v1）

以下内容不在首版范围内，严禁在 v1 未过 Gate 4 前蔓延开发：

- 多机箱库 / 任意 ATX / mATX 机箱适配；
- 一体式水冷（AIO）软管柔性路径与冷排仿真；
- 瞬态热仿真（首版固定稳态 `buoyantSimpleFoam`）；
- 完整多固体域共轭传热（`chtMultiRegionSimpleFoam` 归属 v1.1 / Gate 5 之后）；
- 用户账号系统、多租户计费或通用电商零件库。

---

## 3. 资产来源与保真度合同（Asset Provenance & Fidelity）

### 3.1 保真度分级定义（严格区分原厂 CAD 与参数化重建）

每个进入前端、装配检查或 CFD 流程的 3D 资产，必须在资产清单中显式标注以下四种 `fidelity` 之一：

| `fidelity` 枚举值 | 严格定义 | 允许用途 | 禁止宣称 |
|---|---|---|---|
| `manufacturer_cad` | 原厂公开发布的官方 STEP/BRep CAD，保留真实外廓与安装孔距（可含原厂 IP 简化说明） | 外廓可视化、安装孔位校核、SMLib 实体求交、CFD 表面细化 | 不得隐瞒原厂 IP 简化备注 |
| `manufacturer_external_3d` | 原厂公开发布的外部覆盖件/背板 3D（STEP/OBJ/STL）+ 受官方外包络约束的内部重建组件 | 外廓与接口校核、可视化、受约束包络求交与 CFD 细化 | **禁止**宣称为完整原厂内部 CAD（PCB/鳍片/热管/电机须注明为重建） |
| `parametric_reconstruction` | 依据原厂规格表、官方布局图（PDF/QSG）或实测包络在 Blender/CAD 中重建的参数化几何 | 工程可视化、包络定位、热源/风道建模、接口对齐验证 | **严禁**冒充原厂 STEP CAD 或实机扫描件 |
| `box_envelope` | `GeometryBuilder` 生成的纯轴对齐包络盒（ASCII STL） | CFD 热源/动量源 cellZone、粗筛 AABB、降级调试 | **严禁**作为最终视觉成品或真实外形求交依据 |

### 3.2 首版资产台账（As-Is 与目标合同）

| 资产名 | 文件路径 | 绑定硬件 | 标称尺寸（mm） | `fidelity` | 来源与管道 | 已知局限 / 合同要求 |
|---|---|---|---|---|---|---|
| `noctua-nf-a12x15` | `frontend/public/models/noctua-nf-a12x15.glb` | Noctua NF-A12x15 PWM | `120 × 120 × 15`，孔距 `105 × 105` | `manufacturer_cad` | 官方 `NF-A12x15_Public-CAD.zip`（STEP → CadQuery STL → `tools/import_noctua_fans.py` GLB） | 须在 manifest 中记录原厂 IP 简化声明；**修复**当前 `agent_snapshot.py` 误标 `source: "blender-parametric"` 的问题 |
| `noctua-nf-a9x14` | `frontend/public/models/noctua-nf-a9x14.glb` | Noctua NF-A9x14 PWM | `92 × 92 × 14`，孔距 `82.5 × 82.5` | `manufacturer_cad` | 官方 `NF-A9x14_Public-CAD.zip`（STEP → CadQuery STL → `tools/import_noctua_fans.py` GLB） | 同上；须同步校验减震垫 `15 mm` 净空 |
| `gpu` | `frontend/public/models/gpu.glb` | Palit RTX 4060 Ti Dual OC 8GB（`NE6406TT19P1-1060D`） | `249.9 × 123.5 × 40.1` | `manufacturer_external_3d` | 官方 Palit Maker `Maker_Creator_RTX40SDU_20240117.zip`（Cover/Backplate OBJ/STP）+ `tools/import_palit_gpu.py` 内部 PCB/鳍片/双扇/挡板重建 | 保留 STEP 源压缩包哈希；明确标注内部散热器与转子为受约束重建 |
| `s300-pro` | `frontend/public/models/s300-pro.glb` | Shiny Snake S300 Pro | 主体 `310 × 134 × 205`（另含外置提手与脚垫） | `parametric_reconstruction` | `tools/build_blender_assets.py`（Blender 4.3.2） | 明确区分外壳主体包络与外部附件（提手/脚垫）；不得宣称为原厂 CAD |
| `motherboard` | `frontend/public/models/motherboard.glb` | ASUS ROG STRIX B760-I GAMING WIFI | `170 × 170 × 1.8` | `parametric_reconstruction` | 基于 ASUS 官方规格页与 `Q25037` QSG 布局 PDF 重建（`tools/build_blender_assets.py`） | 保留 QSG PDF 来源；Socket/DIMM/PCIe/后置 I/O 位置须与布局图一致 |
| `cpu` | `frontend/public/models/cpu.glb` | Thermalright AXP90-X53 | `94.5 × 95 × 53` | `parametric_reconstruction` | 基于官方规格在 Blender 中重建（`tools/build_blender_assets.py`） | 明确 92 mm 风扇高度与 53 mm 总高，受主板 LGA1700 位置约束 |
| `psu` | `frontend/public/models/psu.glb` | SFX-L 600W | `125 × 100 × 63` | `parametric_reconstruction` | 基于 SFX-L 标准包络在 Blender 中重建（`tools/build_blender_assets.py`） | 须明确进风风扇面、模组线出口面与 AC 插座朝向 |
| `pcie_riser` | （当前仅 `GeometryBuilder` 盒体，无独立 GLB） | PCIe x16 Riser | 当前 `304 × 2 × 8` | `box_envelope` → 目标 `parametric_reconstruction` | `cfd_engine/geometry_builder.py` | Gate 2 须补齐实体模型与中板固定/弯折路径，避免“有求交盒无视觉实体” |

### 3.3 资产清单强制元数据（Asset Manifest Schema）

无论是 API 快照（`assets[]`）还是每个 CFD 算例目录内的 `component_assets.json`，每条资产记录均必须包含（Gate 1–2 补全）：

```json
{
  "id": "fan.noctua.nf_a12x15_pwm",
  "name": "noctua-nf-a12x15",
  "role": "top_fan_1",
  "source_model": "Noctua NF-A12x15 PWM",
  "product_code": "NF-A12x15 PWM",
  "source_url": "https://cdn.noctua.at/media/467a7543/NF-A12x15_Public-CAD.zip?download=true",
  "retrieved_at": "2027-01-02",
  "pipeline": "manufacturer-step->cadquery-stl->blender-glb",
  "format": "glb",
  "url": "/models/noctua-nf-a12x15.glb",
  "fidelity": "manufacturer_cad",
  "fidelity_note": "Official Noctua external and mounting geometry; minor internal features simplified per Noctua IP notice.",
  "dimensions_mm": [120.0, 120.0, 15.0],
  "mounting_hole_spacing_mm": [105.0, 105.0],
  "sha256": "<hex-sha256-of-shipped-glb>",
  "source_archive_sha256": "<hex-sha256-of-upstream-step-or-pdf>",
  "unit": "m",
  "origin_mm": [29.0, 7.0, 189.0],
  "size_mm": [120.0, 120.0, 15.0],
  "rotation_quat_xyzw": [0.0, 0.0, 0.0, 1.0],
  "triangles": 0,
  "watertight": true
}
```

### 3.4 资产跨端一致性要求（前端 vs CFD STL）

- **现状差距**：`cfd_engine/model_assets.py` 目前仅导出 `chassis`、`cpu`、`gpu` 三个资产为 `*_model.stl`，缺失 `motherboard`、`psu`、`noctua-nf-a12x15`、`noctua-nf-a9x14`，且采用硬编码 `rotation_x = -pi/2` 与非均匀缩放到包络盒，与 `frontend/src/components/SceneView.tsx` 的旋转定义不完全一致。
- **合同要求（Gate 2）**：
  1. 资产变换表（`origin_mm`、`size_mm`、`rotation_quat_xyzw`）必须由后端单一注册表生成，前端与 `model_assets.py` 共享同一变换定义。
  2. 原厂 CAD 资产（`manufacturer_cad`）**禁止**非均匀拉伸破坏安装孔距；若尺寸与目标槽位不匹配，应由装配检查报错而非缩放强塞。

---

## 4. 统一坐标系与单位合同（Coordinate System & Units）

### 4.1 基准坐标系（右手系）

全系统采用唯一右手坐标系：

- **原点 `(0, 0, 0)`**：S300 Pro 主体包络的**下-前-左角（lower-front-left corner）**。
- **`+X`（长度 Length）**：机箱前板（Front I/O，`x = 0`）→ 机箱后板（Rear I/O 与 PCIe 挡板，`x = L = 310 mm`）。
- **`+Y`（深度/宽度 Width/Depth）**：主板侧（`y = 0`）→ A4 中隔板（`y ≈ 0.49 × W ≈ 65.66 mm`）→ GPU 侧（`y = W = 134 mm`）。
- **`+Z`（高度 Height）**：机箱底面（`z = 0`，92 mm 风扇侧）→ 机箱顶面（`z = H = 205 mm`，双 120 mm 风扇侧）。

### 4.2 各子系统单位与换算

| 子系统 | 长度单位 | 温度 | 速度 | 功率 | 压力 / 静压 | 角度 / 体积 |
|---|---|---|---|---|---|---|
| API 输入 / `GeometryManifest` / SMLib | `mm` | `°C`（`C`） | `m/s` | `W` | `Pa`（规格页 `1 mm H₂O = 9.80665 Pa`） | `deg` / `mm³` |
| OpenFOAM 算例 / STL / PyVista 场 | `m`（`mm × 0.001`） | 内部 `K`（导出 `T_C = T_K - 273.15`） | `m/s` | `W` | `Pa`（`p_rgh` / `p`） | 重力 `g = (0, 0, -9.81) m/s²` |
| Three.js / WebGL 场景 | `m`（整箱居中平移 `[-L/2, -W/2, -H/2]`） | `°C`（色标映射） | `m/s` | `W` | — | 弧度（内部）/ 度（相机 FOV `42°`） |

### 4.3 glTF（Y-up）到机箱坐标系（Z-up）的权威旋转约定

glTF 标准为 Y-up，而 RigStudio 机箱坐标系为 Z-up。每个资产在箱体内的朝向必须严格遵循下表并在 `assets[].rotation_quat_xyzw` 中披露：

| 资产 | 原始导出朝向 | 施加旋转（Three.js Euler / Quat `xyzw`） | 物理语义 |
|---|---|---|---|
| `s300-pro.glb` | Y-up | `[+π/2, 0, 0]` / `[0.7071068, 0, 0, 0.7071068]` | 机箱长/深/高对齐 `+X/+Y/+Z`，Front I/O 在 `X=0`，Rear 在 `X=L` |
| `motherboard.glb` | 已按 X/Z 主板面制作 | `[0, 0, 0]` / `[0, 0, 0, 1]` | 竖置主板仓，后置 I/O 朝向 `X=L` |
| `cpu.glb` | Y-up | `[+π/2, 0, 0]` / `[0.7071068, 0, 0, 0.7071068]` | 下压风扇面向 `-Y`（主板侧开孔），底座贴主板侧 |
| `gpu.glb` | X/Z 竖置，挡板在局部 `X=0` | `[0, 0, π]` / `[0, 0, 1, 0]` | 旋转 180° 使双槽挡板对齐后壁 `X=L`，风扇朝向 `+Y` 侧板 |
| `psu.glb` | Y-up | `[+π/2, 0, 0]` / `[0.7071068, 0, 0, 0.7071068]` | 位于前置电源仓，包络 `(length, thickness, height)` 对齐箱体轴 |
| `noctua-nf-a12x15.glb` | Y-up（Blender 导出，扇厚沿局部 Y） | `[+π/2, 0, 0]` / `[0.7071068, 0, 0, 0.7071068]` | 顶置水平平面，轴线沿 `±Z`，严格各向同性缩放不拉伸孔距 |
| `noctua-nf-a9x14.glb` | Y-up（Blender 导出，扇厚沿局部 Y） | `[+π/2, 0, 0]` / `[0.7071068, 0, 0, 0.7071068]` | 底置水平平面，轴线沿 `±Z`，严格各向同性缩放不拉伸孔距 |

### 4.4 剖切面与相机同步规则

- 剖切参数 `clip ∈ [0.0, 1.0]` 对应箱体 `X` 坐标 `x_clip = clip × L`；Three.js 世界空间（居中偏移 `-L/2`）中剖切面法向 `(1, 0, 0)`，常数 `(0.5 - clip) × L`。
- 默认透视相机距箱体中心 `distance = max(0.48, hypot(L, W, H) × 1.15)`（单位 `m`），位置 `[0.72d, 0.56d, 0.76d]`，目标 `[0, 0, 0.01]`，`fov = 42°`；`SceneView.tsx` 与 `agent_snapshot.py` 必须锁步一致。

---

## 5. 接口与安装关系合同（Interfaces & Mounting）

### 5.1 A4 三明治空间拓扑与默认定位（S300 Pro `310 × 134 × 205 mm`）

| 组件 | `GeometryManifest` 名称 | 默认 `origin_mm` | 默认 `size_mm`（箱体 `X × Y × Z`） | 安装归属与物理约束 |
|---|---|---|---|---|
| 机箱外包络 | `chassis_shell` | `(0, 0, 0)` | `(310, 134, 205)` | 内部可用净空基准，壁面净空 `≥ 0.5 mm` |
| 左侧板 / 右侧板 | `side_panel_left` / `side_panel_right` | `(0,0,0)` / `(308.5,0,0)` | `(1.5, 134, 205)` | **现状缺陷**：当前放于 `X=0/X=L`（前后壁），实际 S300 Pro 透风侧板位于 **`Y=0` 与 `Y=W`**！Gate 2/3 必须修正侧板法向与位置 |
| A4 中隔板 | `a4_midplane` | `(5, 65.66, 5)` | `(300, 2.0, 195)` | 分隔主板/电源仓与 GPU 仓；顶部/底部留出风扇与 riser 过线空间 |
| Mini-ITX 主板 | `motherboard_tray` | `(132, 8, 18)` | `(170, 2.0, 170)` | 4 孔铜柱安装于中板主板侧；后端距后壁留 I/O 挡板口 |
| PCIe Riser | `pcie_riser` | `(3, 64, 74)` | `(304, 2.0, 8)` | 连接主板 PCIe x16 与 GPU 金手指；Gate 2 须精化实际跨距与弯折净空 |
| CPU 散热器 | `cpu_heatsink` | `(155, 10, 78)` | `(95, 53, 95)` | 底座坐落于主板 LGA1700 区域（`y = 10` 贴合主板面），沿 `+Y` 伸展 `53 mm ≤ 60 mm` |
| GPU（Palit 4060 Ti） | `gpu_heatsink` | `(3, 70, 35)` | `(249.9, 40.1, 123.5)` | 位于 GPU 仓（`y ≥ 70`，越过中板 `67.66`），挡板靠后壁 `X=max` |
| SFX-L PSU | `psu_unit` | `(5, 2, 85)` | `(125, 63, 100)` | 位于前置主板侧电源仓（`x ∈ [5, 130]`，`y ∈ [2, 65]`），与主板（`x ≥ 132`）及 GPU（`y ≥ 70`）保持实测净空 |
| 顶部双 12015 风扇 | `top_fan_1`, `top_fan_2` | `(30, 7, 189)` / `(160, 7, 189)` | `(120, 120, 15)` | 间距 `10 mm`，顶置安装框，孔距 `105 × 105 mm` |
| 底部 9214 风扇 | `bottom_fan_1` | `(109, 21, 2)` | `(92, 92, 14)` | 底置 92 mm 扇位，孔距 `82.5 × 82.5 mm` |

### 5.2 外部接口与对齐合同

所有可接触外部接口必须在 `constraints.interfaces` 与 3D 几何中保持一致：

1. **Front I/O（`x = 0`）**：电源键、USB-C、USB-A 位于前板，不得被前置 PSU 干涉。
2. **主板后置 I/O（`x = L`）**：位于主板侧 `y ≈ 9 mm`、`z ∈ [18, 188] mm`，挡板平面与机箱后壁齐平。
3. **GPU 双槽 PCIe 挡板（`x = L`）**：`y ∈ [gpu.y, gpu.y + gpu_thickness]`，`z ∈ [gpu.z, gpu.z + gpu_height]`，2-slot 对齐后板扩展槽；**合同要求**（Gate 2）：当 GPU 长度不足以贯通至 `x = L` 时，应从后壁 `x = L` 反向定位（挡板锁紧在后壁 `x = L - 2`），而非从前壁 `x = 3` 开始导致挡板悬空于机箱内部！
4. **PSU 后置 IEC C14 电源接口（`x = L`）**：S300 Pro 前置电源通过机内 AC 延长线引至后壁面板插座。**现状缺陷（必须在 Gate 1 修复）**：`GeometryBuilder` 中 `psu_unit` 占用 `(length=125, height=63, width=100)`，而 `agent_snapshot.py` 的 `psu_iec_inlet` 与 `SceneView.tsx` 的 `RearInterface` 却使用了 `y = psu.y + psu_width_mm (100)`、`z = psu.z + psu_height_mm (63)`，轴序与实体不一致。

### 5.3 禁止静默改写越界输入

- **现状缺陷**：`GeometryBuilder.manifest()` 中的 `fit_box()` 会把超出机箱范围的坐标/尺寸静默 clamp 到 `[2, limit - 2]`，导致用户或 Agent 传入越界坐标时被静默“自动修好”，逃过装配碰撞/越界拦截。
- **合同要求（Gate 1）**：`GeometryBuilder` 必须保留用户请求的原始位置与尺寸供 `validate_manifest()` 检验；超出机箱可用净空的方案必须直接返回 `valid: false`（HTTP 422），禁止静默 clamp。

---

## 6. SMLib 装配与求交检查合同（SMLib Assembly Contract）

### 6.1 运行内核与环境约束

- **首选且生产强制内核**：NVIDIA SMLib，通过 `usd_brep` Python 包调用（`a700` 基线为 CPython `3.12.13` + `usd-brep 2.0.0`）。
- **环境变量**：`THERMOITX_COLLISION_KERNEL` 支持：
  - `smlib`（生产强制）：必须使用 `nvidia-smlib`。若 `usd_brep` 导入失败或布尔求交抛错，**必须直接返回失败/不可用（HTTP 503 或 `valid: false` 且显式 `kernel_error`）**，严禁静默降级为 `analytic-aabb` 仍返回 `valid: true`（当前代码会静默回退，列为 Gate 1 必改项）。
  - `auto`（开发环境）：优先 `nvidia-smlib`，未安装 `usd_brep` 时回退 `analytic-aabb` 并在报告中明确标注 `kernel: "analytic-aabb"`。
  - `aabb`（仅单元测试对照）：强制解析盒求交。

### 6.2 校验规则与分级

1. **包络包容性检查（`kind: "containment"`）**：
   - 以 `chassis_shell` 为有效外包络，每个实体件在 `x / y / z` 三轴与外壳内壁的最小距离必须 `≥ clearance_mm`（默认 `0.5 mm`）。
   - 若小于阈值，记录 `{kind, part, axis, clearance_mm, required_mm, message}`。
2. **实体干涉检查（`kind: "intersection"`）**：
   - 检查集合：当前 `_PHYSICAL_PARTS` 为 8 件（`motherboard_tray`, `pcie_riser`, `cpu_heatsink`, `gpu_heatsink`, `psu_unit`, `top_fan_1`, `top_fan_2`, `bottom_fan_1`）；Gate 2 须纳入 `a4_midplane`（并显式建模 riser 过孔豁免规则）及线缆弯折保留区。
   - 允许嵌套对（`_NESTED`）：`(cpu_heat_source, cpu_heatsink)`、`(gpu_heat_source, gpu_heatsink)`、`(psu_heat_source, psu_unit)`。
   - 重叠体积 `volume_mm3 > 0`（超过容差 `tolerance_mm`）即判定硬干涉，记录 `{kind, parts, volume_mm3, aabb_volume_mm3, kernel_volume_mm3, depth_mm, message}`。
3. **求解前置硬门禁**：
   - `POST /api/simulations` 必须先执行 `validate_manifest()`；当 `valid === false` 时必须返回 **`HTTP 422 Unprocessable Entity`**，响应体包含完整 `assembly` 报告，绝不允许将碰撞方案推入队列或 OpenFOAM。

### 6.3 求交精度演进（诚实区分当前阶段与目标阶段）

| 阶段 | 求交几何对象 | 说明 | 对应门禁 |
|---|---|---|---|
| **Stage A（当前已上线）** | `GeometryManifest` 轴对齐包络盒 → `usd_brep.primitives.create_box` → `boolean_intersection` | 已在 `a700` 验证 `usd-brep 2.0.0` 调用与体积测量，但本质仍是包络盒 BRep 求交，且未检 `a4_midplane` | Gate 0 基线 |
| **Stage B（目标成品）** | 真实 STEP/BRep 实体（Noctua STEP、Palit Cover/Backplate STP、参数化 BRep 实体）+ 最小净空距离计算 | 区分 `hard_interference`（阻断 422）与 `clearance_warning`（净空预警）；支持非轴对齐特征（风扇圆框倒角、散热鳍片、提手/接口避让） | Gate 2 强制 |

---

## 7. OpenFOAM 热仿真合同（Thermal Simulation Contract）

### 7.1 输入合同（`SimulationRequest`）

所有仿真输入通过严格 Pydantic Schema 校验（`extra="forbid"`）：

| 字段组 | 关键字段与范围 | 首版默认值 | 输入生效状态（As-Is vs To-Be） |
|---|---|---|---|
| `chassis` | `length_mm [220,450]`、`width_mm [90,250]`、`height_mm [130,320]`、`side_panel_open_area [0,0.9]`、`cpu_duct (bool)` | `310 / 134 / 205 / 0.42 / true` | **差距**：`side_panel_open_area` 与 `cpu_duct` 目前未写入 OpenFOAM 字典；Gate 3 必须全部真实生效 |
| `thermal` | `cpu_watts [45,120]`、`gpu_watts [150,320]`、`psu_watts [0,150]`、`ambient_c [-20,60]` | `85 / 160 / 45 / 25` | **差距**：`schemas.py` 当前默认 `gpu_watts=250`，与前端/文档 `160 W`（Palit 4060 Ti TDP）不一致；Gate 1 统一为 `160 W` |
| `hardware` | 具名尺寸、位置、`cpu_fan_rpm [800,3000]`、`top_fans[2]`、`bottom_fans[1]`（每扇 `rpm [800,2200]`、`direction: exhaust\|intake`、`enabled: bool`） | 见第 2.1/5.1 节 | **差距**：`cpu_fan_rpm` 当前未写入 `fvOptions`；Gate 3 必须驱动 CPU 下压风道动量源 |
| 求解控制 | `max_steps`（高上限安全保护，默认 `5000`，高精档最高 `10000`，以达标 `eps` 提前收敛退出为主）、`refinement_level [1,4]`、`convergence_profile ("standard" \| "high")` | `5000 / 2 / "standard"` | 控制 `controlDict.endTime`、`fvSolution.residualControl`、`snappyHexMesh` 加密等级与单 Socket 阶梯并行核数 |

### 7.2 物理模型与边界条件合同

- **求解器栈**：OpenFOAM v2412 `buoyantSimpleFoam`，`heRhoThermo` + `perfectGas` + `sensibleEnthalpy`，`RAS kOmegaSST`，`g = (0, 0, -9.81) m/s²`。
- **关键物理缺陷与 Gate 3 硬改造要求**：
  - **As-Is 缺陷**：当前 `case_generator.py` 将 `blockMesh` 的 6 个外表面全部合并为 `walls { type noSlip; }` 且 `T` 为 `zeroGradient`（完全封闭绝热盒），没有任何开放进/出风口或多孔侧板边界，导致注入机箱的热量（`85 + 160 + 45 = 290 W`）无法通过物理边界排出，热力学上不守恒。
  - **To-Be 合同（Gate 3）**：
    1. 将机箱外边界按物理功能拆分为独立 patch：`side_panel_mb`（`y=0`）、`side_panel_gpu`（`y=W`）、`top_exhaust_openings`（`z=H` 对应双 120 扇孔）、`bottom_intake_opening`（`z=0` 对应 92 扇孔）、`solid_walls`（其余封闭面板）。
    2. 开放/透风边界配置真实可出入流条件（如 `pressureInletOutletVelocity`、`totalPressure` / 多孔阻力压降与 `inletOutlet` 环境温度 `ambient_c + 273.15 K`），并与 `side_panel_open_area` 参数挂钩。
    3. 风扇优先基于 Noctua 实测规格（NF-A12x15 / NF-A9x14 最大风量与静压）建立单调合理的动量/压升模型（Gate 3 先实现方向+转速+开孔联动与能量守恒，Gate 5 升级完整 PQ 曲线与散热器多孔阻力 `darcyForchheimer`）。
    4. 物理实体阻挡：`cpu`、`gpu`、`psu`、`motherboard`、`a4_midplane` 需在流体网格中形成真实流动阻隔或多孔鳍片区，禁止气流毫无阻碍地穿透实心电源与主板。

### 7.3 网格生成与质量门禁（Mesh）

- **生产流水线**：`blockMesh` → `snappyHexMesh -overwrite`（`THERMOITX_MESH_MODE=snappy`）→ `checkMesh` → `topoSet` → `buoyantSimpleFoam`。
- **强制网格质量门槛（Gate 3 自动断言）**：
  1. `checkMesh` 返回码为 0，负体积单元数 `= 0`，`maxNonOrtho ≤ 65`（或在 `fvSolution` 中开启匹配的非正交修正 `nNonOrthogonalCorrectors ≥ 1`）。
  2. 每个已启用的 `cellZone`（`cpu_heat_source`、`gpu_heat_source`、`psu_heat_source` 及已启用风扇区）单元数必须 `> 0`，并在 `case` 日志中显式记录各区单元数与体积；若任一源区为 0 单元，直接终止算例并返回 `mesh_failed`。
  3. 移除当前 `runner.py` 中遇到 `Bad token` 盲目删网格重试一次却不查根因的脆弱做法，记录完整 `blockMesh.log`、`snappyHexMesh.log`、`checkMesh.log`、`topoSet.log`、`solver.log`。

### 7.4 收敛判定合同（Convergence & `eps`）

> **概念说明**：“未收敛”专指稳态热流体求解（`buoyantSimpleFoam` SIMPLE 迭代）在达到最大迭代保护步数前，流场与温度场的代数方程残差仍未降到收敛阈值 `eps` 以下，或物理场出现震荡/发散。

- **监控指标**：每步解析 `p_rgh`（continuity）、`h/T`（temperature/energy）、`U`（velocity）残差并通过 `GET /api/tasks/{task_id}` 实时上报，同时追踪 CPU/GPU 区域温度随迭代步的漂移量 `ΔT`。
- **最小收敛阈值 `eps` 与退出准则（基于 `a700` EPYC 9654 算力，精度为主，同时满足）**：
  1. **精确默认档（`standard`，默认）**：`p_rgh ≤ 1e-4`、`U ≤ 1e-4`、**`h / T ≤ 1e-5`**、`k, omega ≤ 1e-4`；最近 100 步 `|ΔT_cpu_max| < 0.05 °C` 且 `|ΔT_gpu_max| < 0.05 °C`；质量守恒误差 `< 1%`，能量守恒误差 `< 5%`；保护步数上限 `max_steps = 5000`。
  2. **高精标定档（`high`，用于 L3/L4 校验）**：`p_rgh ≤ 1e-5`、`U ≤ 1e-5`、**`h / T ≤ 1e-6`**、`k, omega ≤ 1e-5`；最近 100 步 `|ΔT| < 0.02 °C`；质量守恒误差 `< 0.5%`，能量守恒误差 `< 2%`；保护步数上限 `max_steps = 10000`。
  3. **物理合理性**：全程无 `NaN`/`Inf`，且 `T_min ≥ ambient_c - 1 °C`。
- **算力、单 Socket 并行阶梯与硬内存约束（针对 `a700` 62 GiB / 0 Swap）**：
  - **超时与熔断**：`a700` 单次真实求解**不设墙钟短超时**，仅保留数值发散熔断（残差 `> 1e3` 或出现 `NaN`/`Floating point exception` 立即中止）与 `max_steps` 保护上限。
  - **硬内存上限与并发锁**：OpenFOAM 容器启动强制施加 `--memory 38g --memory-swap 38g`（可通过 `RIGSTUDIO_OPENFOAM_MEMORY` 调整，默认 `38g`），且生产模式同一时刻最多允许 **1 个** OpenFOAM 任务执行（其余排队），防止 62 GiB 无 Swap 主机 OOM。
  - **单 Socket NUMA 并行阶梯**（严格绑单 NUMA 物理核如 `--cpuset-cpus=0-95`，禁 SMT，目标 `~30k–50k cells/rank`）：
    - `L1`（`~20 万–50 万` cells）：`16` 核（预估 `4–7 GiB`）
    - `L2`（默认，`~60 万–150 万` cells）：`32` 核（预估 `8–15 GiB`）
    - `L3`（`~150 万–350 万` cells）：`64` 核（预估 `16–26 GiB`）
    - `L4`（上限，`~350 万–600 万` cells）：`96` 核占满单 Socket（预估 `28–38 GiB`，受 `38g` 硬内存保护）
- **未达 `eps`（未收敛）处理**：
  - 若触发发散熔断：立即终止并标为 `status = "failed"`（`stage = "solver_diverged"`）。
  - 若跑满 `max_steps` 仍未达到 `eps`：标为 `status = "failed"`（`stage = "unconverged"`，`converged = false`），同时完整保留算例目录、日志与诊断场文件以便排错，绝不作为合格稳态成品放行。

### 7.5 结果载荷与后处理合同（Results）

- `GET /api/tasks/{task_id}/results` 仅在任务 `succeeded` 时返回 `200`（未完成返回 `409`）。
- `summary` 必须包含：`cpu_avg_c`、`cpu_max_c`、`gpu_avg_c`、`gpu_max_c`、`enclosure_avg_c`、`mean_speed_mps`、`solver`、`case_dir`、`mesh_cells`、`iterations`、`converged`、`temperature_unit: "C"`、`speed_unit: "m/s"`；Gate 1/3 新增强制溯源字段：`result_kind`（`"openfoam_real"` | `"synthetic_demo"`）、`mesh_mode`、`energy_balance_err`、`mass_balance_err`、`git_commit`。
- **必须修复的现有后处理缺陷（Gate 1 & Gate 3）**：
  1. `PostProcessor.process()` 绝不允许在 `_try_openfoam()` 异常或读不到 `T`/`U` 时静默回退到 `_synthetic(case, solver)` 并冒充 `solver="buoyantSimpleFoam"`！
  2. `_region_mean` / `_region_max` 绝不允许在热源区域选中 0 个单元时返回硬编码 `ambient_c + 45 / 60 / 55 / 72`！
  3. `_polydata_lines` 与流线采样绝不允许把单点 `values[0]` 写给所有流线顶点，必须按每个流线点插值真实的局部温度 `T(x,y,z)`。

### 7.6 失败状态机与禁止假结果机制

- 任务状态枚举：`queued` → `running` → `succeeded` | `failed`。
- 失败时必须保留完整算例目录与日志，且在 `TaskStatus` 中填充结构化 `error`（含失败阶段 `stage`：`assembly_validation` | `case_generation` | `mesh` | `solver` | `timeout` | `postprocess` | `queue`）与日志尾部诊断摘要。
- **反假结果硬开关**：
  - 生产部署固定 `THERMOITX_DEMO_MODE=0`。
  - 当 `THERMOITX_DEMO_MODE=0` 时，若 OpenFOAM 不可用、容器启动失败或 PyVista 读取失败，任务必须进入 `failed`，**绝对禁止**调用 `_run_demo()` 或 `_synthetic()`。
  - 仅当本地开发/CI 显式设置 `THERMOITX_DEMO_MODE=1` 时，才允许执行 `synthetic-demo`，且响应中 `solver` 固定为 `"synthetic-demo"`、`result_kind` 固定为 `"synthetic_demo"`，前端必须显示显著的 `SYNTHETIC DEMO — NOT OPENFOAM` 标识。

---

## 8. Agent API 与无浏览器工作流合同

### 8.1 协议版本与发现端点

- 协议版本：`rigstudio.agent/v1`
- 发现入口：`GET /api/agent/capabilities`，返回协议版本、坐标系、单位和全部端点清单。

### 8.2 核心端点契约

| 端点 | 方法 | 语义与副作用 | 关键合同要求 |
|---|---|---|---|
| `/api/agent/capabilities` | `GET` | 无副作用，发现接口能力 | 返回 `schema_version`、`coordinate_system`、`endpoints`、`units` |
| `/api/agent/current` | `GET` | 读取当前持久化的设计上下文 | 返回完整 `AgentSnapshot`（`snapshot_id`, `revision`, `created_at`, `source="current"`, `coordinate_system`, `scheme`, `geometry`, `assembly`, `assets`, `constraints`, `view`, `render`） |
| `/api/agent/current` | `PUT` | 更新并持久化当前设计 | 原子写入 `THERMOITX_DATA_DIR/agent-current.json`，`revision` 单调递增。**Gate 4 必须增加乐观并发控制**（`expected_revision` 或 `If-Match` 头），版本冲突返回 `HTTP 409`，避免浏览器 350 ms 防抖同步覆盖 Agent 写入 |
| `/api/agent/preview` | `POST` | 无副作用预览提案设计 | 严格校验 `AgentDesign`，返回 `source="preview"` 的 `AgentSnapshot`（含实时 SMLib `assembly`），不修改 `current` 也不改 `revision` |
| `/api/agent/current/render.svg` | `GET` | 渲染当前设计等轴测 SVG | `Content-Type: image/svg+xml`，`Cache-Control: no-store`，`1200×760`，内嵌 `<metadata>` 精确几何与装配 JSON，抬头标明 `ASSEMBLY OK / BLOCKED` 与 `kernel` |
| `/api/agent/render.svg` | `POST` | 渲染任意提案设计 SVG | 同上，无副作用 |
| `/api/agent/current/assembly` | `GET` | 对当前设计执行 SMLib 校验 | 返回完整装配报告（`valid`, `kernel`, `requested_kernel`, `clearance_requirement_mm`, `checked_parts`, `issues`） |
| `/api/agent/assembly` | `POST` | 对提案设计执行 SMLib 校验 | 无需浏览器、不触发 CFD，直接返回装配报告 |
| `/api/simulations` | `POST` | 提交真实热仿真 | 先运行 SMLib 校验（不通过返回 `422`），通过返回 `202 Accepted` + `task_id` |
| `/api/tasks/{task_id}` | `GET` | 查询仿真进度、残差与状态 | 返回 `TaskStatus`（含 `residuals[]`、`error`） |
| `/api/tasks/{task_id}/results` | `GET` | 读取最终仿真结果 | 仅 `succeeded` 返回 `200`，否则 `409`（未完成）或 `404` |
| `/api/health` | `GET` | 服务与引擎健康检查 | Gate 1/4 扩展返回 `status`, `mode`, `collision_kernel`, `smlib_ready`, `openfoam_ready`, `demo_mode`, `mesh_mode`, `git_commit` |

### 8.3 Revision 与多写者同步规则

- 浏览器编辑态通过防抖同步到 `PUT /api/agent/current` 时，必须携带其最近一次读取的 `revision`；若后端 `revision` 已被 Agent 更新，前端应提示或拉取最新状态，**不得静默覆写 Agent 的修改**。
- Agent 修改布局的标准流程：
  1. `GET /api/agent/current` 获取当前 `revision` 与 `scheme`；
  2. `POST /api/agent/assembly` 或 `POST /api/agent/preview` + `POST /api/agent/render.svg` 本地验证无干涉与几何合理；
  3. `PUT /api/agent/current`（带 `expected_revision`）提交更新；
  4. `POST /api/simulations` 提交 OpenFOAM 求解并轮询 `/api/tasks/{task_id}` 直至 `succeeded` 或 `failed`。

### 8.4 无浏览器 CLI 桥接（`tools/rigstudio_agent.py`）

- 保持**零外部依赖**（仅 Python 3 标准库），支持 `--base-url` 与 `RIGSTUDIO_URL`（默认 `https://rigstudio.shouss.top`）。
- 写操作凭据通过环境变量 `RIGSTUDIO_TOKEN`（Sentri 签发的 `sat_...` Scoped Access Token）以 `Authorization: Bearer <token>` 传递，绝不依赖浏览器 Cookie。
- 已有子命令：`capabilities`、`current`、`inspect`、`render`、`preview`。
- **Gate 4 补齐子命令**：`assembly`、`apply`（`PUT` + `--expected-revision`）、`simulate`、`status`、`results`，确保命令行 Agent 无需手写 `curl` 即可完成全流程。

### 8.5 公网写操作鉴权合同（接入 `auth.shouss.top` / Sentri）

参考本机 `S-entri` 仓库（`deploy/ha/README.md`、`docs/idp-ha-design.md`、`docs/session-api.md`），RigStudio 复用统一身份中心 **`https://auth.shouss.top`**，不自建账号密码库：

1. **受保护接口边界**：
   - **写操作 / 算力入口（强制鉴权）**：`PUT /api/agent/current`、`POST /api/simulations`（及后续任何修改状态或触发算力的端点）。
   - **只读与无副作用接口**：`GET /api/health`、`GET /api/agent/capabilities`、`GET /api/agent/current`、`GET /api/agent/current/assembly`、`GET /api/agent/current/render.svg`、`POST /api/agent/preview`、`POST /api/agent/assembly`、`POST /api/agent/render.svg`、`GET /api/tasks/{id}`、`GET /api/tasks/{id}/results` 可按部署策略开放只读或全站受控。
2. **双通道身份验证（浏览器 SSO + 无浏览器 Agent）**：
   - **浏览器通道（ForwardAuth）**：前置反代（Caddy）配置 Sentri `forward_auth`（主备自动 failover 至 Primary/Standby 的 `/auth/verify`），入口先清除客户端伪造的 `Remote-User` / `Remote-Sub` / `Remote-Auth-Level`，校验通过后注入真实身份头，并在转发上游前剥离 `sentri_session` Cookie（防上游泄露 T9）。RigStudio API **仅在请求来自可信反代（`RIGSTUDIO_TRUSTED_PROXIES`）时**接受 `Remote-User` / `Remote-Sub` / `Remote-Auth-Level`。
   - **无浏览器 Agent / CLI 通道（Scoped Access Token）**：通过 Sentri `sentri-admin token issue` 或 OAuth2 Device Flow 签发 `sat_...` 令牌（`aud = "rigstudio"`，`scopes` 如 `rigstudio:write`、`rigstudio:simulate`）。RigStudio 后端调用 Sentri `GET /auth/session`（支持逗号分隔的主备多端点 failover：`RIGSTUDIO_SENTRI_ENDPOINTS`）校验 `Authorization: Bearer sat_...`，严格检查 `aud == "rigstudio"` 与所需 `scope`。
3. **Fail-Closed 安全不变量**：
   - 写操作在 Sentri 返回 `401` / `403` 或全部认证端点不可达（`503`）时必须严格拒绝（Fail-Closed），绝不静默放行。
   - 仅本地开发/单元测试允许显式关闭鉴权（`RIGSTUDIO_AUTH_MODE=disabled`）；生产部署固定 `RIGSTUDIO_AUTH_MODE=sentri`。

---

## 9. 前端视觉与 UX 验收合同

### 9.1 3D 场景视觉验收标准

1. **几何真实与无穿模**：
   - S300 Pro 外壳、Mini-ITX 主板、AXP90-X53、Palit RTX 4060 Ti、SFX-L PSU、顶置双 Noctua NF-A12x15、底置 Noctua NF-A9x14 全部可见、材质层次分明（散热鳍片/热管/风扇叶片/背板/后置接口清晰可辨）。
   - 无部件翻面、无漂浮、无错误缩放、无肉眼可见的部件穿模或穿出机箱外框。
   - 顶/底风扇严格位于机箱水平面内，GPU 双槽挡板与主板 I/O 挡板齐平于机箱后壁 `X=L`。
2. **坐标与剖切体验**：
   - 半透明线框准确标示 `310 × 134 × 205 mm` 机箱基准，`X/Y/Z` 轴标清晰。
   - `CLIP X` 滑块从 `0%` 到 `100%` 平滑剖切流场并可检查内部风道。
3. **CFD 场可视化**：
   - 流线颜色严格按每个点的真实局部温度映射到温度色标，色标上下限与 `streamlines.temperature_range_c` 一致。
   - 等温面清晰叠加在对应空间位置，切换 `LAYOUT` / `CFD FIELD` 不丢失相机控制。

### 9.2 信息透明与防误导 UI 合同

- **禁止静态假状态**：顶栏 `ENGINE READY` 必须由真实 `/api/health` 轮询驱动，异常时明确显示 `ENGINE OFFLINE` 或 `OPENFOAM UNAVAILABLE`。
- **装配状态联动**：顶栏实时显示 `ASSEMBLY VALID`（或 `N COLLISION(S)`）及当前内核名称（`nvidia-smlib`）；当 `assembly.valid === false` 时禁用运行按钮并列出具体碰撞零件与干涉体积。
- **求解结果诚信展示**：
  - `result_kind === "synthetic_demo"` 时必须展示显著警告徽标，防止演示数据被误认成 OpenFOAM 结果。
  - `converged === false` 时必须显示 `Unconverged (max steps reached)` 警告，禁止显示为 `Converged field`。
  - 展示残差曲线/最新残差、网格单元数、迭代步数、求解器名、CPU/GPU 均值与峰值温度、平均流速及方案快照对比（Δ GPU-CPU）。

### 9.3 视觉验收执行方式

- **自动化检查**：在公网 URL 上使用无头浏览器验证页面 HTTP 200、7 个 `/models/*.glb` 全部 HTTP 200、Console 0 Error、顶栏文本包含 `ASSEMBLY VALID`，并截取至少 4 个固定视角（默认等轴测、后置 I/O 视角、剖切视角、CFD 流线视角）。
- **人类视觉复核**：每次涉及模型资产、坐标系或渲染器改动的发布，由人类复核上述 4 张截图后方可宣布视觉验收通过。

---

## 10. 公网部署与运维合同（Public Deployment & Operations）

### 10.1 生产运行拓扑（`a700`）

| 组件 | 生产配置要求 |
|---|---|
| 公网入口 | `https://rigstudio.shouss.top`（HTTPS TLS，反向代理前端静态构建产物与 `/api/*`） |
| API 进程 | systemd 服务 `thermoitx-api`（`active`），运行于 `.venv312`（CPython `3.12.13` + `usd-brep 2.0.0`） |
| 关键环境变量 | `THERMOITX_COLLISION_KERNEL=smlib`、`THERMOITX_DEMO_MODE=0`、`THERMOITX_MESH_MODE=snappy`、`THERMOITX_OPENFOAM_IMAGE=openeuler/openfoam:2412-oe2403sp1`、`THERMOITX_DATA_DIR=<local-disk-path>`、`RIGSTUDIO_AUTH_MODE=sentri`、`RIGSTUDIO_SENTRI_ENDPOINTS=<primary,standby>`、`RIGSTUDIO_OPENFOAM_MEMORY=38g`、`RIGSTUDIO_OPENFOAM_CPUSET=0-95` |
| 求解执行层 | OpenFOAM v2412 Docker 容器（隔离权限 `--user uid:gid`、`--memory 38g --memory-swap 38g` 硬内存限制、单 NUMA `--cpuset-cpus` 绑定单 Socket 最多 96 物理核、单任务排队防 OOM、算例写入本地盘 `/dev/sda1` 避开 97% 满的 NFS `/home`）；**大内存备选主机**：若 Gate 3–5 高精网格压测出现明显内存瓶颈（mem-bound / 逼近 38 GiB 上限），求解部署无缝迁移至 **`m701`（500 GiB RAM + Intel Xeon Gold 5418Y）** |
| 任务持久化与恢复 | 任务记录与原始请求持久化于 `THERMOITX_DATA_DIR/tasks/*.json`（及可选 Redis/Celery）；API 启动自动触发 `recover_incomplete_tasks` 恢复未完成任务 |
| 设计状态持久化 | `THERMOITX_DATA_DIR/agent-current.json` 原子写入，服务重启不丢失最新布局与 `revision` |

### 10.2 发布与健康验收规程

每次部署更新至 `a700` 后，必须按顺序通过以下验证方可放行：

1. `systemctl is-active thermoitx-api` 返回 `active`；
2. 远程 `pytest` 全量通过（不得低于基线 `12 passed`，且随 Gate 递增）；
3. 公网 `GET https://rigstudio.shouss.top/api/health` 返回 `200` 且报告 `smlib_ready: true`、`openfoam_ready: true`、`demo_mode: false`；
4. 公网 `GET https://rigstudio.shouss.top/api/agent/current/assembly` 返回 `kernel: "nvidia-smlib"`、`valid: true`；
5. 公网 `GET https://rigstudio.shouss.top/api/agent/current/render.svg` 返回 `200` + `image/svg+xml`；
6. 公网页面 `https://rigstudio.shouss.top/` 无报错加载，全部 `.glb` 返回 `200`，页面显示 `ASSEMBLY VALID`。

---

## 11. 版本交付门禁（Release Gates 0–5）

每个 Gate 必须满足全部退出条件并提供第 12 章对应证据，**禁止跳 Gate 堆功能**。

| Gate | 名称 | 核心交付内容 | 强制退出条件（Exit Criteria） |
|---|---|---|---|
| **Gate 0** | **合同冻结与基线确认** | 合入 `docs/product-contract.md`；确认仓库主线（`1f8d7be`）与 `a700` 线上基线 | 合同文档获用户确认；无运行时代码漂移；基线（`CPython 3.12.13` / `usd-brep 2.0.0` / `nvidia-smlib` / `valid=true` / `12 passed` / 公网 `ASSEMBLY VALID`）保持绿灯 |
| **Gate 1** | **单一真源与反假结果止血** | 消灭静默假结果与已知合同违背：禁止 `DEMO_MODE=0` 静默回退 demo 或 `_synthetic`；禁止 `smlib` 静默降级 `aabb`；禁止 `fit_box` 静默吞掉越界；统一 `gpu_watts=160`、PSU 接口轴序、资产 `source/fidelity` 诚实标注；扩展 `/api/health` | 负例单测全绿（OpenFOAM 缺失/后处理失败/源区空单元均显式 `failed`；越界坐标返回 `422`；`smlib` 缺失在 `KERNEL=smlib` 下不静默降级）；回归测试全部通过 |
| **Gate 2** | **S300 Pro 真实可装机 CAD 与 SMLib 实体求交** | 补齐全部 7 类核心组件 + `a4_midplane` + `pcie_riser` 资产清单（含 SHA-256、`fidelity`、来源 URL）；统一前后端变换矩阵与全量 STL 导出；修正侧板位于 `Y=0/Y=W` 与 GPU 后壁对齐；升级 SMLib 对真实 BRep 实体求交与净空检查 | 资产审计脚本 100% 通过；SMLib 真实实体正/负例（合法装机、GPU-PSU 碰撞、风扇干涉、超限高散热器）全部准确判定；公网多视角无穿模 |
| **Gate 3** | **OpenFOAM 真实可信稳态热仿真闭环** | 替换绝热密闭盒为真实开孔/多孔侧板与顶底风道边界；接通 `side_panel_open_area`、`cpu_duct`、`cpu_fan_rpm`；接入 `checkMesh` 质量与非空源区门禁；修复流线局部温度插值；落地收敛与质量/能量守恒校验 | `a700` 上默认配置跑通真实 `snappyHexMesh + buoyantSimpleFoam`；`result_kind="openfoam_real"`；至少 3 组敏感性实验（改 CPU/GPU 功耗、改风扇 RPM、翻转风扇方向）显示物理合理的单调变化与能量守恒记录 |
| **Gate 4** | **无浏览器 Agent 全闭环与前端/公网验收** | `PUT /api/agent/current` 乐观锁（`expected_revision` / `409`）；`tools/rigstudio_agent.py` 补齐 `assembly/apply/simulate/status/results`；前端绑定真实 `/api/health`、内核与收敛状态并消灭静态误导；公网端到端压测与视觉验收 | 纯 CLI/HTTP Agent 无浏览器完成“读取 → 改方案 → 求交拦截与修复 → 更新 current → 提交 OpenFOAM → 读真实结果 → 导 SVG”；公网 4 视角截图经自动化与人类验收通过 |
| **Gate 5** | **物理保真升级与 v1.0 成品发布** | 引入真实 Noctua 风扇 PQ 曲线与散热器多孔阻力校准（评估固体区/共轭传热演进路径）；重启恢复演练、故障注入与完整归档；发布 `v1.0.0` | 故障恢复演练（求解中断重启自动续跑、磁盘保留诊断日志）通过；全部 Gate 0–5 证据包归档完备；公网稳定运行验收通过 |

---

## 12. 防止半成品的证据清单（Anti-Half-Baked Evidence Checklist）

任何里程碑宣称完成时，**不能只给口头结论或截图**，必须同步提供下表列出的机器可验证证据。凡命中“禁止信号”即视为**验收不通过**。

| 检查维度 | 禁止信号（Red Flags — 命中即打回） | 必交证据（Mandatory Proof Artifacts） | 验证方式 / 命令示例 |
|---|---|---|---|
| **1. 资产与保真度** | 把参数化重建写为 `manufacturer_cad`；Noctua 仍标 `blender-parametric`；缺少来源 URL 或 SHA-256；前端与 CFD 旋转/缩放不一致 | 资产清单元数据 JSON、所有 `.glb` 与上游归档的 `sha256sum`、`ATTRIBUTION.md` 对照表、前后端变换一致性单测报告 | 校验 `GET /api/agent/current` 中 `assets[]` 字段与 `component_assets.json` 哈希一致 |
| **2. 装配与 SMLib 求交** | `kernel` 返回 `analytic-aabb` 却宣称 SMLib 生效；越界坐标被 `fit_box` 静默修成 `valid=true`；只测了合法案例没测非法碰撞 | ① 公网 `GET /api/agent/current/assembly` 原始 JSON（`kernel="nvidia-smlib", valid=true`）；② 故意构造碰撞/越界调用 `POST /api/agent/assembly` 与 `POST /api/simulations` 返回 `valid=false` 及 `HTTP 422` 原始响应 | `curl -s https://rigstudio.shouss.top/api/agent/current/assembly` + 负例 `POST /api/simulations` 断言 `422` |
| **3. OpenFOAM 真实求解** | `THERMOITX_DEMO_MODE=1` 充当生产验收；`_try_openfoam` 报错后静默返回 `_synthetic` 且 `solver="buoyantSimpleFoam"`；流线温度全是同一个常数；热源区 0 单元返回硬编码温度；改功耗/改风向结果不变 | ① 算例目录 `simulation_request.json`、`run_config.json`、`component_assets.json`、`checkMesh.log`、`solver.log`、`thermoitx-result.json`；② 网格数、残差收敛曲线、质量/能量守恒误差；③ ≥3 组参数敏感性对比表（基准 vs 增功耗 vs 改风向） | 检查 `solver.log` 含 `buoyantSimpleFoam` 迭代记录与网格数；验证 `streamlines.lines` 内温度点沿流线真实变化（方差 `> 0`） |
| **4. 失败状态诚实性** | 制造故障时服务返回 `200` 假结果，或错误被吞掉导致前端一直卡在 `running` | 故障注入测试记录（OpenFOAM 不可用、坏网格、超时、后处理缺场）均明确落入 `status="failed"` 并携带结构化 `error` | 自动化单测与远程故障演练日志 |
| **5. Agent 无浏览器闭环** | 必须打开浏览器才能检查布局/碰撞/渲染；`PUT /api/agent/current` 无版本冲突保护被浏览器覆盖 | 完整无浏览器终端执行记录（`tools/rigstudio_agent.py` 或 `curl`）：`capabilities → current → preview → assembly → render.svg → apply → simulate → status → results`，加并发写 `409` 单测 | 审阅 CLI stdout/stderr、生成的 `scene.svg` 内 `<metadata>` JSON |
| **6. 前端与公网部署** | 仅在 `localhost` 截图；顶栏 `ENGINE READY` 为静态写死文案；公网 `.glb` 404 或 Console 报错；服务重启后任务丢失 | ① `systemctl status thermoitx-api`；② 公网 `/api/health` 与全部 `/models/*.glb` HTTP 200 记录；③ 远程 `pytest` 全绿日志；④ 公网 4 视角截图（等轴测/后置 I/O/剖切/CFD）与 0 Console Error 报告；⑤ API 重启恢复任务测试记录 | 远程检查命令 + 无头浏览器校验报告 + 人类截图签字 |

---

## 13. 已定稿决策记录（Gate 0 Locked）

1. **品牌统一**：对外 UI、API 与文档统一更名为 **RigStudio**（运维层保留 `thermoitx-api` / `THERMOITX_*` 兼容别名）。
2. **无原厂 STEP 零件保真度**：采用官方图纸 + 实测包络约束的高精参数化重建，诚实标注 `parametric_reconstruction`。
3. **`a700` 算力、硬内存上限与 `m701` 备选迁移**：`a700` 实测硬件 `2 × AMD EPYC 9654`（96 核/Socket）+ `62 GiB RAM`（0 Swap）；单次真实求解无短超时、精度为主；容器层硬约束 `--memory 38g --memory-swap 38g` 与单并发求解防 OOM；后续并行上限绑定单 Socket（`16/32/64/96` 阶梯，绑单 NUMA 物理核），算例目录迁本地盘避开 97% 满的 NFS `/home`。若后续高精网格出现严重 mem-bound，切换部署至 **`m701`（500 GiB RAM + Xeon Gold 5418Y）**。
4. **最小收敛阈值 `eps`**：默认 `standard` 档（`p/U ≤ 1e-4`、`h/T ≤ 1e-5`、100 步 `|ΔT| < 0.05 °C`、`max_steps = 5000`），另设 `high` 标定档（`h/T ≤ 1e-6`、`max_steps = 10000`）；未达 `eps` 或发散标 `failed` 并完整保留诊断场。
5. **公网写鉴权**：统一接入 `auth.shouss.top`（Sentri ForwardAuth + `sat_...` Scoped Access Token via `GET /auth/session`，Fail-Closed）。
6. **执行编排**：单兵先行快速收口 **Gate 1**，底座契约锁死后在 **Gate 2–4** 按专业线评估启用 `/swarm` 并行推进。
