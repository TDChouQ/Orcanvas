"""Texts for files of other programs (.molden, Gaussian .log/.fchk) and NBO results."""

from __future__ import annotations

EXTRA: dict[str, dict[str, str]] = {
    "zh_CN": {
        "orb.running_own": "正在计算第 {n} 号轨道…",
        "orb.own_tip": "用文件里的基组和轨道系数直接计算，不需要 orca_plot。",
        "orb.own_density_tip": "由占据轨道直接计算。用了赝势（ECP）的元素不含内层电子。",
        "orb.no_esp_own": "静电势需要 ORCA 的 .gbw 文件和 orca_vpot，从这种文件里算不出来。",
        "orb.err.basis": "不能用这个文件里的基组或轨道系数。",
        "note.orbitals_not_normalised": "{file}：按已知的几种写法读取，占据轨道都没有归一化，轨道图可能不对，"
                                        "请和写出这个文件的程序对照。",
        "note.link1_jobs": "输出里有 {n} 个计算，显示的是最后一个的结果。",
        "note.no_basis": "{file}：不能用文件里的基组画轨道（{reason}）。",
        "note.what.orbitals": "轨道",
        "menu.tools.nbo": "NBO 分析...",
        "menu.tools.nbo_tip": "输出文件里有 NBO 程序的结果时可用",
        "nbo.title": "NBO 分析",
        "nbo.tab.pairs": "供体–受体相互作用",
        "nbo.tab.orbitals": "自然键轨道",
        "nbo.min_e2": "E(2) 不小于",
        "nbo.between": "只看分子之间",
        "nbo.between_tip": "只列出供体和受体在不同分子（NBO 里的 unit）上的相互作用，例如氢键",
        "nbo.hide_rydberg": "不看 Rydberg 轨道",
        "nbo.col.donor": "供体 NBO (i)",
        "nbo.col.acceptor": "受体 NBO (j)",
        "nbo.col.spin": "自旋",
        "nbo.col.occ": "占据数",
        "nbo.col.energy": "能量 (Eh)",
        "nbo.count": "显示 {n} / {total} 条",
        "nbo.hint": "E(2) 是二阶微扰稳定化能，越大说明供体到受体的离域越强。选中一行，相关原子会在三维视图里高亮。"
                    "BD 成键，BD* 反键，LP 孤对，CR 内层，RY Rydberg。",
    },
    "en": {
        "orb.running_own": "Computing orbital {n}…",
        "orb.own_tip": "Computed from the basis set and coefficients in the file; orca_plot is not needed.",
        "orb.own_density_tip": "Computed from the occupied orbitals. Elements with an effective core potential lack "
                               "their core electrons.",
        "orb.no_esp_own": "The electrostatic potential needs ORCA's .gbw file and orca_vpot; it cannot be computed "
                          "from this kind of file.",
        "orb.err.basis": "The basis set or the coefficients in this file cannot be used.",
        "note.orbitals_not_normalised": "{file}: in none of the known conventions are the occupied orbitals "
                                        "normalised, so the orbital pictures may be wrong. Please compare with the "
                                        "program that wrote the file.",
        "note.link1_jobs": "The output contains {n} calculations; results are from the last one.",
        "note.no_basis": "{file}: orbitals cannot be drawn from the basis set in this file ({reason}).",
        "note.what.orbitals": "orbitals",
        "menu.tools.nbo": "NBO Analysis...",
        "menu.tools.nbo_tip": "Available when the output contains results of the NBO program",
        "nbo.title": "NBO Analysis",
        "nbo.tab.pairs": "Donor–acceptor interactions",
        "nbo.tab.orbitals": "Natural bond orbitals",
        "nbo.min_e2": "E(2) at least",
        "nbo.between": "Between molecules only",
        "nbo.between_tip": "Only interactions whose donor and acceptor are on different molecules (NBO units), "
                           "for example hydrogen bonds",
        "nbo.hide_rydberg": "Hide Rydberg orbitals",
        "nbo.col.donor": "Donor NBO (i)",
        "nbo.col.acceptor": "Acceptor NBO (j)",
        "nbo.col.spin": "Spin",
        "nbo.col.occ": "Occupancy",
        "nbo.col.energy": "Energy (Eh)",
        "nbo.count": "{n} of {total} shown",
        "nbo.hint": "E(2) is the second-order stabilisation energy: the larger, the stronger the delocalisation from "
                    "donor to acceptor. Select a row to highlight its atoms in the 3-D view. BD bond, BD* antibond, "
                    "LP lone pair, CR core, RY Rydberg.",
    },
}
