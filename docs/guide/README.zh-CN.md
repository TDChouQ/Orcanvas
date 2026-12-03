# Orcanvas 上手指南

[English](README.md) · [返回 README](../../README.zh-CN.md)

本指南从第一次启动一直走到画出反应能量图。文中提到的文件都在示例文件夹里（**帮助 → 打开示例文件夹**，源码里是 `examples/`）。
截图是英文界面；中文界面的菜单位置完全相同。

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

**测试** 按钮会运行一次 ORCA 并显示版本号。`orca_plot`、`orca_vpot`、`orca_2mkl` 同样设置（它们和 `orca` 在同一目录），用来生成轨道和密度的 cube。

## 2. 看结果

打开 `02_benzene_optfreq/benzene_optfreq.out`。

![苯和它的红外谱](../screenshots/overview.png)

- **信息**：最终能量、HOMO/LUMO、热化学、电荷、偶极矩；算失败时给出原因（SCF 不收敛、关键词写错、缺程序……）。
- **轨迹**：优化每一步的结构、能量和收敛判据。
- **振动**：所有简正模式，点一个就播放动画，可导出 GIF 或 MP4。
- **光谱**：输出里有的红外、拉曼、VCD、紫外-可见、ECD、NMR；线型、展宽、校正因子可调，导出 PNG、SVG、CSV。
- **轨道**：轨道列表和能级图；点 *生成并显示所选轨道* 会调用 `orca_plot` 并显示等值面。也可以直接打开 cube：

![轨道等值面](../screenshots/orbital.png)

反应路径（`06_hcn_isomerisation/hcn_irc.out`、NEB 输出）和柔性扫描（`04_h2o2_scan`、`05_water_scan2d`）打开时带能量曲线：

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

## 4. 比较多个结果

**工具 → 能量汇总表** 收集多个输出（文件或整个文件夹）。

![能量汇总表](../screenshots/energy_table.png)

- *比较* 可选 E、H、G，或"单点电子能 + 同一结构频率计算的热校正"（自动配对，以蓝色显示）。
- *以所选为参比*：一行或几行之和（A + B）。
- 方法和参比不同的行变灰；原子与参比不守恒的行标红并带 ⚠；各行热化学温度不同时，表格上方会提示。
- *热化学条件…* 把所有频率计算换成同一套条件（温度、压力、1 mol/L 标准态、准 RRHO）；*能量图…* 画反应能量图：

![能量图](../screenshots/energy_diagram.png)

## 5. 接下来

- 每个示例展示什么：[examples/README.md](../../examples/README.md)
- 问题和建议：[Issues](https://github.com/TDChouQ/Orcanvas/issues)
