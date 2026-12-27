CREATE TABLE IF NOT EXISTS product_details (
 passport_id TEXT PRIMARY KEY REFERENCES passports(id),
 category TEXT NOT NULL CHECK(category IN ('textiles','woodcraft','food','pottery','metalcraft','agriculture','natural-products','other')),
 batch_code TEXT, attributes_json TEXT CHECK(attributes_json IS NULL OR json_valid(attributes_json)),
 publication_status TEXT NOT NULL DEFAULT 'draft' CHECK (publication_status IN ('draft','published','withdrawn'))
);
CREATE TABLE IF NOT EXISTS product_contributors (
 passport_id TEXT NOT NULL REFERENCES passports(id), artisan_id TEXT NOT NULL REFERENCES artisans(id),
 role TEXT NOT NULL, verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected')), publication_status TEXT NOT NULL DEFAULT 'draft' CHECK (publication_status IN ('draft','published','withdrawn')),
 PRIMARY KEY(passport_id,artisan_id,role)
);
CREATE TABLE IF NOT EXISTS suppliers (
 id TEXT PRIMARY KEY, display_name TEXT NOT NULL, supplier_type TEXT NOT NULL,
 village_id TEXT REFERENCES villages(id), publication_consent INTEGER NOT NULL DEFAULT 0 CHECK(publication_consent IN (0,1)),
 verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected')), publication_status TEXT NOT NULL DEFAULT 'draft' CHECK (publication_status IN ('draft','published','withdrawn'))
);
CREATE TABLE IF NOT EXISTS materials (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, material_type TEXT NOT NULL, description TEXT,
 verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected')), publication_status TEXT NOT NULL DEFAULT 'draft' CHECK (publication_status IN ('draft','published','withdrawn'))
);
CREATE TABLE IF NOT EXISTS material_batches (
 id TEXT PRIMARY KEY, material_id TEXT NOT NULL REFERENCES materials(id),
 supplier_id TEXT REFERENCES suppliers(id), village_id TEXT REFERENCES villages(id),
 batch_code TEXT, harvest_date TEXT, processing_description TEXT,
 verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected')), publication_status TEXT NOT NULL DEFAULT 'draft' CHECK (publication_status IN ('draft','published','withdrawn'))
);
CREATE TABLE IF NOT EXISTS product_materials (
 passport_id TEXT NOT NULL REFERENCES passports(id), batch_id TEXT NOT NULL REFERENCES material_batches(id),
 role TEXT NOT NULL, quantity REAL CHECK(quantity IS NULL OR quantity>0), unit TEXT,
 verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('unverified','pending','verified','rejected')), publication_status TEXT NOT NULL DEFAULT 'draft' CHECK (publication_status IN ('draft','published','withdrawn')),
 PRIMARY KEY(passport_id,batch_id,role)
);
CREATE INDEX IF NOT EXISTS idx_contributor_artisan ON product_contributors(artisan_id);
CREATE INDEX IF NOT EXISTS idx_batch_material ON material_batches(material_id);
CREATE INDEX IF NOT EXISTS idx_batch_supplier ON material_batches(supplier_id);
CREATE INDEX IF NOT EXISTS idx_product_material_batch ON product_materials(batch_id);
