-- Public provenance records only; never store private consent evidence here.
PRAGMA foreign_keys = ON;
CREATE TABLE villages (
  id TEXT PRIMARY KEY NOT NULL,
  name TEXT NOT NULL,
  district TEXT,
  state TEXT NOT NULL,
  country TEXT NOT NULL DEFAULT 'India'
);
CREATE TABLE artisans (
  id TEXT PRIMARY KEY NOT NULL,
  display_name TEXT NOT NULL,
  village_id TEXT REFERENCES villages(id),
  publication_consent INTEGER NOT NULL DEFAULT 0 CHECK (publication_consent IN (0,1)),
  verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected'))
);
CREATE TABLE passports (
  id TEXT PRIMARY KEY NOT NULL,
  product_name TEXT NOT NULL,
  craft_name TEXT NOT NULL,
  artisan_id TEXT REFERENCES artisans(id),
  village_id TEXT REFERENCES villages(id),
  description TEXT,
  verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected')),
  publication_status TEXT NOT NULL DEFAULT 'draft' CHECK (publication_status IN ('draft','published','withdrawn')),
  is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0,1)),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CHECK (is_demo = 0 OR verification_status <> 'verified')
);
CREATE TABLE provenance_events (
  id INTEGER PRIMARY KEY,
  passport_id TEXT NOT NULL REFERENCES passports(id),
  stage TEXT NOT NULL CHECK (stage IN ('raw_material','processing','crafting','finishing','distribution')),
  material_name TEXT,
  origin_description TEXT,
  event_date TEXT,
  verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_provenance_passport ON provenance_events(passport_id);
CREATE INDEX idx_passports_publication ON passports(publication_status);
CREATE INDEX idx_artisans_village ON artisans(village_id);
CREATE VIEW public_passports AS
SELECT p.id, p.product_name, p.craft_name, p.description,
       p.verification_status, p.is_demo, p.updated_at,
       CASE WHEN a.publication_consent = 1 THEN a.display_name END AS artisan_name,
       v.name AS village_name, v.district, v.state, v.country
FROM passports p
LEFT JOIN artisans a ON a.id = p.artisan_id
LEFT JOIN villages v ON v.id = p.village_id
WHERE p.publication_status = 'published'
  AND (p.artisan_id IS NULL OR a.publication_consent = 1);
