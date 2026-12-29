"""Bilingual internationalisation (zh_CN / en) for the Orcanvas GUI.

All user-visible GUI strings pass through :func:`tr`. Both ``zh_CN`` and ``en``
tables share the exact same key set (verified by unit tests).
"""

from __future__ import annotations

import locale
import os
from typing import Any

SUPPORTED_LANGUAGES: tuple[str, ...] = ("zh_CN", "en")

TRANSLATIONS: dict[str, dict[str, str]] = {
    "zh_CN": {
        # App & window
        "app.name": "Orcanvas",
        "app.window_title": "Orcanvas",
        "app.window_title_file": "Orcanvas — {filename}",
        "app.dock_title": "分析面板",
        "app.ready": "就绪",
        "app.loaded_file": "已打开：{filename}",
        "app.no_file": "打开 ORCA 输出文件、.hess、.xyz 或 .inp 开始分析（可直接拖放文件到窗口）",
        "app.orca_version_detected": "已检测到 ORCA 版本：{what}（已记入设置）",
        "app.saved_file": "已保存：{filename}",
        "app.exported_file": "已导出：{filename}",
        "app.copied_clipboard": "摘要已复制到剪贴板",
        "app.open_error_title": "无法打开文件",
        "app.open_error_body": "读取文件失败：\n{path}\n\n{error}",
        "app.save_error_title": "保存失败",
        "app.save_error_body": "写入文件失败：\n{path}\n\n{error}",
        "app.no_structure": "当前文档没有可导出的三维结构。",
        "app.no_frames": "当前文档没有可导出的轨迹帧。",
        # Menus
        "menu.file": "文件(&F)",
        "menu.file.open": "打开…",
        "menu.file.recent": "最近打开",
        "menu.file.recent_empty": "（无最近文件）",
        "menu.file.recent_clear": "清空列表",
        "menu.file.save_xyz": "另存当前结构…",
        "menu.file.export_all_xyz": "导出全部帧为多帧 XYZ…",
        "menu.file.export_image": "导出图像…",
        "menu.file.exit": "退出",
        "menu.view": "视图(&V)",
        "menu.view.style": "显示样式",
        "menu.view.labels": "显示原子标签",
        "menu.view.show_hydrogens": "显示氢原子",
        "menu.view.reset_view": "重置视图",
        "menu.view.projection": "投影方式",
        "menu.view.perspective": "透视投影",
        "menu.view.orthographic": "正交投影",
        "menu.view.background": "背景颜色…",
        "menu.tools": "工具(&T)",
        "menu.tools.settings": "设置…",
        "menu.help": "帮助(&H)",
        "menu.help.about": "关于 Orcanvas…",
        "menu.help.guide": "上手指南",
        "start.title": "Orcanvas",
        "start.subtitle": "打开 ORCA 的输出、输入或结构文件（也可以直接拖进窗口），或者新建一个分子。",
        "start.open": "📂  打开文件…",
        "start.smiles": "🧪  用 SMILES 新建分子…",
        "start.examples": "📚  打开示例…",
        "start.orca": "⚙  设置 ORCA 路径…",
        "start.guide": "第一次用？看看上手指南",
        "start.orca_missing": "还没有设置 ORCA：看结果不需要它，写好的输入要运行时才需要。",
        "start.orca_set": "ORCA：{path}（{where}）",
        "start.local": "本机",
        "jobs.go_settings": "去设置…",
        "menu.help.examples": "打开示例文件夹",
        "menu.help.issue": "报告问题…",
        "menu.help.licences": "第三方软件许可",
        "help.no_examples": "没有找到示例文件夹。源码版的示例在仓库的 examples 目录里。",
        # Display styles & labels
        "style.ball_and_stick": "球棍",
        "style.stick": "棍状",
        "style.spacefill": "空间填充",
        "style.wireframe": "线框",
        "label.off": "关闭",
        "label.element_index": "元素+编号",
        "label.index": "编号",
        "label.charge": "原子电荷",
        # Toolbar
        "toolbar.main": "主工具栏",
        "toolbar.style": "样式：",
        "toolbar.labels": "标签：",
        "toolbar.ortho": "正交",
        "toolbar.hydrogens": "氢原子",
        # Tabs
        "tab.info": "信息",
        "tab.trajectory": "轨迹",
        "tab.vibrations": "振动",
        "tab.spectra": "光谱",
        # Measurements & viewer
        "measure.atom": "{label}  ({x:.4f}, {y:.4f}, {z:.4f}) Å",
        "measure.distance": "键长 {a}–{b}：{val:.4f} Å",
        "measure.angle": "键角 {a}–{b}–{c}：{val:.2f}°",
        "measure.dihedral": "二面角 {a}–{b}–{c}–{d}：{val:.2f}°",
        "measure.hint": "左键选中原子，Ctrl+左键多选（最多 4 个）测量键长/键角/二面角，Esc 清除",
        # Export image dialog
        "export_img.title": "导出三维图像",
        "export_img.scale": "分辨率倍率：",
        "export_img.transparent": "透明背景",
        "export_img.browse": "选择保存路径…",
        "export_img.path": "输出文件：",
        "export_img.filter": "PNG 图像 (*.png)",
        # File dialogs
        "dialog.open_title": "打开量子化学文件",
        "dialog.open_filter": (
            "支持的全部文件 (*.out *.orcrxn *.log *.hess *.xyz *.allxyz *.inp *.gjf *.com *.mol *.sdf *.mol2 *.pdb *.cif *.vasp POSCAR* CONTCAR* *.cube *.cub *.molden *.molden.input *.fchk *.fch);;"
            "ORCA 输出 (*.out *.log);;"
            "ORCA Hessian (*.hess);;"
            "XYZ 结构/轨迹 (*.xyz *.allxyz);;"
            "ORCA 输入 (*.inp);;"
            "Gaussian 输出 (*.log *.out *.fchk *.fch);;"
            "Gaussian 输入 (*.gjf *.com);;"
            "MDL Molfile / SD (*.mol *.sdf);;"
            "Tripos Mol2 (*.mol2);;"
            "PDB (*.pdb *.ent);;"
            "周期性结构 CIF / VASP (*.cif *.vasp POSCAR* CONTCAR*);;"
            "Molden 轨道文件 (*.molden *.molden.input);;"
            "Cube 体数据 (*.cube *.cub);;"
            "所有文件 (*)"
        ),
        "dialog.save_xyz_title": "另存结构",
        "dialog.save_xyz_filter": "XYZ 文件 (*.xyz)",
        "dialog.export_plot_title": "导出图像",
        "dialog.export_plot_filter": "PNG 图像 (*.png);;SVG 矢量图 (*.svg)",
        "dialog.export_csv_title": "导出数据为 CSV",
        "dialog.export_csv_filter": "CSV 文件 (*.csv)",
        "dialog.bg_color_title": "选择背景颜色",
        # Info tab
        "info.abnormal_banner": "计算未正常结束",
        "info.section_summary": "计算概要",
        "info.section_atoms": "原子列表",
        "info.copy_summary": "复制摘要",
        "info.warnings_toggle": "警告与提示（{count}）",
        "info.no_warnings": "无警告",
        "info.file": "文件",
        "info.version": "程序版本",
        "info.keywords": "关键词",
        "info.integral": "积分近似",
        "info.integral.RIJCOSX": "RIJCOSX（库仑项 RI，交换项 COSX）",
        "info.integral.RI-JK": "RI-JK（库仑项和交换项都用 RI）",
        "info.integral.RI-J": "RI-J（仅库仑项用 RI）",
        "info.gpu": "GPU",
        "info.gpu.yes": "是（RI-JK 在 GPU 上计算）",
        "info.gpu.no": "否",
        "info.charge_mult": "电荷 / 自旋多重度",
        "info.natoms_formula": "原子数 / 分子式",
        "info.final_energy": "最终单点能",
        "info.opt_converged": "结构优化收敛",
        "info.imag_count": "虚频数",
        "info.zpe": "零点能 (ZPE)",
        "info.enthalpy": "总焓 (H)",
        "info.gibbs": "吉布斯自由能 (G)",
        "info.s2": "⟨S²⟩（开壳层）",
        "info.dipole": "偶极矩",
        "info.runtime": "运行时间",
        "info.termination": "结束状态",
        "info.status_normal": "正常结束",
        "info.status_abnormal": "未正常结束",
        "info.yes": "是",
        "info.no": "否",
        "info.na": "—",
        "info.col.index": "编号",
        "info.col.element": "元素",
        "info.col.x": "X (Å)",
        "info.col.y": "Y (Å)",
        "info.col.z": "Z (Å)",
        "info.col.mulliken_q": "Mulliken 电荷",
        "info.col.mulliken_spin": "Mulliken 自旋",
        "info.col.loewdin_q": "Löwdin 电荷",
        # Trajectory tab
        "traj.frame": "帧：",
        "traj.fps": "帧率：",
        "traj.loop": "循环播放",
        "traj.unit": "能量单位：",
        "traj.unit.eh": "Eh（绝对能量）",
        "traj.unit.kcal": "相对 kcal/mol",
        "traj.unit.kj": "相对 kJ/mol",
        "traj.unit.ev": "相对 eV",
        "traj.xlabel_step": "优化步数 / 帧号",
        "traj.xlabel_scan": "扫描坐标",
        "traj.xlabel_scan_bond": "扫描键长 ({atoms}) (Å)",
        "traj.xlabel_scan_angle": "扫描键角 ({atoms}) (°)",
        "traj.xlabel_scan_dihedral": "扫描二面角 ({atoms}) (°)",
        "traj.ylabel_eh": "能量 (Eh)",
        "traj.ylabel_rel": "相对能量 ({unit})",
        "traj.export_frame": "导出当前帧 XYZ",
        "traj.export_all": "导出全部帧 XYZ",
        "traj.export_plot": "导出曲线图",
        "traj.export_csv": "导出 CSV",
        "traj.tip_first": "第一帧",
        "traj.tip_prev": "上一帧",
        "traj.tip_play": "播放 / 暂停",
        "traj.tip_next": "下一帧",
        "traj.tip_last": "最后一帧",
        "traj.no_energy": "当前轨迹不含能量数据",
        # Vibrations tab
        "vib.col.mode": "模式 #",
        "vib.col.freq": "振动频率 (cm⁻¹)",
        "vib.col.ir": "红外强度 (km/mol)",
        "vib.show_trans_rot": "显示平动/转动零频模式",
        "vib.amplitude": "振幅：",
        "vib.speed": "速度：",
        "vib.play": "播放",
        "vib.pause": "暂停",
        "vib.stop": "停止并复位",
        "vib.show_arrows": "显示位移箭头",
        "vib.export_xyz": "导出动画 XYZ（20 帧）",
        "vib.source_hess": "数据来源：.hess 文件",
        "vib.source_out": "数据来源：.out 输出",
        "vib.no_mode_selected": "请先在列表中选择一个振动模式。",
        # Spectra tab
        "spec.type": "光谱类型：",
        "spec.type.ir": "红外光谱 (IR)",
        "spec.type.uvvis": "紫外-可见吸收光谱 (UV-Vis)",
        "spec.type.nmr": "核磁 NMR",
        "spec.type.raman": "拉曼光谱 (Raman)",
        "spec.type.vcd": "振动圆二色谱 (VCD)",
        "spec.type.ecd": "电子圆二色谱 (ECD)",
        "spec.raman_activity": "拉曼活性",
        "spec.raman_intensity": "散射强度",
        "spec.laser_tip": "激发光波长；散射强度按 (ν₀−ν)⁴·S/[ν(1−e^(−hcν/kT))] 换算，298.15 K，取最强峰与最大活性同高",
        "spec.gauge_length": "长度规范",
        "spec.gauge_velocity": "速度规范",
        "spec.gauge_tip": "旋转强度用长度规范还是速度规范（后者与原点无关）",
        "spec.raman_ylabel": r"拉曼活性 ($\mathrm{\AA^4\,amu^{-1} / cm^{-1}}$)",
        "spec.raman_ylabel_int": "拉曼散射强度（相对）",
        "spec.raman_ylabel_norm": "归一化拉曼强度",
        "spec.raman_stick_label": r"拉曼活性 ($\mathrm{\AA^4/amu}$)",
        "spec.raman_stick_int": "散射强度（相对）",
        "spec.cd_ylabel": r"$\Delta\varepsilon$ ($\mathrm{L\cdot mol^{-1}\cdot cm^{-1}}$)",
        "spec.cd_ylabel_norm": r"归一化 $\Delta\varepsilon$",
        "spec.vcd_stick_label": r"旋转强度 $R$ ($\mathrm{10^{-44}\,esu^2\,cm^2}$)",
        "spec.ecd_stick_label": r"旋转强度 $R$ ($\mathrm{10^{-40}\,cgs}$)",
        "spec.ecd_hover": "激发态 {idx}：{ev:.3f} eV | {nm:.1f} nm | R = {r:+.2f}",
        "spec.ecd_hint": "提示：鼠标悬停谱线可查看激发态能量与旋转强度；正负号即 Cotton 效应方向",
        "nmr.nucleus": "核：",
        "nmr.use_reference": "换算成化学位移 δ",
        "nmr.sigma_ref": "参考 σ：",
        "nmr.ref_from_file": "从参考物输出读取…",
        "nmr.ref_from_file_tip": "选一个同一方法、基组、溶剂下算的参考分子（如 TMS）的 NMR 输出，取该元素的平均屏蔽常数作为 σ_ref；δ = σ_ref − σ",
        "nmr.ref_filter": "ORCA 输出 (*.out *.log);;所有文件 (*)",
        "nmr.ref_usual": "实验参考物：{compound}。",
        "nmr.ref_from": "σ_ref 来自 {file}。",
        "nmr.showing_sigma": "现在显示的是屏蔽常数 σ（没有参考值）。",
        "nmr.ref_none_in_file": "{file} 里没有 {element} 的屏蔽常数",
        "nmr.ref_set": "{element} 的参考屏蔽常数设为 {value:.3f} ppm（来自 {file}）",
        "nmr.merge": "合并相近峰：",
        "nmr.merge_tip": "值相差不超过这个数的核合并成一个峰（例如甲基上的三个 H）；0 表示不合并",
        "nmr.broaden": "画展宽曲线",
        "nmr.col.atoms": "原子",
        "nmr.col.n": "个数",
        "nmr.col.sigma": "σ (ppm)",
        "nmr.col.delta": "δ (ppm)",
        "nmr.col.aniso": "各向异性",
        "nmr.couplings": "自旋-自旋耦合常数",
        "nmr.col.pair": "原子对",
        "nmr.col.j": "J (Hz)",
        "nmr.xlabel_delta": "{iso} 化学位移 δ (ppm)",
        "nmr.xlabel_sigma": "{iso} 屏蔽常数 σ (ppm)",
        "nmr.ylabel": "核数",
        "nmr.no_shielding": "此输出只有耦合常数，没有屏蔽张量（%eprnmr 里加 shift）",
        "spec.shape": "展宽线型：",
        "spec.shape.lorentzian": "洛伦兹 (Lorentzian)",
        "spec.shape.gaussian": "高斯 (Gaussian)",
        "spec.fwhm_ir": "半高宽 (cm⁻¹)：",
        "spec.fwhm_uv": "半高宽 (eV)：",
        "spec.scale": "频率校正因子：",
        "spec.xunit": "横轴单位：",
        "spec.xmin": "X 范围：",
        "spec.to": "至",
        "spec.sticks": "显示谱线",
        "spec.normalise": "归一化",
        "spec.export_plot": "导出谱图",
        "spec.export_csv": "导出 CSV",
        "spec.ir_xlabel": r"波数 ($\mathrm{cm^{-1}}$)",
        "spec.ir_ylabel": r"红外吸收强度 ($\mathrm{km\cdot mol^{-1} / cm^{-1}}$)",
        "spec.ir_ylabel_norm": "归一化红外强度",
        "spec.ir_stick_label": "红外积分强度 (km/mol)",
        "spec.uv_xlabel_nm": "波长 (nm)",
        "spec.uv_xlabel_ev": "激发能 (eV)",
        "spec.uv_xlabel_cm1": r"波数 ($\mathrm{cm^{-1}}$)",
        "spec.uv_ylabel": r"摩尔吸光系数 $\varepsilon$ ($\mathrm{L\cdot mol^{-1}\cdot cm^{-1}}$)",
        "spec.uv_ylabel_norm": "归一化吸光度",
        "spec.uv_fosc_ylabel": r"振子强度 $f_{\mathrm{osc}}$",
        "spec.uv_hover": "激发态 {idx}：{ev:.3f} eV | {nm:.1f} nm | f = {fosc:.4f}",
        "spec.ir_hint": "提示：点击谱线可跳转至对应振动模式并播放动画",
        "spec.uv_hint": "提示：鼠标悬停谱线可查看激发态能量、波长与振子强度",
        # Settings dialog
        "settings.title": "设置",
        "settings.tab_general": "常规",
        "settings.tab_tools": "外部程序",
        "settings.language": "界面语言：",
        "settings.lang_auto": "自动（跟随系统）",
        "settings.lang_zh": "简体中文",
        "settings.lang_en": "English",
        "settings.lang_restart_note": "语言更改将在重启程序后生效",
        "settings.atom_base": "原子编号起点：",
        "settings.atom_base_0": "从 0 开始（ORCA 惯例）",
        "settings.atom_base_1": "从 1 开始",
        "settings.energy_unit": "默认能量单位：",
        "settings.display_style": "默认显示样式：",
        "settings.bg_color": "默认背景颜色：",
        "settings.choose_color": "选择颜色…",
        "settings.tool.mode": "运行方式：",
        "settings.tool.mode_win_native": "Windows 本机",
        "settings.tool.mode_wsl": "WSL",
        "settings.tool.mode_native": "Linux 本机",
        "settings.tool.mode_mac_native": "macOS 本机",
        "settings.tool.path": "程序路径：",
        "settings.tool.browse": "浏览…",
        "settings.tool.distro": "WSL 发行版：",
        "settings.tool.env": "环境初始化命令：",
        "settings.tool.env_placeholder": "source ~/env/orca.sh",
        "settings.tool.autofill": "关联工具改回自动选择",
        "settings.tool.companion_auto_placeholder": "留空 = 自动：取自与输出文件同版本的 ORCA 安装",
        "settings.companion_auto_note": "orca_plot、orca_vpot、orca_2mkl 默认按输出文件的 ORCA 版本，从对应的那套 ORCA 安装目录里取（ORCA 6 的工具读不了 ORCA 7 的文件）。只有在下面填写其他位置的程序时，才固定使用它。",
        "settings.tool.test": "测试",
        "settings.tool.run_test_job": "运行测试算例",
        "settings.tool.testing": "正在检测…",
        "settings.tool.running_job": "正在运行 H₂ 测试算例…",
        "settings.tool.test_ok": "检测通过：{msg}",
        "tool.orca_version": "（ORCA {v}）",
        "tool.orca_untested": "Orcanvas 是按 ORCA {tested} 测试的：输出大多能读，生成的输入按 ORCA 6 的写法，请先用小算例试一下。",
        "settings.tool.test_fail": "检测失败：{msg}",
        "settings.tool.job_ok": "测试算例正常结束（ORCA TERMINATED NORMALLY）",
        "settings.tool.job_fail": "测试算例失败，请展开日志查看详情",
        "settings.tool.show_log": "展开日志",
        "settings.tool.hide_log": "收起日志",
        "settings.tool.warn_wsl_path": "WSL 模式下路径应以 / 开头（Linux 路径）",
        "settings.tool.warn_native_missing": "本机路径不存在或不可访问（仍允许保存）",
        "settings.tool.browse_title": "选择外部程序可执行文件",
        "settings.orca.group": "ORCA 安装",
        "settings.orca.add": "添加",
        "settings.orca.remove": "删除",
        "settings.orca.set_default": "设为默认",
        "settings.orca.name": "名称：",
        "settings.orca.name_placeholder": "例如 ORCA 7.0.0",
        "settings.orca.unnamed": "ORCA",
        "settings.orca.default_badge": " — 默认",
        "settings.orca.mode_native": "本机",
        "settings.orca.mode_wsl": "WSL",
        "settings.btn_ok": "确定",
        "settings.btn_cancel": "取消",
        "settings.btn_apply": "应用",
        # About dialog
        "about.title": "关于 Orcanvas",
        "about.body": (
            "<h3>Orcanvas {version}</h3>"
            "<p>面向 ORCA 量子化学计算的开源跨平台图形界面。</p>"
            "<p>许可证：MIT License</p>"
            "<p>项目主页：<a href='{url}'>{url}</a></p>"
            "<p>本程序使用的第三方软件（Qt / PySide6 按 LGPL-3.0 动态链接，以及 VTK、NumPy、Matplotlib 等）"
            "各按其许可证发布，详见 帮助 → 第三方软件许可。Orcanvas 与 ORCA 开发团队无隶属关系。</p>"
            "<p><b>运行环境：</b><br>{deps}</p>"
        ),
    },
    "en": {
        # App & window
        "app.name": "Orcanvas",
        "app.window_title": "Orcanvas",
        "app.window_title_file": "Orcanvas — {filename}",
        "app.dock_title": "Analysis",
        "app.ready": "Ready",
        "app.loaded_file": "Opened: {filename}",
        "app.no_file": "Open an ORCA output, .hess, .xyz or .inp file (or drag and drop onto the window)",
        "app.orca_version_detected": "ORCA version detected: {what} (saved in the settings)",
        "app.saved_file": "Saved: {filename}",
        "app.exported_file": "Exported: {filename}",
        "app.copied_clipboard": "Summary copied to clipboard",
        "app.open_error_title": "Failed to Open File",
        "app.open_error_body": "Could not load file:\n{path}\n\n{error}",
        "app.save_error_title": "Save Failed",
        "app.save_error_body": "Could not write file:\n{path}\n\n{error}",
        "app.no_structure": "The current document has no 3D structure to export.",
        "app.no_frames": "The current document has no trajectory frames to export.",
        # Menus
        "menu.file": "&File",
        "menu.file.open": "Open…",
        "menu.file.recent": "Recent Files",
        "menu.file.recent_empty": "(No recent files)",
        "menu.file.recent_clear": "Clear List",
        "menu.file.save_xyz": "Save Current Structure As…",
        "menu.file.export_all_xyz": "Export All Frames as Multi-Frame XYZ…",
        "menu.file.export_image": "Export Image…",
        "menu.file.exit": "Exit",
        "menu.view": "&View",
        "menu.view.style": "Display Style",
        "menu.view.labels": "Atom Labels",
        "menu.view.show_hydrogens": "Show Hydrogens",
        "menu.view.reset_view": "Reset View",
        "menu.view.projection": "Projection",
        "menu.view.perspective": "Perspective",
        "menu.view.orthographic": "Orthographic",
        "menu.view.background": "Background Colour…",
        "menu.tools": "&Tools",
        "menu.tools.settings": "Settings…",
        "menu.help": "&Help",
        "menu.help.about": "About Orcanvas…",
        "menu.help.guide": "Getting Started Guide",
        "start.title": "Orcanvas",
        "start.subtitle": "Open an ORCA output, input or structure file (or drop it on the window), or build a molecule.",
        "start.open": "📂  Open a file…",
        "start.smiles": "🧪  New molecule from SMILES…",
        "start.examples": "📚  Open an example…",
        "start.orca": "⚙  Set up ORCA…",
        "start.guide": "New here? Read the getting started guide",
        "start.orca_missing": "ORCA is not set up yet: looking at results does not need it, running inputs does.",
        "start.orca_set": "ORCA: {path} ({where})",
        "start.local": "this computer",
        "jobs.go_settings": "Open Settings…",
        "menu.help.examples": "Open the Examples Folder",
        "menu.help.issue": "Report a Problem…",
        "menu.help.licences": "Third-Party Licences",
        "help.no_examples": "The examples folder was not found. In the source tree it is the examples folder at the top.",
        # Display styles & labels
        "style.ball_and_stick": "Ball & Stick",
        "style.stick": "Stick",
        "style.spacefill": "Spacefill",
        "style.wireframe": "Wireframe",
        "label.off": "Off",
        "label.element_index": "Element + Index",
        "label.index": "Index",
        "label.charge": "Charge",
        # Toolbar
        "toolbar.main": "Main Toolbar",
        "toolbar.style": "Style:",
        "toolbar.labels": "Labels:",
        "toolbar.ortho": "Ortho",
        "toolbar.hydrogens": "Hydrogens",
        # Tabs
        "tab.info": "Info",
        "tab.trajectory": "Trajectory",
        "tab.vibrations": "Vibrations",
        "tab.spectra": "Spectra",
        # Measurements & viewer
        "measure.atom": "{label}  ({x:.4f}, {y:.4f}, {z:.4f}) Å",
        "measure.distance": "Distance {a}–{b}: {val:.4f} Å",
        "measure.angle": "Angle {a}–{b}–{c}: {val:.2f}°",
        "measure.dihedral": "Dihedral {a}–{b}–{c}–{d}: {val:.2f}°",
        "measure.hint": "Click an atom to select; Ctrl+click (up to 4) for distance/angle/dihedral; Esc clears",
        # Export image dialog
        "export_img.title": "Export 3D Image",
        "export_img.scale": "Scale factor:",
        "export_img.transparent": "Transparent background",
        "export_img.browse": "Browse…",
        "export_img.path": "Output file:",
        "export_img.filter": "PNG Image (*.png)",
        # File dialogs
        "dialog.open_title": "Open Quantum Chemistry File",
        "dialog.open_filter": (
            "All Supported Files (*.out *.orcrxn *.log *.hess *.xyz *.allxyz *.inp *.gjf *.com *.mol *.sdf *.mol2 *.pdb *.cif *.vasp POSCAR* CONTCAR* *.cube *.cub *.molden *.molden.input *.fchk *.fch);;"
            "ORCA Output (*.out *.log);;"
            "ORCA Hessian (*.hess);;"
            "XYZ Structure/Trajectory (*.xyz *.allxyz);;"
            "ORCA Input (*.inp);;"
            "Gaussian Output (*.log *.out *.fchk *.fch);;"
            "Gaussian Input (*.gjf *.com);;"
            "MDL Molfile / SD (*.mol *.sdf);;"
            "Tripos Mol2 (*.mol2);;"
            "PDB (*.pdb *.ent);;"
            "Periodic CIF / VASP (*.cif *.vasp POSCAR* CONTCAR*);;"
            "Molden Orbitals (*.molden *.molden.input);;"
            "Cube Volume Data (*.cube *.cub);;"
            "All Files (*)"
        ),
        "dialog.save_xyz_title": "Save Structure",
        "dialog.save_xyz_filter": "XYZ Files (*.xyz)",
        "dialog.export_plot_title": "Export Plot",
        "dialog.export_plot_filter": "PNG Image (*.png);;SVG Vector (*.svg)",
        "dialog.export_csv_title": "Export Data as CSV",
        "dialog.export_csv_filter": "CSV Files (*.csv)",
        "dialog.bg_color_title": "Choose Background Colour",
        # Info tab
        "info.abnormal_banner": "Calculation did not terminate normally",
        "info.section_summary": "Calculation Summary",
        "info.section_atoms": "Atom Table",
        "info.copy_summary": "Copy Summary",
        "info.warnings_toggle": "Warnings & Notes ({count})",
        "info.no_warnings": "No warnings",
        "info.file": "File",
        "info.version": "Program Version",
        "info.keywords": "Keywords",
        "info.integral": "Integral approximation",
        "info.integral.RIJCOSX": "RIJCOSX (RI for Coulomb, COSX for exchange)",
        "info.integral.RI-JK": "RI-JK (RI for both Coulomb and exchange)",
        "info.integral.RI-J": "RI-J (RI for Coulomb only)",
        "info.gpu": "GPU",
        "info.gpu.yes": "Yes (RI-JK computed on the GPU)",
        "info.gpu.no": "No",
        "info.charge_mult": "Charge / Multiplicity",
        "info.natoms_formula": "Atoms / Formula",
        "info.final_energy": "Final Single-Point Energy",
        "info.opt_converged": "Optimisation Converged",
        "info.imag_count": "Imaginary Frequencies",
        "info.zpe": "Zero-Point Energy (ZPE)",
        "info.enthalpy": "Enthalpy (H)",
        "info.gibbs": "Gibbs Free Energy (G)",
        "info.s2": "⟨S²⟩ (Open Shell)",
        "info.dipole": "Dipole Moment",
        "info.runtime": "Run Time",
        "info.termination": "Termination",
        "info.status_normal": "Normal",
        "info.status_abnormal": "Abnormal",
        "info.yes": "Yes",
        "info.no": "No",
        "info.na": "—",
        "info.col.index": "Index",
        "info.col.element": "Element",
        "info.col.x": "X (Å)",
        "info.col.y": "Y (Å)",
        "info.col.z": "Z (Å)",
        "info.col.mulliken_q": "Mulliken q",
        "info.col.mulliken_spin": "Mulliken spin",
        "info.col.loewdin_q": "Löwdin q",
        # Trajectory tab
        "traj.frame": "Frame:",
        "traj.fps": "FPS:",
        "traj.loop": "Loop",
        "traj.unit": "Energy unit:",
        "traj.unit.eh": "Eh (absolute)",
        "traj.unit.kcal": "Relative kcal/mol",
        "traj.unit.kj": "Relative kJ/mol",
        "traj.unit.ev": "Relative eV",
        "traj.xlabel_step": "Step / Frame",
        "traj.xlabel_scan": "Scan Coordinate",
        "traj.xlabel_scan_bond": "Scan Bond ({atoms}) (Å)",
        "traj.xlabel_scan_angle": "Scan Angle ({atoms}) (°)",
        "traj.xlabel_scan_dihedral": "Scan Dihedral ({atoms}) (°)",
        "traj.ylabel_eh": "Energy (Eh)",
        "traj.ylabel_rel": "Relative Energy ({unit})",
        "traj.export_frame": "Export Frame XYZ",
        "traj.export_all": "Export All XYZ",
        "traj.export_plot": "Export Plot",
        "traj.export_csv": "Export CSV",
        "traj.tip_first": "First frame",
        "traj.tip_prev": "Previous frame",
        "traj.tip_play": "Play / Pause",
        "traj.tip_next": "Next frame",
        "traj.tip_last": "Last frame",
        "traj.no_energy": "No energy data available for this trajectory",
        # Vibrations tab
        "vib.col.mode": "Mode #",
        "vib.col.freq": "Frequency (cm⁻¹)",
        "vib.col.ir": "IR Intensity (km/mol)",
        "vib.show_trans_rot": "Show trans/rot zero modes",
        "vib.amplitude": "Amplitude:",
        "vib.speed": "Speed:",
        "vib.play": "Play",
        "vib.pause": "Pause",
        "vib.stop": "Stop & Reset",
        "vib.show_arrows": "Show displacement arrows",
        "vib.export_xyz": "Export Animation XYZ (20 frames)",
        "vib.source_hess": "Source: .hess file",
        "vib.source_out": "Source: .out output",
        "vib.no_mode_selected": "Please select a vibrational mode first.",
        # Spectra tab
        "spec.type": "Spectrum:",
        "spec.type.ir": "IR Spectrum",
        "spec.type.uvvis": "UV-Vis Absorption Spectrum",
        "spec.type.nmr": "NMR",
        "spec.type.raman": "Raman Spectrum",
        "spec.type.vcd": "VCD Spectrum",
        "spec.type.ecd": "ECD Spectrum",
        "spec.raman_activity": "Activity",
        "spec.raman_intensity": "Scattering intensity",
        "spec.laser_tip": "Laser wavelength; intensity = (ν₀−ν)⁴·S/[ν(1−e^(−hcν/kT))] at 298.15 K, scaled so the strongest line matches the largest activity",
        "spec.gauge_length": "Length gauge",
        "spec.gauge_velocity": "Velocity gauge",
        "spec.gauge_tip": "Rotatory strengths in the length or the (origin-independent) velocity gauge",
        "spec.raman_ylabel": r"Raman activity ($\mathrm{\AA^4\,amu^{-1} / cm^{-1}}$)",
        "spec.raman_ylabel_int": "Raman intensity (relative)",
        "spec.raman_ylabel_norm": "Normalised Raman intensity",
        "spec.raman_stick_label": r"Raman activity ($\mathrm{\AA^4/amu}$)",
        "spec.raman_stick_int": "Intensity (relative)",
        "spec.cd_ylabel": r"$\Delta\varepsilon$ ($\mathrm{L\cdot mol^{-1}\cdot cm^{-1}}$)",
        "spec.cd_ylabel_norm": r"Normalised $\Delta\varepsilon$",
        "spec.vcd_stick_label": r"Rotatory strength $R$ ($\mathrm{10^{-44}\,esu^2\,cm^2}$)",
        "spec.ecd_stick_label": r"Rotatory strength $R$ ($\mathrm{10^{-40}\,cgs}$)",
        "spec.ecd_hover": "State {idx}: {ev:.3f} eV | {nm:.1f} nm | R = {r:+.2f}",
        "spec.ecd_hint": "Tip: hover a line for the state's energy and rotatory strength; the sign is the Cotton effect",
        "nmr.nucleus": "Nucleus:",
        "nmr.use_reference": "Convert to chemical shift δ",
        "nmr.sigma_ref": "Reference σ:",
        "nmr.ref_from_file": "From reference output…",
        "nmr.ref_from_file_tip": "Pick the NMR output of a reference molecule (e.g. TMS) at the same method, basis and solvent; its mean shielding of this element becomes σ_ref; δ = σ_ref − σ",
        "nmr.ref_filter": "ORCA output (*.out *.log);;All files (*)",
        "nmr.ref_usual": "Experimental reference: {compound}.",
        "nmr.ref_from": "σ_ref from {file}.",
        "nmr.showing_sigma": "Showing shieldings σ (no reference set).",
        "nmr.ref_none_in_file": "{file} has no {element} shieldings",
        "nmr.ref_set": "Reference shielding of {element} set to {value:.3f} ppm (from {file})",
        "nmr.merge": "Merge peaks within:",
        "nmr.merge_tip": "Nuclei whose values differ by at most this much become one peak (e.g. the three H of a methyl); 0 = no merging",
        "nmr.broaden": "Broadened curve",
        "nmr.col.atoms": "Atoms",
        "nmr.col.n": "Count",
        "nmr.col.sigma": "σ (ppm)",
        "nmr.col.delta": "δ (ppm)",
        "nmr.col.aniso": "Anisotropy",
        "nmr.couplings": "Spin-spin couplings",
        "nmr.col.pair": "Pair",
        "nmr.col.j": "J (Hz)",
        "nmr.xlabel_delta": "{iso} chemical shift δ (ppm)",
        "nmr.xlabel_sigma": "{iso} shielding σ (ppm)",
        "nmr.ylabel": "Nuclei",
        "nmr.no_shielding": "Couplings only, no shielding tensors in this output (add shift to %eprnmr)",
        "spec.shape": "Line shape:",
        "spec.shape.lorentzian": "Lorentzian",
        "spec.shape.gaussian": "Gaussian",
        "spec.fwhm_ir": "FWHM (cm⁻¹):",
        "spec.fwhm_uv": "FWHM (eV):",
        "spec.scale": "Scale factor:",
        "spec.xunit": "X axis:",
        "spec.xmin": "X range:",
        "spec.to": "to",
        "spec.sticks": "Sticks",
        "spec.normalise": "Normalise",
        "spec.export_plot": "Export Plot",
        "spec.export_csv": "Export CSV",
        "spec.ir_xlabel": r"Wavenumber ($\mathrm{cm^{-1}}$)",
        "spec.ir_ylabel": r"IR Intensity ($\mathrm{km\cdot mol^{-1} / cm^{-1}}$)",
        "spec.ir_ylabel_norm": "Normalised IR Intensity",
        "spec.ir_stick_label": "Integrated IR Intensity (km/mol)",
        "spec.uv_xlabel_nm": "Wavelength (nm)",
        "spec.uv_xlabel_ev": "Excitation Energy (eV)",
        "spec.uv_xlabel_cm1": r"Wavenumber ($\mathrm{cm^{-1}}$)",
        "spec.uv_ylabel": r"Molar Absorptivity $\varepsilon$ ($\mathrm{L\cdot mol^{-1}\cdot cm^{-1}}$)",
        "spec.uv_ylabel_norm": "Normalised Absorbance",
        "spec.uv_fosc_ylabel": r"Oscillator Strength $f_{\mathrm{osc}}$",
        "spec.uv_hover": "State {idx}: {ev:.3f} eV | {nm:.1f} nm | f = {fosc:.4f}",
        "spec.ir_hint": "Tip: click near a stick to animate that mode in Vibrations",
        "spec.uv_hint": "Tip: hover over a stick to inspect state energy, λ and f_osc",
        # Settings dialog
        "settings.title": "Settings",
        "settings.tab_general": "General",
        "settings.tab_tools": "External Programs",
        "settings.language": "Language:",
        "settings.lang_auto": "Auto (System)",
        "settings.lang_zh": "简体中文",
        "settings.lang_en": "English",
        "settings.lang_restart_note": "Language change takes effect after restart",
        "settings.atom_base": "Atom numbering base:",
        "settings.atom_base_0": "0-based (ORCA convention)",
        "settings.atom_base_1": "1-based",
        "settings.energy_unit": "Default energy unit:",
        "settings.display_style": "Default display style:",
        "settings.bg_color": "Default background colour:",
        "settings.choose_color": "Choose Colour…",
        "settings.tool.mode": "Execution mode:",
        "settings.tool.mode_win_native": "Windows Native",
        "settings.tool.mode_wsl": "WSL",
        "settings.tool.mode_native": "Linux native",
        "settings.tool.mode_mac_native": "macOS native",
        "settings.tool.path": "Executable path:",
        "settings.tool.browse": "Browse…",
        "settings.tool.distro": "WSL distribution:",
        "settings.tool.env": "Environment setup command:",
        "settings.tool.env_placeholder": "source ~/env/orca.sh",
        "settings.tool.autofill": "Pick Companion Tools Automatically",
        "settings.tool.companion_auto_placeholder": "Empty = automatic: from the ORCA installation of the output's version",
        "settings.companion_auto_note": "orca_plot, orca_vpot and orca_2mkl are taken from the ORCA installation that matches the output file's ORCA version (ORCA 6 tools cannot read ORCA 7 files). A program entered below is used for every file only when it is somewhere else.",
        "settings.tool.test": "Test",
        "settings.tool.run_test_job": "Run Test Job",
        "settings.tool.testing": "Checking…",
        "settings.tool.running_job": "Running H₂ test job…",
        "settings.tool.test_ok": "OK: {msg}",
        "tool.orca_version": "(ORCA {v})",
        "tool.orca_untested": "Orcanvas is tested with ORCA {tested}: outputs mostly read, inputs are written in ORCA 6 syntax; try a small job first.",
        "settings.tool.test_fail": "Failed: {msg}",
        "settings.tool.job_ok": "Test job succeeded (ORCA TERMINATED NORMALLY)",
        "settings.tool.job_fail": "Test job failed — expand log for details",
        "settings.tool.show_log": "Show Log",
        "settings.tool.hide_log": "Hide Log",
        "settings.tool.warn_wsl_path": "In WSL mode the path should be a Linux path starting with /",
        "settings.tool.warn_native_missing": "Path does not exist locally (still allowed to save)",
        "settings.tool.browse_title": "Select External Executable",
        "settings.orca.group": "ORCA Installations",
        "settings.orca.add": "Add",
        "settings.orca.remove": "Remove",
        "settings.orca.set_default": "Set as Default",
        "settings.orca.name": "Name:",
        "settings.orca.name_placeholder": "e.g. ORCA 7.0.0",
        "settings.orca.unnamed": "ORCA",
        "settings.orca.default_badge": " — default",
        "settings.orca.mode_native": "Native",
        "settings.orca.mode_wsl": "WSL",
        "settings.btn_ok": "OK",
        "settings.btn_cancel": "Cancel",
        "settings.btn_apply": "Apply",
        # About dialog
        "about.title": "About Orcanvas",
        "about.body": (
            "<h3>Orcanvas {version}</h3>"
            "<p>Open-source cross-platform GUI for ORCA quantum chemistry.</p>"
            "<p>Licence: MIT License</p>"
            "<p>Homepage: <a href='{url}'>{url}</a></p>"
            "<p>Third-party software used by this program (Qt / PySide6, dynamically linked under LGPL-3.0, "
            "VTK, NumPy, Matplotlib and others) is under its own licences: see Help → Third-Party Licences. "
            "Orcanvas is not affiliated with the ORCA developers.</p>"
            "<p><b>Environment:</b><br>{deps}</p>"
        ),
    },
}

def _merge_extra() -> None:
    from orcanvas.gui import (strings_build, strings_export, strings_extra, strings_jobs, strings_orbitals,
                              strings_struct, strings_symmetry, strings_cube, strings_files,
                              strings_library, strings_methods, strings_reaction, strings_remote, strings_support,
                              strings_thermo)

    for module in (strings_extra, strings_jobs, strings_struct, strings_orbitals, strings_build, strings_export,
                   strings_symmetry, strings_cube, strings_library, strings_remote, strings_thermo, strings_methods,
                   strings_support, strings_files, strings_reaction):
        for lang, table in module.EXTRA.items():
            TRANSLATIONS.setdefault(lang, {}).update(table)


_merge_extra()

_current_language: str = "zh_CN"


def detect_system_language() -> str:
    """Detect whether the current OS locale prefers Simplified Chinese or English."""
    try:
        from PySide6.QtCore import QLocale

        name = QLocale.system().name()
        if name.lower().startswith("zh"):
            return "zh_CN"
        if name:
            return "en"
    except Exception:
        pass

    env_lang = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    if env_lang.lower().startswith("zh"):
        return "zh_CN"
    loc = locale.getlocale()[0] or ""
    if loc.lower().startswith(("zh", "chinese")):
        return "zh_CN"
    return "en"


def set_language(lang: str) -> str:
    """Set the active UI language (``'auto'``, ``'zh_CN'``, or ``'en'``)."""
    global _current_language
    if lang == "auto":
        _current_language = detect_system_language()
    elif lang in TRANSLATIONS:
        _current_language = lang
    else:
        _current_language = "en"
    return _current_language


def get_language() -> str:
    """Return the active UI language code (``'zh_CN'`` or ``'en'``)."""
    return _current_language


def tr(key: str, **kwargs: Any) -> str:
    """Translate ``key`` into the active language with optional ``str.format`` kwargs."""
    table = TRANSLATIONS.get(_current_language, TRANSLATIONS["en"])
    text = table.get(key)
    if text is None:
        text = TRANSLATIONS["en"].get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text
