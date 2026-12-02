const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-device-uid",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

const allowedEntityTypes = new Set([
  "schools",
  "rooms",
  "students",
  "parents",
  "student_parents",
  "cards",
  "card_categories",
  "alerts",
  "audit_logs",
  "sms_queue",
  "sms_templates",
  "police_stations",
  "app_settings",
  "analytics",
]);

const allowedOperatingModes = new Set([
  "unknown",
  "developer",
  "simulation",
  "mixed",
  "real_hardware",
  "degraded",
  "reader_offline",
]);
const allowedCommandResults = new Set(["applied", "failed", "rejected"]);

const jsonResponse = (status: number, body: Record<string, unknown>) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function summarizeDatabaseError(responseText: string): string {
  try {
    const body: unknown = JSON.parse(responseText);
    if (!isObject(body)) return "unstructured database response";
    const code = typeof body.code === "string" ? body.code : "";
    const message = typeof body.message === "string" ? body.message : "";
    const summary = [code, message].filter(Boolean).join(": ").replace(/\s+/g, " ").trim();
    return summary ? summary.slice(0, 240) : "database response did not include an error message";
  } catch {
    return "non-JSON database response";
  }
}

async function sha256(value: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

Deno.serve(async (request: Request) => {
  if (request.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }
  if (request.method !== "POST") {
    return jsonResponse(405, { error: "Method not allowed." });
  }
  if (!request.headers.get("content-type")?.toLowerCase().startsWith("application/json")) {
    return jsonResponse(415, { error: "Content-Type must be application/json." });
  }

  const supabaseUrl = Deno.env.get("SUPABASE_URL");
  const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!supabaseUrl || !serviceRoleKey) {
    console.error("Supabase sync function is missing required server configuration.");
    return jsonResponse(503, { error: "Device sync service is not configured." });
  }
  if (!request.headers.get("apikey")) {
    return jsonResponse(401, { error: "The public project key is required." });
  }

  const deviceUid = request.headers.get("x-device-uid")?.trim() ?? "";
  const authorization = request.headers.get("authorization") ?? "";
  const tokenMatch = authorization.match(/^Bearer ([a-f0-9]{64})$/);
  if (!deviceUid || deviceUid.length > 128 || !tokenMatch) {
    return jsonResponse(401, { error: "Device credentials are missing or invalid." });
  }

  const bodyText = await request.text();
  if (new TextEncoder().encode(bodyText).length > 512_000) {
    return jsonResponse(413, { error: "Sync batch is too large." });
  }

  let body: unknown;
  try {
    body = JSON.parse(bodyText);
  } catch {
    return jsonResponse(400, { error: "Request body must be valid JSON." });
  }
  if (!isObject(body) || !isObject(body.heartbeat) || !Array.isArray(body.records)) {
    return jsonResponse(400, { error: "Invalid sync batch shape." });
  }
  if (body.records.length > 100) {
    return jsonResponse(413, { error: "Sync batch exceeds the maximum record count." });
  }
  const commandResults = body.command_results ?? [];
  if (!Array.isArray(commandResults) || commandResults.length > 20) {
    return jsonResponse(400, { error: "Invalid device command results." });
  }
  for (const result of commandResults) {
    if (
      !isObject(result)
      || typeof result.id !== "string"
      || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(result.id)
      || typeof result.status !== "string"
      || !allowedCommandResults.has(result.status)
      || (result.result_summary !== undefined
        && (typeof result.result_summary !== "string" || result.result_summary.length > 500))
    ) {
      return jsonResponse(400, { error: "Device command result contains invalid fields." });
    }
  }

  const heartbeat = body.heartbeat;
  if (
    typeof heartbeat.app_version !== "string"
    || heartbeat.app_version.length > 64
    || typeof heartbeat.room_name !== "string"
    || heartbeat.room_name.length > 160
    || typeof heartbeat.rfid_connected !== "boolean"
    || typeof heartbeat.gsm_connected !== "boolean"
    || ("local_database_connected" in heartbeat
      && typeof heartbeat.local_database_connected !== "boolean")
    || typeof heartbeat.pending_sync_count !== "number"
    || !Number.isInteger(heartbeat.pending_sync_count)
    || heartbeat.pending_sync_count < 0
    || heartbeat.pending_sync_count > 2_147_483_647
    || ("operating_mode" in heartbeat
      && (typeof heartbeat.operating_mode !== "string"
        || !allowedOperatingModes.has(heartbeat.operating_mode)))
    || ("developer_controls_enabled" in heartbeat
      && typeof heartbeat.developer_controls_enabled !== "boolean")
    || ("mock_rfid_enabled" in heartbeat
      && typeof heartbeat.mock_rfid_enabled !== "boolean")
    || ("mock_gsm_enabled" in heartbeat
      && typeof heartbeat.mock_gsm_enabled !== "boolean")
    || ("current_screen" in heartbeat
      && (typeof heartbeat.current_screen !== "string" || heartbeat.current_screen.length > 80))
  ) {
    return jsonResponse(400, { error: "Invalid heartbeat fields." });
  }

  let recordsSize = 0;
  for (const record of body.records) {
    if (
      !isObject(record)
      || typeof record.event_id !== "string"
      || !record.event_id.trim()
      || record.event_id.length > 64
      || typeof record.entity_type !== "string"
      || !allowedEntityTypes.has(record.entity_type)
      || typeof record.source_record_id !== "string"
      || !record.source_record_id.trim()
      || record.source_record_id.length > 128
      || (record.operation !== "upsert" && record.operation !== "delete")
      || !isObject(record.payload)
      || typeof record.occurred_at !== "string"
      || Number.isNaN(Date.parse(record.occurred_at))
    ) {
      return jsonResponse(400, { error: "Sync batch contains an invalid record." });
    }
    recordsSize += JSON.stringify(record).length;
  }
  if (recordsSize > 450_000) {
    return jsonResponse(413, { error: "Sync batch records exceed the size limit." });
  }

  const tokenHash = await sha256(tokenMatch[1]);
  const credentialsUrl = new URL("/rest/v1/tagap_device_credentials", supabaseUrl);
  credentialsUrl.search = new URLSearchParams({
    select: "device_id,workspace_id",
    token_hash: `eq.${tokenHash}`,
    device_uid: `eq.${deviceUid}`,
    active: "eq.true",
    limit: "1",
  }).toString();

  const serverHeaders = {
    apikey: serviceRoleKey,
    Authorization: `Bearer ${serviceRoleKey}`,
    "Content-Type": "application/json",
  };
  const credentialResponse = await fetch(credentialsUrl, { headers: serverHeaders });
  if (!credentialResponse.ok) {
    console.error("Device credential lookup failed:", credentialResponse.status);
    return jsonResponse(503, { error: "Unable to validate device credentials." });
  }
  const credentialRows: unknown = await credentialResponse.json();
  if (!Array.isArray(credentialRows) || credentialRows.length !== 1 || !isObject(credentialRows[0])) {
    return jsonResponse(401, { error: "Device credentials are invalid or inactive." });
  }

  const credential = credentialRows[0];
  if (typeof credential.device_id !== "string" || typeof credential.workspace_id !== "string") {
    console.error("Device credential row is malformed.");
    return jsonResponse(503, { error: "Unable to validate device credentials." });
  }

  const rpcResponse = await fetch(new URL("/rest/v1/rpc/ingest_tagap_sync_batch", supabaseUrl), {
    method: "POST",
    headers: serverHeaders,
    body: JSON.stringify({
      target_device_id: credential.device_id,
      target_workspace_id: credential.workspace_id,
      heartbeat,
      records: body.records,
    }),
  });
  if (!rpcResponse.ok) {
    console.error("Device sync batch was rejected by the database:", rpcResponse.status);
    return jsonResponse(400, { error: "The database rejected the sync batch." });
  }

  const acknowledgedEventIds: unknown = await rpcResponse.json();
  if (!Array.isArray(acknowledgedEventIds)) {
    console.error("Device sync RPC returned an invalid acknowledgement.");
    return jsonResponse(503, { error: "Invalid sync acknowledgement." });
  }

  const deviceState: Record<string, unknown> = {};
  for (const field of [
    "operating_mode",
    "developer_controls_enabled",
    "mock_rfid_enabled",
    "mock_gsm_enabled",
    "local_database_connected",
    "current_screen",
  ]) {
    if (field in heartbeat) deviceState[field] = heartbeat[field];
  }
  if (Object.keys(deviceState).length > 0) {
    const deviceStateUrl = new URL("/rest/v1/tagap_devices", supabaseUrl);
    deviceStateUrl.search = new URLSearchParams({
      id: `eq.${credential.device_id}`,
      workspace_id: `eq.${credential.workspace_id}`,
    }).toString();
    const stateResponse = await fetch(deviceStateUrl, {
      method: "PATCH",
      headers: { ...serverHeaders, Prefer: "return=minimal" },
      body: JSON.stringify(deviceState),
    });
    if (!stateResponse.ok) {
      console.error("Device state update failed:", stateResponse.status);
      return jsonResponse(503, { error: "Unable to update device status." });
    }
  }

  let acknowledgedCommands: unknown = [];
  if (commandResults.length > 0) {
    const completedResponse = await fetch(
      new URL("/rest/v1/rpc/complete_tagap_device_commands", supabaseUrl),
      {
        method: "POST",
        headers: serverHeaders,
        body: JSON.stringify({
          target_device_id: credential.device_id,
          target_workspace_id: credential.workspace_id,
          command_results: commandResults,
        }),
      },
    );
    if (!completedResponse.ok) {
      console.error("Device command completion failed:", completedResponse.status);
      return jsonResponse(503, { error: "Unable to acknowledge device commands." });
    }
    acknowledgedCommands = await completedResponse.json();
    if (!Array.isArray(acknowledgedCommands)) {
      console.error("Command completion RPC returned an invalid acknowledgement.");
      return jsonResponse(503, { error: "Invalid command acknowledgement." });
    }
  }

  const commandResponse = await fetch(
    new URL("/rest/v1/rpc/claim_tagap_device_commands", supabaseUrl),
    {
      method: "POST",
      headers: serverHeaders,
      body: JSON.stringify({
        target_device_id: credential.device_id,
        target_workspace_id: credential.workspace_id,
        target_limit: 10,
      }),
    },
  );
  if (!commandResponse.ok) {
    const databaseError = summarizeDatabaseError(await commandResponse.text());
    console.error("Device command claim failed:", commandResponse.status, databaseError);
    return jsonResponse(503, {
      error: `Unable to retrieve device commands. Database HTTP ${commandResponse.status}: ${databaseError}`,
    });
  }
  const commands: unknown = await commandResponse.json();
  if (
    !Array.isArray(commands)
    || !commands.every((command) =>
      isObject(command)
      && typeof command.id === "string"
      && typeof command.command_type === "string"
      && isObject(command.payload)
      && typeof command.expires_at === "string"
    )
  ) {
    console.error("Command claim RPC returned an invalid response.");
    return jsonResponse(503, { error: "Invalid device command response." });
  }

  const viewerUrl = new URL("/rest/v1/device_viewer_sessions", supabaseUrl);
  viewerUrl.search = new URLSearchParams({
    select: "session_id",
    device_id: `eq.${credential.device_id}`,
    workspace_id: `eq.${credential.workspace_id}`,
    last_seen_at: `gt.${new Date(Date.now() - 60_000).toISOString()}`,
    limit: "1",
  }).toString();
  const viewerResponse = await fetch(viewerUrl, { headers: serverHeaders });
  if (!viewerResponse.ok) {
    console.error("Device viewer presence lookup failed:", viewerResponse.status);
    return jsonResponse(503, { error: "Unable to retrieve management viewing status." });
  }
  const viewerRows: unknown = await viewerResponse.json();
  if (!Array.isArray(viewerRows)) {
    console.error("Device viewer presence query returned an invalid response.");
    return jsonResponse(503, { error: "Invalid management viewing response." });
  }

  return jsonResponse(200, {
    acknowledged_event_ids: acknowledgedEventIds,
    acknowledged_commands: acknowledgedCommands,
    commands,
    management_viewing: viewerRows.length > 0,
  });
});
