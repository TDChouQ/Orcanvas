# Orcanvas examples / 示例

Real ORCA 6.1.1 runs, small enough to open instantly. In the program: **Help → Open the Examples Folder**.
They are copies of the test fixtures (`tools/make_examples.py`; checksums in `CHECKSUMS.txt`), so every
number shown here is also checked by the test suite. Host names and folders in the outputs were replaced.

ORCA 6.1.1 的真实算例，打开即看。程序里：**帮助 → 打开示例文件夹**。它们复制自测试数据，所以这里能看到的数值同时被测试检查；
输出里的主机名和路径已替换。

| Folder | Open | Look at | 看什么 |
|---|---|---|---|
| `01_water_optfreq` | `h2o_optfreq.out` | Info: energies, thermochemistry; Trajectory: optimisation; Tools → Thermochemistry | 能量、热化学、优化过程、热化学重算 |
| `02_benzene_optfreq` | `benzene_optfreq.out` | Spectra: IR; Vibrations: animate a mode; Orbitals (has `.gbw`, needs orca_plot); Edit → Point Group | 红外谱、振动动画、分子轨道、点群 D6h |
| `03_formaldehyde_tddft` | `ch2o_tddft.out`, `ch2o_nto.out` | Spectra: UV-Vis; Orbitals: difference / transition densities (needs orca_plot); NTOs | 紫外-可见、差分密度和跃迁密度、NTO |
| `04_h2o2_scan` | `h2o2_scan.out` | Trajectory: the energy along the dihedral | 一维柔性扫描曲线 |
| `05_water_scan2d` | `h2o_scan2d.out` | Trajectory: 2-D surface | 二维势能面 |
| `06_hcn_isomerisation` | `hcn_irc.out`, `hcn_nebts.out`; all `*_optfreq.out` | Reaction path; Tools → Energy Table (HCN, TS, HNC) → Energy diagram | IRC、NEB-TS 路径；能量汇总表与反应能量图 |
| `07_nmr` | `ch3f_nmr.out` (`tms_nmr.out` as reference) | Spectra: NMR shifts, J couplings | NMR 化学位移与耦合常数 |
| `08_chiroptical` | `methyloxirane_ecd.out`, `methyloxirane_vcd.out`, `ch2o_raman.out` | Spectra: ECD, VCD, Raman | 电子圆二色、振动圆二色、拉曼 |
| `09_goat_conformers` | `glycol_goat.out` | Trajectory: conformer table, Boltzmann weights | GOAT 构象系综 |
| `10_md` | `zundel_md.out` | Trajectory: MD energies and temperature | 分子动力学 |
| `11_multiscale` | `a_qmxtb.out`, `h_hf3c_active.out`, `f_qmmm.out`; `*.inp` in Calculate → Calculation Setup | Info: whole-system energy and parts | QM/QM2、QM/MM 多尺度 |
| `12_periodic` | `rutile.cif`, `POSCAR`, `nacl_tv.gjf` | View → Show Unit Cell; File → Save Current Structure As… (CIF, POSCAR) | 晶胞显示与格式转换 |
| `13_failures` | `h2o_scf_fail.out`, `bad_keyword.out`, `xtb_missing.out` | Info: why each run failed | 失败原因 |
| `14_tutorial_vinyl_alcohol` | all `.out`; `vinyl_alcohol_syn.molden.input` | The files of the [tutorial](../docs/guide/tutorial.md): energy table, energy diagram, IR, orbitals without ORCA | [入门教程](../docs/guide/tutorial.zh-CN.md)用的文件：能量汇总表、能量图、红外谱、不装 ORCA 看轨道 |
| `15_tutorial_reaction` | `tautomerisation.orcrxn` (or Tools → Reaction Project → Add Folder); `ts_direct_irc.out` | The files of [tutorial 2](../docs/guide/tutorial2.md): transition states without and with a water molecule, barrier, reaction paths, supporting information | [教程二](../docs/guide/tutorial2.zh-CN.md)用的文件：没有水和有一个水分子的过渡态、能垒、反应路径、支持信息 |

To run the inputs yourself, set up ORCA first (Tools → Settings → External programs). The xtb-based
examples need xtb, given to ORCA through `XTBEXE`.

自己运行这些输入前，先在 工具 → 设置 → 外部程序 里设置 ORCA；用到 xtb 的例子需要通过 `XTBEXE` 告诉 ORCA xtb 在哪里。
