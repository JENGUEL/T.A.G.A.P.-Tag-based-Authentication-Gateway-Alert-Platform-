alter table public.device_commands
    drop constraint if exists device_commands_notice_display_check,
    add constraint device_commands_notice_display_check check (
        command_type <> 'show_notice'
        or (
            (
                payload -> 'title' is null
                or (
                    jsonb_typeof(payload -> 'title') = 'string'
                    and length(trim(payload ->> 'title')) between 1 and 80
                )
            )
            and (
                payload -> 'urgency' is null
                or (
                    jsonb_typeof(payload -> 'urgency') = 'string'
                    and payload ->> 'urgency' in ('information', 'important', 'urgent')
                )
            )
        )
    );

create table if not exists public.device_viewer_sessions (
    device_id uuid not null,
    workspace_id uuid not null,
    session_id uuid not null,
    user_id uuid not null references auth.users(id) on delete cascade,
    last_seen_at timestamptz not null default now(),
    primary key (device_id, session_id),
    foreign key (device_id, workspace_id)
        references public.tagap_devices(id, workspace_id) on delete cascade
);

create index if not exists device_viewer_sessions_active_idx
    on public.device_viewer_sessions (device_id, last_seen_at desc);

alter table public.device_viewer_sessions enable row level security;
revoke all on public.device_viewer_sessions from anon, authenticated;
grant select on public.device_viewer_sessions to service_role;

create or replace function public.heartbeat_tagap_device_view(
    target_device_id uuid,
    target_session_id uuid
)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
    target_workspace_id uuid;
begin
    if auth.uid() is null then
        raise exception 'Authentication is required to report device viewing.'
            using errcode = '42501';
    end if;

    select device.workspace_id
      into target_workspace_id
    from public.tagap_devices device
    where device.id = target_device_id;

    if target_workspace_id is null
       or not public.is_workspace_member(target_workspace_id) then
        raise exception 'You are not allowed to view this device.'
            using errcode = '42501';
    end if;

    delete from public.device_viewer_sessions presence
    where presence.device_id = target_device_id
      and presence.last_seen_at < now() - interval '2 minutes';

    insert into public.device_viewer_sessions (
        device_id,
        workspace_id,
        session_id,
        user_id,
        last_seen_at
    )
    values (
        target_device_id,
        target_workspace_id,
        target_session_id,
        auth.uid(),
        now()
    )
    on conflict (device_id, session_id)
    do update set
        workspace_id = excluded.workspace_id,
        user_id = excluded.user_id,
        last_seen_at = now();
end;
$$;

create or replace function public.end_tagap_device_view(
    target_device_id uuid,
    target_session_id uuid
)
returns void
language sql
security definer
set search_path = ''
as $$
    delete from public.device_viewer_sessions presence
    where presence.device_id = target_device_id
      and presence.session_id = target_session_id
      and presence.user_id = auth.uid();
$$;

revoke all on function public.heartbeat_tagap_device_view(uuid, uuid)
    from public, anon, authenticated;
grant execute on function public.heartbeat_tagap_device_view(uuid, uuid)
    to authenticated;

revoke all on function public.end_tagap_device_view(uuid, uuid)
    from public, anon, authenticated;
grant execute on function public.end_tagap_device_view(uuid, uuid)
    to authenticated;

notify pgrst, 'reload schema';
