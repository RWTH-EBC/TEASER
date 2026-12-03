"""Reproducible calibration of the German TABULA type elements.

This subpackage contains the scripts used to build
``TypeElements_TABULA_DE.json`` from a TABULA WebTool snapshot:

- :mod:`fetch_tabula_de` downloads the expert data of all German TABULA
  building variants and stores the snapshot
  ``inputdata/TABULA_DE_reference_<date>.json``.
- :mod:`calibrate_tabula_de` reads the snapshot, the current catalogue and
  the material templates (offline) and writes the calibrated catalogue, new
  material records and a report.
- :mod:`ureference` provides the U-value convention and the mapping of TEASER
  elements to TABULA element slots.

See https://github.com/RWTH-EBC/TEASER/issues/850.
"""
