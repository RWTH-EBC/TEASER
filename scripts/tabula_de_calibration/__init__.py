"""Reproducible calibration of the German TABULA type elements (issue #850).

Development tooling, not part of the installed teaser package. It builds
``teaser/data/input/inputdata/TypeElements_TABULA_DE.json`` and the TABULA DE
records in ``MaterialTemplates.json`` from a TABULA WebTool snapshot:

- :mod:`fetch_tabula_de` downloads the expert data of all German TABULA
  building variants and stores the snapshot
  ``data/TABULA_DE_reference_<date>.json``.
- :mod:`calibrate_tabula_de` reads the snapshot, the construction
  assumptions and the pre-calibration catalogue and materials in
  ``data/baseline/`` (offline) and writes the calibrated catalogue, the
  material records and the report in ``report/``.
- :mod:`ureference` provides the U-value convention and the mapping of TEASER
  elements to TABULA element slots.

See https://github.com/RWTH-EBC/TEASER/issues/850.
"""
