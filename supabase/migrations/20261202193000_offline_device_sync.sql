create extension if not exists pgcrypto with schema extensions;

create table public.tagap_device_credentials (
    device_id uuid primary key,
    workspace_id uuid not null,
    device_uid text not null check (length(trim(device_uid)) between 1 and 128),
    token_hash text not null check (token_hash ~ '^[0-9a-f]{64}$'),
    active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade,
    unique (workspace_id, device_uid)
);

create table public.device_sync_records (
    id uuid primary key default gen_random_uuid(),
    workspace_id uuid not null,
    device_id uuid not null,
    entity_type text not null check (
        entity_type in (
            'schools',
            'rooms',
            'students',
            'parents',
            'student_parents',
            'cards',
            'card_categories',
            'alerts',
            'audit_logs',
            'sms_queue',
            'sms_templates',
            'police_stations',
            'app_settings',
            'analytics'
        )
    ),
    source_record_id text not null check (length(trim(source_record_id)) between 1 and 128),
    operation text not null check (operation in ('upsert', 'delete')),
    payload jsonb not null default '{}'::jsonb check (jsonb_typeof(payload) = 'object'),
    occurred_at timestamptz not null,
    received_at timestamptz not null default now(),
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade,
    unique (device_id, entity_type, source_record_id)
);

create index device_sync_records_workspace_type_time_idx
    on public.device_sync_records (workspace_id, entity_type, occurred_at desc);

alter table public.tagap_device_credentials enable row level security;
alter table public.device_sync_records enable row level security;

revoke all on public.tagap_device_credentials from anon, authenticated;
revoke all on public.device_sync_records from anon, authenticated;
grant select on public.device_sync_records to authenticated;
grant select on public.tagap_device_credentials to service_role;

create policy "workspace members can view synced alerts and audits"
    on public.device_sync_records for select to authenticated
    using (
        entity_type in ('alerts', 'audit_logs')
        and public.is_workspace_member(workspace_id)
    );

create policy "workspace administrators can view synced records"
    on public.device_sync_records for select to authenticated
    using (
        public.has_workspace_role(
            workspace_id,
            array['owner', 'admin']::public.management_role[]
        )
    );

create function public.provision_tagap_device(
    target_workspace_id uuid,
    target_device_uid text,
    target_display_name text,
    target_room_name text default ''
)
returns table (device_id uuid, device_token text)
language plpgsql
security definer
set search_path = ''
as $$
declare
    created_device_id uuid;
    generated_token text;
    credential_exists boolean;
begin
    if auth.uid() is null or not public.has_workspace_role(
        target_workspace_id,
        array['owner', 'admin']::public.management_role[]
    ) then
        raise exception 'Only workspace owners and administrators can provision TAGAP devices.';
    end if;

    if length(trim(coalesce(target_device_uid, ''))) not between 1 and 128
       or length(trim(coalesce(target_display_name, ''))) not between 1 and 160
       or length(coalesce(target_room_name, '')) > 160 then
        raise exception 'Invalid TAGAP device details.';
    end if;

    generated_token := encode(extensions.gen_random_bytes(32), 'hex');

    insert into public.tagap_devices (
        workspace_id,
        device_uid,
        display_name,
        room_name
    )
    values (
        target_workspace_id,
        trim(target_device_uid),
        trim(target_display_name),
        trim(coalesce(target_room_name, ''))
    )
    on conflict (workspace_id, device_uid)
    do update set
        display_name = excluded.display_name,
        room_name = excluded.room_name,
        updated_at = now()
    returning id into created_device_id;

    select exists (
        select 1
        from public.tagap_device_credentials credential
        where credential.device_id = created_device_id
    ) into credential_exists;

    insert into public.tagap_device_credentials (
        device_id,
        workspace_id,
        device_uid,
        token_hash,
        active,
        updated_at
    )
    values (
        created_device_id,
        target_workspace_id,
        trim(target_device_uid),
        encode(extensions.digest(convert_to(generated_token, 'UTF8'), 'sha256'), 'hex'),
        true,
        now()
    )
    on conflict (device_id)
    do update set
        device_uid = excluded.device_uid,
        token_hash = excluded.token_hash,
        active = true,
        updated_at = now();

    insert into public.audit_events (
        source_event_id,
        workspace_id,
        device_id,
        event_type,
        payload,
        occurred_at
    )
    values (
        gen_random_uuid(),
        target_workspace_id,
        created_device_id,
        case when credential_exists then 'device_token_rotated' else 'device_provisioned' end,
        jsonb_build_object(
            'device_uid', trim(target_device_uid),
            'actor_user_id', auth.uid()
        ),
        now()
    );

    return query select created_device_id, generated_token;
end;
$$;

revoke all on function public.provision_tagap_device(uuid, text, text, text)
    from public, anon;
grant execute on function public.provision_tagap_device(uuid, text, text, text)
    to authenticated;

create function public.ingest_tagap_sync_batch(
    target_device_id uuid,
    target_workspace_id uuid,
    heartbeat jsonb,
    records jsonb
)
returns text[]
language plpgsql
security definer
set search_path = ''
as $$
declare
    record_item jsonb;
    acknowledged_ids text[] := array[]::text[];
    record_count integer;
begin
    if jsonb_typeof(heartbeat) <> 'object'
       or jsonb_typeof(records) <> 'array' then
        raise exception 'Invalid sync batch shape.';
    end if;

    record_count := jsonb_array_length(records);
    if record_count > 100 then
        raise exception 'Sync batch exceeds the maximum record count.';
    end if;

    if not exists (
        select 1
        from public.tagap_device_credentials credential
        where credential.device_id = target_device_id
          and credential.workspace_id = target_workspace_id
          and credential.active
    ) then
        raise exception 'Device sync credential is inactive or unknown.';
    end if;

    update public.tagap_devices
    set last_seen_at = now(),
        app_version = coalesce(nullif(heartbeat ->> 'app_version', ''), app_version),
        room_name = coalesce(heartbeat ->> 'room_name', room_name),
        rfid_connected = (heartbeat ->> 'rfid_connected')::boolean,
        gsm_connected = (heartbeat ->> 'gsm_connected')::boolean,
        pending_sync_count = (heartbeat ->> 'pending_sync_count')::integer,
        updated_at = now()
    where id = target_device_id
      and workspace_id = target_workspace_id;

    if not found then
        raise exception 'Provisioned device was not found.';
    end if;

    for record_item in select value from jsonb_array_elements(records)
    loop
        if jsonb_typeof(record_item) <> 'object'
           or record_item ->> 'entity_type' not in (
                'schools', 'rooms', 'students', 'parents', 'student_parents',
                'cards', 'card_categories', 'alerts', 'audit_logs', 'sms_queue',
                'sms_templates', 'police_stations', 'app_settings', 'analytics'
           )
           or record_item ->> 'operation' not in ('upsert', 'delete')
           or length(trim(coalesce(record_item ->> 'source_record_id', ''))) not between 1 and 128
           or length(trim(coalesce(record_item ->> 'event_id', ''))) not between 1 and 64
           or jsonb_typeof(record_item -> 'payload') <> 'object'
           or nullif(record_item ->> 'occurred_at', '') is null then
            raise exception 'Sync batch contains an invalid record.';
        end if;

        insert into public.device_sync_records (
            workspace_id,
            device_id,
            entity_type,
            source_record_id,
            operation,
            payload,
            occurred_at
        )
        values (
            target_workspace_id,
            target_device_id,
            record_item ->> 'entity_type',
            record_item ->> 'source_record_id',
            record_item ->> 'operation',
            record_item -> 'payload',
            (record_item ->> 'occurred_at')::timestamptz
        )
        on conflict (device_id, entity_type, source_record_id)
        do update set
            operation = excluded.operation,
            payload = excluded.payload,
            occurred_at = excluded.occurred_at,
            received_at = now()
        where excluded.occurred_at >= public.device_sync_records.occurred_at;

        acknowledged_ids := array_append(acknowledged_ids, record_item ->> 'event_id');
    end loop;

    return acknowledged_ids;
end;
$$;

revoke all on function public.ingest_tagap_sync_batch(uuid, uuid, jsonb, jsonb)
    from public, anon, authenticated;
grant execute on function public.ingest_tagap_sync_batch(uuid, uuid, jsonb, jsonb)
    to service_role;

do $$
begin
    if exists (
        select 1 from pg_publication where pubname = 'supabase_realtime'
    ) and not exists (
        select 1 from pg_publication_tables
        where pubname = 'supabase_realtime'
          and schemaname = 'public'
          and tablename = 'device_sync_records'
    ) then
        alter publication supabase_realtime add table public.device_sync_records;
    end if;
end;
$$;
