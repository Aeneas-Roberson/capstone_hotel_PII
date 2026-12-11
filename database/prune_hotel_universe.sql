-- Remove fields unused by hotel templates; preserve the original truth corpus.
-- No CASCADE: fail if dependent database objects require a dropped field.
BEGIN;
ALTER TABLE public.hotel_universe
    DROP COLUMN IF EXISTS dataset_split,
    DROP COLUMN IF EXISTS gender,
    DROP COLUMN IF EXISTS city_state_zip_id,
    DROP COLUMN IF EXISTS date_of_birth,
    DROP COLUMN IF EXISTS social_security_number,
    DROP COLUMN IF EXISTS dl_state,
    DROP COLUMN IF EXISTS dl_number,
    DROP COLUMN IF EXISTS bank_id,
    DROP COLUMN IF EXISTS bank_account_number,
    DROP COLUMN IF EXISTS credit_card_number,
    DROP COLUMN IF EXISTS credit_card_exp_month,
    DROP COLUMN IF EXISTS credit_card_exp_year,
    DROP COLUMN IF EXISTS credit_card_cvv,
    DROP COLUMN IF EXISTS medical_provider_id,
    DROP COLUMN IF EXISTS medical_record_number,
    DROP COLUMN IF EXISTS health_insurance_company_id,
    DROP COLUMN IF EXISTS health_insurance_member_id,
    DROP COLUMN IF EXISTS username,
    DROP COLUMN IF EXISTS ip_address,
    DROP COLUMN IF EXISTS area_code,
    DROP COLUMN IF EXISTS dob_month,
    DROP COLUMN IF EXISTS dob_day,
    DROP COLUMN IF EXISTS dob_year,
    DROP COLUMN IF EXISTS full_name,
    DROP COLUMN IF EXISTS full_address,
    DROP COLUMN IF EXISTS health_insurance_company,
    DROP COLUMN IF EXISTS bank_name,
    DROP COLUMN IF EXISTS credit_card_exp_date;
COMMIT;
