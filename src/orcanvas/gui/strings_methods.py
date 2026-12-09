"""Translations for the methods-section generator (Tools → Methods Section for a Paper)."""

from __future__ import annotations

EXTRA: dict[str, dict[str, str]] = {
    "zh_CN": {
        "menu.tools.methods": "生成论文计算方法…",
        "meth.title": "论文计算方法（中英文）",
        "meth.files": "用到的输出文件（勾选要写进去的）：",
        "meth.add_files": "添加输出文件…",
        "meth.add_tabs": "加入已打开的输出",
        "meth.remove": "移除",
        "meth.scope": "引用范围：",
        "meth.scope.concise": "精简（程序、方法、基组、色散、溶剂等）",
        "meth.scope.standard": "标准（再加 ORCA 列出的高优先级算法论文）",
        "meth.scope.full": "完整（再加 ORCA 建议的补充引用）",
        "meth.scope_tip": "ORCA 6.1 在每个输出末尾列出了建议引用的论文。精简只引用泛函、基组、色散、溶剂模型等"
                          "必需的文献；标准再加上 ORCA 认为高优先级的算法论文（RIJCOSX、解析 Hessian 等）；"
                          "完整再加上 ORCA 建议的补充引用。",
        "meth.tab.zh": "中文",
        "meth.tab.en": "English",
        "meth.body": "正文（可以直接改）：",
        "meth.refs.zh": "参考文献（GB/T 7714-2015）：",
        "meth.refs.en": "References (ACS style):",
        "meth.copy_body": "复制正文",
        "meth.copy_refs": "复制参考文献",
        "meth.copy_all": "全部复制",
        "meth.save_txt": "保存为文本…",
        "meth.bibtex": "导出 BibTeX…",
        "meth.ris": "导出 RIS（EndNote / Zotero / NoteExpress）…",
        "meth.copied": "已复制到剪贴板",
        "meth.saved": "已保存：{path}",
        "meth.notes": "请核对：",
        "meth.note_always": "文字只写了输出文件里能确认的设置；参考文献都按 DOI 与 Crossref 核对过。投稿前请通读一遍，"
                            "按期刊要求调整格式。",
        "meth.empty": "先勾选至少一个 ORCA 输出文件（.out）。",
        "meth.read_error": "{file}：读取失败（{error}）",
        "meth.filter": "ORCA 输出 (*.out *.log);;所有文件 (*)",
        "meth.note.no_input": "所选文件里没有找到 ORCA 的输入回显，可能不是 ORCA 输出。",
        "meth.note.not_normal": "{file} 没有正常结束，确认这个计算确实可以写进论文。",
        "meth.note.no_version": "没有读到 ORCA 版本号，请手动补上。",
        "meth.note.several_versions": "这些文件来自不同的 ORCA 版本（{versions}），通常应统一用同一版本。",
        "meth.note.mixed_6_7": "所选文件同时有 ORCA 6 和 ORCA 7 的输出。两个版本的能量不一定能直接比较，例如含 P86 相关的泛函（BP86 等）在 ORCA 7.0 里改了（局域部分由 PW 改为 PZ81）。",
        "meth.note.unknown_method": "方法 {method} 不在文献库里，没有写它的介绍和引用，请手动补充。",
        "meth.note.method_ref_partial": "{method} 只引用了基础方法的文献，请补充该变体的原始文献。",
        "meth.note.method_ref_missing": "{method} 的原始文献不在文献库里，请手动补充。",
        "meth.note.no_dispersion": "{method} 没有加色散校正。如果是有意为之可以忽略；多数体系建议加 D3(BJ) 或 D4。",
        "meth.note.basis_ref_missing": "基组 {basis} 的文献不在文献库里，请手动补充。",
        "meth.note.ecp_ref": "{elements} 使用了有效核势（ECP），请按 ORCA 输出开头列出的文献补充 ECP 的引用。",
        "meth.note.ref_unchecked": "这条文献是 ORCA 输出里打印的原文，没有 DOI，未经核对：{text}",
        "meth.note.solvation_ref_missing": "溶剂模型 {model} 的文献不在文献库里，请手动补充。",
        "meth.note.min_has_imag": "{file} 是优化+频率，但有 {n} 个虚频，结构不是极小点，文字里没有写“无虚频”。",
        "meth.note.ts_not_one_imag": "{file} 是过渡态，但虚频数是 {n}（应为 1），请检查。",
        "meth.note.qmmm_details": "QM/MM 只写了 QM 区域的水平，请补充力场、QM 区域选取和嵌入方式等细节。",
        "meth.note.combination_check": "最后一句“Gibbs 自由能 = 单点能 + 热校正”是按文件推测的组合方式，不是这样算的请删掉。",
    },
    "en": {
        "menu.tools.methods": "Methods Section for a Paper…",
        "meth.title": "Methods section (English and Chinese)",
        "meth.files": "Outputs used (tick the ones to describe):",
        "meth.add_files": "Add Outputs…",
        "meth.add_tabs": "Add Open Outputs",
        "meth.remove": "Remove",
        "meth.scope": "References:",
        "meth.scope.concise": "Concise (program, method, basis, dispersion, solvent …)",
        "meth.scope.standard": "Standard (plus ORCA's high-priority algorithm papers)",
        "meth.scope.full": "Full (plus ORCA's suggested additional papers)",
        "meth.scope_tip": "ORCA 6.1 lists suggested citations at the end of every output. Concise cites only what a "
                          "methods section needs (functional, basis set, dispersion, solvation …); Standard adds the "
                          "algorithm papers ORCA marks as high priority (RIJCOSX, analytic Hessian …); Full adds "
                          "ORCA's suggested additional citations.",
        "meth.tab.zh": "中文",
        "meth.tab.en": "English",
        "meth.body": "Text (you can edit it here):",
        "meth.refs.zh": "参考文献 (GB/T 7714-2015):",
        "meth.refs.en": "References (ACS style):",
        "meth.copy_body": "Copy Text",
        "meth.copy_refs": "Copy References",
        "meth.copy_all": "Copy All",
        "meth.save_txt": "Save as Text…",
        "meth.bibtex": "Export BibTeX…",
        "meth.ris": "Export RIS (EndNote / Zotero)…",
        "meth.copied": "Copied to the clipboard",
        "meth.saved": "Saved: {path}",
        "meth.notes": "Please check:",
        "meth.note_always": "The text states only settings the outputs confirm; every reference was checked against "
                            "Crossref by its DOI. Read it through before submission and adapt it to the journal.",
        "meth.empty": "Tick at least one ORCA output (.out).",
        "meth.read_error": "{file}: could not be read ({error})",
        "meth.filter": "ORCA outputs (*.out *.log);;All files (*)",
        "meth.note.no_input": "No ORCA input echo found in the chosen files: they may not be ORCA outputs.",
        "meth.note.not_normal": "{file} did not terminate normally: make sure this calculation belongs in the paper.",
        "meth.note.no_version": "The ORCA version could not be read: add it by hand.",
        "meth.note.several_versions": "These outputs come from different ORCA versions ({versions}); usually one "
                                      "version is used throughout.",
        "meth.note.mixed_6_7": "Outputs from ORCA 6 and ORCA 7 are mixed. Energies are not always comparable between "
                               "the two: e.g. functionals with P86 correlation (BP86 and others) changed in ORCA 7.0 "
                               "(PZ81 instead of PW LDA).",
        "meth.note.unknown_method": "Method {method} is not in the reference library: describe and cite it by hand.",
        "meth.note.method_ref_partial": "{method}: only the parent method is cited; add the paper of this variant.",
        "meth.note.method_ref_missing": "{method}: its original paper is not in the reference library; add it by hand.",
        "meth.note.no_dispersion": "{method} was run without a dispersion correction. Ignore this if intended; most "
                                   "systems call for D3(BJ) or D4.",
        "meth.note.basis_ref_missing": "Basis set {basis} is not in the reference library: cite it by hand.",
        "meth.note.ecp_ref": "Effective core potentials were used for {elements}: add their references (listed at the "
                             "top of the ORCA output).",
        "meth.note.ref_unchecked": "This reference is ORCA's printed text without a DOI and was not checked: {text}",
        "meth.note.solvation_ref_missing": "Solvation model {model} is not in the reference library: cite it by hand.",
        "meth.note.min_has_imag": "{file} is an optimization + frequency run with {n} imaginary frequencies: it is not "
                                  "a minimum, so the text does not claim one.",
        "meth.note.ts_not_one_imag": "{file} is a transition state with {n} imaginary frequencies (should be 1).",
        "meth.note.qmmm_details": "QM/MM: only the QM level is stated; add the force field, the QM region and the "
                                  "embedding.",
        "meth.note.combination_check": "The last sentence (Gibbs energy = single point + thermal correction) is "
                                       "inferred from the files; delete it if that is not how you combined them.",
    },
}
