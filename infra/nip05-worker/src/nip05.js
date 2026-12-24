/** NIP-05 assembly and HTTP handling for tollbooth-dpyc.org.
 *
 * Names live in infra/nostr.json. Relay URLs live in relays.json. The join
 * happens here so adding a relay is a one-line relays.json change.
 */

export const NIP05_PATH = "/.well-known/nostr.json";
export const APEX_REDIRECT = "https://tollbooth-dpyc.com";

export const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
};

export const NIP05_HEADERS = {
  "Content-Type": "application/json; charset=utf-8",
  "Cache-Control": "public, max-age=300",
  ...CORS_HEADERS,
};

export function relayUrls(relaysDoc) {
  const relays = relaysDoc && Array.isArray(relaysDoc.relays) ? relaysDoc.relays : [];
  return relays.map((entry) => entry.url);
}

export function assembleNip05(namesDoc, relaysDoc, name) {
  const names = namesDoc && namesDoc.names && typeof namesDoc.names === "object"
    ? namesDoc.names
    : {};
  const urls = relayUrls(relaysDoc);

  if (name != null && name !== "") {
    const wanted = String(name).toLowerCase();
    const pubkey = names[wanted];
    if (typeof pubkey !== "string") {
      return { names: {}, relays: {} };
    }
    return { names: { [wanted]: pubkey }, relays: { [pubkey]: urls.slice() } };
  }

  const relays = {};
  for (const pubkey of Object.values(names)) {
    relays[pubkey] = urls.slice();
  }
  return { names: { ...names }, relays };
}

function nip05Path(pathname) {
  if (pathname.length > 1 && pathname.endsWith("/")) {
    return pathname.slice(0, -1);
  }
  return pathname;
}

function jsonResponse(body, method) {
  const payload = JSON.stringify(body, null, 2) + "\n";
  return new Response(method === "HEAD" ? null : payload, {
    status: 200,
    headers: NIP05_HEADERS,
  });
}

function optionsResponse() {
  return new Response(null, {
    status: 204,
    headers: CORS_HEADERS,
  });
}

function redirectHome() {
  return new Response(null, {
    status: 301,
    headers: { Location: APEX_REDIRECT },
  });
}

export function handleRequest(request, namesDoc, relaysDoc) {
  const url = new URL(request.url);
  const path = nip05Path(url.pathname);
  const method = request.method.toUpperCase();

  if (path === NIP05_PATH) {
    if (method === "OPTIONS") {
      return optionsResponse();
    }
    if (method === "GET" || method === "HEAD") {
      const name = url.searchParams.has("name") ? url.searchParams.get("name") : null;
      return jsonResponse(assembleNip05(namesDoc, relaysDoc, name), method);
    }
    return new Response("Method Not Allowed", {
      status: 405,
      headers: { Allow: "GET, HEAD, OPTIONS", ...CORS_HEADERS },
    });
  }

  // Other /.well-known/* paths stay on this host and never redirect: NIP-05
  // fetchers refuse redirects, and a 301 here would be indistinguishable from
  // a missing identity document.
  if (path === "/.well-known" || path.startsWith("/.well-known/")) {
    return new Response("Not Found", { status: 404 });
  }

  if (method === "GET" || method === "HEAD") {
    return redirectHome();
  }
  if (method === "OPTIONS") {
    return optionsResponse();
  }
  return new Response("Method Not Allowed", {
    status: 405,
    headers: { Allow: "GET, HEAD, OPTIONS" },
  });
}
