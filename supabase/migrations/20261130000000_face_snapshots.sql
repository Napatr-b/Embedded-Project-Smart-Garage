-- Face snapshots from the Raspberry Pi gateway (POST /api/snapshot).
-- Run once in the Supabase SQL Editor after 20261118000000_smart_garage.sql.
begin;

-- Face events share garage_events with parking events (event_type FACE_RECOGNIZED / FACE_UNKNOWN,
-- source CAMERA). The photo itself is in Storage; the row keeps its path.
alter table public.garage_events
  add column if not exists image_path text,
  add column if not exists face_name text,
  add column if not exists face_score double precision;

alter table public.garage_events
  add constraint garage_events_face_check check (
    event_type not in ('FACE_RECOGNIZED', 'FACE_UNKNOWN') or
    (source = 'CAMERA' and image_path is not null and face_score is not null)
  );

create index if not exists garage_events_faces_idx
  on public.garage_events (gateway_id, occurred_at desc)
  where event_type in ('FACE_RECOGNIZED', 'FACE_UNKNOWN');

-- Private bucket: photos of people are only reachable through short-lived signed links made by the API.
-- 1 MB limit and JPEG only, matching the API checks.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('snapshots', 'snapshots', false, 1000000, array['image/jpeg'])
on conflict (id) do nothing;

commit;
