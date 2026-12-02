const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-device-uid",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

const jsonResponse = (status: number, body: Record<string, unknown>) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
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
    console.error("Device enrollment function is missing required server configuration.");
    return jsonResponse(503, { error: "Device enrollment service is not configured." });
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
  if (new TextEncoder().encode(bodyText).length > 8_192) {
    return jsonResponse(413, { error: "Enrollment request is too large." });
  }

  let body: unknown;
  try {
    body = JSON.parse(bodyText);
  } catch {
    return jsonResponse(400, { error: "Request body must be valid JSON." });
  }
  if (
    !isObject(body)
    || typeof body.display_name !== "string"
    || !body.display_name.trim()
    || body.display_name.length > 160
    || typeof body.room_name !== "string"
    || body.room_name.length > 160
    || typeof body.app_version !== "string"
    || body.app_version.length > 64
  ) {
    return jsonResponse(400, { error: "Invalid device enrollment details." });
  }

  const tokenHash = await sha256(tokenMatch[1]);
  const rpcResponse = await fetch(new URL("/rest/v1/rpc/request_tagap_device_enrollment", supabaseUrl), {
    method: "POST",
    headers: {
      apikey: serviceRoleKey,
      Authorization: `Bearer ${serviceRoleKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      target_device_uid: deviceUid,
      target_token_hash: tokenHash,
      target_display_name: body.display_name.trim(),
      target_room_name: body.room_name.trim(),
      target_app_version: body.app_version.trim(),
    }),
  });
  if (!rpcResponse.ok) {
    console.error("Device enrollment request was rejected by the database:", rpcResponse.status);
    return jsonResponse(503, { error: "Unable to process device enrollment." });
  }

  const enrollmentStatus: unknown = await rpcResponse.json();
  if (enrollmentStatus !== "pending" && enrollmentStatus !== "approved" && enrollmentStatus !== "rejected") {
    console.error("Device enrollment RPC returned an invalid status.");
    return jsonResponse(503, { error: "Invalid device enrollment status." });
  }

  return jsonResponse(200, { status: enrollmentStatus });
});
