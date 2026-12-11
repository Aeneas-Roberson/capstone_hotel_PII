-- Study scope chosen by the user: uppercase letter followed by eight digits.
-- This is a study restriction, not a claim that older passports are invalid.
ALTER TABLE truth.people DROP CONSTRAINT people_passport_number_check;
ALTER TABLE truth.people ADD CONSTRAINT people_passport_number_check
CHECK (reference.full_match(passport_number, '[A-Z][0-9]{8}'));
