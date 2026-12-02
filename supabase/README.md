    # Supabase setup and kiosk sync

The management website and TAGAP kiosk remain separate applications. The kiosk keeps using its
local SQLite database and runs normally without internet; this sync path uploads queued records
when the kiosk can reach Supabase.

## Database setup

The initial management schema is `migrations/20261202190000_initial_management_schema.sql`.
The offline device-sync schema is `migrations/20261202193000_offline_device_sync.sql`.
The automatic device-enrollment schema is `migrations/20261202200500_auto_device_enrollment.sql`.
The remote device-control schema is `migrations/20261202204500_remote_device_control.sql`.
Centered management notices and viewer presence are in
`migrations/20261202211000_centered_notices_and_viewer_presence.sql`.
Apply all five migrations in timestamp order, using the Supabase SQL Editor or `supabase db push`.

The sync migration adds:

- private per-device credential hashes and an owner/admin-only device provisioning function;
- an RLS-protected `device_sync_records` table for local kiosk model snapshots and change records;
- a service-role-only database ingestion function for atomic heartbeat and batch writes.

The enrollment migration adds a private pending-device registry and an owner/admin approval
function. The device token hash stays inaccessible to management browser clients. Automatic
enrollment requires exactly one workspace in the project; requests fail closed if there are zero or
multiple workspaces.

The remote-control migration adds device mode/screen and local-database telemetry, validates the
supported management commands, and adds service-role-only command claim/acknowledgement functions.
The existing `device_commands` table continues to enforce owner/admin authorization for command
creation.
The remote-control migration can be rerun safely if an earlier attempt already added some of its
columns.

The notice/presence migration validates optional notice titles and urgency presets, and records
short-lived management viewing sessions. The kiosk only reports a viewer while the management
device console is open and its heartbeat is fresh.

## First workspace owner

1. Create the first management user under **Authentication → Users** in the Supabase dashboard.
2. Replace the example email and workspace name below, then run this once in the SQL Editor:

```sql
do $$
declare
    owner_user_id uuid;
    workspace_id uuid;
begin
    select id into owner_user_id
    from auth.users
    where email = 'miguelmamertod1@gmail.com';

    if owner_user_id is null then
        raise exception 'Create the admin auth user before bootstrapping the workspace.';
    end if;

    insert into public.workspaces (name)
    values ('St. Mary''s Academy of Palo, Leyte, Inc.')
    returning id into workspace_id;

    insert into public.workspace_memberships (workspace_id, user_id, role)
    values (workspace_id, owner_user_id, 'owner');
end;
$$;
```

## Deploy the kiosk endpoints

Deploy both Edge Functions to the same Supabase project:

```powershell
supabase functions deploy tagap-sync --project-ref YOUR_PROJECT_ID
supabase functions deploy tagap-enroll --project-ref YOUR_PROJECT_ID
```

`tagap-enroll` records a device's first contact as pending and reports its approval status on later
checks. `tagap-sync` validates the device token after approval, delegates data writes to the
restricted ingestion function, reports device mode/screen state, and delivers/acknowledges queued
management commands. Redeploy `tagap-sync` after applying the remote-control migration. Supabase supplies each function's server-side
`SUPABASE_SERVICE_ROLE_KEY`; it must never be copied into the browser app, kiosk `.env`, source
control, or chat. `supabase/config.toml` disables gateway JWT verification for these endpoints
because kiosks authenticate with their own device tokens.

## Enroll and configure a kiosk

1. Apply all migrations and deploy both functions.
2. On a trusted configuration machine, run `python -m services.secure_config --create-bootstrap`.
   Enter the Supabase project URL, the public anon/publishable key, and a strong provisioning
   passphrase (at least 14 characters). The command writes the encrypted `tagap-bootstrap.enc`,
   which may be committed and pushed with the project so a fresh clone includes it. Keep the
   passphrase out of source control and distribute it separately. Never put a service-role/secret
   key in this bundle.
3. Clone the project on each new kiosk, then start `run_tagap.bat`. If the bootstrap file is not
   tracked, copy `tagap-bootstrap.enc` beside `run_tagap.bat` manually. On first launch, enter the
   passphrase once. TAGAP stores the settings and generated device identity in a Windows
   DPAPI-protected file, scoped to that Windows user; later launches do not ask for the passphrase.
   Do not copy the DPAPI file to another computer or Windows account.
4. The launcher reports Supabase configuration and `tagap-sync` endpoint reachability before
   starting; this check is non-blocking, and authenticated database/RPC failures are reported by
   the sync worker. It also offers a confirmed `git pull --ff-only` when the checkout is clean.
   Local edits and diverged branches are never overwritten.
5. When online, the kiosk sends its UID and basic device metadata to Supabase. It does not send its
   token or local records to the website; only a hash of the token is kept in the pending request.
6. Sign in to the management website as a workspace owner/admin and open **TAGAP systems**. Approve
   the pending kiosk. It will begin its initial local-data sync automatically after its next
   enrollment check.
7. If offline or awaiting approval, the kiosk continues its local RFID/GSM work and keeps data in
   SQLite. Enrollment and data sync retry when connectivity and approval are available.
8. In the management device console, select an online kiosk to see its latest reported mode,
   hardware connectivity, screen label, and outbox count. The central kiosk panel is a status-based
   preview, not a live screenshot. Owners/admins can queue a popup, request immediate kiosk-to-cloud
   sync, switch simulation/hardware mode, toggle developer mock controls, or restart the app.
   Commands expire after 10 minutes and the kiosk applies them on its next sync check.
   Popup notices support information, important, and urgent styles with a live kiosk-screen preview.
   Information and important notices auto-dismiss; urgent notices require kiosk acknowledgement.

The kiosk loads `TAGAP_SUPABASE_URL`, `TAGAP_SUPABASE_ANON_KEY`, `TAGAP_DEVICE_UID`, and
`TAGAP_DEVICE_TOKEN` into process memory from its protected local configuration. Existing `.env`
installations are migrated into DPAPI storage at startup and those five values are removed from the
plaintext `.env`. Its outbox retries after network or server errors and never blocks local RFID,
GSM, alert, or SMS workflows. The website and kiosk can be started and stopped independently.
The existing manual provisioning RPC remains available for legacy devices, but new kiosks no longer
need a UID or token entered into the website.

## Data and access

The sync includes school/room data, roster and parent contacts, RFID cards/categories, alerts,
local audit records, SMS queue/delivery state, templates, settings, police stations, and analytics.
Sensitive settings whose keys contain PIN/password/token/secret/credential/key are excluded.
Audit payloads redact phone numbers and raw modem responses. Parent contact and SMS data remain in
`device_sync_records` and are visible only to workspace owners/admins; workspace members can read
the synced alert and redacted audit records used by the overview. Local deletions are represented
as sync tombstones instead of silently erasing remote history. Management data sync is currently
kiosk-to-cloud only; edits made in the website are not written back into the kiosk's local database.

The management browser uses only the public key and authenticated RLS policies. It cannot write
kiosk data records directly; the existing constrained command queue is the only remote write path.
`device_sync_records` stores the device's latest synced record per local
entity ID; audit rows remain individually addressable. Remote command delivery/acknowledgement is
reported in the device command history and device status updates.

## Current implementation boundary

The management overview reads live device heartbeats and synced alert/audit records, with Realtime
refreshes. The kiosk has a durable SQLite outbox and a background uploader/command poller that
remains gated until enrollment approval. Apply the enrollment and remote-control migrations and
deploy both Edge Functions before expecting device status or controls to work. Verify the initial
sync and command acknowledgements in the management website before considering remote access; do
not port-forward the Vite development server.
