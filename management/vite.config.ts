import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import type { IncomingMessage, ServerResponse } from "node:http";
import { defineConfig, type ViteDevServer } from "vite";
import { applyUpdate, inspectUpdates } from "./scripts/git-updater.mjs";

const managementRoot = fileURLToPath(new URL(".", import.meta.url));
const repositoryRoot = resolve(managementRoot, "..");

function isLoopback(request: IncomingMessage) {
  const address = request.socket.remoteAddress ?? "";
  const host = request.headers.host?.split(":")[0] ?? "";
  return (
    (address === "::1" || address === "127.0.0.1" || address.startsWith("::ffff:127.")) &&
    (host === "127.0.0.1" || host === "localhost")
  );
}

function hasSameOrigin(request: IncomingMessage) {
  const origin = request.headers.origin;
  const host = request.headers.host;
  if (!origin || !host) return false;
  try {
    const parsedOrigin = new URL(origin);
    return parsedOrigin.protocol === "http:" && parsedOrigin.host === host;
  } catch {
    return false;
  }
}

function sendJson(response: ServerResponse, status: number, body: object) {
  response.statusCode = status;
  response.setHeader("Content-Type", "application/json; charset=utf-8");
  response.setHeader("Cache-Control", "no-store");
  response.end(JSON.stringify(body));
}

function localGitUpdater() {
  return {
    name: "tagap-local-git-updater",
    configureServer(server: ViteDevServer) {
      server.middlewares.use((request, response, next) => {
        const pathname = new URL(
          request.url ?? "/",
          `http://${request.headers.host ?? "127.0.0.1"}`,
        ).pathname;
        if (pathname !== "/__tagap/update-status" && pathname !== "/__tagap/update") {
          next();
          return;
        }

        if (!isLoopback(request)) {
          sendJson(response, 403, { error: "The updater is available only on this computer." });
          return;
        }

        if (pathname === "/__tagap/update-status" && request.method === "GET") {
          if (request.headers.origin && !hasSameOrigin(request)) {
            sendJson(response, 403, { error: "A same-origin request is required." });
            return;
          }
          void inspectUpdates()
            .then((status) => sendJson(response, 200, status))
            .catch(() => sendJson(response, 502, {
              error: "Could not check the configured Git remote or branch.",
            }));
          return;
        }

        if (pathname === "/__tagap/update" && request.method === "POST") {
          if (!hasSameOrigin(request)) {
            sendJson(response, 403, { error: "A same-origin request is required." });
            return;
          }
          void applyUpdate()
            .then((status) => sendJson(response, 200, status))
            .catch((error: unknown) => sendJson(response, 409, {
              error: error instanceof Error ? error.message : "The Git update failed.",
            }));
          return;
        }

        response.setHeader("Allow", pathname.endsWith("update-status") ? "GET" : "POST");
        sendJson(response, 405, { error: "Method not allowed." });
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), localGitUpdater()],
  root: managementRoot,
  server: {
    host: "127.0.0.1",
  },
});
