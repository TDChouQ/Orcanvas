# Tutorial: from building a molecule to finished figures

[中文](tutorial.zh-CN.md) · [Getting started guide](README.md) · [Back to the README](../../README.md)

This tutorial takes you through Orcanvas once with a small question: **which is more stable, acetaldehyde
(CH₃CHO) or vinyl alcohol (CH₂=CHOH), and by how much?** Both are C₂H₄O and differ only in where one hydrogen
sits; chemists call this keto–enol tautomerism.

You will build the molecules, write and run the inputs, check the results, compare the energies, draw an energy
diagram, an orbital and the electrostatic potential, export the pictures and draft the methods section.

- **Time**: each molecule has 7 atoms and takes 2–4 minutes on 2 cores of a laptop.
- **You need** Orcanvas and ORCA, set up as in [section 1 of the guide](README.md#1-first-start).
- **No ORCA?** You can still follow: the finished files are in `14_tutorial_vinyl_alcohol` in the examples folder
  (**Help → Open the Examples Folder**). Skip step 2 and open those files from step 3 on.

The numbers here come from ORCA 6.1.1. The last digit or two of your own may differ slightly; that is normal.

## 1. Build the molecules

Make an empty folder for the files first, for example `D:\orca\tutorial`.

**Acetaldehyde**: **File → New Structure from SMILES** (Ctrl+N), type `CC=O`, OK. SMILES writes a molecule as one
line of text; the hydrogens are added for you.

**Vinyl alcohol**: the same with `C=CO`.

The O–H of vinyl alcohol can point two ways, which gives two conformers. SMILES gives the **anti** form, with the
O–H pointing away from C=C; in the **syn** form it is turned towards C=C. You need both to know which is lower.
To turn anti into syn:

1. **Edit → Build Panel** (Ctrl+B) opens the Build tab on the right.
2. In the 3-D view pick C, C, O and the H on the O, in this order: click the first, Ctrl+click the other three.
   The view shows the dihedral angle, 180°.

![Four atoms selected in order; the dihedral is 180°](../screenshots/tutorial/01_build_en.png)

3. Under **Bond length / angle / dihedral** change `180` to `0` and press **Set**. The O–H turns round. Ctrl+Z
   undoes a mistake.

![syn-vinyl alcohol, with the dihedral at 0°](../screenshots/tutorial/02_syn_en.png)

> The order matters: the side of the atom you clicked **last** is the one that moves, so click the H last.

## 2. Write the input and run it

With syn-vinyl alcohol on screen, open **Calculate → Calculation Setup** (Ctrl+G) and fill in:

| Field | Value | Why |
|---|---|---|
| Job type | Optimisation + frequencies | Finds the structure of lowest energy, then confirms it and gives the thermal correction for the free energy |
| Method | `r2SCAN-3c` | A fast, robust composite method, well suited to structures; its basis set and dispersion correction are built in, so those two fields are grey |
| Charge / multiplicity | 0 / 1 | A neutral molecule with all electrons paired |
| Cores / memory per core | To suit your computer, e.g. 4 / 2000 MB | The total is roughly the two multiplied; keep it below the free memory |
| Follow-up single point (scroll down) | `wB97X-D4 def2-TZVP` | Computes the energy again on the optimised structure with a hybrid functional and a larger basis set |

![The calculation setup, with the input to be written on the right](../screenshots/tutorial/03_setup_en.png)

The right-hand side is the ORCA input that will be written. Blue text below it is a hint; if there is red text,
correct what it says first.

Press **Save and Run** and save the file as `vinyl_alcohol_syn.inp`. The **Jobs** tab shows the output as it is
written. When the optimisation and frequencies are done, the single point `vinyl_alcohol_syn_sp.inp` starts by itself.

Run the other two molecules with the same settings:

- anti-vinyl alcohol as `vinyl_alcohol_anti.inp` (Ctrl+Z to undo the rotation, or type `C=CO` again);
- acetaldehyde as `acetaldehyde.inp`.

Keep all three in one folder; that makes comparing them easier.

## 3. Check the results

Before looking at energies, make sure the calculations are sound. Open `vinyl_alcohol_syn.out` and look at the
**Info** tab:

![The Info tab](../screenshots/tutorial/04_info_en.png)

1. **Optimisation Converged** should say that it converged.
2. Further down, **Imaginary Frequencies** should be 0. An imaginary frequency is printed as a negative number; a
   stable structure has none, a transition state exactly one. If one appears here, the optimisation stopped at an
   unstable point: adjust the structure and optimise again.
3. ORCA always prints the two lines under "Warnings & Notes" for this kind of job: one says that an r2SCAN
   functional is used, the other that this is an optimisation. Nothing to do.

Check the other two `.out` files in the same way.

Now look at the IR spectrum in the **Spectra** tab. Clicking a line jumps to that vibration and animates it:

![IR spectrum of syn-vinyl alcohol](../screenshots/tutorial/05_ir_en.png)

- 3796 cm⁻¹: O–H stretch;
- 1692 cm⁻¹: C=C stretch;
- 470 cm⁻¹: the O–H twisting about the C–O bond.

Computed frequencies are usually somewhat higher than measured ones. To compare with an experimental spectrum, use the
**frequency scale factor** that belongs to your method.

## 4. Compare the energies

Open **Tools → Energy Table**, press **Add Folder** and choose your folder; all six outputs are added. (Without your
own runs, choose `14_tutorial_vinyl_alcohol` in the examples folder.)

1. Set **Compare** to *G (single point + thermal correction)*: the electronic energy comes from the wB97X-D4 single
   point, the thermal correction from the r2SCAN-3c frequencies. Files of the same structure are paired
   automatically, and a borrowed correction is shown in blue.
2. Select the row `acetaldehyde_sp.out` and press **Use Selection as Reference**; it becomes 0.

![The energy table](../screenshots/tutorial/06_energy_table_en.png)

Read only the three `_sp.out` rows. The grey italic rows use a different method from the reference, so the
difference means nothing; the table greys them to warn you.

| Structure | ΔG (298.15 K) / kcal·mol⁻¹ |
|---|---|
| acetaldehyde | 0.00 |
| syn-vinyl alcohol | 12.76 |
| anti-vinyl alcohol | 13.92 |

**Acetaldehyde is much more stable, about 13 kcal/mol below syn-vinyl alcohol. Of the two enol conformers, syn is
about 1.2 kcal/mol below anti.** That is why you meet acetaldehyde and not vinyl alcohol in a bottle.

### Can you trust this number?

Compare it with the literature. With more accurate composite methods, da Silva et al. found −9.7 kcal/mol for the
enthalpy change from vinyl alcohol to acetaldehyde ([J. Phys. Chem. A 2006, 110, 7925](https://doi.org/10.1021/jp0602878)).
The matching quantity is the enthalpy difference ΔH, not ΔG:

| Method | ΔH (syn-vinyl alcohol − acetaldehyde) / kcal·mol⁻¹ |
|---|---|
| r2SCAN-3c | 9.90 |
| wB97X-D4/def2-TZVP single point + r2SCAN-3c thermal correction | 12.29 |
| Literature (composite methods) | 9.7 |

You can read the first row from the table yourself: set **Compare** to *H (enthalpy)* and take `acetaldehyde.out` as
the reference.

All three agree on the answer and differ by 2–3 kcal/mol. Here the more expensive functional is further from the
literature value: **a more expensive functional is not always a more accurate one**, and errors of a few kcal/mol are
common in DFT. If your conclusion rests on a difference that small, compare several methods or check with a more
accurate one such as DLPNO-CCSD(T).

## 5. Draw the energy diagram

Set **Compare** and the reference back to those of step 4, select the three `_sp.out` rows with Ctrl+click and press
**Energy diagram**.

![The energy diagram](../screenshots/tutorial/07_diagram_en.png)

- Double-click a label in the table on the left to change the name shown.
- Set the font size, width and height your journal asks for. **Export image** writes PNG or TIFF at 600 dpi, or SVG
  that you can go on editing.

> The connecting lines only join the levels; **they are not reaction barriers**. For a barrier you need the transition
> state, see "Where to go next".

## 6. Draw an orbital and the electrostatic potential

Back in the main window, go to `vinyl_alcohol_syn.out` and open the **Orbitals** tab.

**HOMO** (the highest occupied orbital): select number 11 in the list and press **Make and show the selected orbital**.

![The HOMO of syn-vinyl alcohol](../screenshots/tutorial/08_homo_en.png)

Blue and red are the two signs (phases) of the wavefunction, not charges. The HOMO sits on C=C with a part on the
oxygen, and the two parts have opposite phase.

**Electrostatic potential**: press **ESP** and wait a moment.

![The electrostatic potential of syn-vinyl alcohol](../screenshots/tutorial/09_esp_en.png)

Here the colours do have to do with charge: red is negative, blue is positive. On this surface the potential runs from
−24.0 to 48.8 kcal/mol. The region around the oxygen is negative and the O–H hydrogen is the most positive spot, ready
to form a hydrogen bond. To compare several molecules, give them the same **colour bar** range.

> Without ORCA: open `vinyl_alcohol_syn.molden.input` from the examples folder. Orcanvas draws its orbitals itself. The
> electrostatic potential needs ORCA.

## 7. Export the pictures

Turn the molecule the way you want it, then **File → Export Image**:

![The export dialog](../screenshots/tutorial/10_export_en.png)

- **Background**: usually white for a paper, transparent for slides.
- **Scale factor**: sets the number of pixels; ×3 is usually enough.
- **DPI**: journals often ask for 300 or 600.
- **Format**: TIFF uses lossless compression and is common for submissions; PNG files are smaller.

In the Spectra tab, **Export Plot** saves the IR spectrum and **Export CSV** gives the data for another plotting program.

## 8. Draft the methods section

Open **Tools → Methods Section for a Paper** and add the six outputs. Orcanvas writes the computational details in
English and Chinese with numbered references: functionals, basis sets, dispersion, thermochemistry conditions, and how
the single-point energies and thermal corrections are combined. The references export as BibTeX or RIS.

The list below the text names what you have to confirm yourself. Go through it before the text goes into a paper.

## Where to go next

- **A reaction barrier**: the example `06_hcn_isomerisation` is a complete HCN → HNC case with reactant, transition
  state, product, IRC and NEB-TS path.
- **A solvent**: choose CPCM or SMD and a solvent under **Solvation** in the calculation setup, run again, and see how the
  difference changes.
- **Your own molecule**: SMILES for small ones, **File → Open** for structures you already have.
- The [getting started guide](README.md) explains every part in detail; more examples are in [examples](../../examples/README.md).
- If a step did not work for you, please tell us in the [Issues](https://github.com/TDChouQ/Orcanvas/issues).
