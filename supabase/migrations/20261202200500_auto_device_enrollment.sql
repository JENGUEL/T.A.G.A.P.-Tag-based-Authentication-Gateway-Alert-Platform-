create table public.device_enrollment_requests (
    workspace_id uuid not null references public.workspaces(id) on delete cascade,
    device_uid text not null check (length(trim(device_uid)) between 1 and 128),
    token_hash text check (token_hash is null or token_hash ~ '^[0-9a-f]{64}$'),
    display_name text not null check (length(trim(display_name)) between 1 and 160),
    room_name text not null default '' check (length(room_name) <= 160),
    app_version text not null default '' check (length(app_version) <= 64),
    status text not null default 'pending' check (status in ('pending', 'approved')),
    requested_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (workspace_id, device_uid)
);

alter table public.device_enrollment_requests enable row level security;

revoke all on public.device_enrollment_requests from anon, authenticated;
grant select (
    workspace_id,
    device_uid,
    display_name,
    room_name,
    app_version,
    status,
    requested_at,
    updated_at
) on public.device_enrollment_requests to authenticated;
grant all on public.device_enrollment_requests to service_role;

create policy "workspace administrators can view device enrollment requests"
    on public.device_enrollment_requests for select to authenticated
    using (
        public.has_workspace_role(
            workspace_id,
            array['owner', 'admin']::public.management_role[]
        )
    );

create function public.request_tagap_device_enrollment(
    target_device_uid text,
    target_token_hash text,
    target_display_name text,
    target_room_name text,
    target_app_version text
)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
    matching_workspace_count integer;
    target_workspace_id uuid;
    existing_token_hash text;
    existing_active boolean;
    existing_status text;
begin
    if length(trim(coalesce(target_device_uid, ''))) not between 1 and 128
       or coalesce(target_token_hash, '') !~ '^[0-9a-f]{64}$'
       or length(trim(coalesce(target_display_name, ''))) not between 1 and 160
       or length(coalesce(target_room_name, '')) > 160
       or length(coalesce(target_app_version, '')) > 64 then
        raise exception 'Invalid device enrollment details.';
    end if;

    select count(*), (array_agg(id order by created_at))[1]
      into matching_workspace_count, target_workspace_id
    from public.workspaces;

    if matching_workspace_count <> 1 then
        raise exception 'Automatic enrollment requires exactly one workspace.';
    end if;

    select credential.token_hash, credential.active
      into existing_token_hash, existing_active
    from public.tagap_devices device
    join public.tagap_device_credentials credential
      on credential.device_id = device.id
     and credential.workspace_id = device.workspace_id
    where device.workspace_id = target_workspace_id
      and device.device_uid = trim(target_device_uid);

    if found then
        if existing_active and existing_token_hash = target_token_hash then
            return 'approved';
        end if;
        return 'rejected';
    end if;

    select token_hash, status
      into existing_token_hash, existing_status
    from public.device_enrollment_requests
    where workspace_id = target_workspace_id
      and device_uid = trim(target_device_uid)
    for update;

    if found then
        if existing_status = 'approved' then
            return 'approved';
        end if;
        if existing_token_hash is distinct from target_token_hash then
            return 'rejected';
        end if;

        update public.device_enrollment_requests
        set display_name = trim(target_display_name),
            room_name = trim(coalesce(target_room_name, '')),
            app_version = trim(coalesce(target_app_version, '')),
            updated_at = now()
        where workspace_id = target_workspace_id
          and device_uid = trim(target_device_uid);
        return 'pending';
    end if;

    insert into public.device_enrollment_requests (
        workspace_id,
        device_uid,
        token_hash,
        display_name,
        room_name,
        app_version
    )
    values (
        target_workspace_id,
        trim(target_device_uid),
        target_token_hash,
        trim(target_display_name),
        trim(coalesce(target_room_name, '')),
        trim(coalesce(target_app_version, ''))
    );

    return 'pending';
end;
$$;

revoke all on function public.request_tagap_device_enrollment(text, text, text, text, text)
    from public, anon, authenticated;
grant execute on function public.request_tagap_device_enrollment(text, text, text, text, text)
    to service_role;

create function public.approve_tagap_device_enrollment(
    target_workspace_id uuid,
    target_device_uid text
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    request_row public.device_enrollment_requests%rowtype;
    created_device_id uuid;
begin
    if auth.uid() is null or not public.has_workspace_role(
        target_workspace_id,
        array['owner', 'admin']::public.management_role[]
    ) then
        raise exception 'Only workspace owners and administrators can approve TAGAP devices.';
    end if;

    select *
      into request_row
    from public.device_enrollment_requests
    where workspace_id = target_workspace_id
      and device_uid = trim(coalesce(target_device_uid, ''))
      and status = 'pending'
    for update;

    if not found or request_row.token_hash is null then
        raise exception 'Pending TAGAP device enrollment was not found.';
    end if;

    insert into public.tagap_devices (
        workspace_id,
        device_uid,
        display_name,
        room_name,
        app_version
    )
    values (
        target_workspace_id,
        request_row.device_uid,
        request_row.display_name,
        request_row.room_name,
        request_row.app_version
    )
    returning id into created_device_id;

    insert into public.tagap_device_credentials (
        device_id,
        workspace_id,
        device_uid,
        token_hash,
        active
    )
    values (
        created_device_id,
        target_workspace_id,
        request_row.device_uid,
        request_row.token_hash,
        true
    );

    update public.device_enrollment_requests
    set status = 'approved',
        token_hash = null,
        updated_at = now()
    where workspace_id = target_workspace_id
      and device_uid = request_row.device_uid;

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
        'device_auto_enrollment_approved',
        jsonb_build_object(
            'device_uid', request_row.device_uid,
            'actor_user_id', auth.uid()
        ),
        now()
    );

    return created_device_id;
end;
$$;

revoke all on function public.approve_tagap_device_enrollment(uuid, text)
    from public, anon;
grant execute on function public.approve_tagap_device_enrollment(uuid, text)
    to authenticated;

do $$
begin
    if exists (
        select 1 from pg_publication where pubname = 'supabase_realtime'
    ) and not exists (
        select 1 from pg_publication_tables
        where pubname = 'supabase_realtime'
          and schemaname = 'public'
          and tablename = 'device_enrollment_requests'
    ) then
        alter publication supabase_realtime add table public.device_enrollment_requests;
    end if;
end;
$$;
