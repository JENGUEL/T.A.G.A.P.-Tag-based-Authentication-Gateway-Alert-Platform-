# T.A.G.A.P. Management Dashboard

The management website is a separate React/Vite application. It runs independently from the
TAGAP kiosk and connects to Supabase; it does not start, bundle, or require the kiosk application.

## Requirements

- Node.js 22.12 or newer
- npm

## Run locally

Run `run_management.bat` from the repository root, or use:

```powershell
cd management
node scripts/ensure-dependencies.mjs
npm run dev
```

The Vite server binds to `127.0.0.1`. The launcher checks Git updates and asks before applying
them. The dashboard also has **Check updates** and **Update now** controls. Updates use
`git pull --ff-only` and are disabled when local edits exist or the branch has diverged; local work
is never forcibly overwritten. Restart `run_management.bat` after an update so dependencies can
be refreshed from the lockfile. The kiosk continues to run with its own launcher.

## Connect to Supabase

1. Copy `.env.example` to `.env.local`.
2. Set `VITE_SUPABASE_URL` and the public anon/publishable key in `.env.local`.
3. Apply the Supabase migrations and bootstrap a workspace owner using [`../supabase/README.md`](../supabase/README.md).
4. Deploy the `tagap-sync` Edge Function, create or invite management users in Supabase Auth, then sign in.

The overview reads authenticated workspace, device-heartbeat, alert, and audit data from Supabase
and subscribes to Realtime updates. **Alerts & audits**, **RFID cards**, and **Reports & exports**
read the synced device records; the latter two require owner/admin access. **Remote actions** uses
the device command queue and requires an online kiosk plus owner/admin access.

The kiosk's sync is implemented separately from the website: it uses a durable local SQLite
outbox and retries uploads when internet returns. Existing local records are queued on first
configured startup. Management record views are read-only; website edits do not write back to the
kiosk database. See [`../supabase/README.md`](../supabase/README.md) for deployment and kiosk
configuration steps. Do not expose the development server publicly.

Never put a Supabase `service_role` or secret key in this browser app. Browser code uses only the
public anon/publishable key and authenticated RLS policies.
