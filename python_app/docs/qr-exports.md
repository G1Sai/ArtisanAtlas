# Passport QR exports and labels

The renderer encodes only the canonical, permanent first-party HTTPS passport
URL. It never accepts a URL from a user, request host, staging setting, or
personal data field. The QR is a lookup link, **not a tamper-proof certificate
or anti-counterfeit authentication mechanism**.

## Operator workflow

In the password-and-MFA protected Passport administration list, select
one to 100 issued and currently visible passports. Choose **Prepare QR /
print label export** from Actions, then select a format. For print labels,
choose label height and width; PDF sheets support A4 or US Letter. Choose
**Download QR assets**. If any selected record is suspended, withdrawn or
loses publication permission, the entire download is refused.

For sheets, start with the default 60 × 60 mm dimensions, print at actual
size (100%, not fit-to-page), and scan a test label before printing a run.

## Integration

- Include `atlas.qr_urls` ahead of the catch-all in the application's URLconf
  and remove the original duplicate `qr` named route. Its name and default
  SVG-download behavior are preserved for old links.
- Passport model permission `atlas.export_passport` is required alongside
  `atlas.view_passport`; assign only to authorized label operators.
- Both endpoints must use the application's centralized, consent-aware public
  visibility queryset. They do not expose unpublished/withdrawn passports.
- Individual GET or HEAD:
  `/admin-qr/<public_id>/?format=svg|png|label-svg|label-pdf&preview=1`.
  Omit preview to download. Label width/height default to 60 by 60 mm.
- Bulk POST: `/admin-qr/bulk/` with repeated `public_id` form fields, format
  `svg|png|label-svg|label-pdf|sheet-pdf`, valid CSRF token and optional
  `width_mm`/`height_mm` (42–150 whole mm), `page_size=A4|LETTER` for sheets.
  The entire request is rejected if any selected identifier is not eligible or
  the count exceeds 100; this is deliberate to prevent partial, misleading
  exports and limit resource consumption.
- Print PDF labels at actual size (100%, no fit-to-page) and test sample labels
  with an actual scan. Minimum designed QR module width is 0.4 mm, there is a
  four-module quiet zone and level Q error correction. The label border and
  typography do not overlay the QR.
- No external QR generation subscriptions or services are required. Existing
  QR codes cannot physically be recalled, so revocation depends on the public
  passport resolver displaying the correct status notice.

## Tested dependency pins

Runtime: existing `qrcode==8.3.1` and Python standard library only.
PNG renders a bounded, grayscale matrix with the standard library's zlib and
struct modules; PDF emits a narrowly scoped vector document with standard
PDF fonts and explicit cross-reference offsets. Neither export parses images,
fonts or PDF input. Pillow and ReportLab are intentionally not required.
Tests: `zxing-cpp==3.2.2`; install that in both SQLite and PostgreSQL CI jobs.
ZXing reads standard-library memoryviews; no Pillow, NumPy or ReportLab is
required in tests. Install Poppler (`poppler-utils`) in CI for independent
PDF print-raster checks; the test explicitly skips with a reason if
`pdftoppm` is unavailable.

## Actual local verification

Against baseline development branch `6c380d4`, Python 3.12.16,
Django 5.2.20: 22/22 complete tests passed, including 12 new QR tests,
after uninstalling Pillow, ReportLab and charset-normalizer.
Independent ZXing decoded actual SVG path geometry and generated PNG bytes.
Poppler independently rasterized a vector PDF at 300 DPI and ZXing decoded it
to the exact production URL. The decoded path resolved to the intended
published example passport on the isolated Django test database. Direct
requests, staff permission restrictions, draft/withdrawal rejection, CSRF
protection and bounded ZIP export were exercised. This does not prove
production deployment, hosted domain routing, physical printer behavior or
production security configuration. Those must be verified in staging before
release.
