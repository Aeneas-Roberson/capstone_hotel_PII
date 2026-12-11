-- User-supplied hotel rate codes and nightly room prices, October 26, 2026.
-- Saved definition and seed data; run against the intended hotel database.
-- Prices are room rates, not tax-inclusive stay totals.
BEGIN;

CREATE TABLE IF NOT EXISTS public.hotel_rate_codes (
    rate_code TEXT PRIMARY KEY,
    nightly_room_rate NUMERIC(10, 2) NOT NULL CHECK (nightly_room_rate >= 0)
);

INSERT INTO public.hotel_rate_codes (rate_code, nightly_room_rate) VALUES
    ('INF0G', 85.68),
    ('ISZ6C', 86.07),
    ('IOJ9R', 86.37),
    ('IVF04', 86.80),
    ('IVX0U', 94.32),
    ('IRZ5O', 94.51),
    ('IJD84', 101.21),
    ('ITQ3A', 104.48),
    ('IOG19', 107.21),
    ('IRE5R', 111.12),
    ('IHR4V', 111.90),
    ('IBS7G', 112.76),
    ('IZY7H', 113.97),
    ('IOX66', 118.34),
    ('IIB95', 120.24),
    ('IZI0J', 121.91),
    ('IDD2Y', 123.83),
    ('IJZ28', 131.58),
    ('IMN1T', 133.77),
    ('IQO0K', 135.43),
    ('IVG32', 137.82),
    ('IAU0Q', 138.59),
    ('IQF8U', 138.81),
    ('ILU95', 139.07),
    ('IFY8S', 139.15),
    ('ITM4I', 139.51),
    ('IRJ4G', 142.32),
    ('IJX9J', 143.30),
    ('IJN65', 145.95),
    ('IXW2N', 148.09),
    ('IGA7V', 148.30),
    ('IAD09', 151.18),
    ('INJ7J', 151.30),
    ('IBS7B', 151.81),
    ('IQT4Q', 152.69),
    ('IEJ1A', 159.21),
    ('IBV0C', 159.66),
    ('IPZ97', 161.64),
    ('ILU4Z', 165.41),
    ('IYR2C', 168.14),
    ('IOK7G', 168.50),
    ('IUF9A', 169.39),
    ('IQH6F', 170.11),
    ('IUE41', 172.45),
    ('ITK7B', 172.46),
    ('IFV5C', 173.13),
    ('IAO0G', 173.53),
    ('ILX05', 173.66),
    ('IVE0M', 174.46),
    ('IEG12', 176.95)
ON CONFLICT (rate_code) DO UPDATE
SET nightly_room_rate = EXCLUDED.nightly_room_rate;

COMMIT;
