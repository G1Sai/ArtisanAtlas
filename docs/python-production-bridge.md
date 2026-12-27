# Early-access production bridge

The root Cloudflare Worker remains the public front door and retains the D1
binding and all pre-existing slashless URLs and detailed legacy identifiers.
The Python app is deployed independently from `python-rebuild` using the
Railway service's existing HTTPS domain and an isolated Neon PostgreSQL DB.
No DNS records, email settings, paid plans, or D1 schema/data are changed.

The bridge sends read-only GET/HEAD traffic for the new home page, pre-approved
public Django directory URLs, new canonical `/p/<ID>/` URLs, selected static
assets, and SEO endpoints to the Python service. It never forwards browser
cookies, authorization headers, or any admin, bootstrap, QR management or
private evidence paths. Public responses are not cached, and backend noindex
headers remain enabled for this early-access period. The BIMI SVG is served
from the existing Cloudflare static asset binding. Private administrative
operations are on the Railway HTTPS hostname, with MFA and CSRF.

If Django is temporarily unavailable, the existing Worker renders compatible
legacy pages; new passport paths return 503 rather than silently displaying
other records. A genuine Django 404/410 is passed through without fallback.
No legacy data migration is implied by this release. Existing demo and legacy
details remain accessible under their original routes. Audit and data
migration, private evidence enablement, and owner account activation remain
separate controlled steps; no public billing.

Rollback: revert the bridge commit on main (do not force-push); the original
Worker immediately becomes the public path after the deployment succeeds.
The Python service and both data stores remain untouched. The prior main
commit before adding the bridge was 7c0ce420941fb0eed645708f9d99a4030fbb9226.

Test with `node --test tests/python-edge.test.mjs`. Verify deployed homepage,
public directory, production canonical origin, protected admin route,
`/p/` unknown or withdrawn 404, existing `/passport/AA-DEMO-001`,
BIMI SVG, and no authentication cookies at the public bridge. Record actual
deployment evidence separately; a passing local test does not prove that
Cloudflare deployed the commit.
