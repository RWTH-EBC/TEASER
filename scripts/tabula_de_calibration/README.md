# TABULA DE calibration (#850)

Development tooling that builds the German TABULA type elements
(`teaser/data/input/inputdata/TypeElements_TABULA_DE.json`) and their
material records (`MaterialTemplates.json`) from TABULA WebTool data.
It is not part of the installed `teaser` package.

| Path | Content |
|---|---|
| `calibrate_tabula_de.py` | calibration; all modelling decisions are in its configuration section |
| `ureference.py` | U-value convention and mapping of TEASER elements to TABULA slots |
| `fetch_tabula_de.py` | download of the TABULA WebTool snapshot |
| `data/TABULA_DE_reference_<date>.json` | TABULA WebTool snapshot (all German variants, three states) |
| `data/TABULA_DE_construction_assumptions.json` | brochure values for 2010+ buildings, with page numbers |
| `data/baseline/` | catalogue and materials before the calibration (TEASER commit `92ec587c`) |
| `report/TABULA_DE_calibration_report.{md,csv}` | U-value of every element against TABULA, changes and deviations |

Run from the repository root, so that the TEASER of this repository is used:

```
python -m scripts.tabula_de_calibration.calibrate_tabula_de   # offline, deterministic
python -m scripts.tabula_de_calibration.fetch_tabula_de       # only to refresh the snapshot
```

The calibration overwrites the two JSON files in `teaser/data/input/inputdata/`
and the report. Do not edit the generated JSON by hand.
