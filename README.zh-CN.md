# Orcanvas

**[ORCA](https://www.faccts.de/orca/) 6 和 7 的桌面图形界面：看结果、写输入、跑计算——在本机、WSL 或超算上。**

[English](README.md) · [入门教程](docs/guide/tutorial.zh-CN.md) · [上手指南](docs/guide/README.zh-CN.md) · [示例](examples/README.md) · [更新记录](CHANGELOG.md)

![Orcanvas 显示苯的红外光谱](docs/screenshots/overview.png)

> Orcanvas 与 ORCA 开发团队（MPI für Kohlenforschung / FACCTs）无隶属关系。ORCA 是另一个程序，有自己的许可；
> 发表成果时请按 ORCA 手册的要求引用。
> 当前状态：**公开预览版（0.9）**。在 Windows 10/11（本机和 WSL）与 Linux 上用 ORCA 6.1.1 测试过，在 WSL 中用 ORCA 7.0.0 测试过。

## 能做什么

- **读结果**：ORCA 输出（`.out`/`.log`，PowerShell 存成 UTF-16 的也行）、`.hess`、轨迹、输入、cube、
  Molden 文件、Gaussian 的 `.log`、`.fchk` 和 `.gjf`、`.mol`/`.sdf`、`.mol2`、`.pdb`、CIF、POSCAR。能量、轨道、电荷、热化学，算失败时给出**失败原因**。
- **看结果**：带键级的三维结构，优化和扫描曲线（一维、二维），IRC、NEB 路径，振动动画，红外 / 拉曼 / VCD /
  紫外-可见 / ECD / NMR 谱，分子轨道、电子密度、差分密度和跃迁密度、NTO、静电势映射，GOAT 构象系综，分子动力学，氢键和近接触，NBO 供体–受体分析。
- **比较结果**：多个输出的能量汇总表（参比可以是几行之和，支持"高级别单点 + 低级别频率"，换单位，
  并检查各行是否可比），反应能量图，结构叠合与 RMSD，任意温度、压力、浓度、准 RRHO 下重算热化学。
- **做反应机理**：反应项目把反应物、过渡态、产物放在一起，自动检查（收敛、虚频、方法和原子是否一致），画一条或多条路线的能量图，
  并把支持信息导出成 Word、Excel 和 xyz。
- **写论文**：根据输出生成中英文"计算方法"段落，带编号引用和参考文献表（GB/T 7714 / ACS，可导出 BibTeX、RIS），
  文献按 DOI 核对过。
- **写输入**：计算设置对话框覆盖单点、优化、频率、过渡态、柔性扫描、IRC、NEB、TD-DFT、分子动力学和多尺度
  （QM/QM2、QM/QM2/MM、QM/MM），实时预览和检查；输入模板；从已有 `.inp` 读回设置。
- **跑计算**：在本机、WSL 或通过 SSH 在集群上运行（Slurm、PBS/Torque、LSF、天河 `yhbatch`、无排队系统的工作站）：
  批量提交、查看状态和输出尾部、取消、取回结果、浏览远程文件夹。
- **多版本 ORCA 与 GPU**：可同时配置多个 ORCA 6 / 7 安装（Windows / WSL / Linux），每次计算按需选择并提示版本差异；
  支持 ORCA 7 的 RI-JK GPU 加速开关，提交到 Slurm、PBS、Torque、LSF 时自动申请 1 张 GPU。
- **建模**：SMILES 生成三维结构（需要 RDKit），改元素、补氢、片段库、按数值设键长键角、点群识别与对称化。
- **给 AI 和脚本用的命令行**：`orcanvas-cli` 不开窗口就能读结果、写和检查输入、运行 ORCA、出光谱图、cube 和分子图，
  每条命令返回一个 JSON。说明见 [docs/CLI.md](docs/CLI.md)（英文）。
  `orcanvas-cli mcp` 是同一套功能的 MCP 服务，Claude Desktop、Claude Code、Cursor 等可以直接连接，
  要复制的内容在 **帮助 → 连接 AI 助手** 里，说明见 [docs/MCP.md](docs/MCP.md)（英文）。

## 安装

### Windows：直接用打包好的程序

1. 从 [Releases](https://github.com/TDChouQ/Orcanvas/releases) 下载 `Orcanvas-0.9.0-win64.zip`，解压到任意文件夹
   （例如 `D:\Programs\Orcanvas`）。
2. 双击 `Orcanvas.exe`。程序暂时没有数字签名，如果 Windows 提示"Windows 已保护你的电脑"，点 **更多信息 → 仍要运行**。
3. 打开结果不需要任何设置。要从 Orcanvas 里**运行** ORCA，打开 **工具 → 设置 → 外部程序**（或起始页上的
   **设置 ORCA 路径**），填 ORCA 的位置：Windows 路径，或者 WSL 发行版加 Linux 路径。

导出 MP4 动画需要 PATH 里有 `ffmpeg`；导出 GIF 不需要。

### 从源码运行（Windows、Linux、macOS）

需要 Python 3.10 或更新：

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[smiles]"     # Windows 用 .venv\Scripts\python.exe
.venv/bin/python -m orcanvas path/to/job.out
```

Linux 上 Qt 6 需要 `libxcb-cursor0`（Ubuntu/Debian：`sudo apt install libxcb-cursor0`）。

## 五分钟上手

1. **帮助 → 打开示例文件夹**，打开 `02_benzene_optfreq/benzene_optfreq.out`：信息页是能量，振动页和光谱页是简正模式和红外谱。
2. **文件 → 从 SMILES 新建结构**，输入 `CCO`，再点 **计算 → 计算设置**（Ctrl+G）：选任务和方法，看预览，**保存并运行**。
3. **工具 → 能量汇总表**：加入一个文件夹的输出，选参比，读 ΔE / ΔG；点 **能量图** 画反应能量图。

第一次用，建议先跟着[入门教程](docs/guide/tutorial.zh-CN.md)做一遍：用一个小问题从建模走到出图，没装 ORCA 也能做。[教程二](docs/guide/tutorial2.zh-CN.md)接着算一个反应能垒。
[上手指南](docs/guide/README.zh-CN.md) 按功能配图逐一说明。

## ORCA 版本

在 ORCA **6.1.1** 和 **7.0.0** 上测试过（7.0.0 目前只在 Windows 的 WSL 中测过）；ORCA 6.0 的输出也能读。其他版本的输出可以打开，
但会提示"未在该版本上测试"。不支持 ORCA 5 及更早版本。ORCA 7 的支持进度和待补充项见 [ORCA 7 计划](docs/ORCA7_PLAN.md)。

## 已知限制

- ORCA 6.1 无法运行**文件名**里带空格或引号的输入（目录名带空格、中文目录和中文文件名没问题）。
- 周期性结构（CIF、POSCAR、扩展 XYZ、带 `Tv` 的 gjf）只读、显示和另存；ORCA 不做周期性计算，Orcanvas
  也不做晶体建模。跨越晶胞边界的键不画。
- QM/MM 需要用 ORCA 的 `orca_mm` 生成力场文件。
- 远程提交只在模拟的集群上测试过；如果你的排队系统表现不同，欢迎提 issue。

## 和其他软件的关系

Orcanvas 专门围绕 ORCA 的输入语法和输出文件来做：写输入、在本机或集群上运行、读结果的每一部分，都在同一个程序里。
通用的分子编辑和可视化，ORCA 手册列出的 Avogadro 2、ChimeraX（加 SEQCROW 插件）、Chemcraft 都是很好的搭配；
内禀键轨道（IBO）分析推荐 IboView。

"GaussView"和"Gaussian"是 Gaussian, Inc. 的商标，Orcanvas 与其无关。

## 引用

如果 Orcanvas 对你的工作有帮助，请按 [CITATION.cff](CITATION.cff) 引用（GitHub 页面上的 "Cite this repository"
可以直接给出 BibTeX），同时按 ORCA 手册的要求引用 ORCA。

## 反馈与参与

问题和建议请发 [Issues](https://github.com/TDChouQ/Orcanvas/issues)（请附上 ORCA 输出，并写明 ORCA 版本和操作系统）。
开发说明见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

Orcanvas 采用 MIT 许可证（[LICENSE](LICENSE)）。打包程序里还包含按各自许可证发布的第三方软件——Qt / PySide6
（LGPL-3.0）、VTK、NumPy、Matplotlib、RDKit 等，清单见 [packaging/THIRD_PARTY_LICENSES.md](packaging/THIRD_PARTY_LICENSES.md)。
