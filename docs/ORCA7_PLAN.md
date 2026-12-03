# Supporting ORCA 7 next to ORCA 6

Goal: one Orcanvas that works with ORCA 6.x and ORCA 7.x. Nothing of ORCA 7 is public yet
(checked 2026-12-03), so this is the plan for the day it is released.

## What already holds for any version

- Outputs are read by text markers ("FINAL SINGLE POINT ENERGY", "VIBRATIONAL FREQUENCIES",
  "THERMOCHEMISTRY AT", ...) and not by line positions. An output from a version outside
  `orcanvas/orca_versions.py: TESTED_ORCA_MAJOR` loads normally with a note asking to check
  the numbers.
- Settings → ORCA → Test reports the version of the configured program (`orca --version`)
  and says when it is not a tested one.
- Files are read in whatever encoding they come in (UTF-8, UTF-8 with BOM, UTF-16 from
  PowerShell redirection).

## Steps when ORCA 7 is released

1. Install it next to 6.1.1 (its own folder; the WSL setup and 6.1.1 stay as they are).
2. Rerun the validation with it, one job at a time, 1–2 cores, low priority:
   `tests/integration/validate_inputgen.py` (every calculation type the form writes:
   do the inputs run?) and the output-reading checks under `tests/integration`.
3. Copy a small sample of its outputs to `tests/data/orca7/` (personal paths and host
   names replaced) and run the parser tests over both `orca611` and `orca7`.
4. Fix what differs:
   - output headings or table layouts that changed → parser, with both versions under test;
   - keywords or block syntax that changed → input generation, chosen by the detected
     version of the configured ORCA (6 stays the default);
   - helper programs renamed (orca_plot, orca_2mkl, orca_vib, ...) → `runtime/tools.py`.
5. Add 7 to `TESTED_ORCA_MAJOR`; note the differences in `docs/DECISIONS.md`.
