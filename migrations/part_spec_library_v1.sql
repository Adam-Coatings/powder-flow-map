-- Migration: part_spec_library_v1
-- Applied to Supabase project Core (axcmilxpxiqbfqskyfxe) 2026-06-22.
-- Block 2 — Active Part Spec Library. Bind, don't re-apply.

-- 3a. Active flags on the existing parts mirror
ALTER TABLE mirror.parts
  ADD COLUMN IF NOT EXISTS last_activity_date date,
  ADD COLUMN IF NOT EXISTS is_active          boolean DEFAULT false;

-- 3b. Parsed spec library (1:1 with active mirror.parts)
CREATE TABLE IF NOT EXISTS mirror.part_spec (
  part_id          bigint PRIMARY KEY REFERENCES mirror.parts(id),
  part_number      text NOT NULL,
  customer_listid  text,
  color_code       text,
  color_name       text,
  powder_mil       text,
  ecoat_material   text,
  ecoat_mil        text,
  is_masked        boolean DEFAULT false,
  mask_spec        text,
  pcs_per_lb       numeric,
  box_dims         text,
  packout          text,
  powder_tool      text,
  pcs_per_tool     integer,
  spacing          numeric,
  price_changes    text,
  xref             text,
  raw_finish       text,
  raw_special      text,
  loaded_at        timestamptz DEFAULT now()
);
ALTER TABLE mirror.part_spec ENABLE ROW LEVEL SECURITY;  -- no anon policy; service-role only

-- 3c. Consumption view (apps read THIS, never the raw tables)
CREATE OR REPLACE VIEW v_part_library AS
SELECT p.part_number, c.name AS customer, p.customer_listid,
       s.color_name, s.color_code, s.powder_mil,
       s.ecoat_material, s.ecoat_mil,
       s.is_masked, s.mask_spec,
       s.powder_tool, s.pcs_per_tool, s.spacing,
       s.pcs_per_lb, s.box_dims, s.packout,
       s.price_changes, s.xref,
       p.last_activity_date
FROM mirror.parts p
JOIN mirror.part_spec s ON s.part_id = p.id
LEFT JOIN mirror.customers c ON c.listid = p.customer_listid
WHERE p.is_active;
