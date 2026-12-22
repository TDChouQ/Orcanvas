"""Additional translation entries (iteration 1C onward), merged into ``i18n.TRANSLATIONS``.

Kept separate so ``i18n.py`` stays a manageable size. Keys must exist in both languages
(checked by ``tests/test_gui_panels.py``).
"""

from __future__ import annotations

EXTRA: dict[str, dict[str, str]] = {
    "zh_CN": {
        # measurement wording (G6): two atoms are not necessarily bonded
        "measure.distance": "距离 {a}–{b}：{val:.4f} Å",
        "measure.angle": "角度 {a}–{b}–{c}：{val:.2f}°",
        "measure.hint": "左键选中原子，Ctrl+左键多选（最多 4 个）测量距离/角度/二面角，Esc 清除",
        # info panel
        "info.opt_status.converged": "已收敛",
        "info.opt_status.not_converged": "未收敛",
        "info.opt_status.incomplete": "未完成",
        "info.job_types": "任务类型",
        "info.homo_lumo": "HOMO / LUMO",
        "info.homo_lumo_value": "{homo:.4f} / {lumo:.4f} eV（{spin}）",
        "info.gap": "HOMO–LUMO 能隙",
        "info.spin_alpha": "α",
        "info.spin_beta": "β",
        "info.spin_restricted": "闭壳层",
        "info.solvation": "溶剂化能 (CPCM)",
        "info.gsolv": "溶剂化自由能 (GSOLV)",
        "info.gsolv_thermal": "热力学溶剂化自由能 ΔGsolv(T)",
        "info.gibbs_correction": "自由能校正 G − E(el)",
        "info.temperature": "温度 / 压力",
        "info.temperature_value": "{t:.2f} K / {p:.2f} atm",
        "info.errors_title": "失败原因",
        "info.banner_failed": "计算失败：{reason}",
        "info.banner_incomplete": "计算未结束（可能仍在运行，或被中断）",
        "info.col.loewdin_spin": "Löwdin 自旋",
        "info.col.hirshfeld_q": "Hirshfeld 电荷",
        "info.col.natural_q": "NPA 电荷",
        "info.col.esp_q": "ESP 拟合电荷",
        # error codes from the parser
        "err.scf_not_converged": "SCF 未收敛",
        "err.input_error": "输入文件有错（关键词无法识别或重复）",
        "err.error_termination": "ORCA 在 {detail} 模块出错终止",
        "err.orca_error": "ORCA 报错",
        "err.gaussian_error": "Gaussian 出错终止",
        "err.xtb_missing": "找不到 xtb 程序：请设置 XTBEXE 环境变量，或把 xtb 放到 ORCA 所在目录",
        "err.opt_not_converged": "结构优化在最大步数内未收敛",
        # document notes
        "note.reaction_path": "{kind} 路径：{n} 个点，来自 {files}。",
        "note.goat_ensemble": "GOAT 构象系综：{n} 个构象，来自 {file}。",
        "note.goat_no_ensemble": "输出里有 GOAT 构象表，但 {file} 缺失或对不上（{reason}）。",
        "note.md_loaded": "分子动力学轨迹：{n} 帧，{t} fs，来自 {files}。",
        "app.cancel_loading": "取消",
        "app.loading_cancelled": "已取消打开 {filename}",
        "note.md_no_traj": "这是分子动力学计算，但没有找到输出里写的轨迹文件（Dump Position 的 Filename）。",
        "note.irc_sparse": "没有找到 {trj}：能量曲线是完整的，但只有过渡态和两个端点有结构。重新跑 IRC 时保留这个文件即可看到整条路径的动画。",
        "note.neb_no_images": "没有找到 {trj}：只显示能量曲线，没有各个 image 的结构。",
        "note.orca_version_untested": "这是 ORCA {v} 的输出，Orcanvas 是按 ORCA {tested} 测试的。大部分结果应能读出，但请对照输出核对数值。",
        "note.periodic_loaded": "{file}：周期性晶胞 a = {a}、b = {b}、c = {c} Å，α = {alpha}、β = {beta}、γ = {gamma}°。ORCA 不做周期性计算，这里只显示和转存。",
        "note.poscar_selective": "{file}：选择性动力学（T/F 标记）没有保留。",
        "periodic.box_written": "这个结构没有晶胞，{name} 里写入的是一个 {a} × {b} × {c} Å 的正交盒子（分子外围各留 5 Å）。",
        "note.cif_no_position": "{n} 个原子在 CIF 里没有坐标（? 或 .），已略去。",
        "note.cif_disorder": "{n} 个位点的占有率小于 1（无序结构）：全部画了出来，会有重叠的原子。",
        "note.cif_symmetry": "不对称单元 {unique} 个原子，{n} 个对称操作，晶胞内共 {atoms} 个原子。",
        "note.gjf_tv_partial": "{file} 只有 {n} 行 Tv（一维或二维周期），没有读入晶胞。",
        "note.multiscale_out": "多尺度计算（{tag}）：显示的能量是整个体系的总能量；高层 {n} 个原子。",
        "note.thermo_multi_t": "输出里有 {temps} K 几组热化学，这里显示的是 {shown} K 的；其他温度可以用“重算热化学”得到。",
        "note.multiscale_start_only": "这个输出只打印了 QM 区的坐标，旁边也没有对应的 _trj.xyz 或 .xyz：显示的是【起始结构】，不是优化后的结构。",
        "note.utf16_output": "{file} 是 UTF-16 编码（PowerShell 重定向保存的），已按 UTF-16 读取。",
        "note.not_terminated": "计算没有正常结束（输出可能不完整，或任务仍在运行）。",
        "note.opt_not_converged": "结构优化未收敛。",
        "note.opt_incomplete": "输出结束时结构优化还没有完成。",
        "note.scan_multi_d": "这是 {n} 个参数的柔性扫描，能量曲线按步数显示（两个参数的扫描会画成二维势能面图）。",
        "note.sibling_unreadable": "无法读取 {file}：{error}",
        "note.sibling_mismatch": "已忽略 {file}：它不属于这个输出（{reason}）。",
        "note.sibling_used": "已使用 {file} 中的{what}数据。",
        "note.xyz_truncated": "{file} 的最后一帧不完整，已跳过。",
        "note.vib_multiple_blocks": "输出里有 {n} 次频率计算，显示的是最后一次。",
        "note.multi_job": "输出包含 {n} 个任务（$new_job），显示的是最后一个任务的结果。",
        "note.inp_note": "{text}",
        "note.reason.different atoms": "原子不同",
        "note.reason.energies differ": "能量对不上",
        "note.reason.different geometry": "结构不同",
        "note.reason.point count differs": "点数不同",
        "note.what.scan": "扫描",
        "note.what.vibrations": "振动",
        "note.what.final structure": "优化后的整个体系结构",
        # external-tool check results (G7)
        "tool.ok_native": "找到可执行文件：{path}",
        "tool.ok_wsl": "已在 WSL（{distro}）中确认可执行：{path}",
        "tool.empty_path": "程序路径为空。",
        "tool.not_found": "文件不存在：{path}",
        "tool.not_file": "不是文件：{path}",
        "tool.not_executable": "文件没有执行权限：{path}",
        "tool.wsl_missing": "这台电脑上找不到 wsl.exe。",
        "tool.timeout": "等待 {seconds} 秒后超时。",
        "tool.launch_failed": "无法启动：{error}",
        "tool.wsl_not_executable": "在 WSL 中无法执行：{path} {detail}",
        "tool.bad_mode": "不支持的运行方式：{mode}",
        # vibrations (G4)
        "vib.ir_missing_tip": "ORCA 没有给出这个模式的红外强度（虚频模式通常不列出）",
        # trajectory convergence plot (S1)
        "traj.show_convergence": "显示收敛判据",
        "traj.conv_ylabel": "相对于阈值的倍数（对数）",
        "traj.conv.energy_change": "能量变化",
        "traj.conv.rms_gradient": "RMS 梯度",
        "traj.conv.max_gradient": "最大梯度",
        "traj.conv.rms_step": "RMS 步长",
        "traj.conv.max_step": "最大步长",
        "traj.conv_threshold": "收敛阈值",
        "app.loading": "正在读取 {filename} …",
    },
    "en": {
        "measure.distance": "Distance {a}–{b}: {val:.4f} Å",
        "measure.angle": "Angle {a}–{b}–{c}: {val:.2f}°",
        "measure.hint": "Click an atom to select; Ctrl+click (up to 4) for distance/angle/dihedral; Esc clears",
        "info.opt_status.converged": "Converged",
        "info.opt_status.not_converged": "Not converged",
        "info.opt_status.incomplete": "Not finished",
        "info.job_types": "Job type",
        "info.homo_lumo": "HOMO / LUMO",
        "info.homo_lumo_value": "{homo:.4f} / {lumo:.4f} eV ({spin})",
        "info.gap": "HOMO–LUMO gap",
        "info.spin_alpha": "α",
        "info.spin_beta": "β",
        "info.spin_restricted": "closed shell",
        "info.solvation": "Solvation energy (CPCM)",
        "info.gsolv": "Solvation free energy (GSOLV)",
        "info.gsolv_thermal": "Thermal solvation free energy ΔGsolv(T)",
        "info.gibbs_correction": "Free-energy correction G − E(el)",
        "info.temperature": "Temperature / pressure",
        "info.temperature_value": "{t:.2f} K / {p:.2f} atm",
        "info.errors_title": "Why it failed",
        "info.banner_failed": "Calculation failed: {reason}",
        "info.banner_incomplete": "Calculation not finished (still running, or interrupted)",
        "info.col.loewdin_spin": "Löwdin spin",
        "info.col.hirshfeld_q": "Hirshfeld q",
        "info.col.natural_q": "Natural q (NPA)",
        "info.col.esp_q": "ESP-fitted q",
        "err.scf_not_converged": "SCF did not converge",
        "err.input_error": "Input error (unrecognised or duplicated keyword)",
        "err.error_termination": "ORCA stopped with an error in {detail}",
        "err.orca_error": "ORCA error",
        "err.gaussian_error": "Gaussian stopped with an error",
        "err.xtb_missing": "xtb not found: set XTBEXE or put xtb next to the ORCA binaries",
        "err.opt_not_converged": "Geometry optimisation did not converge within the maximum number of cycles",
        "note.reaction_path": "{kind} path: {n} points from {files}.",
        "note.goat_ensemble": "GOAT ensemble: {n} conformers from {file}.",
        "note.goat_no_ensemble": "GOAT ensemble table found, but {file} is missing or does not match ({reason}).",
        "note.md_loaded": "MD trajectory: {n} frames, {t} fs, from {files}.",
        "app.cancel_loading": "Cancel",
        "app.loading_cancelled": "Opening {filename} was cancelled",
        "note.md_no_traj": "MD run, but the position file named in the output (Dump Position Filename) was not found.",
        "note.irc_sparse": "{trj} is missing: the energy profile is complete, but only the TS and the end points have structures. Keep this file to animate the whole path.",
        "note.neb_no_images": "{trj} is missing: the energy profile is shown without the image structures.",
        "note.orca_version_untested": "Written by ORCA {v}; Orcanvas is tested with ORCA {tested}. Most results should read, but check the numbers against the output.",
        "periodic.box_written": "This structure has no cell: {name} has an orthogonal {a} × {b} × {c} Å box (5 Å around the molecule).",
        "note.periodic_loaded": "{file}: periodic cell a = {a}, b = {b}, c = {c} Å, α = {alpha}, β = {beta}, γ = {gamma}°. ORCA does not run periodic calculations; the cell is shown and kept when saving.",
        "note.poscar_selective": "{file}: selective dynamics flags were not kept.",
        "note.cif_no_position": "{n} atoms have no position in the CIF (? or .) and were left out.",
        "note.cif_disorder": "{n} sites are partly occupied (a disordered structure): all are drawn, so some atoms overlap.",
        "note.cif_symmetry": "{unique} atoms in the asymmetric unit, {n} symmetry operations: {atoms} atoms in the cell.",
        "note.gjf_tv_partial": "{file} has {n} Tv lines (one- or two-dimensional periodicity); the cell was not read.",
        "note.multiscale_out": "Multiscale run ({tag}): the energy is the whole system's; {n} atoms at the high level.",
        "note.thermo_multi_t": "The output has thermochemistry at {temps} K; the values shown are for {shown} K (Thermochemistry recomputes any other temperature).",
        "note.multiscale_start_only": "This output prints only the QM part's coordinates and no _trj.xyz / .xyz belonging to it was found: the structure shown is the STARTING structure, not the optimised one.",
        "note.utf16_output": "{file} was saved as UTF-16 (PowerShell redirection); it was read as such.",
        "note.not_terminated": "The job did not terminate normally (output incomplete, or still running).",
        "note.opt_not_converged": "Geometry optimisation did not converge.",
        "note.opt_incomplete": "The optimisation had not finished when the output ended.",
        "note.scan_multi_d": "{n}-parameter relaxed scan: the energy is plotted against the step number (two-parameter scans are drawn as 2-D maps).",
        "note.sibling_unreadable": "Could not read {file}: {error}",
        "note.sibling_mismatch": "Ignored {file}: it does not belong to this output ({reason}).",
        "note.sibling_used": "Using {what} data from {file}.",
        "note.xyz_truncated": "The last frame of {file} is incomplete and was skipped.",
        "note.vib_multiple_blocks": "{n} frequency calculations found; showing the last one.",
        "note.multi_job": "The output contains {n} jobs ($new_job); results are from the last job.",
        "note.inp_note": "{text}",
        "note.reason.different atoms": "different atoms",
        "note.reason.energies differ": "energies differ",
        "note.reason.different geometry": "different geometry",
        "note.reason.point count differs": "point count differs",
        "note.what.scan": "scan",
        "note.what.vibrations": "vibration",
        "note.what.final structure": "the optimised whole system",
        "tool.ok_native": "Found executable: {path}",
        "tool.ok_wsl": "Executable verified in WSL ({distro}): {path}",
        "tool.empty_path": "Tool path is empty.",
        "tool.not_found": "File does not exist: {path}",
        "tool.not_file": "Not a file: {path}",
        "tool.not_executable": "File is not executable: {path}",
        "tool.wsl_missing": "wsl.exe was not found on this computer.",
        "tool.timeout": "Timed out after {seconds} s.",
        "tool.launch_failed": "Could not start: {error}",
        "tool.wsl_not_executable": "Not executable in WSL: {path} {detail}",
        "tool.bad_mode": "Unsupported run mode: {mode}",
        "vib.ir_missing_tip": "ORCA printed no IR intensity for this mode (imaginary modes are usually omitted)",
        "traj.show_convergence": "Show convergence criteria",
        "traj.conv_ylabel": "Value / threshold (log scale)",
        "traj.conv.energy_change": "Energy change",
        "traj.conv.rms_gradient": "RMS gradient",
        "traj.conv.max_gradient": "Max gradient",
        "traj.conv.rms_step": "RMS step",
        "traj.conv.max_step": "Max step",
        "traj.conv_threshold": "Threshold",
        "app.loading": "Loading {filename} …",
    },
}


def _tr_or(key: str, fallback: str) -> str:
    from orcanvas.gui.i18n import TRANSLATIONS, get_language

    return TRANSLATIONS.get(get_language(), {}).get(key) or TRANSLATIONS["en"].get(key) or fallback


def translate_note(code: str, params: dict) -> str:
    """Translate a :class:`orcanvas.io.registry.Note`, localising known parameter values."""
    from orcanvas.gui.i18n import tr

    p = dict(params)
    if "reason" in p:
        p["reason"] = _tr_or(f"note.reason.{p['reason']}", str(p["reason"]))
    if "what" in p:
        p["what"] = _tr_or(f"note.what.{p['what']}", str(p["what"]))
    return tr(f"note.{code}", **p)


def translate_error(code: str, detail: str) -> str:
    """Translate an :class:`orcanvas.io.orca_types.ErrorInfo`; ORCA's own text is appended where useful."""
    from orcanvas.gui.i18n import get_language, tr

    text = tr(f"err.{code}", detail=detail)
    if code in ("orca_error", "input_error", "gaussian_error") and detail:
        sep = "：" if get_language() == "zh_CN" else ": "
        text = f"{text}{sep}{detail}"
    return text
