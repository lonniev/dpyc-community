import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import {
  APEX_REDIRECT,
  assembleNip05,
  handleRequest,
  NIP05_HEADERS,
} from "../src/nip05.js";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "../../..");
const namesDoc = JSON.parse(readFileSync(join(repoRoot, "infra/nostr.json"), "utf8"));
const relaysDoc = JSON.parse(readFileSync(join(repoRoot, "relays.json"), "utf8"));
const relayUrls = relaysDoc.relays.map((entry) => entry.url);

function request(path, method = "GET") {
  return new Request(`https://tollbooth-dpyc.org${path}`, { method });
}

async function jsonBody(response) {
  return JSON.parse(await response.text());
}

describe("NIP-05 assembly", () => {
  it("maps every published pubkey to the relays.json URL list", () => {
    const doc = assembleNip05(namesDoc, relaysDoc);
    assert.equal(Object.keys(doc.names).length, 20);
    for (const pubkey of Object.values(doc.names)) {
      assert.deepEqual(doc.relays[pubkey], relayUrls);
    }
    assert.equal(Object.keys(doc.relays).length, 20);
  });

  it("picks up a new relay URL from relays.json without editing names", () => {
    const next = {
      relays: [...relaysDoc.relays, { url: "wss://relay.tollbooth-dpyc.org" }],
    };
    const doc = assembleNip05(namesDoc, next);
    for (const pubkey of Object.values(doc.names)) {
      assert.equal(doc.relays[pubkey].at(-1), "wss://relay.tollbooth-dpyc.org");
    }
  });

  it("lists wss://relay.tollbooth-dpyc.org first for every pubkey (relays.json 1.5.0)", () => {
    const doc = assembleNip05(namesDoc, relaysDoc);
    assert.equal(relayUrls[0], "wss://relay.tollbooth-dpyc.org");
    for (const pubkey of Object.values(doc.names)) {
      assert.equal(doc.relays[pubkey][0], "wss://relay.tollbooth-dpyc.org");
    }
  });
});

describe("NIP-05 HTTP", () => {
  it("returns the full document on GET /.well-known/nostr.json", async () => {
    const response = handleRequest(request("/.well-known/nostr.json"), namesDoc, relaysDoc);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("Content-Type"), NIP05_HEADERS["Content-Type"]);
    assert.equal(response.headers.get("Access-Control-Allow-Origin"), "*");
    assert.equal(response.headers.get("Access-Control-Allow-Methods"), "GET, HEAD, OPTIONS");
    assert.equal(response.headers.get("Cache-Control"), "public, max-age=300");
    assert.equal(response.headers.get("Location"), null);
    const body = await jsonBody(response);
    assert.deepEqual(body.names, namesDoc.names);
    assert.equal(Object.keys(body.names).length, 20);
    for (const pubkey of Object.values(body.names)) {
      assert.deepEqual(body.relays[pubkey], relayUrls);
    }
  });

  it("filters ?name= to one handle and is case-insensitive", async () => {
    const response = handleRequest(
      request("/.well-known/nostr.json?name=GoodEarth"),
      namesDoc,
      relaysDoc,
    );
    assert.equal(response.status, 200);
    const body = await jsonBody(response);
    assert.deepEqual(body.names, { goodearth: namesDoc.names.goodearth });
    assert.deepEqual(body.relays, {
      [namesDoc.names.goodearth]: relayUrls,
    });
  });

  it("returns empty maps and HTTP 200 for an unknown handle", async () => {
    const response = handleRequest(
      request("/.well-known/nostr.json?name=nobody"),
      namesDoc,
      relaysDoc,
    );
    assert.equal(response.status, 200);
    assert.deepEqual(await jsonBody(response), { names: {}, relays: {} });
  });

  it("serves HEAD with NIP-05 headers and an empty body", async () => {
    const response = handleRequest(
      request("/.well-known/nostr.json", "HEAD"),
      namesDoc,
      relaysDoc,
    );
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("Access-Control-Allow-Origin"), "*");
    assert.equal(await response.text(), "");
  });

  it("answers OPTIONS with 204 and CORS", async () => {
    const response = handleRequest(
      request("/.well-known/nostr.json", "OPTIONS"),
      namesDoc,
      relaysDoc,
    );
    assert.equal(response.status, 204);
    assert.equal(response.headers.get("Access-Control-Allow-Origin"), "*");
    assert.equal(response.headers.get("Access-Control-Allow-Methods"), "GET, HEAD, OPTIONS");
    assert.equal(await response.text(), "");
  });

  it("never redirects /.well-known/nostr.json", async () => {
    for (const path of [
      "/.well-known/nostr.json",
      "/.well-known/nostr.json?name=goodearth",
      "/.well-known/nostr.json/",
    ]) {
      const response = handleRequest(request(path), namesDoc, relaysDoc);
      assert.equal(response.status, 200, path);
      assert.equal(response.headers.get("Location"), null, path);
    }
  });

  it("301s / and other non-.well-known paths to tollbooth-dpyc.com", async () => {
    for (const path of ["/", "/index.html", "/favicon.ico"]) {
      const response = handleRequest(request(path), namesDoc, relaysDoc);
      assert.equal(response.status, 301, path);
      assert.equal(response.headers.get("Location"), APEX_REDIRECT, path);
    }
  });
});
