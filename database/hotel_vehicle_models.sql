-- Curated 50-model U.S. vehicle pool approved October 26, 2026.
-- Synthetic-data choices, NOT a verified top-50 ranking or market-share sample.
-- No popularity ranks or sampling weights have been assigned.
-- Context: https://www.iseecars.com/most-popular-cars-study
-- Context: https://top100sales.com/lists/us-best-selling-vehicles-2025/
-- Sources inform the selection; neither establishes this exact list as a top 50.
-- Definition and seed data only; not yet applied to PostgreSQL.
BEGIN;

CREATE TABLE IF NOT EXISTS public.hotel_vehicle_models (
    vehicle_model_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    make TEXT NOT NULL,
    model TEXT NOT NULL,
    UNIQUE (make, model)
);

INSERT INTO public.hotel_vehicle_models (make, model) VALUES
    ('Chevrolet', 'Equinox'),
    ('Chevrolet', 'Malibu'),
    ('Chevrolet', 'Silverado 1500'),
    ('Chevrolet', 'Tahoe'),
    ('Chevrolet', 'Traverse'),
    ('Chevrolet', 'Trax'),
    ('Ford', 'Edge'),
    ('Ford', 'Escape'),
    ('Ford', 'Expedition'),
    ('Ford', 'Explorer'),
    ('Ford', 'F-150'),
    ('Ford', 'Fusion'),
    ('GMC', 'Sierra 1500'),
    ('GMC', 'Terrain'),
    ('GMC', 'Yukon'),
    ('Honda', 'Accord'),
    ('Honda', 'Civic'),
    ('Honda', 'CR-V'),
    ('Honda', 'HR-V'),
    ('Honda', 'Pilot'),
    ('Hyundai', 'Elantra'),
    ('Hyundai', 'Santa Fe'),
    ('Hyundai', 'Sonata'),
    ('Hyundai', 'Tucson'),
    ('Jeep', 'Cherokee'),
    ('Jeep', 'Compass'),
    ('Jeep', 'Grand Cherokee'),
    ('Jeep', 'Wrangler'),
    ('Kia', 'Forte'),
    ('Kia', 'Sorento'),
    ('Kia', 'Soul'),
    ('Kia', 'Sportage'),
    ('Mazda', 'CX-5'),
    ('Nissan', 'Altima'),
    ('Nissan', 'Pathfinder'),
    ('Nissan', 'Rogue'),
    ('Nissan', 'Sentra'),
    ('Ram', '1500'),
    ('Subaru', 'Crosstrek'),
    ('Subaru', 'Forester'),
    ('Subaru', 'Outback'),
    ('Tesla', 'Model 3'),
    ('Tesla', 'Model Y'),
    ('Toyota', '4Runner'),
    ('Toyota', 'Camry'),
    ('Toyota', 'Corolla'),
    ('Toyota', 'Highlander'),
    ('Toyota', 'RAV4'),
    ('Toyota', 'Tacoma'),
    ('Volkswagen', 'Tiguan')
ON CONFLICT (make, model) DO NOTHING;

COMMIT;
