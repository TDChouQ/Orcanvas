# Orcanvas 上手指南

[English](README.md) · [返回 README](../../README.zh-CN.md)

本指南从第一次启动一直走到画出反应能量图。文中提到的文件都在示例文件夹里（**帮助 → 打开示例文件夹**，源码里是 `examples/`）。
Orcanvas 在 ORCA 6.1.1 和 7.0.0 上测试过（7.0.0 目前只在 Windows 的 WSL 中测过），ORCA 6.0 的输出也能读。部分截图是英文界面，中文界面的菜单位置完全相同。

## 1. 第一次启动

![起始页](../screenshots/start.png)

空窗口显示起始页：打开文件（也可以直接拖进窗口）、用 SMILES 新建分子、打开示例、设置 ORCA。按钮下面一行说明 ORCA 是否已设置。
只看结果完全不需要设置；只有要运行输入时才需要 ORCA。

**设置 ORCA**（工具 → 设置 → 外部程序），按 ORCA 装在哪里选择运行方式：

| ORCA 在哪里 | 填写 |
|---|---|
| Windows | *Windows 本机*，`orca.exe` 的完整路径 |
| WSL | *WSL*，发行版（如 `Ubuntu`），Linux 路径（如 `/home/me/orca_6_1_1/orca`），需要的话再填环境初始化命令，如 `source ~/env/orca.sh`（Open MPI 路径、xtb 的 `XTBEXE`） |
| Linux | *Linux 本机*，完整路径和环境初始化命令 |

**测试** 按钮会运行一次 ORCA 并显示版本号（还不知道版本的安装，比如从 Orcanvas 0.6 升级过来的设置，会在程序启动后在后台自动检测）。可以同时添加多个 ORCA 安装（比如把 ORCA 6.1 和 7.0 放在一起按需选用，见第 6 节）。`orca_plot`、`orca_vpot`、`orca_2mkl` 用来生成轨道和密度的 cube，一般不用填：Orcanvas 按输出文件的 ORCA 版本，从对应那套 ORCA 安装的目录里取（ORCA 6.1 的工具读不了 ORCA 7.0 的 `.gbw`；ORCA 7.0 的 `orca_plot` 能读 6.1 的 `.gbw`，但它的 `orca_vpot` 不行，所以静电势要用同版本的 ORCA）。这三个路径留空即可（旧版本自动补全的、正好是某套 ORCA 目录下同名程序的路径，读设置时会自动清空；点 **关联工具改回自动选择** 也会清空）。只有程序放在别处时才需要手动填写，填了就对所有文件都用它。

## 2. 看结果

### 打开文件

有三种方式，效果一样：

- **拖进窗口**：程序开着的时候，从资源管理器把文件拖到窗口里任何地方（起始页、三维视图、右侧面板都行），松开就自动读取并打开。一次拖多个文件，每个文件各开一个标签页。
- **文件 → 打开**（Ctrl+O），或起始页的 *打开文件…*；**文件 → 最近打开** 里有最近用过的文件。
- **拖到程序图标上**：把文件拖到 `Orcanvas.exe`（或它的快捷方式）上，或在文件上右键 → *打开方式* 选 Orcanvas，程序启动后直接打开这个文件。

能打开的文件：ORCA 的输出（`.out`、`.log`）、Hessian（`.hess`）、输入（`.inp`）、轨迹和结构（`.xyz`、`.allxyz`）、cube（`.cube`、`.cub`），以及 Gaussian 输入（`.gjf`、`.com`）、`.mol`、`.sdf`、`.mol2`、`.pdb`、`.cif`、POSCAR/CONTCAR（`.vasp`）。
大文件（长轨迹、大的输出）在后台读取，窗口不会卡住。已经打开的文件再打开一次，会切到它的标签页并重新读取，方便看还在运行的计算的最新结果。

### 读一个输出

打开 `02_benzene_optfreq/benzene_optfreq.out`。

![苯和它的红外谱](../screenshots/overview.png)

- **信息**：最终能量、积分近似（`RI-J`、`RIJCOSX`、`RI-JK` 等）、GPU 使用情况（ORCA 7 输出）、HOMO/LUMO、热化学、电荷、偶极矩；算失败时给出原因（SCF 不收敛、关键词写错、缺程序，以及 ORCA 7 的 `... aborting the run` 报错原因）。
- **轨迹**：优化每一步的结构、能量和收敛判据。
- **振动**：所有简正模式，点一个就播放动画，可导出 GIF 或 MP4。
- **光谱**：输出里有的红外、拉曼、VCD、紫外-可见、ECD、NMR；线型、展宽、校正因子可调，导出 PNG、SVG、CSV。
- **轨道**：轨道列表和能级图；点 *生成并显示所选轨道* 会调用 `orca_plot`（ORCA 6.1 和 7.0 均适用，Orcanvas 会先读取菜单编号）并显示等值面。也可以直接打开 cube：

![轨道等值面](../screenshots/orbital.png)

反应路径（`06_hcn_isomerisation/hcn_irc.out`、NEB 输出）和柔性扫描（`04_h2o2_scan`、`05_water_scan2d`）打开时带能量曲线（ORCA 7 的 IRC 横轴按新增的 `SDispl.` 列显示累计位移，单位为 Bohr，并支持 `Direction down`；ORCA 6 仍按步数显示）：

![HCN → HNC 的 IRC](../screenshots/irc.png)

## 3. 写输入、跑计算

**文件 → 从 SMILES 新建结构**（或打开任意结构），再点 **计算 → 计算设置**（Ctrl+G）。

![计算设置](../screenshots/job_setup.png)

选任务、方法、基组、色散、溶剂；右边是将要写出的输入，下面列出会出问题的地方（电子数与多重度不符、内存超过本机、缺 xtb……）。
**保存并运行** 以低优先级启动 ORCA，"任务"页显示实时输出，算完自动打开结果。**保存并提交到远程** 发到集群
（在 计算 → 远程服务器 里设置：SSH 主机、用户、ORCA 路径、排队系统，也可以导入自己的作业脚本作模板）。

值得知道的几点：

- 对话框里的原子编号和屏幕上一样（设置 → 常规 里选择从 0 开始，与 ORCA 一致，还是从 1 开始）。多尺度一栏会把选中的原子写成 `O3 H4 H5` 回显，方便核对。
- *后续单点* 会另写一个输入（`名称_sp.inp`），第一个任务正常结束且优化收敛后，在优化好的结构上自动运行。
- 已有的 `.inp` 可以打开后在对话框里改；表单不管的部分原样保留。
- 程序运行时右下角托盘里有 Orcanvas 图标：鼠标停在上面显示有几个计算在跑；单击把窗口调回前台；右键菜单可以打开文件、看计算任务、退出。窗口不在前台时，本机或远程的计算结束会弹出通知。关闭窗口仍然是退出程序。

## 4. 比较多个结果

**工具 → 能量汇总表** 收集多个输出（文件或整个文件夹）。

![能量汇总表](../screenshots/energy_table.png)

- *比较* 可选 E、H、G，或"单点电子能 + 同一结构频率计算的热校正"（自动配对，以蓝色显示）。
- *以所选为参比*：一行或几行之和（A + B）。
- 方法和参比不同的行变灰；原子与参比不守恒的行标红并带 ⚠；各行热化学温度不同时，表格上方会提示。
- *热化学条件…* 把所有频率计算换成同一套条件（温度、压力、1 mol/L 标准态、准 RRHO）；*能量图…* 画反应能量图：

![能量图](../screenshots/energy_diagram.png)

## 5. 写论文的计算方法

**工具 → 生成论文计算方法** 根据打开的输出写出中英文两段"计算方法"（Computational Details），可以直接放进论文。

![论文计算方法](../screenshots/methods.png)

- 从输出里读出 ORCA 版本、泛函、色散校正、基组、RI / RIJCOSX / RI-JK 及辅助基组（含 JK 辅助基组文献）、溶剂模型和溶剂、任务类型（优化、频率、EnGrad、过渡态、扫描、IRC、NEB、GOAT、MD、TD-DFT、NMR……）、收敛标准、GPU 计算情况（ORCA 7 使用 GPU 跑 RI-JK 时会写出一句说明），以及热化学的温度、压力和准 RRHO。只写输出里能确认的内容。
- 勾选多个输出可以合在一起写，例如"在 A 水平下优化和算频率，在 B 水平下算单点"，并补一句 Gibbs 自由能的组合方式（这一句会在下方提示里请你核对）。如果混选了 ORCA 6 和 ORCA 7 的输出，还会提醒注意版本差异（如 P86 泛函在 ORCA 7 中有改动）。
- 正文带编号引用（ORCA 6 和 7 会同时引用 2012 年 WIREs 综述和 ORCA 6.0 更新论文）；参考文献中文用 GB/T 7714-2015，英文用 ACS 格式，也可以导出 BibTeX 或 RIS（EndNote、Zotero、NoteExpress 都能导入）。文献都按 DOI 与 Crossref 核对过，其中一部分直接取自 ORCA 6.1 和 7.0 在输出末尾列出的"建议引用"。
- *引用范围*：精简只引用方法本身需要的文献（程序、泛函、基组、色散、溶剂模型等）；标准再加上 ORCA 认为高优先级的算法论文；完整再加上 ORCA 建议的补充引用。
- 下方"请核对"列出需要你手动补充或确认的地方，例如文献库里没有的方法、没加色散校正、过渡态的虚频数不对。

## 6. 多个 ORCA 版本和 GPU

Orcanvas 在 ORCA **6.1.1** 和 **7.0.0** 上测试过（7.0.0 目前只在 Windows 的 WSL 中测过）；ORCA 6.0 的输出也能正常读取。其他版本的输出打开时会提示"未在该版本上测试"。不支持 ORCA 5 及更早版本。

### 配置多个 ORCA 安装

![设置中的 ORCA 安装列表](../screenshots/orca_installs_zh.png)

在 **工具 → 设置 → 外部程序 → ORCA 安装** 中，可以同时配置多个 ORCA（例如把 ORCA 6.1 和 7.0 装在一起）。每一条记录名称、运行方式（Windows 本机 / WSL / Linux 本机）、可执行文件路径、可选的环境初始化命令，以及点击 **测试** 后自动检测出的版本号；其中一条设为默认。

- **计算设置对话框**：通过 **用哪个 ORCA 运行** 选择本次使用的安装（或远程服务器），程序会记住上次的选择；右侧预览顶部显示 `按 ORCA x.y.z 生成`。如果当前还没有检测到版本号，会出现 **目标版本** 下拉框（`ORCA 6` / `ORCA 7`，默认 7）。
- **远程服务器**：点击 **测试连接** 时会自动检测服务器上的 ORCA 版本，也可以手动指定 ORCA 6 或 7。
- **运行已有 `.inp` 文件**：配置了多个 ORCA 安装时，运行已有输入前会询问用哪一个。
- **ORCA 7 语法与读回**：程序内置版本语法表，认识 ORCA 7 新增的关键词和块（`SmartSCF`、`COSX26`、`NormalPNO/2026`、`TightPNO/2026`、`PAL<n>(<i>x<j>)`、`%irc Direction down`、`* MolFile`、`DHS`、`MOIST`/`GSOLV`、`SURFF`、`UseGPU`），从 ORCA 7 的 `.inp` 读回设置时会原样保留。另外，RI-MP2 配 `def2-QZVP` 时现在写出 `def2-QZVPP/C`（ORCA 6.1.1 和 7.0.0 均没有 `def2-QZVP/C`）。
- **SCF 求解器（ORCA 7）**：目标版本为 ORCA 7 时，**计算设置**提供 **SCF 求解器**（`默认（LeanSCF）`、`SmartSCF`、`SmartSCF(AH)`），采用基于轨道梯度的收敛判据，内存占用略高。
- **积分近似（`RI-JK`）**：**计算设置**提供 **积分近似**（`默认`、`RI-JK`）和 **AuxJK 辅助基组**，无需 GPU 也能启用，只适用于含精确（HF）交换的方法（HF、杂化、meta 杂化和范围分离杂化泛函）；`RI-JK` 解析频率需要 ORCA 7（目标为 ORCA 6 时会报错）。
- **DLPNO 精度**：选择 DLPNO 方法时，**计算设置**提供 **DLPNO 精度**（`默认（NormalPNO）`、`LoosePNO`、`NormalPNO`、`TightPNO`，以及仅限 ORCA 7 闭壳层的 `NormalPNO/2026`、`TightPNO/2026`，耗时约为标准预设的 2–4 倍）。
- **过渡态搜索（DHS，ORCA 7）**：目标版本为 ORCA 7 时，**计算设置**提供 **过渡态搜索（DHS）**（`DHS-TS` 与 `%dhs product`，可选 `OptimizeInitials true`），共用 NEB 的产物结构选择器；完成后建议在过渡态结构上再算一次频率（`Freq`）确认虚频。
- **溶剂化自由能（`GSOLV`，ORCA 7）**：目标版本为 ORCA 7 且使用 `CPCM`（单点、`Opt` 或 `Opt + Freq`，不含 SMD、`%cpcm`、TD-DFT、多尺度或 XTB）时，**计算设置**在溶剂旁提供 **溶剂化自由能（GSOLV，ORCA 7）** 复选框；输出里的 `SOLVATION FREE ENERGY (GSOLV)` 块会被解析并在**信息**面板以 Eh 和 kcal/mol 显示。
- **SURFF 力场（`SURFF` / `L-Opt`，ORCA 7）**：目标版本为 ORCA 7 时，**计算设置**的方法列表提供 `SURFF`（支持单点能和 `L-Opt` 结构优化，固定拓扑，无基组/色散/溶剂），并可选 **从 .mol 文件读取成键拓扑（`* MolFile`）** 写出同名 `.mol` 文件；输出不含坐标块时会自动回退读取同目录的 `.xyz` / `_trj.xyz`。选 SURFF 后 SCF 收敛、SCF 求解器、积分近似、积分格点和优化收敛都会变灰并恢复默认，GPU 也会取消勾选（力场没有 SCF），切回别的方法时不会恢复原来的选择；`L-Opt` 只能固定原子坐标，不能固定键长、键角或二面角（ORCA 7.0.0 会报 "Non Cartesian constraint found" 并退出）。
- **`orca_plot`**：轨道、电子密度和 TD-DFT 差分/跃迁密度同时支持 ORCA 6.1 和 7.0。ORCA 7 调整了交互菜单编号，Orcanvas 会先读取菜单再按实际编号作答。`orca_plot`、`orca_vpot` 取自与输出文件 ORCA 版本相同的那套安装；如果读不了别的版本写的 `.gbw`，轨道页会说明是哪两个版本不匹配。

### 版本差异提醒

为了避免误把两个版本的结果混用或把新语法交给旧版本跑，Orcanvas 会在以下情况给出提示：

- **ORCA 7 + BP86 / P86**：提示 ORCA 7 修改了 P86 相关泛函，能量与 ORCA 6 不同，不能混用。
- **ORCA 7 + IRC**：提示 ORCA 7 的默认 IRC 收敛阈值和初始步长与 ORCA 6 不同。
- **目标版本为 ORCA 6 但包含 ORCA 7 语法**：在设置对话框里标出这些仅限 ORCA 7 的关键词。
- **用 ORCA 6 安装运行 ORCA 7 输入**：启动前先弹窗确认。
- **计算结束后版本不一致**：如果输出里记录的 ORCA 版本与所选安装检测到的版本不一致，会在任务列表（该任务一行变成橙色并附说明）、状态栏和托盘通知里说明，不弹出需要点掉的对话框。

### GPU 加速（ORCA 7）

![计算设置中的 GPU 选项](../screenshots/job_gpu_zh.png)

目标版本为 ORCA 7 且方法适用时，可以勾选计算设置里的 **使用 GPU（ORCA 7，仅 RI-JK）**（否则该项变灰，鼠标悬停说明原因），并选择 **AuxJK 辅助基组**（`def2-SVP` 默认 `def2/JKsmall`，其余默认 `def2/JK`）。勾选后会在输入里写入 `RI-JK`、`%basis AUXJK` 和 `%method UseGPU true`。

使用时注意以下限制：

- **不开放的情形**：ORCA 6 不可选；范围分离杂化泛函（`wB97X-D4`、`wB97M-V`、`CAM-B3LYP`、`wB97X-3c`，ORCA 手册指出它们在 GPU 上给出的能量不对）不可选；不含精确（HF）交换的方法也不可选：`PBE`、`BP86`、`r2SCAN`、`TPSS` 等纯泛函（ORCA 7.0.0 会关掉 RI-JK 然后报错退出）、"3c" 复合方法、双杂化、电子相关方法和 xtb。手动输入的方法只有核实过的（`B3PW91`、`M06`、`PW6B95`、`BHandHLYP`、`TPSS0`、`r2SCAN0`）才能用 GPU，其他名字一律不开放：范围分离泛函（比如 `wr2SCAN`、`wB2PLYP`）在 GPU 上会正常结束但能量错几个 Eh，ORCA 不报错。不用 GPU 时，不认识的方法选 RI-JK 只给提醒。实测水分子上 `wB97X-D4` 在 GPU 上的能量偏低 6 Eh。
- **加速范围与显存**：只有 RI-J/K 积分在 GPU 上计算，其余部分仍用 CPU 核心；显存大小限制了能算的体系规模。
- **需要带 GPU 支持编译的 ORCA 7**：纯 CPU 版 ORCA 7 会忽略 `UseGPU true` 并退回 CPU 计算，此时信息页会显示 `GPU：否`。
- **已验证**：咖啡因 `PBE0/def2-SVP` 的 GPU 计算能量与手写参考输入一致（差值在 `1e-9 Eh` 以内）；水分子用 `HF`、`B3LYP`、`PBE0`、`TPSSh`、`M062X` 时，GPU 与 CPU 上 RI-JK 的能量一致（差值在 `1e-11 Eh` 以内）；开壳层只测过 OH 自由基（B3LYP），差 `7e-8 Eh`，在默认 SCF 收敛范围内。
- **集群作业脚本**：提交的输入包含 `UseGPU true` 时，作业脚本会自动申请 1 张 GPU：Slurm 写 `--gres=gpu:1`，PBS Pro 写 `ngpus=1`，Torque 写 `gpus=1`，LSF 写 `-gpu "num=1"`。天河的 GPU 申请语法暂未确定，需自行加到 **附加指令** 中。

## 7. 接下来

- 每个示例展示什么：[examples/README.md](../../examples/README.md)
- 问题和建议：[Issues](https://github.com/TDChouQ/Orcanvas/issues)
