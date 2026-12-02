import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bell,
  Check,
  Clock3,
  Command,
  CreditCard,
  Database,
  Download,
  FileClock,
  LayoutDashboard,
  LifeBuoy,
  LogOut,
  Menu,
  MessageSquareText,
  Monitor,
  MoreHorizontal,
  Power,
  Radio,
  RefreshCw,
  Search,
  ShieldCheck,
  Smartphone,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import type { Session } from "@supabase/supabase-js";
import {
  isSupabaseConfigured,
  supabase,
} from "./lib/supabase";

type Section =
  | "Overview"
  | "TAGAP systems"
  | "Alerts & audits"
  | "RFID cards"
  | "Reports & exports"
  | "Remote actions";

type DeviceState = "Online" | "Offline" | "Syncing";
type RealtimeState = "connecting" | "connected" | "error";
type MessageUrgency = "information" | "important" | "urgent";

interface MembershipRow {
  workspace_id: string;
  role: string;
}

interface Workspace {
  id: string;
  name: string;
  role: string;
}

interface DeviceRow {
  id: string;
  device_uid: string;
  display_name: string;
  room_name: string;
  app_version: string;
  last_seen_at: string | null;
  rfid_connected: boolean;
  gsm_connected: boolean;
  local_database_connected: boolean;
  pending_sync_count: number;
  operating_mode: string;
  developer_controls_enabled: boolean;
  mock_rfid_enabled: boolean;
  mock_gsm_enabled: boolean;
  current_screen: string;
}

interface DeviceCommandRow {
  id: string;
  device_id: string;
  command_type: string;
  status: string;
  result_summary: string | null;
  created_at: string;
  expires_at: string;
}

interface AuditEventRow {
  id: string;
  device_id: string;
  payload: Record<string, unknown>;
  occurred_at: string;
}

interface SyncedRecordRow {
  id: string;
  device_id: string;
  entity_type: string;
  source_record_id: string;
  operation: "upsert" | "delete";
  payload: Record<string, unknown>;
  occurred_at: string;
  received_at: string;
}

interface ProvisionAuditRow {
  id: string;
  device_id: string;
  event_type: string;
  payload: Record<string, unknown>;
  occurred_at: string;
}

interface ManagementUpdateStatus {
  branch?: string;
  ahead?: number;
  behind?: number;
  clean?: boolean;
  updateAvailable?: boolean;
  canUpdate?: boolean;
  updated?: boolean;
  error?: string;
}

interface EnrollmentRequestRow {
  workspace_id: string;
  device_uid: string;
  display_name: string;
  room_name: string;
  app_version: string;
  status: "pending" | "approved";
  requested_at: string;
  updated_at: string;
}

const navigation: { name: Section; icon: typeof LayoutDashboard }[] = [
  { name: "Overview", icon: LayoutDashboard },
  { name: "TAGAP systems", icon: Radio },
  { name: "Alerts & audits", icon: FileClock },
  { name: "RFID cards", icon: CreditCard },
  { name: "Reports & exports", icon: Download },
  { name: "Remote actions", icon: Command },
];

function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [authError, setAuthError] = useState("");

  useEffect(() => {
    if (!supabase) {
      setAuthReady(true);
      return;
    }

    let active = true;
    const { data: authListener } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      if (active) {
        setSession(nextSession);
        setAuthError("");
      }
    });

    void supabase.auth.getSession().then(({ data, error }) => {
      if (!active) return;
      if (error) setAuthError(error.message);
      setSession(data.session);
      setAuthReady(true);
    }).catch((error: unknown) => {
      if (!active) return;
      setAuthError(error instanceof Error ? error.message : "Unable to check the current sign-in session.");
      setAuthReady(true);
    });

    return () => {
      active = false;
      authListener.subscription.unsubscribe();
    };
  }, []);

  if (!isSupabaseConfigured || !supabase) {
    return <SetupScreen />;
  }
  const client = supabase;

  if (!authReady) {
    return <StatusScreen message="Checking management account…" />;
  }

  if (!session) {
    return <SignInScreen initialError={authError} />;
  }

  return <WorkspaceApp session={session} onSignOut={() => void client.auth.signOut()} />;
}

function WorkspaceApp({
  session,
  onSignOut,
}: {
  session: Session;
  onSignOut: () => void;
}) {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState("");
  const [workspaceLoading, setWorkspaceLoading] = useState(true);
  const [workspaceError, setWorkspaceError] = useState("");

  useEffect(() => {
    let active = true;

    async function loadWorkspaces() {
      if (!supabase) return;
      setWorkspaceLoading(true);
      setWorkspaceError("");

      try {
        const { data: memberships, error: membershipError } = await supabase
          .from("workspace_memberships")
          .select("workspace_id, role")
          .eq("user_id", session.user.id)
          .returns<MembershipRow[]>();

        if (membershipError) throw membershipError;

        const workspaceIds = (memberships ?? []).map((membership) => membership.workspace_id);
        if (workspaceIds.length === 0) {
          if (active) {
            setWorkspaces([]);
            setWorkspaceId("");
          }
          return;
        }

        const { data: rows, error: workspaceQueryError } = await supabase
          .from("workspaces")
          .select("id, name")
          .in("id", workspaceIds)
          .order("name")
          .returns<{ id: string; name: string }[]>();

        if (workspaceQueryError) throw workspaceQueryError;
        const roles = new Map(memberships?.map((membership) => [membership.workspace_id, membership.role]));
        const availableWorkspaces = (rows ?? []).map((workspace) => ({
          ...workspace,
          role: roles.get(workspace.id) ?? "viewer",
        }));

        if (active) {
          setWorkspaces(availableWorkspaces);
          setWorkspaceId((current) =>
            availableWorkspaces.some((workspace) => workspace.id === current)
              ? current
              : availableWorkspaces[0]?.id ?? "",
          );
        }
      } catch (error: unknown) {
        if (active) {
          setWorkspaceError(error instanceof Error ? error.message : "Unable to load workspace access.");
        }
      } finally {
        if (active) setWorkspaceLoading(false);
      }
    }

    void loadWorkspaces();
    return () => {
      active = false;
    };
  }, [session.user.id]);

  if (workspaceLoading) {
    return <StatusScreen message="Loading your workspaces…" />;
  }

  if (workspaceError) {
    return (
      <AccessErrorScreen
        message={workspaceError}
        onSignOut={onSignOut}
      />
    );
  }

  if (workspaces.length === 0) {
    return (
      <AccessErrorScreen
        message="This account does not have a TAGAP workspace membership yet. Ask the workspace owner to add your account."
        onSignOut={onSignOut}
      />
    );
  }

  return (
    <Dashboard
      session={session}
      workspaces={workspaces}
      workspaceId={workspaceId}
      onWorkspaceChange={setWorkspaceId}
      onSignOut={onSignOut}
    />
  );
}

function Dashboard({
  session,
  workspaces,
  workspaceId,
  onWorkspaceChange,
  onSignOut,
}: {
  session: Session;
  workspaces: Workspace[];
  workspaceId: string;
  onWorkspaceChange: (workspaceId: string) => void;
  onSignOut: () => void;
}) {
  const [activeSection, setActiveSection] = useState<Section>("Overview");
  const [filter, setFilter] = useState<DeviceState | "All">("All");
  const [search, setSearch] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [devices, setDevices] = useState<DeviceRow[]>([]);
  const [events, setEvents] = useState<AuditEventRow[]>([]);
  const [monthlyAlertCount, setMonthlyAlertCount] = useState(0);
  const [dataLoading, setDataLoading] = useState(true);
  const [dataError, setDataError] = useState("");
  const [realtimeState, setRealtimeState] = useState<RealtimeState>("connecting");

  const workspace = workspaces.find((item) => item.id === workspaceId);

  const loadDashboard = useCallback(async () => {
    if (!supabase || !workspaceId) return;
    setDataLoading(true);
    setDataError("");

    const monthStart = new Date();
    monthStart.setDate(1);
    monthStart.setHours(0, 0, 0, 0);

    try {
      const [deviceResult, alertResult, eventResult] = await Promise.all([
        supabase
          .from("tagap_devices")
          .select("id, device_uid, display_name, room_name, app_version, last_seen_at, rfid_connected, gsm_connected, local_database_connected, pending_sync_count, operating_mode, developer_controls_enabled, mock_rfid_enabled, mock_gsm_enabled, current_screen")
          .eq("workspace_id", workspaceId)
          .order("display_name")
          .returns<DeviceRow[]>(),
        supabase
          .from("device_sync_records")
          .select("id", { count: "exact", head: true })
          .eq("workspace_id", workspaceId)
          .eq("entity_type", "alerts")
          .eq("operation", "upsert")
          .gte("occurred_at", monthStart.toISOString()),
        supabase
          .from("device_sync_records")
          .select("id, device_id, payload, occurred_at")
          .eq("workspace_id", workspaceId)
          .eq("entity_type", "audit_logs")
          .eq("operation", "upsert")
          .order("occurred_at", { ascending: false })
          .limit(5)
          .returns<AuditEventRow[]>(),
      ]);

      const queryError = deviceResult.error ?? alertResult.error ?? eventResult.error;
      if (queryError) throw queryError;

      setDevices(deviceResult.data ?? []);
      setMonthlyAlertCount(alertResult.count ?? 0);
      setEvents(eventResult.data ?? []);
    } catch (error: unknown) {
      setDataError(error instanceof Error ? error.message : "Unable to load live Supabase records.");
    } finally {
      setDataLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  useEffect(() => {
    const client = supabase;
    if (!client || !workspaceId) return;

    setRealtimeState("connecting");
    const filterByWorkspace = `workspace_id=eq.${workspaceId}`;
    const channel = client
      .channel(`management-workspace-${workspaceId}`)
      .on("postgres_changes", { event: "*", schema: "public", table: "tagap_devices", filter: filterByWorkspace }, () => {
        void loadDashboard();
      })
      .on("postgres_changes", { event: "*", schema: "public", table: "device_sync_records", filter: filterByWorkspace }, () => {
        void loadDashboard();
      })
      .subscribe((status) => {
        if (status === "SUBSCRIBED") setRealtimeState("connected");
        else if (status === "CHANNEL_ERROR" || status === "TIMED_OUT") setRealtimeState("error");
        else setRealtimeState("connecting");
      });

    return () => {
      void client.removeChannel(channel);
    };
  }, [workspaceId, loadDashboard]);

  const devicesWithStatus = useMemo(
    () => devices.map((device) => ({ ...device, status: getDeviceStatus(device) })),
    [devices],
  );
  const filteredDevices = useMemo(() => {
    const searchTerm = search.trim().toLowerCase();
    return devicesWithStatus.filter((device) => {
      const matchesFilter = filter === "All" || device.status === filter;
      const matchesSearch =
        !searchTerm ||
        `${device.device_uid} ${device.display_name} ${device.room_name}`.toLowerCase().includes(searchTerm);
      return matchesFilter && matchesSearch;
    });
  }, [devicesWithStatus, filter, search]);

  const onlineCount = devicesWithStatus.filter((device) => device.status === "Online").length;
  const syncingCount = devicesWithStatus.filter((device) => device.status === "Syncing").length;
  const offlineCount = devicesWithStatus.length - onlineCount - syncingCount;
  const pendingSyncCount = devices.reduce((total, device) => total + device.pending_sync_count, 0);
  const healthPercentage = devices.length ? Math.round((onlineCount / devices.length) * 100) : 0;
  const eventDeviceNames = new Map(devices.map((device) => [device.id, device.device_uid]));
  const greeting =
    new Date().getHours() < 12
      ? "Good morning"
      : new Date().getHours() < 18
        ? "Good afternoon"
        : "Good evening";

  return (
    <div className="app-shell">
      <aside className={`sidebar ${menuOpen ? "sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-mark">T</div>
          <div className="brand-copy">
            <strong>T.A.G.A.P.</strong>
            <span>MANAGEMENT</span>
          </div>
          <button className="icon-button mobile-close" aria-label="Close navigation" onClick={() => setMenuOpen(false)}>
            <X size={18} />
          </button>
        </div>

        <label className="workspace-switcher">
          <div className="school-avatar">{workspace?.name.slice(0, 1) ?? "T"}</div>
          <span className="workspace-copy">
            <strong>{workspace?.name ?? "Workspace"}</strong>
            <span>{workspace?.role ?? "Member"}</span>
          </span>
          {workspaces.length > 1 && (
            <select
              aria-label="Select workspace"
              value={workspaceId}
              onChange={(event) => onWorkspaceChange(event.target.value)}
            >
              {workspaces.map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          )}
        </label>

        <div className="nav-label">WORKSPACE</div>
        <nav className="main-nav" aria-label="Main navigation">
          {navigation.map(({ name, icon: Icon }) => (
            <button
              key={name}
              className={`nav-item ${activeSection === name ? "nav-item-active" : ""}`}
              onClick={() => {
                setActiveSection(name);
                setMenuOpen(false);
              }}
            >
              <Icon size={18} strokeWidth={1.8} />
              <span>{name}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-help">
            <div className="help-icon"><LifeBuoy size={17} /></div>
            <div>
              <strong>Independent applications</strong>
              <span>TAGAP kiosk runs separately</span>
            </div>
          </div>
          <button className="profile-button" onClick={onSignOut}>
            <div className="profile-avatar">{session.user.email?.slice(0, 2).toUpperCase() ?? "U"}</div>
            <div className="profile-copy">
              <strong>{session.user.email ?? "Management user"}</strong>
              <span>Sign out</span>
            </div>
            <LogOut size={16} className="muted-icon" />
          </button>
        </div>
      </aside>

      {menuOpen && <button className="mobile-backdrop" onClick={() => setMenuOpen(false)} aria-label="Close menu" />}

      <main className="main-content">
        <header className="topbar">
          <button className="icon-button mobile-menu" aria-label="Open navigation" onClick={() => setMenuOpen(true)}>
            <Menu size={20} />
          </button>
          <div className="breadcrumbs">
            <span>Management</span>
            <span className="breadcrumb-divider">/</span>
            <strong>{activeSection}</strong>
          </div>
          <div className="topbar-actions">
            <div className={`connection-pill ${dataError ? "" : "connection-configured"}`}>
              <span className="connection-dot" />
              {dataError ? "Connection issue" : realtimeState === "connected" ? "Live data" : "Connecting"}
            </div>
            <button
              className="icon-button notification-button"
              aria-label="View alerts and audits"
              title="View alerts and audits"
              onClick={() => setActiveSection("Alerts & audits")}
            >
              <Bell size={18} />
            </button>
          </div>
        </header>

        <div className="page-content">
          {dataError && (
            <div className="data-error" role="alert">
              <AlertTriangle size={17} />
              <span><strong>Live data unavailable.</strong> {dataError}</span>
              <button className="text-button" onClick={() => void loadDashboard()}>Retry</button>
            </div>
          )}

          <div className="page-heading">
            <div>
              <div className="eyebrow"><span className="eyebrow-line" /> SYSTEM CONTROL CENTER</div>
              <h1>{activeSection === "Overview" ? `${greeting}` : activeSection}</h1>
              <p>{workspace?.name} · Live records from Supabase</p>
            </div>
            <div className="heading-actions">
              <ManagementUpdateControl />
              <button className="button button-secondary" onClick={() => void loadDashboard()} disabled={dataLoading}>
                <RefreshCw size={15} className={dataLoading ? "spin" : ""} />
                Refresh
              </button>
              <button className="button button-primary" onClick={() => setActiveSection("TAGAP systems")}>
                <Radio size={16} />
                View systems
              </button>
            </div>
          </div>

          {activeSection === "TAGAP systems" ? (
            <>
              <DeviceControlCenter
                workspace={workspace}
                devices={devicesWithStatus}
                loading={dataLoading}
                actorId={session.user.id}
              />
              <DeviceEnrollmentPanel workspace={workspace} />
            </>
          ) : activeSection === "Remote actions" ? (
            <DeviceControlCenter
              workspace={workspace}
              devices={devicesWithStatus}
              loading={dataLoading}
              actorId={session.user.id}
            />
          ) : activeSection === "Alerts & audits" ||
            activeSection === "RFID cards" ||
            activeSection === "Reports & exports" ? (
            <WorkspaceRecordsSection
              section={activeSection}
              workspace={workspace}
              devices={devicesWithStatus}
            />
          ) : (
            <>
              <section className="metrics-grid" aria-label="Network summary">
                <MetricCard
                  label="Registered systems"
                  value={formatCount(devices.length)}
                  detail="In this workspace"
                  icon={<Radio size={18} />}
                  tone="red"
                />
                <MetricCard
                  label="Systems online"
                  value={formatCount(onlineCount)}
                  detail={`${offlineCount} offline · ${syncingCount} syncing`}
                  icon={<Wifi size={18} />}
                  tone="green"
                />
                <MetricCard
                  label="Alerts this month"
                  value={formatCount(monthlyAlertCount)}
                  detail="Recorded this calendar month"
                  icon={<Activity size={18} />}
                  tone="blue"
                  onClick={() => setActiveSection("Alerts & audits")}
                />
                <MetricCard
                  label="Pending sync"
                  value={formatCount(pendingSyncCount)}
                  detail="Reported by connected kiosks"
                  icon={<Clock3 size={18} />}
                  tone="amber"
                  onClick={() => setActiveSection("TAGAP systems")}
                />
              </section>

              <section className="content-grid">
                <div className="panel systems-panel">
                  <div className="panel-heading">
                    <div>
                      <div className="panel-title-row">
                        <h2>TAGAP systems</h2>
                        <span className="count-badge">{formatCount(devices.length)}</span>
                      </div>
                      <p>Latest device heartbeat and hardware status</p>
                    </div>
                    <button className="text-button" onClick={() => setActiveSection("TAGAP systems")}>
                      View all <ArrowUpRight size={15} />
                    </button>
                  </div>

                  <div className="device-toolbar">
                    <label className="search-field">
                      <Search size={16} />
                      <input
                        value={search}
                        onChange={(event) => setSearch(event.target.value)}
                        placeholder="Search systems..."
                      />
                    </label>
                    <select
                      aria-label="Filter systems by status"
                      value={filter}
                      onChange={(event) => setFilter(event.target.value as DeviceState | "All")}
                    >
                      <option value="All">All systems</option>
                      <option value="Online">Online</option>
                      <option value="Offline">Offline</option>
                      <option value="Syncing">Syncing</option>
                    </select>
                  </div>

                  <div className="device-list" aria-live="polite">
                    {dataLoading && devices.length === 0 ? (
                      <div className="empty-search">Loading registered systems…</div>
                    ) : filteredDevices.length > 0 ? (
                      filteredDevices.map((device) => <DeviceRow key={device.id} device={device} />)
                    ) : devices.length === 0 ? (
                      <div className="empty-search">
                        No TAGAP systems have synced to this workspace yet. No sample systems are shown.
                      </div>
                    ) : (
                      <div className="empty-search">No live systems match this search or status filter.</div>
                    )}
                  </div>
                  <div className="panel-footnote">
                    <span className="live-dot" />
                    {realtimeState === "connected" ? "Live Supabase updates enabled" : "Showing latest successfully loaded database records"}
                  </div>
                </div>

                <div className="right-column">
                  <div className="panel health-panel">
                    <div className="panel-heading compact-heading">
                      <div>
                        <h2>Network health</h2>
                        <p>Based on latest kiosk heartbeat</p>
                      </div>
                      <button className="icon-button subtle-icon" aria-label="Refresh network status" onClick={() => void loadDashboard()}>
                        <MoreHorizontal size={18} />
                      </button>
                    </div>
                    <div className="health-score">
                      <div className="health-ring" style={{ background: `conic-gradient(#4a9278 0 ${healthPercentage}%, #f0eceb ${healthPercentage}% 100%)` }}>
                        <span>{healthPercentage}<small>%</small></span>
                      </div>
                      <div className="health-copy">
                        <strong>{devices.length === 0 ? "Awaiting kiosk data" : offlineCount === 0 ? "Systems reporting" : "Needs attention"}</strong>
                        <span>
                          {devices.length === 0
                            ? "No device heartbeat has been received."
                            : `${onlineCount} online, ${offlineCount} offline, ${syncingCount} syncing.`}
                        </span>
                      </div>
                    </div>
                    <div className="health-progress"><span style={{ width: `${healthPercentage}%` }} /></div>
                    <div className="health-legend">
                      <span><i className="legend-online" /> Online <b>{onlineCount}</b></span>
                      <span><i className="legend-offline" /> Offline <b>{offlineCount}</b></span>
                    </div>
                    <div className="health-note">
                      <ShieldCheck size={16} />
                      The kiosk application runs independently and keeps operating locally while offline.
                    </div>
                  </div>

                  <div className="panel quick-actions-panel">
                    <div className="panel-heading compact-heading">
                      <div>
                        <h2>Management tools</h2>
                        <p>Open a live-data module</p>
                      </div>
                    </div>
                    <QuickAction
                      icon={<FileClock size={17} />}
                      title="Review audit history"
                      detail="Browse recorded device events"
                      onClick={() => setActiveSection("Alerts & audits")}
                    />
                    <QuickAction
                      icon={<CreditCard size={17} />}
                      title="Manage RFID cards"
                      detail="View workspace card inventory"
                      onClick={() => setActiveSection("RFID cards")}
                    />
                    <QuickAction
                      icon={<Download size={17} />}
                      title="Reports & exports"
                      detail="Build reports from synced records"
                      onClick={() => setActiveSection("Reports & exports")}
                    />
                  </div>
                </div>
              </section>

              <section className="panel activity-panel">
                <div className="panel-heading">
                  <div>
                    <div className="panel-title-row">
                      <h2>Recent activity</h2>
                      <span className={`live-tag ${realtimeState === "connected" ? "live-tag-active" : ""}`}>
                        <span /> {realtimeState === "connected" ? "LIVE" : "DATABASE"}
                      </span>
                    </div>
                    <p>Most recent audit events recorded by TAGAP systems</p>
                  </div>
                  <button className="text-button" onClick={() => setActiveSection("Alerts & audits")}>
                    View audit log <ArrowUpRight size={15} />
                  </button>
                </div>
                <div className="activity-table-wrap">
                  <table className="activity-table">
                    <thead>
                      <tr><th>EVENT</th><th>SYSTEM</th><th>DETAILS</th><th>TIME</th><th>STATUS</th></tr>
                    </thead>
                    <tbody>
                      {events.map((event) => (
                        <ActivityRow
                          key={event.id}
                          icon={<Check size={14} />}
                          tone={auditEventLabel(event).toLowerCase().includes("fail") ? "amber" : "blue"}
                          event={formatEventType(auditEventLabel(event))}
                          system={eventDeviceNames.get(event.device_id) ?? event.device_id}
                          details={formatAuditPayloadDetails(event.payload)}
                          time={formatDateTime(event.occurred_at)}
                          status="Recorded"
                        />
                      ))}
                      {events.length === 0 && (
                        <tr>
                          <td colSpan={5} className="activity-empty">
                            {dataLoading ? "Loading recent events…" : "No audit events have synced to this workspace yet."}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          )}

          <footer className="page-footer">
            <span>
              T.A.G.A.P. Management <span className="footer-dot">·</span> v0.1.0
              <DeveloperCredit className="footer-credit" />
            </span>
            <span><span className="footer-status-dot" /> {dataError ? "Database unavailable" : "Authenticated Supabase data"}</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

function ManagementUpdateControl() {
  const [status, setStatus] = useState<ManagementUpdateStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [message, setMessage] = useState("Checking local Git updates…");

  const checkForUpdates = useCallback(async () => {
    setChecking(true);
    try {
      const response = await fetch("/__tagap/update-status", { cache: "no-store" });
      const result = await readManagementUpdateResponse(response);
      if (!response.ok) throw new Error(result.error || "Update check failed.");
      setStatus(result);
      setMessage(
        result.updateAvailable
          ? result.canUpdate
            ? `${result.behind} update${result.behind === 1 ? "" : "s"} available`
            : "Update available; local changes prevent a safe pull"
          : `Up to date${result.branch ? ` · ${result.branch}` : ""}`,
      );
    } catch (caught: unknown) {
      setStatus(null);
      setMessage(caught instanceof Error ? caught.message : "Local updater is unavailable.");
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void checkForUpdates();
  }, [checkForUpdates]);

  async function updateNow() {
    if (!status?.canUpdate || updating) return;
    if (!window.confirm("Pull the latest Git changes now? Local edits will never be overwritten.")) return;
    setUpdating(true);
    try {
      const response = await fetch("/__tagap/update", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
      });
      const result = await readManagementUpdateResponse(response);
      if (!response.ok) throw new Error(result.error || "Git update failed.");
      setStatus(result);
      setMessage("Update applied. Restart run_management.bat to load all changes.");
    } catch (caught: unknown) {
      setMessage(caught instanceof Error ? caught.message : "Git update failed.");
      void checkForUpdates();
    } finally {
      setUpdating(false);
    }
  }

  return (
    <div className="management-updater">
      <span className="management-update-message" role="status" aria-live="polite">{message}</span>
      <button
        className="button button-secondary"
        onClick={() => void checkForUpdates()}
        disabled={checking || updating}
        title="Check for source updates without installing them"
      >
        <RefreshCw size={14} className={checking ? "spin" : ""} />
        Check updates
      </button>
      {status?.updateAvailable && (
        <button
          className="button button-primary"
          onClick={() => void updateNow()}
          disabled={!status.canUpdate || updating}
          title={status.canUpdate ? "Pull updates using git pull --ff-only" : "Commit or save local changes before updating"}
        >
          <Download size={14} />
          {updating ? "Updating…" : "Update now"}
        </button>
      )}
    </div>
  );
}

async function readManagementUpdateResponse(response: Response): Promise<ManagementUpdateStatus> {
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("The local Git updater is unavailable. Start management with run_management.bat.");
  }
  return await response.json() as ManagementUpdateStatus;
}

function SignInScreen({ initialError }: { initialError: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(initialError);
  const [submitting, setSubmitting] = useState(false);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!supabase) return;
    setSubmitting(true);
    setError("");

    const { error: signInError } = await supabase.auth.signInWithPassword({
      email: email.trim(),
      password,
    });

    if (signInError) setError(signInError.message);
    setSubmitting(false);
  }

  return (
    <main className="auth-page">
      <form className="auth-card" onSubmit={(event) => void signIn(event)}>
        <div className="brand-mark auth-brand-mark">T</div>
        <p className="eyebrow auth-eyebrow">T.A.G.A.P. MANAGEMENT</p>
        <h1>Sign in</h1>
        <p className="auth-description">Use your authorized management account to view live workspace data.</p>
        {error && <div className="form-error" role="alert">{error}</div>}
        <label className="auth-field">
          <span>Email address</span>
          <input type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} />
        </label>
        <label className="auth-field">
          <span>Password</span>
          <input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
        </label>
        <button className="button button-primary auth-submit" type="submit" disabled={submitting}>
          {submitting ? "Signing in…" : "Sign in securely"}
        </button>
        <p className="auth-footnote">Management and kiosk applications run independently.</p>
        <DeveloperCredit className="auth-attribution" />
      </form>
    </main>
  );
}

function SetupScreen() {
  return (
    <StatusScreen
      message="Supabase is not configured. Add VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY to management/.env.local, then restart the website."
    />
  );
}

function StatusScreen({ message }: { message: string }) {
  return (
    <main className="auth-page">
      <section className="auth-card status-card">
        <div className="brand-mark auth-brand-mark">T</div>
        <h1>TAGAP Management</h1>
        <p className="auth-description">{message}</p>
        <DeveloperCredit className="auth-attribution" />
      </section>
    </main>
  );
}

function AccessErrorScreen({ message, onSignOut }: { message: string; onSignOut: () => void }) {
  return (
    <main className="auth-page">
      <section className="auth-card status-card">
        <div className="brand-mark auth-brand-mark">T</div>
        <h1>Workspace unavailable</h1>
        <p className="auth-description">{message}</p>
        <button className="button button-secondary auth-submit" onClick={onSignOut}>Sign out</button>
        <DeveloperCredit className="auth-attribution" />
      </section>
    </main>
  );
}

function DeveloperCredit({ className }: { className: string }) {
  return <span className={`developer-credit ${className}`}>Developed by Miguel Mamerto O. Dinglasa</span>;
}

function DeviceControlCenter({
  workspace,
  devices,
  loading,
  actorId,
}: {
  workspace: Workspace | undefined;
  devices: Array<DeviceRow & { status: DeviceState }>;
  loading: boolean;
  actorId: string;
}) {
  const [selectedDeviceId, setSelectedDeviceId] = useState<string | null>(null);
  const [commands, setCommands] = useState<DeviceCommandRow[]>([]);
  const [messageTitle, setMessageTitle] = useState("Message from management");
  const [message, setMessage] = useState("");
  const [messageDuration, setMessageDuration] = useState(30);
  const [messageUrgency, setMessageUrgency] = useState<MessageUrgency>("information");
  const [busyCommand, setBusyCommand] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [commandsLoading, setCommandsLoading] = useState(false);
  const canControl = workspace?.role === "owner" || workspace?.role === "admin";
  const selectedDevice = devices.find((device) => device.id === selectedDeviceId);
  const canReachDevice = Boolean(selectedDevice && selectedDevice.status !== "Offline");
  const selectedCommands = commands.filter((command) => command.device_id === selectedDeviceId);
  const activeDeviceId = selectedDevice?.id;
  const activeWorkspaceId = workspace?.id;

  useEffect(() => {
    if (devices.length === 0) {
      setSelectedDeviceId(null);
      return;
    }
    if (!selectedDeviceId || !devices.some((device) => device.id === selectedDeviceId)) {
      setSelectedDeviceId(devices[0].id);
    }
  }, [devices, selectedDeviceId]);

  const loadCommands = useCallback(async () => {
    if (!supabase || !workspace) return;
    setCommandsLoading(true);
    const { data, error: loadError } = await supabase
      .from("device_commands")
      .select("id, device_id, command_type, status, result_summary, created_at, expires_at")
      .eq("workspace_id", workspace.id)
      .order("created_at", { ascending: false })
      .limit(40)
      .returns<DeviceCommandRow[]>();
    if (loadError) {
      setError(loadError.message);
    } else {
      setCommands(data ?? []);
    }
    setCommandsLoading(false);
  }, [workspace]);

  useEffect(() => {
    void loadCommands();
    const client = supabase;
    if (!client || !workspace) return;
    const channel = client
      .channel(`device-commands-${workspace.id}`)
      .on(
        "postgres_changes",
        {
          event: "*",
          schema: "public",
          table: "device_commands",
          filter: `workspace_id=eq.${workspace.id}`,
        },
        () => void loadCommands(),
      )
      .subscribe();
    return () => {
      void client.removeChannel(channel);
    };
  }, [workspace, loadCommands]);

  useEffect(() => {
    const client = supabase;
    if (!client || !activeWorkspaceId || !activeDeviceId) return;

    const sessionId = crypto.randomUUID();
    let active = true;
    const updateViewerPresence = async () => {
      if (document.visibilityState !== "visible") return;
      const { error: presenceError } = await client.rpc("heartbeat_tagap_device_view", {
        target_device_id: activeDeviceId,
        target_session_id: sessionId,
      });
      if (presenceError && active) {
        setError(`Management viewing status could not be updated: ${presenceError.message}`);
      }
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") void updateViewerPresence();
    };

    void updateViewerPresence();
    const intervalId = window.setInterval(() => void updateViewerPresence(), 15_000);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      active = false;
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      void client.rpc("end_tagap_device_view", {
        target_device_id: activeDeviceId,
        target_session_id: sessionId,
      }).then(({ error: presenceError }) => {
        if (presenceError) {
          console.error("Management viewer session could not be cleared:", presenceError.message);
        }
      });
    };
  }, [activeDeviceId, activeWorkspaceId]);

  async function sendCommand(commandType: string, payload: Record<string, unknown> = {}): Promise<boolean> {
    if (!supabase || !workspace || !selectedDevice || !canControl || !canReachDevice) return false;
    setBusyCommand(commandType);
    setError("");
    setNotice("");
    try {
      const { error: insertError } = await supabase.from("device_commands").insert({
        workspace_id: workspace.id,
        device_id: selectedDevice.id,
        command_type: commandType,
        payload,
        status: "queued",
        created_by: actorId,
        expires_at: new Date(Date.now() + 10 * 60_000).toISOString(),
      });
      if (insertError) throw insertError;
      setNotice("Command queued. The kiosk will report its result after it checks in.");
      await loadCommands();
      return true;
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : "Unable to send the device command.");
      return false;
    } finally {
      setBusyCommand("");
    }
  }

  async function sendNotice() {
    const queued = await sendCommand("show_notice", {
      title: messageTitle.trim(),
      message: message.trim(),
      urgency: messageUrgency,
      duration_seconds: messageDuration,
    });
    if (queued) setMessage("");
  }

  return (
    <section className="device-control-center">
      <div className="panel control-devices-panel">
        <div className="panel-heading">
          <div>
            <h2>TAGAP device grid</h2>
            <p>Select a kiosk to inspect its latest state and available controls.</p>
          </div>
          <span className="count-badge">{formatCount(devices.length)}</span>
        </div>
        {loading && devices.length === 0 ? (
          <div className="empty-search">Loading registered devices…</div>
        ) : devices.length === 0 ? (
          <div className="empty-search">No connected TAGAP devices are registered in this workspace.</div>
        ) : (
          <div className="connected-device-grid">
            {devices.map((device) => (
              <button
                type="button"
                key={device.id}
                className={`connected-device-card ${selectedDeviceId === device.id ? "connected-device-selected" : ""}`}
                onClick={() => setSelectedDeviceId(device.id)}
                aria-pressed={selectedDeviceId === device.id}
              >
                <span className={`device-avatar device-avatar-${device.status.toLowerCase()}`}><Radio size={18} /></span>
                <span className="connected-device-main">
                  <strong>{device.display_name}</strong>
                  <small>{device.room_name || "Room not set"} · {device.device_uid}</small>
                  <span className={`status-pill status-${device.status.toLowerCase()}`}><i />{device.status}</span>
                </span>
                <span className="connected-device-sync">
                  <span>{formatOperatingMode(device.operating_mode)}</span>
                  <small>{device.pending_sync_count} pending · {formatRelativeTime(device.last_seen_at)}</small>
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {selectedDevice && (
        <div className="device-console-grid">
          <section className="panel kiosk-preview-panel">
            <div className="panel-heading">
              <div>
                <h2>{selectedDevice.display_name}</h2>
                <p>{selectedDevice.device_uid} · Reported {formatRelativeTime(selectedDevice.last_seen_at)}</p>
              </div>
              <span className={`status-pill status-${selectedDevice.status.toLowerCase()}`}>
                <i />{selectedDevice.status}
              </span>
            </div>

            <div className="kiosk-preview-wrap">
              <div className="preview-caption"><Monitor size={14} /> STATUS PREVIEW · NOT A LIVE SCREEN CAPTURE</div>
              <div className="kiosk-preview-screen">
                <div className="preview-brand">
                  <span className="preview-brand-mark">T</span>
                  <span><strong>T.A.G.A.P.</strong><small>St. Mary’s Academy of Palo, Leyte, Inc.</small></span>
                </div>
                <span className={`preview-mode preview-mode-${selectedDevice.operating_mode}`}>
                  {formatOperatingMode(selectedDevice.operating_mode)}
                </span>
                <div className="preview-scanner">RFID</div>
                <strong className="preview-ready">Ready to scan</strong>
                <span className="preview-screen-state">
                  Current kiosk screen: {formatEventType(selectedDevice.current_screen || "unknown")}
                </span>
              </div>
            </div>

            <div className="device-state-grid">
              <div className="device-state-card">
                <CreditCard size={16} />
                <span><strong>RFID</strong><small>{selectedDevice.mock_rfid_enabled ? "Simulation" : selectedDevice.rfid_connected ? "Connected" : "Disconnected"}</small></span>
                <i className={selectedDevice.rfid_connected || selectedDevice.mock_rfid_enabled ? "state-ok" : "state-down"} />
              </div>
              <div className="device-state-card">
                <Smartphone size={16} />
                <span><strong>GSM</strong><small>{selectedDevice.mock_gsm_enabled ? "Simulation" : selectedDevice.gsm_connected ? "Connected" : "Disconnected"}</small></span>
                <i className={selectedDevice.gsm_connected || selectedDevice.mock_gsm_enabled ? "state-ok" : "state-down"} />
              </div>
              <div className="device-state-card">
                <Database size={16} />
                <span><strong>Local database</strong><small>{selectedDevice.local_database_connected ? "Connected" : "Unavailable"}</small></span>
                <i className={selectedDevice.local_database_connected ? "state-ok" : "state-down"} />
              </div>
              <div className="device-state-card">
                <RefreshCw size={16} />
                <span><strong>Data sync</strong><small>{selectedDevice.pending_sync_count > 0 ? `${selectedDevice.pending_sync_count} records pending` : "Queue clear"}</small></span>
                <i className={selectedDevice.pending_sync_count > 0 ? "state-warn" : "state-ok"} />
              </div>
              <div className="device-state-card">
                <Command size={16} />
                <span><strong>Mock controls</strong><small>{selectedDevice.developer_controls_enabled ? "Enabled" : "Disabled"}</small></span>
                <i className={selectedDevice.developer_controls_enabled ? "state-warn" : "state-ok"} />
              </div>
            </div>
            <div className="device-sync-summary">
              <span>Last contact <strong>{formatRelativeTime(selectedDevice.last_seen_at)}</strong></span>
              <span>App version <strong>{selectedDevice.app_version || "Unknown"}</strong></span>
              <span>Reported screen <strong>{selectedDevice.current_screen || "Unknown"}</strong></span>
            </div>
          </section>

          <section className="panel remote-controls-panel">
            <div className="panel-heading">
              <div>
                <h2>Remote controls</h2>
                <p>{canControl ? "Commands require an online device and expire after 10 minutes." : "Owner/admin access is required to send commands."}</p>
              </div>
            </div>
            {error && <div className="form-error remote-control-error" role="alert">{error}</div>}
            {notice && <div className="remote-control-notice" role="status">{notice}</div>}
            {!canReachDevice && (
              <div className="control-offline-note">This kiosk is offline. Controls are disabled until it checks in.</div>
            )}
            <div className="remote-control-actions">
              <button
                className="button button-primary"
                disabled={!canControl || !canReachDevice || busyCommand !== ""}
                onClick={() => void sendCommand("sync_now")}
              >
                <RefreshCw size={15} /> {busyCommand === "sync_now" ? "Queuing…" : "Sync data now"}
              </button>
              <button
                className="button button-secondary"
                disabled={!canControl || !canReachDevice || busyCommand !== ""}
                onClick={() => void sendCommand("set_mock_controls", {
                  enabled: !selectedDevice.developer_controls_enabled,
                })}
              >
                <Command size={15} />
                {selectedDevice.developer_controls_enabled ? "Disable mock controls" : "Enable mock controls"}
              </button>
            </div>

            <div className="remote-control-block">
              <strong>Operating mode</strong>
              <span className="control-help">Switch between simulated devices and real hardware.</span>
              <div className="remote-control-actions">
                <button
                  className="button button-secondary"
                  disabled={!canControl || !canReachDevice || busyCommand !== ""}
                  onClick={() => void sendCommand("set_mode", { mode: "simulation" })}
                >
                  Simulation
                </button>
                <button
                  className="button button-secondary"
                  disabled={!canControl || !canReachDevice || busyCommand !== ""}
                  onClick={() => {
                    if (window.confirm("Switch this kiosk to real RFID and GSM hardware?")) {
                      void sendCommand("set_mode", { mode: "hardware" });
                    }
                  }}
                >
                  Real hardware
                </button>
              </div>
            </div>

            <div className="remote-control-block notice-composer">
              <div className="notice-composer-heading">
                <strong>Popup message</strong>
                <span>Customize the centered kiosk alert and preview it before sending.</span>
              </div>
              <label htmlFor="device-notice-title"><strong>Title</strong></label>
              <input
                id="device-notice-title"
                maxLength={80}
                value={messageTitle}
                onChange={(event) => setMessageTitle(event.target.value)}
                placeholder="Message from management"
              />
              <label htmlFor="device-notice"><strong>Message</strong></label>
              <textarea
                id="device-notice"
                maxLength={500}
                rows={3}
                value={message}
                onChange={(event) => setMessage(event.target.value)}
                placeholder="Write the message to display on the kiosk"
              />
              <div className="notice-form-row">
                <label>
                  <strong>Urgency</strong>
                  <select
                    aria-label="Message urgency"
                    value={messageUrgency}
                    onChange={(event) => {
                      const urgency = event.target.value;
                      if (
                        urgency === "information"
                        || urgency === "important"
                        || urgency === "urgent"
                      ) {
                        setMessageUrgency(urgency);
                      }
                    }}
                  >
                    <option value="information">Information</option>
                    <option value="important">Important</option>
                    <option value="urgent">Urgent · acknowledgement required</option>
                  </select>
                </label>
                {messageUrgency === "urgent" ? (
                  <span className="notice-ack-help">Stays on screen until acknowledged.</span>
                ) : (
                  <label>
                    <strong>Auto-dismiss after</strong>
                    <span className="notice-duration-input">
                      <input
                        aria-label="Popup duration in seconds"
                        type="number"
                        min={5}
                        max={300}
                        step={1}
                        value={messageDuration}
                        onChange={(event) => {
                          const duration = Number(event.target.value);
                          if (Number.isFinite(duration)) {
                            setMessageDuration(Math.min(300, Math.max(5, Math.round(duration))));
                          }
                        }}
                      />
                      <span>seconds</span>
                    </span>
                  </label>
                )}
              </div>
              <div className="notice-preview-section">
                <span className="notice-preview-label">TAGAP SCREEN PREVIEW</span>
                <div className={`notice-preview-screen notice-preview-${messageUrgency}`}>
                  <div className="notice-preview-card">
                    <span className="notice-preview-urgency">{messageUrgency}</span>
                    <strong>{messageTitle.trim() || "Message title"}</strong>
                    <p>{message.trim() || "Your message will appear here."}</p>
                    <small>
                      {messageUrgency === "urgent"
                        ? "Acknowledge to continue"
                        : `Dismisses after ${messageDuration} seconds`}
                    </small>
                  </div>
                </div>
              </div>
              <button
                className="button button-secondary notice-send-button"
                disabled={
                  !canControl
                  || !canReachDevice
                  || !messageTitle.trim()
                  || !message.trim()
                  || busyCommand !== ""
                }
                onClick={() => void sendNotice()}
              >
                <MessageSquareText size={15} />
                {busyCommand === "show_notice" ? "Sending…" : "Send message"}
              </button>
            </div>

            <div className="remote-control-block restart-control">
              <div><strong>Restart kiosk</strong><span className="control-help">The app restarts after the command is acknowledged.</span></div>
              <button
                className="button button-danger"
                disabled={!canControl || !canReachDevice || busyCommand !== ""}
                onClick={() => {
                  if (window.confirm(`Restart ${selectedDevice.display_name} now?`)) {
                    void sendCommand("restart_app");
                  }
                }}
              >
                <Power size={15} /> Restart
              </button>
            </div>

            <div className="command-history">
              <div className="command-history-heading">
                <strong>Recent commands</strong>
                <button className="text-button" onClick={() => void loadCommands()} disabled={commandsLoading}>
                  {commandsLoading ? "Refreshing…" : "Refresh"}
                </button>
              </div>
              {selectedCommands.length === 0 ? (
                <p>No remote commands have been sent to this device.</p>
              ) : (
                selectedCommands.slice(0, 5).map((command) => (
                  <div className="command-history-row" key={command.id}>
                    <span><strong>{formatEventType(command.command_type)}</strong><small>{formatRelativeTime(command.created_at)}</small></span>
                    <span className={`command-status command-status-${command.status}`}>{formatEventType(command.status)}</span>
                    {command.result_summary && <small className="command-result">{command.result_summary}</small>}
                  </div>
                ))
              )}
            </div>
          </section>
        </div>
      )}
    </section>
  );
}

function DeviceEnrollmentPanel({ workspace }: { workspace: Workspace | undefined }) {
  const [enrollments, setEnrollments] = useState<EnrollmentRequestRow[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [approvingUid, setApprovingUid] = useState<string | null>(null);
  const [realtimeState, setRealtimeState] = useState<RealtimeState>("connecting");
  const canApprove = workspace?.role === "owner" || workspace?.role === "admin";

  const loadEnrollments = useCallback(async () => {
    if (!supabase || !workspace || !canApprove) {
      setLoading(false);
      return;
    }

    setLoading(true);
    setError("");
    try {
      const { data, error: loadError } = await supabase
        .from("device_enrollment_requests")
        .select("workspace_id, device_uid, display_name, room_name, app_version, status, requested_at, updated_at")
        .eq("workspace_id", workspace.id)
        .eq("status", "pending")
        .order("requested_at", { ascending: true })
        .returns<EnrollmentRequestRow[]>();
      if (loadError) throw loadError;
      setEnrollments(data ?? []);
    } catch (caught: unknown) {
      setEnrollments([]);
      setError(caught instanceof Error ? caught.message : "Unable to load pending device enrollments.");
    } finally {
      setLoading(false);
    }
  }, [workspace, canApprove]);

  useEffect(() => {
    void loadEnrollments();
    const client = supabase;
    if (!client || !workspace || !canApprove) return;

    setRealtimeState("connecting");
    const channel = client
      .channel(`device-enrollments-${workspace.id}`)
      .on(
        "postgres_changes",
        {
          event: "*",
          schema: "public",
          table: "device_enrollment_requests",
          filter: `workspace_id=eq.${workspace.id}`,
        },
        () => void loadEnrollments(),
      )
      .subscribe((status) => {
        if (status === "SUBSCRIBED") setRealtimeState("connected");
        else if (status === "CHANNEL_ERROR" || status === "TIMED_OUT") setRealtimeState("error");
        else setRealtimeState("connecting");
      });

    return () => {
      void client.removeChannel(channel);
    };
  }, [workspace, canApprove, loadEnrollments]);

  async function approve(enrollment: EnrollmentRequestRow) {
    if (!supabase || !workspace) return;
    setApprovingUid(enrollment.device_uid);
    setError("");
    try {
      const { error: approveError } = await supabase.rpc("approve_tagap_device_enrollment", {
        target_workspace_id: workspace.id,
        target_device_uid: enrollment.device_uid,
      });
      if (approveError) throw approveError;
      await loadEnrollments();
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : "Unable to approve this device.");
    } finally {
      setApprovingUid(null);
    }
  }

  return (
    <section className="panel enrollment-panel">
      <div className="panel-heading">
        <div>
          <h2>Device enrollment</h2>
          <p>New kiosks appear here automatically. Approval enables their cloud sync.</p>
        </div>
        <span className={`realtime-badge ${realtimeState === "connected" ? "live-tag-active" : ""}`}>
          <span /> {realtimeState === "connected" ? "LIVE" : realtimeState === "error" ? "RETRYING" : "CONNECTING"}
        </span>
      </div>

      {!canApprove ? (
        <div className="enrollment-message">Only workspace owners and administrators can approve new kiosks.</div>
      ) : (
        <>
          <div className="enrollment-content">
            {error && <div className="form-error" role="alert">{error}</div>}
            {loading ? (
              <div className="enrollment-message">Checking for new kiosks…</div>
            ) : enrollments.length === 0 ? (
              <div className="enrollment-message">
                No kiosks are waiting for approval. A first-time device will appear here when it can reach
                Supabase; it continues working locally while offline or pending.
              </div>
            ) : (
              <div className="enrollment-list">
                {enrollments.map((enrollment) => (
                  <article className="enrollment-row" key={enrollment.device_uid}>
                    <div className="enrollment-details">
                      <strong>{enrollment.display_name}</strong>
                      <code>{enrollment.device_uid}</code>
                      <span>
                        {[enrollment.room_name, enrollment.app_version && `TAGAP ${enrollment.app_version}`]
                          .filter(Boolean)
                          .join(" · ") || "Room and version not reported"}
                      </span>
                      <small>First seen {formatRelativeTime(enrollment.requested_at)}</small>
                    </div>
                    <button
                      className="button button-primary"
                      disabled={approvingUid !== null}
                      onClick={() => void approve(enrollment)}
                    >
                      <Check size={15} />
                      {approvingUid === enrollment.device_uid ? "Approving…" : "Approve device"}
                    </button>
                  </article>
                ))}
              </div>
            )}
            <button className="button button-secondary enrollment-refresh" onClick={() => void loadEnrollments()} disabled={loading}>
              <RefreshCw size={15} className={loading ? "spin" : ""} />
              Refresh requests
            </button>
          </div>
        </>
      )}
    </section>
  );
}

function WorkspaceRecordsSection({
  section,
  workspace,
  devices,
}: {
  section: "Alerts & audits" | "RFID cards" | "Reports & exports";
  workspace: Workspace | undefined;
  devices: Array<DeviceRow & { status: DeviceState }>;
}) {
  const [records, setRecords] = useState<SyncedRecordRow[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const canReadSensitive = workspace?.role === "owner" || workspace?.role === "admin";
  const workspaceId = workspace?.id;

  const loadRecords = useCallback(async () => {
    if (!supabase || !workspaceId) {
      setRecords([]);
      setLoading(false);
      setError("Choose a workspace to load its records.");
      return;
    }

    if (section !== "Alerts & audits" && !canReadSensitive) {
      setRecords([]);
      setLoading(false);
      setError("");
      return;
    }

    setLoading(true);
    setError("");
    try {
      const entityTypes =
        section === "Alerts & audits"
          ? ["alerts", "audit_logs"]
          : section === "RFID cards"
            ? ["cards"]
            : ["alerts", "audit_logs", "sms_queue", "analytics"];
      const { data, error: recordsError } = await supabase
        .from("device_sync_records")
        .select("id, device_id, entity_type, source_record_id, operation, payload, occurred_at, received_at")
        .eq("workspace_id", workspaceId)
        .in("entity_type", entityTypes)
        .order("occurred_at", { ascending: false })
        .limit(1000)
        .returns<SyncedRecordRow[]>();

      if (recordsError) throw recordsError;
      const nextRecords = data ?? [];

      if (section === "Alerts & audits") {
        const { data: provisionAudits, error: auditError } = await supabase
          .from("audit_events")
          .select("id, device_id, event_type, payload, occurred_at")
          .eq("workspace_id", workspaceId)
          .order("occurred_at", { ascending: false })
          .limit(500)
          .returns<ProvisionAuditRow[]>();
        if (auditError) throw auditError;
        nextRecords.push(
          ...(provisionAudits ?? []).map((event) => ({
            id: event.id,
            device_id: event.device_id,
            entity_type: "audit_events",
            source_record_id: event.id,
            operation: "upsert" as const,
            payload: { ...event.payload, event_type: event.event_type },
            occurred_at: event.occurred_at,
            received_at: event.occurred_at,
          })),
        );
        nextRecords.sort(
          (left, right) =>
            new Date(right.occurred_at).getTime() - new Date(left.occurred_at).getTime(),
        );
      }

      setRecords(nextRecords);
    } catch (caught: unknown) {
      setRecords([]);
      setError(caught instanceof Error ? caught.message : "Unable to load workspace records.");
    } finally {
      setLoading(false);
    }
  }, [canReadSensitive, section, workspaceId]);

  useEffect(() => {
    void loadRecords();
  }, [loadRecords]);

  useEffect(() => {
    const client = supabase;
    if (!client || !workspaceId) return;
    const filter = `workspace_id=eq.${workspaceId}`;
    const channel = client
      .channel(`records-${section}-${workspaceId}`)
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "device_sync_records", filter },
        () => void loadRecords(),
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "audit_events", filter },
        () => void loadRecords(),
      )
      .subscribe();
    return () => {
      void client.removeChannel(channel);
    };
  }, [loadRecords, section, workspaceId]);

  const filteredRecords = useMemo(() => {
    const searchTerm = search.trim().toLowerCase();
    if (!searchTerm) return records;
    return records.filter((record) =>
      `${record.entity_type} ${record.source_record_id} ${record.device_id} ${JSON.stringify(record.payload)}`
        .toLowerCase()
        .includes(searchTerm),
    );
  }, [records, search]);

  const deviceNames = useMemo(
    () => new Map(devices.map((device) => [device.id, device.device_uid])),
    [devices],
  );
  const recordCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const record of records) {
      counts.set(record.entity_type, (counts.get(record.entity_type) ?? 0) + 1);
    }
    return [...counts.entries()].sort(([left], [right]) => left.localeCompare(right));
  }, [records]);

  function exportRecords(exportRows: SyncedRecordRow[], filename: string) {
    const csvRows = [
      ["occurred_at", "device", "entity_type", "operation", "source_record_id", "payload"],
      ...exportRows.map((record) => [
        record.occurred_at,
        deviceNames.get(record.device_id) ?? record.device_id,
        record.entity_type,
        record.operation,
        record.source_record_id,
        JSON.stringify(record.payload),
      ]),
    ];
    const csv = csvRows
      .map((row) => row.map(formatCsvCell).join(","))
      .join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }

  const heading =
    section === "Alerts & audits"
      ? "Alerts & audit history"
      : section === "RFID cards"
        ? "RFID card inventory"
        : "Reports & exports";
  const canView = section === "Alerts & audits" || canReadSensitive;

  return (
    <section className="panel records-panel">
      <div className="panel-heading">
        <div>
          <div className="panel-title-row">
            <h2>{heading}</h2>
            <span className="count-badge">{formatCount(records.length)}</span>
          </div>
          <p>
            {section === "Alerts & audits"
              ? "Device alerts and append-only audit events from this workspace."
              : section === "RFID cards"
                ? "Latest RFID card records synchronized from TAGAP kiosks."
                : "Workspace records available for review and CSV export."}
          </p>
        </div>
        {canView && (
          <div className="records-actions">
            <button
              className="button button-secondary"
              onClick={() => void loadRecords()}
              disabled={loading}
            >
              <RefreshCw size={14} className={loading ? "spin" : ""} />
              Refresh
            </button>
            <button
              className="button button-primary"
              onClick={() => exportRecords(filteredRecords, `tagap-${section.toLowerCase().replaceAll(/[^a-z0-9]+/g, "-")}.csv`)}
              disabled={loading || filteredRecords.length === 0}
            >
              <Download size={14} />
              Export CSV
            </button>
          </div>
        )}
      </div>

      {!canView ? (
        <div className="records-message">
          This section contains restricted workspace records. Ask an owner or administrator for access.
        </div>
      ) : error ? (
        <div className="records-message records-error" role="alert">
          <AlertTriangle size={16} />
          <span>{error}</span>
          <button className="text-button" onClick={() => void loadRecords()}>Retry</button>
        </div>
      ) : (
        <>
          {section === "Reports & exports" && (
            <div className="report-summary">
              {recordCounts.map(([entityType, count]) => (
                <div className="report-count-card" key={entityType}>
                  <span>{formatEventType(entityType)}</span>
                  <strong>{formatCount(count)}</strong>
                </div>
              ))}
              {recordCounts.length === 0 && !loading && (
                <div className="records-message">No reportable records have synced to this workspace yet.</div>
              )}
            </div>
          )}

          <div className="records-toolbar">
            <label className="search-field">
              <Search size={15} />
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder={`Search ${section.toLowerCase()}...`}
              />
            </label>
            <span>{loading ? "Loading records…" : `Showing ${filteredRecords.length} of ${records.length}`}</span>
          </div>

          <div className="records-table-wrap">
            {section === "RFID cards" ? (
              <table className="records-table">
                <thead>
                  <tr><th>CARD UID</th><th>CATEGORY</th><th>ROOM</th><th>STATUS</th><th>DEVICE</th><th>LAST UPDATED</th></tr>
                </thead>
                <tbody>
                  {filteredRecords.map((record) => (
                    <tr key={record.id}>
                      <td><code>{payloadString(record.payload.uid) || record.source_record_id}</code></td>
                      <td>{payloadString(record.payload.type) || payloadString(record.payload.card_type) || "Uncategorized"}</td>
                      <td>{payloadString(record.payload.room_id) || "—"}</td>
                      <td>{record.operation === "delete" ? "Deleted" : record.payload.active === false ? "Inactive" : "Active"}</td>
                      <td>{deviceNames.get(record.device_id) ?? record.device_id}</td>
                      <td>{formatDateTime(record.occurred_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : section === "Alerts & audits" ? (
              <table className="records-table">
                <thead>
                  <tr><th>TIME</th><th>DEVICE</th><th>TYPE</th><th>DETAILS</th><th>STATUS</th></tr>
                </thead>
                <tbody>
                  {filteredRecords.map((record) => (
                    <tr key={`${record.entity_type}-${record.id}`}>
                      <td>{formatDateTime(record.occurred_at)}</td>
                      <td>{deviceNames.get(record.device_id) ?? record.device_id}</td>
                      <td>{formatEventType(payloadString(record.payload.event_type) || record.entity_type)}</td>
                      <td className="record-details">{formatRecordDetails(record)}</td>
                      <td>{record.operation === "delete" ? "Deleted" : record.entity_type === "alerts" ? "Alert" : "Recorded"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <table className="records-table">
                <thead>
                  <tr><th>REPORT</th><th>RECORDS</th><th>LATEST RECORD</th><th>EXPORT</th></tr>
                </thead>
                <tbody>
                  {recordCounts.map(([entityType, count]) => {
                    const entityRecords = records.filter((record) => record.entity_type === entityType);
                    return (
                      <tr key={entityType}>
                        <td>{formatEventType(entityType)}</td>
                        <td>{formatCount(count)}</td>
                        <td>{formatDateTime(entityRecords[0]?.occurred_at ?? "")}</td>
                        <td>
                          <button
                            className="text-button"
                            onClick={() => exportRecords(entityRecords, `tagap-${entityType}.csv`)}
                          >
                            <Download size={13} /> Download CSV
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            {!loading && filteredRecords.length === 0 && (
              <div className="records-message">
                {records.length === 0
                  ? "No records have synced to this workspace yet."
                  : "No records match this search."}
              </div>
            )}
          </div>
          <div className="records-footnote">
            {records.length >= 1000
              ? "Showing the latest 1,000 records. Narrow the date range in Supabase for older records."
              : "Data is read from the kiosk sync history. Website edits do not change kiosk records."}
          </div>
        </>
      )}
    </section>
  );
}

function payloadString(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

function formatRecordDetails(record: SyncedRecordRow): string {
  const payload = record.payload;
  if (record.entity_type === "alerts") {
    return [
      payloadString(payload.card_type),
      payloadString(payload.card_uid),
      payloadString(payload.room_name),
      payloadString(payload.grade_section),
    ].filter(Boolean).join(" · ") || "Alert recorded";
  }

  return formatAuditPayloadDetails(payload);
}

function formatAuditPayloadDetails(payload: Record<string, unknown>): string {
  const nestedPayload = payload.payload_json;
  if (typeof nestedPayload === "string") {
    try {
      return JSON.stringify(JSON.parse(nestedPayload)) ?? "Audit details recorded";
    } catch {
      return "Audit details recorded";
    }
  }
  return Object.entries(payload)
    .filter(([key, value]) => key !== "event_type" && value !== null && typeof value !== "object")
    .slice(0, 4)
    .map(([key, value]) => `${formatEventType(key)}: ${String(value)}`)
    .join(" · ") || "Audit details recorded";
}

function formatCsvCell(value: unknown): string {
  const text = String(value);
  const spreadsheetSafe = /^[\t\r ]*[=+\-@]/.test(text) ? `'${text}` : text;
  return `"${spreadsheetSafe.replaceAll('"', '""')}"`;
}

function getDeviceStatus(device: DeviceRow): DeviceState {
  if (!device.last_seen_at) return "Offline";
  const lastSeenTime = new Date(device.last_seen_at).getTime();
  const isRecent = Number.isFinite(lastSeenTime) && Date.now() - lastSeenTime <= 5 * 60 * 1000;
  if (!isRecent) return "Offline";
  return device.pending_sync_count > 0 ? "Syncing" : "Online";
}

function formatCount(value: number) {
  return value.toLocaleString();
}

function formatRelativeTime(value: string | null) {
  if (!value) return "Never";
  const time = new Date(value).getTime();
  if (!Number.isFinite(time)) return "Unknown";
  const minutes = Math.max(0, Math.floor((Date.now() - time) / 60_000));
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function formatDateTime(value: string) {
  const time = new Date(value);
  return Number.isFinite(time.getTime()) ? time.toLocaleString() : "Unknown time";
}

function formatEventType(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function formatOperatingMode(value: string) {
  const labels: Record<string, string> = {
    unknown: "Mode unavailable",
    developer: "Developer mode",
    simulation: "Simulation mode",
    mixed: "Mixed mode",
    real_hardware: "Real hardware",
    degraded: "Degraded mode",
    reader_offline: "RFID offline",
  };
  return labels[value] ?? formatEventType(value || "unknown");
}

function auditEventLabel(event: AuditEventRow) {
  return typeof event.payload.event_type === "string" ? event.payload.event_type : "Audit event";
}

function MetricCard({
  label,
  value,
  detail,
  icon,
  tone,
  onClick,
}: {
  label: string;
  value: string;
  detail: string;
  icon: ReactNode;
  tone: string;
  onClick?: () => void;
}) {
  return (
    <button className="metric-card" onClick={onClick} disabled={!onClick}>
      <div className="metric-top">
        <span className={`metric-icon metric-icon-${tone}`}>{icon}</span>
      </div>
      <span className="metric-label">{label}</span>
      <div className="metric-value-row">
        <strong>{value}</strong>
        <span>{detail}</span>
      </div>
    </button>
  );
}

function DeviceRow({ device }: { device: DeviceRow & { status: DeviceState } }) {
  const statusClass = device.status.toLowerCase();
  return (
    <div className="device-row">
      <div className={`device-avatar device-avatar-${statusClass}`}><Radio size={18} /></div>
      <div className="device-main">
        <div className="device-id-row">
          <strong>{device.device_uid}</strong>
          <span className={`status-pill status-${statusClass}`}><i />{device.status}</span>
        </div>
        <span className="device-location">{device.display_name} <i>·</i> {device.room_name || "Room not set"}</span>
      </div>
      <div className="device-hardware">
        <span className={device.rfid_connected ? "hardware-ok" : "hardware-down"}><CreditCard size={14} /> RFID</span>
        <span className={device.gsm_connected ? "hardware-ok" : "hardware-down"}><Smartphone size={14} /> GSM</span>
      </div>
      <div className="device-last-seen">
        <span>{formatRelativeTime(device.last_seen_at)}</span>
        <small>{device.app_version ? `v${device.app_version}` : "Version unknown"}</small>
      </div>
      <span className="row-more" aria-label={`Pending sync records: ${device.pending_sync_count}`}>
        {device.pending_sync_count > 0 ? <WifiOff size={16} /> : null}
      </span>
    </div>
  );
}

function QuickAction({
  icon,
  title,
  detail,
  onClick,
}: {
  icon: ReactNode;
  title: string;
  detail: string;
  onClick: () => void;
}) {
  return (
    <button className="quick-action" onClick={onClick}>
      <span className="quick-action-icon">{icon}</span>
      <span className="quick-action-copy"><strong>{title}</strong><small>{detail}</small></span>
      <ArrowUpRight size={15} className="quick-arrow" />
    </button>
  );
}

function ActivityRow({
  icon,
  tone,
  event,
  system,
  details,
  time,
  status,
}: {
  icon: ReactNode;
  tone: string;
  event: string;
  system: string;
  details: string;
  time: string;
  status: string;
}) {
  return (
    <tr>
      <td><span className={`activity-event-icon activity-${tone}`}>{icon}</span><strong>{event}</strong></td>
      <td><span className="table-system-id">{system}</span></td>
      <td className="activity-details">{details}</td>
      <td className="activity-time">{time}</td>
      <td><span className={`audit-status audit-${tone}`}>{status}</span></td>
    </tr>
  );
}

export default App;
