create type public.management_role as enum (
    'owner',
    'admin',
    'operator',
    'viewer'
);

create table public.workspaces (
    id uuid primary key default gen_random_uuid(),
    name text not null check (length(trim(name)) between 1 and 160),
    created_at timestamptz not null default now()
);

create table public.workspace_memberships (
    workspace_id uuid not null references public.workspaces(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    role public.management_role not null default 'viewer',
    created_at timestamptz not null default now(),
    primary key (workspace_id, user_id)
);

create table public.tagap_devices (
    id uuid primary key default gen_random_uuid(),
    workspace_id uuid not null references public.workspaces(id) on delete cascade,
    device_uid text not null check (length(trim(device_uid)) between 1 and 128),
    display_name text not null check (length(trim(display_name)) between 1 and 160),
    room_name text not null default '',
    app_version text not null default '',
    last_seen_at timestamptz,
    rfid_connected boolean not null default false,
    gsm_connected boolean not null default false,
    pending_sync_count integer not null default 0 check (pending_sync_count >= 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workspace_id, device_uid),
    unique (id, workspace_id)
);

create table public.alerts (
    id uuid primary key default gen_random_uuid(),
    source_event_id uuid not null,
    workspace_id uuid not null,
    device_id uuid not null,
    card_uid text not null check (length(trim(card_uid)) between 1 and 128),
    card_type text not null check (length(trim(card_type)) between 1 and 64),
    room_name text not null default '',
    grade_section text not null default '',
    triggered_at timestamptz not null,
    confirmed_at timestamptz,
    sms_queued integer not null default 0 check (sms_queued >= 0),
    created_at timestamptz not null default now(),
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade,
    unique (device_id, source_event_id),
    unique (id, workspace_id, device_id)
);

create table public.audit_events (
    id uuid primary key default gen_random_uuid(),
    source_event_id uuid not null,
    workspace_id uuid not null,
    device_id uuid not null,
    event_type text not null check (length(trim(event_type)) between 1 and 128),
    payload jsonb not null default '{}'::jsonb,
    occurred_at timestamptz not null,
    received_at timestamptz not null default now(),
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade,
    unique (device_id, source_event_id)
);

create table public.registered_cards (
    id uuid primary key default gen_random_uuid(),
    workspace_id uuid not null,
    device_id uuid not null,
    uid text not null check (length(trim(uid)) between 1 and 128),
    card_type text not null check (length(trim(card_type)) between 1 and 64),
    active boolean not null default true,
    updated_at timestamptz not null default now(),
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade,
    unique (workspace_id, device_id, uid)
);

create table public.sms_deliveries (
    id uuid primary key default gen_random_uuid(),
    source_event_id uuid not null,
    workspace_id uuid not null,
    device_id uuid not null,
    alert_id uuid,
    recipient_type text not null check (
        recipient_type in ('PARENT', 'POLICE', 'OTHER')
    ),
    phone_number text not null,
    message_body text not null,
    status text not null check (
        status in ('PENDING', 'SENT', 'FAILED', 'CANCELLED')
    ),
    attempts integer not null default 0 check (attempts >= 0),
    failure_reason text,
    created_at timestamptz not null,
    sent_at timestamptz,
    received_at timestamptz not null default now(),
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade,
    foreign key (alert_id, workspace_id, device_id)
        references public.alerts(id, workspace_id, device_id),
    unique (device_id, source_event_id)
);

create table public.device_commands (
    id uuid primary key default gen_random_uuid(),
    workspace_id uuid not null,
    device_id uuid not null,
    command_type text not null check (
        command_type in (
            'show_notice',
            'restart_rfid',
            'restart_sms',
            'upsert_card',
            'disable_card',
            'request_report',
            'request_diagnostics'
        )
    ),
    payload jsonb not null default '{}'::jsonb,
    status text not null default 'queued' check (
        status in ('queued', 'received', 'applied', 'failed', 'rejected', 'expired')
    ),
    created_by uuid not null references auth.users(id),
    created_at timestamptz not null default now(),
    expires_at timestamptz not null default (now() + interval '10 minutes'),
    received_at timestamptz,
    completed_at timestamptz,
    result_summary text,
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade,
    check (
        expires_at > created_at
        and expires_at <= created_at + interval '30 minutes'
    ),
    check (
        command_type <> 'show_notice'
        or (
            jsonb_typeof(payload) = 'object'
            and length(trim(coalesce(payload ->> 'message', ''))) between 1 and 500
            and coalesce(payload ->> 'duration_seconds', '') ~ '^[0-9]{1,3}$'
            and (payload ->> 'duration_seconds')::integer between 5 and 300
        )
    ),
    check (
        command_type <> 'upsert_card'
        or (
            jsonb_typeof(payload) = 'object'
            and length(trim(coalesce(payload ->> 'uid', ''))) between 1 and 128
            and length(trim(coalesce(payload ->> 'card_type', ''))) between 1 and 64
        )
    ),
    check (
        command_type <> 'disable_card'
        or (
            jsonb_typeof(payload) = 'object'
            and length(trim(coalesce(payload ->> 'uid', ''))) between 1 and 128
        )
    ),
    check (
        command_type not in ('restart_rfid', 'restart_sms', 'request_report', 'request_diagnostics')
        or jsonb_typeof(payload) = 'object'
    )
);

create index alerts_workspace_time_idx
    on public.alerts (workspace_id, triggered_at desc);
create index audit_events_workspace_time_idx
    on public.audit_events (workspace_id, occurred_at desc);
create index sms_deliveries_workspace_time_idx
    on public.sms_deliveries (workspace_id, created_at desc);
create index device_commands_pending_idx
    on public.device_commands (device_id, created_at)
    where status = 'queued';

create function public.is_workspace_member(target_workspace_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select exists (
        select 1
        from public.workspace_memberships membership
        where membership.workspace_id = target_workspace_id
          and membership.user_id = auth.uid()
    );
$$;

create function public.has_workspace_role(
    target_workspace_id uuid,
    allowed_roles public.management_role[]
)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select exists (
        select 1
        from public.workspace_memberships membership
        where membership.workspace_id = target_workspace_id
          and membership.user_id = auth.uid()
          and membership.role = any (allowed_roles)
    );
$$;

revoke all on function public.is_workspace_member(uuid) from public, anon;
revoke all on function public.has_workspace_role(uuid, public.management_role[]) from public, anon;
grant execute on function public.is_workspace_member(uuid) to authenticated;
grant execute on function public.has_workspace_role(uuid, public.management_role[]) to authenticated;

alter table public.workspaces enable row level security;
alter table public.workspace_memberships enable row level security;
alter table public.tagap_devices enable row level security;
alter table public.alerts enable row level security;
alter table public.audit_events enable row level security;
alter table public.registered_cards enable row level security;
alter table public.sms_deliveries enable row level security;
alter table public.device_commands enable row level security;

revoke all on public.workspaces from anon, authenticated;
revoke all on public.workspace_memberships from anon, authenticated;
revoke all on public.tagap_devices from anon, authenticated;
revoke all on public.alerts from anon, authenticated;
revoke all on public.audit_events from anon, authenticated;
revoke all on public.registered_cards from anon, authenticated;
revoke all on public.sms_deliveries from anon, authenticated;
revoke all on public.device_commands from anon, authenticated;

grant select on public.workspaces to authenticated;
grant select, insert, update, delete on public.workspace_memberships to authenticated;
grant select on public.tagap_devices to authenticated;
grant select on public.alerts to authenticated;
grant select on public.audit_events to authenticated;
grant select on public.registered_cards to authenticated;
grant select on public.sms_deliveries to authenticated;
grant select, insert on public.device_commands to authenticated;

create policy "workspace members can view their workspaces"
    on public.workspaces for select to authenticated
    using (public.is_workspace_member(id));

create policy "workspace members can view memberships"
    on public.workspace_memberships for select to authenticated
    using (public.is_workspace_member(workspace_id));

create policy "owners can add workspace members"
    on public.workspace_memberships for insert to authenticated
    with check (
        public.has_workspace_role(workspace_id, array['owner']::public.management_role[])
    );

create policy "owners can change workspace memberships"
    on public.workspace_memberships for update to authenticated
    using (
        public.has_workspace_role(workspace_id, array['owner']::public.management_role[])
    )
    with check (
        public.has_workspace_role(workspace_id, array['owner']::public.management_role[])
    );

create policy "owners can remove workspace memberships"
    on public.workspace_memberships for delete to authenticated
    using (
        public.has_workspace_role(workspace_id, array['owner']::public.management_role[])
    );

create policy "workspace members can view devices"
    on public.tagap_devices for select to authenticated
    using (public.is_workspace_member(workspace_id));

create policy "workspace members can view alerts"
    on public.alerts for select to authenticated
    using (public.is_workspace_member(workspace_id));

create policy "workspace members can view audit events"
    on public.audit_events for select to authenticated
    using (public.is_workspace_member(workspace_id));

create policy "workspace members can view registered cards"
    on public.registered_cards for select to authenticated
    using (public.is_workspace_member(workspace_id));

create policy "administrators can view SMS delivery records"
    on public.sms_deliveries for select to authenticated
    using (
        public.has_workspace_role(
            workspace_id,
            array['owner', 'admin']::public.management_role[]
        )
    );

create policy "workspace members can view device commands"
    on public.device_commands for select to authenticated
    using (public.is_workspace_member(workspace_id));

create policy "administrators can queue constrained device commands"
    on public.device_commands for insert to authenticated
    with check (
        created_by = auth.uid()
        and status = 'queued'
        and created_at between now() - interval '1 minute' and now() + interval '1 minute'
        and expires_at > now()
        and expires_at <= now() + interval '30 minutes'
        and public.has_workspace_role(
            workspace_id,
            array['owner', 'admin']::public.management_role[]
        )
    );

create function public.reject_audit_event_mutation()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    raise exception 'Audit events are append-only.';
end;
$$;

create trigger audit_events_are_immutable
    before update or delete on public.audit_events
    for each row execute function public.reject_audit_event_mutation();

do $$
declare
    table_name text;
begin
    if exists (
        select 1
        from pg_publication
        where pubname = 'supabase_realtime'
    ) then
        foreach table_name in array array[
            'tagap_devices',
            'alerts',
            'audit_events',
            'registered_cards',
            'sms_deliveries',
            'device_commands'
        ] loop
            if not exists (
                select 1
                from pg_publication_tables
                where pubname = 'supabase_realtime'
                  and schemaname = 'public'
                  and tablename = table_name
            ) then
                execute format(
                    'alter publication supabase_realtime add table public.%I',
                    table_name
                );
            end if;
        end loop;
    end if;
end;
$$;
