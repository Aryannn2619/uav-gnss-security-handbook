# Advanced UAV Communication, Navigation and Cybersecurity Research Handbook

An engineering research handbook on UAV GNSS spoofing vulnerability, detection and protection,
focused on the u-blox NEO-M8N, u-blox NEO-M6N and RadioLink SE100 receivers, plus a supporting
study of UAV radio-link security (FrSky R9/TD R12, Holybro P900).

## Contents

- `docx/` — the current finished handbook (Word format), with cover illustration.
- `markdown-source/` — the original chapter-by-chapter Markdown source used to draft the report.
- `figures/` — original diagrams (receiver signal chain, spoofing taxonomy, GIM architecture) and
  the cover illustration, as both editable SVG and rendered PNG.
- `scripts/reference.docx` — the Word style template (fonts, heading colors, margins) used when
  building the handbook from Markdown via Pandoc.

## Rebuilding the handbook from source

```bash
pandoc markdown-source/*.md -o handbook.docx \
  --reference-doc=scripts/reference.docx \
  --toc --toc-depth=2 \
  -V geometry:margin=0.9in \
  --resource-path=figures
```

## Status

This is a research/engineering draft. Every technical claim in the document is labelled by its
evidentiary basis (manufacturer datasheet, published standard, peer-reviewed research, or
engineering reasoning). No spoofing procedure in this report involves over-the-air transmission
of deceptive GNSS signals; all RF procedures are conducted, attenuated, or simulation-based.

## License

Add a license of your choice here (e.g., MIT, CC BY 4.0) before making the repository public.
