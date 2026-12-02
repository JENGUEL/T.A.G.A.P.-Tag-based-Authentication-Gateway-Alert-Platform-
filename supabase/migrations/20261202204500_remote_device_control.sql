alter table public.tagap_devices
    add column if not exists operating_mode text,
    add column if not exists developer_controls_enabled boolean,
    add column if not exists mock_rfid_enabled boolean,
    add column if not exists mock_gsm_enabled boolean,
    add column if not exists local_database_connected boolean,
    add column if not exists current_screen text;

update public.tagap_devices
set operating_mode = coalesce(operating_mode, 'unknown'),
    developer_controls_enabled = coalesce(developer_controls_enabled, false),
    mock_rfid_enabled = coalesce(mock_rfid_enabled, false),
    mock_gsm_enabled = coalesce(mock_gsm_enabled, false),
    local_database_connected = coalesce(local_database_connected, false),
    current_screen = coalesce(current_screen, 'unknown');

alter table public.tagap_devices
    alter column operating_mode set default 'unknown',
    alter column operating_mode set not null,
    alter column developer_controls_enabled set default false,
    alter column developer_controls_enabled set not null,
    alter column mock_rfid_enabled set default false,
    alter column mock_rfid_enabled set not null,
    alter column mock_gsm_enabled set default false,
    alter column mock_gsm_enabled set not null,
    alter column local_database_connected set default false,
    alter column local_database_connected set not null,
    alter column current_screen set default 'unknown',
    alter column current_screen set not null;

alter table public.tagap_devices
    drop constraint if exists tagap_devices_operating_mode_check,
    add constraint tagap_devices_operating_mode_check check (
        operating_mode in (
            'unknown',
            'developer',
            'simulation',
            'mixed',
            'real_hardware',
            'degraded',
            'reader_offline'
        )
    ),
    drop constraint if exists tagap_devices_current_screen_check,
    add constraint tagap_devices_current_screen_check check (length(current_screen) <= 80);

grant select, update on public.tagap_devices to service_role;

alter table public.device_commands
    drop constraint if exists device_commands_command_type_check,
    add constraint device_commands_command_type_check check (
        command_type in (
            'show_notice',
            'restart_rfid',
            'restart_sms',
            'upsert_card',
            'disable_card',
            'request_report',
            'request_diagnostics',
            'sync_now',
            'set_mode',
            'set_mock_controls',
            'restart_app'
        )
    ),
    drop constraint if exists device_commands_remote_control_payload_check,
    add constraint device_commands_remote_control_payload_check check (
        case command_type
            when 'sync_now' then jsonb_typeof(payload) = 'object'
            when 'restart_app' then jsonb_typeof(payload) = 'object'
            when 'set_mode' then
                jsonb_typeof(payload) = 'object'
                and coalesce(payload ->> 'mode' in ('simulation', 'hardware'), false)
            when 'set_mock_controls' then
                jsonb_typeof(payload) = 'object'
                and coalesce(jsonb_typeof(payload -> 'enabled') = 'boolean', false)
            else true
        end
    );

create or replace function public.claim_tagap_device_commands(
    target_device_id uuid,
    target_workspace_id uuid,
    target_limit integer default 10
)
returns table (
    id uuid,
    command_type text,
    payload jsonb,
    expires_at timestamptz
)
language plpgsql
security definer
set search_path = ''
as $$
begin
    if target_limit is null or target_limit not between 1 and 20 then
        raise exception 'Command claim limit must be between 1 and 20.';
    end if;

    update public.device_commands as command_row
    set status = case when command_row.expires_at <= now() then 'expired' else 'queued' end,
        completed_at = case when command_row.expires_at <= now() then now() else null end,
        result_summary = 'Delivery lease expired before command completion.'
    where command_row.device_id = target_device_id
      and command_row.workspace_id = target_workspace_id
      and command_row.status = 'received'
      and command_row.received_at < now() - interval '2 minutes';

    update public.device_commands as command_row
    set status = 'expired',
        completed_at = now(),
        result_summary = 'Command expired before delivery.'
    where command_row.device_id = target_device_id
      and command_row.workspace_id = target_workspace_id
      and command_row.status = 'queued'
      and command_row.expires_at <= now();

    return query
    with candidates as (
        select device_command.id
        from public.device_commands device_command
        where device_command.device_id = target_device_id
          and device_command.workspace_id = target_workspace_id
          and device_command.status = 'queued'
          and device_command.expires_at > now()
        order by device_command.created_at
        limit target_limit
        for update skip locked
    ),
    claimed as (
        update public.device_commands device_command
        set status = 'received',
            received_at = now(),
            result_summary = null
        from candidates
        where device_command.id = candidates.id
        returning
            device_command.id,
            device_command.command_type,
            device_command.payload,
            device_command.expires_at
    )
    select claimed.id, claimed.command_type, claimed.payload, claimed.expires_at
    from claimed;
end;
$$;

revoke all on function public.claim_tagap_device_commands(uuid, uuid, integer)
    from public, anon, authenticated;
grant execute on function public.claim_tagap_device_commands(uuid, uuid, integer)
    to service_role;

create or replace function public.complete_tagap_device_commands(
    target_device_id uuid,
    target_workspace_id uuid,
    command_results jsonb
)
returns uuid[]
language plpgsql
security definer
set search_path = ''
as $$
declare
    result_item jsonb;
    result_id uuid;
    result_status text;
    existing_status text;
    acknowledged_ids uuid[] := array[]::uuid[];
begin
    if jsonb_typeof(command_results) is distinct from 'array' then
        raise exception 'Invalid device command results.';
    end if;
    if jsonb_array_length(command_results) > 20 then
        raise exception 'Invalid device command results.';
    end if;

    for result_item in select value from jsonb_array_elements(command_results)
    loop
        if jsonb_typeof(result_item) <> 'object'
           or coalesce(result_item ->> 'id', '') !~*
                '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
           or result_item ->> 'status' not in ('applied', 'failed', 'rejected')
           or length(coalesce(result_item ->> 'result_summary', '')) > 500 then
            raise exception 'Invalid device command result.';
        end if;

        result_id := (result_item ->> 'id')::uuid;
        result_status := result_item ->> 'status';

        select status
          into existing_status
        from public.device_commands
        where id = result_id
          and device_id = target_device_id
          and workspace_id = target_workspace_id
        for update;

        if not found then
            continue;
        end if;

        if existing_status not in ('queued', 'received', 'expired')
           and existing_status <> result_status then
            continue;
        end if;

        update public.device_commands
        set status = result_status,
            completed_at = now(),
            result_summary = nullif(trim(coalesce(result_item ->> 'result_summary', '')), '')
        where id = result_id
          and device_id = target_device_id
          and workspace_id = target_workspace_id
          and existing_status in ('queued', 'received', 'expired');

        acknowledged_ids := array_append(acknowledged_ids, result_id);
    end loop;

    return acknowledged_ids;
end;
$$;

revoke all on function public.complete_tagap_device_commands(uuid, uuid, jsonb)
    from public, anon, authenticated;
grant execute on function public.complete_tagap_device_commands(uuid, uuid, jsonb)
    to service_role;
