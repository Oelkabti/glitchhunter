import { Container } from "@cloudflare/containers";

export class GlitchhunterContainer extends Container {
  defaultPort = 8080;
  sleepAfter = "5m";
}

interface Env {
  GLITCHHUNTER: DurableObjectNamespace<GlitchhunterContainer>;
}

async function runContainerScan(env: Env): Promise<Response> {
  const container = env.GLITCHHUNTER.getByName("scanner");
  return container.fetch("http://container.internal/scan", { method: "POST" });
}

export default {
  async fetch(request, env): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return new Response(JSON.stringify({ status: "ok" }), {
        headers: { "content-type": "application/json" },
      });
    }

    if (url.pathname === "/scan") {
      return runContainerScan(env);
    }

    return new Response(
      "GlitchHunter Cloudflare deployment is live.\nUse GET /health or POST /scan.",
      { status: 200 },
    );
  },

  async scheduled(_controller, env, ctx): Promise<void> {
    ctx.waitUntil(
      (async () => {
        const response = await runContainerScan(env);
        if (!response.ok) {
          const body = await response.text();
          console.error(`Scheduled scan failed: ${response.status} ${body}`);
        }
      })(),
    );
  },
} satisfies ExportedHandler<Env>;
