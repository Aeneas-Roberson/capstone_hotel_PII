-- User-approved room descriptions; remaining king variants assigned for the project.
BEGIN;
ALTER TABLE public.hotel_rooms ADD COLUMN IF NOT EXISTS room_type_name TEXT;
UPDATE public.hotel_rooms SET room_type_name = 'Two Queen Beds' WHERE room_type_code = 'TQNN';
UPDATE public.hotel_rooms SET room_type_name = 'Two Queen Beds with Sofa Sleeper' WHERE room_type_code = 'XDBN';
UPDATE public.hotel_rooms SET room_type_name = 'Two Full-Size Beds with Accessible Bathroom' WHERE room_type_code = 'TWBN';
UPDATE public.hotel_rooms SET room_type_name = 'Standard King Bedroom' WHERE room_type_code = 'KEXN';
UPDATE public.hotel_rooms SET room_type_name = 'King Penthouse Suite' WHERE room_type_code = 'XKLN';
UPDATE public.hotel_rooms SET room_type_name = 'King Bedroom with Accessible Bathroom' WHERE room_type_code = 'KWEN';
UPDATE public.hotel_rooms SET room_type_name = 'Standard King Bedroom' WHERE room_type_code = 'KWHN';
UPDATE public.hotel_rooms SET room_type_name = 'King Suite with Separate Living Area' WHERE room_type_code = 'XFTN';
ALTER TABLE public.hotel_rooms ALTER COLUMN room_type_name SET NOT NULL;
COMMIT;
