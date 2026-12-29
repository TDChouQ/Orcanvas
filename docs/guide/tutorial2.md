# Tutorial 2: a reaction barrier, from transition states to supporting information

[中文](tutorial2.zh-CN.md) · [Tutorial 1](tutorial.md) · [Getting started guide](README.md) · [Back to the README](../../README.md)

[Tutorial 1](tutorial.md) showed that acetaldehyde is about 13 kcal/mol more stable than vinyl alcohol. This one asks
the next question: **how high is the barrier between them, and how much does one water molecule lower it?**

In the direct reaction the hydrogen on the oxygen jumps straight to the carbon. With a water molecule in between, the
O–H gives its hydrogen to the water while the water gives another one to the carbon.

You will look at two transition states, put all the files of the reaction into one project, let Orcanvas check them,
draw the energy diagram, export the supporting information, and see how to go on from a finished or failed calculation.

- **Time**: about 20 minutes to read and click. The new calculations took 9 minutes in total on 2 cores of a laptop, the
  reaction path of step 6 another 14 minutes.
- **No ORCA?** Every output is in `15_tutorial_reaction` in the examples folder (**Help → Open the Examples Folder**).
  Only step 7 needs ORCA.

The numbers here come from ORCA 6.1.1, for molecules in the gas phase at 298.15 K and 1 atm.

## 1. The calculations

Copy the folder `15_tutorial_reaction` to a place of your own, for example `D:\orca\tutorial2`, and work in the copy.

| Files | What it is |
|---|---|
| `vinyl_alcohol_syn`, `acetaldehyde` | The start and the end, from tutorial 1 |
| `water` | One water molecule |
| `ts_direct` | Transition state of the direct reaction |
| `ts_water` | Transition state with one water molecule |
| `*_sp` | A wB97X-D4/def2-TZVP single point on each of these structures |
| `ts_*_pre.inp` | How the guesses for the transition states were made |
| `ts_direct_irc` | The reaction path of the direct reaction, for step 6 |

A minimum can be found from almost any reasonable start. A transition state needs a good guess, and the usual way to
make one is in two steps:

1. Hold the bonds that form and break at lengths in between and optimise everything else. `ts_direct_pre.inp` does this
   with a fast method (HF-3c) and two fixed distances: O–H at 1.30 Å and C–H at 1.50 Å.
2. From that structure, run a transition state search with frequencies: **Transition state + frequencies** under
   **Job type** in the calculation setup. `ts_direct.inp` also computes the exact second derivatives at the start
   (`Calc_Hess true`), which makes the search much more reliable.

## 2. Look at the transition state

Open `ts_water.out` and go to the **Vibrations** tab. The first line, in red, is the imaginary frequency. Click it and
press **Play**.

![The imaginary mode of the transition state with water](../screenshots/tutorial2/01_ts_en.png)

A transition state has **exactly one** imaginary frequency, and its motion has to be the reaction you want. Here one
hydrogen moves from the oxygen of the enol to the water while another moves from the water to the carbon, so this is the
right one. It lies at 1669i cm⁻¹; that of `ts_direct.out` is at 2072i cm⁻¹. (The table of the reaction project shows
imaginary frequencies as negative numbers, as ORCA does.)

## 3. Put the files into a reaction project

Open **Tools → Reaction Project** and press **Add Folder**. Each frequency run is paired with the single point on the
same structure, so the ten outputs become five species. The reaction path is left out, because it is not one
species; the line at the bottom says so.

![The five species after adding the folder](../screenshots/tutorial2/02_added_en.png)

The program cannot know what reacts with what, so that part is yours. **Every state must contain the same atoms**,
otherwise their energies cannot be compared. The path through `ts_water` has a water molecule in it, so the other states
need one too:

1. Select `vinyl_alcohol_syn` and `water` (Ctrl+click) and press **Combine**. They become one state, and their energies
   are added.
2. Select `ts_direct`, press **Add Species** and choose `water`. Do the same for `acetaldehyde`.
3. Bring the states into the order of the reaction with **Up** and **Down**: vinyl alcohol, the two transition states,
   acetaldehyde.
4. Select vinyl alcohol and press **Set as Reference**. It becomes 0.
5. Under **Selected state**, give the states readable names. For the two transition states also fill in **Route**, for
   example `direct` and `one water molecule`. Leave it empty for vinyl alcohol and acetaldehyde, which both routes share.

![The finished project](../screenshots/tutorial2/03_project_en.png)

Press **Save**. The project is a small `.orcrxn` file that remembers where the outputs are; it does not contain them. If
you move the outputs later, open the project and press **Find Moved Files**.

> A finished project is in the folder as well: open `tautomerisation.orcrxn` with **File → Open**.

## 4. Read the checks and the numbers

The line under the table is green: every calculation ended normally and converged, the minima have no imaginary frequency
and the transition states one, and method, solvent, temperature and atoms agree everywhere. If something is wrong, the
line turns into a list; click an entry to go to the species it is about. Try it: remove the water from `ts_direct`, and
the program reports the atoms that are missing and no longer gives a number for that state.

| State | ΔG | ΔH |
|---|---|---|
| vinyl alcohol + water | 0.00 | 0.00 |
| direct transition state + water | 55.27 | 55.03 |
| transition state with water | 32.22 | 20.79 |
| acetaldehyde + water | −12.76 | −12.29 |

(kcal/mol; change **Compare** to see ΔH.)

**Without help the barrier is about 55 kcal/mol, far too high for room temperature. One water molecule brings it down to
about 32.** Two things to take from the table:

- For the direct reaction ΔG and ΔH are nearly the same. With water they differ by 11 kcal/mol, because two free
  molecules have to come together first, which costs entropy. Judging the effect of a catalyst by ΔH or by the electronic
  energy alone makes it look better than it is.
- The direct barrier can be checked against the literature: da Silva et al. calculated an activation energy of
  55.9 kcal/mol ([J. Phys. Chem. A 2006, 110, 7925](https://doi.org/10.1021/jp0602878)). The method errors discussed in
  tutorial 1 apply here too, so do not read much into differences of 2–3 kcal/mol.

What this small model leaves out: the solvent, acids and bases, and further water molecules. In real water, acids and
bases speed this reaction up a great deal, so these numbers are no prediction of how fast vinyl alcohol disappears there.

## 5. The energy diagram and the supporting information

Press **Energy Diagram**. The diagram opens in a window of its own, where you can set labels, size and font and export
it. States shared by both routes are drawn once in black, the rest in the colour of the route.

![The energy diagram with two routes](../screenshots/tutorial2/04_diagram_en.png)

Then press **Export SI** in the project window.

![Exporting the supporting information](../screenshots/tutorial2/05_si_en.png)

| File | Contents |
|---|---|
| Word | Computational details with references, table of relative energies, table of absolute energies and imaginary frequencies, energy diagram, coordinates of every structure |
| Excel | The same numbers in full precision, to calculate or plot with |
| xyz | All structures in one file, which most molecular viewers open |

The numbers come straight from the outputs, nothing is typed by hand. Read the computational details before you use them:
they describe what the files say, not why you chose it.

## 6. Does the transition state connect the right molecules?

One imaginary frequency with the right motion is good evidence. Proof is a reaction path (IRC), which follows the
reaction downhill on both sides. Open `ts_direct_irc.out` and go to the **Trajectory** tab.

![The reaction path of the direct reaction](../screenshots/tutorial2/06_irc_en.png)

Drag the slider from one end to the other. One end is vinyl alcohol, with O–H 0.97 Å and C=C 1.33 Å; the other is
acetaldehyde, with C=O 1.21 Å. So this transition state does connect the two.

## 7. Go on from a calculation

**Calculate → Continue a Calculation** writes the next input from an output you already have. Choose the output, and the
window proposes what fits:

- **The optimisation stopped or did not converge**: go on from its last structure.
- **A minimum has an imaginary frequency**: push the structure a little along that vibration and optimise again.
- **Read the old orbitals (MORead)**: when the `.gbw` file is next to the output, the SCF starts from it and usually
  needs fewer cycles.

![Pushing the transition state along its imaginary mode](../screenshots/tutorial2/07_restart_en.png)

It also gives a simpler check than a full IRC, here for the route with water. Choose `ts_water.out`, then **Displaced
along a vibration** and the task **Optimise a minimum + frequencies**, and press **Save and Run**. Do it again for
**the other way (−)**, with another file name. One side ends as vinyl alcohol with water, the other as acetaldehyde
with water. The old files are never overwritten; the new input gets a name of its own.

The water is held only loosely in these two structures, so the optimisation takes many steps and may stop at ORCA's step
limit. That is the first case of the list above: choose the new output, go on from its last structure, and it finishes.

## Where to go next

- **Your own reaction**: the same steps work for any number of states and routes. For a molecule that appears twice, set
  **Number** instead of adding it twice.
- **Another temperature, pressure or standard state** (for example 1 mol/L in solution): **Conditions** in the project
  window recomputes H and G from the frequencies.
- **A solvent**: all calculations of a project need the same one; the checks tell you if they do not match.
- **Gaussian** outputs can be added to a project too.
- For scripts, `orcanvas-cli reaction` and `orcanvas-cli restart` do the same from the command line, see [CLI](../CLI.md).
- If a step did not work for you, please tell us in the [Issues](https://github.com/TDChouQ/Orcanvas/issues).
