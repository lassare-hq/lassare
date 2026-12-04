export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const hostname = url.hostname;

    // www.lassare.com → redirect to lassare.com (SEO: single canonical domain)
    if (hostname === "www.lassare.com") {
      return Response.redirect(
        `https://lassare.com${url.pathname}${url.search}`,
        301,
      );
    }

    // community.lassare.com → redirect to GitHub Discussions
    if (hostname === "community.lassare.com") {
      return Response.redirect(
        "https://github.com/lassare-hq/docs/discussions",
        301,
      );
    }

    // docs.lassare.com → redirect to agent setup guides
    if (hostname === "docs.lassare.com") {
      return Response.redirect(
        "https://github.com/lassare-hq/agent-configs",
        302,
      );
    }

    // status.lassare.com → redirect to UptimeRobot status page
    if (hostname === "status.lassare.com") {
      return Response.redirect(
        "https://stats.uptimerobot.com/d6uRt5T3GU",
        301,
      );
    }

    // Route to correct Lambda based on hostname
    const lambdaUrl = hostname.includes("-dev")
      ? env.LAMBDA_URL_DEV
      : env.LAMBDA_URL_PROD;

    const targetUrl = lambdaUrl + url.pathname + url.search;

    // Forward the request to Lambda
    const headers = new Headers(request.headers);
    headers.set("Host", new URL(lambdaUrl).host);
    headers.set("X-Origin-Verify", env.ORIGIN_SECRET);

    const response = await fetch(targetUrl, {
      method: request.method,
      headers: headers,
      body: request.method !== "GET" && request.method !== "HEAD"
        ? request.body
        : undefined,
      duplex: "half",
    });

    // Stream the response back (preserves SSE)
    return new Response(response.body, {
      status: response.status,
      statusText: response.statusText,
      headers: response.headers,
    });
  },
};
