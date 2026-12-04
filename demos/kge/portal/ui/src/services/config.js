import { useEffect, useState } from "react";

export const DEFAULT_PRODUCT_SHORT_NAME = "ALTA";
export const DEFAULT_PRODUCT_NAME = `Client ${DEFAULT_PRODUCT_SHORT_NAME}`;
/* Cerebro's name until the install names it otherwise (PORTAL_CEREBRO_NAME). */
export const DEFAULT_CEREBRO_NAME = "Cerebro";

export const DEFAULT_CONFIG = Object.freeze({
  knowledgeHome: true,
  apps: Object.freeze({ certify: true, context: false, discover: true, cerebro: false }),
  certifyUrl: null,
  cerebroName: DEFAULT_CEREBRO_NAME,
  cerebroCurateWrites: false,
  productName: DEFAULT_PRODUCT_NAME,
  productShortName: DEFAULT_PRODUCT_SHORT_NAME,
  logoTitle: false,
  contextMcpUrl: null,
  kgeJoined: false,
  askGuide: true,
  useCaseExport: true,
});

const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);

export function normaliseConfig(body) {
  const raw = body && typeof body === "object" ? body : {};
  const apps = raw.apps && typeof raw.apps === "object" ? raw.apps : {};
  return {
    knowledgeHome: raw.knowledgeHome !== false,
    // Cerebro counts only when the server says it is on. It needs KGE behind the portal
    // (kgeJoined), not Context: it may be a single-app install's one app.
    configuredApps: { certify: apps.certify !== false, context: apps.context !== false, discover: apps.discover !== false, cerebro: apps.cerebro === true },
    apps: { certify: apps.certify !== false, context: apps.context !== false && Boolean(text(raw.contextMcpUrl)), discover: apps.discover !== false, cerebro: apps.cerebro === true && raw.kgeJoined === true },
    certifyUrl: text(raw.certifyUrl),
    cerebroName: text(raw.cerebroName) || DEFAULT_CEREBRO_NAME,
    cerebroCurateWrites: raw.cerebroCurateWrites === true,
    productName: text(raw.productName) || DEFAULT_PRODUCT_NAME,
    productShortName: text(raw.productShortName) || DEFAULT_PRODUCT_SHORT_NAME,
    logoTitle: raw.logoTitle === true,
    contextMcpUrl: text(raw.contextMcpUrl),
    kgeJoined: raw.kgeJoined === true,
    // Discover's Ask Guidelines (PORTAL_ASK_GUIDE): shown unless the server says off.
    askGuide: raw.askGuide !== false,
    // Export as ODCS on the homepage's use case cards (PORTAL_USE_CASE_EXPORT): shown unless the server says off.
    useCaseExport: raw.useCaseExport !== false,
  };
}

/* The product's short name from the served settings, or ALTA before they are known. */
export const shortNameOf = (config) => text(config?.productShortName) || DEFAULT_PRODUCT_SHORT_NAME;

let known = null;
let pending = null;

export const knownConfig = () => known;

export function loadConfig() {
  if (known) return Promise.resolve(known);
  if (!pending) {
    pending = (async () => {
      try {
        const response = await fetch("/api/config", { credentials: "same-origin" });
        if (!response.ok) throw new Error("Settings unavailable");
        const body = await response.json();
        if (!body || typeof body.knowledgeHome !== "boolean" ||
            !["certify", "context", "discover"].every((app) => typeof body.apps?.[app] === "boolean")) {
          throw new Error("Settings unavailable");
        }
        known = normaliseConfig(body);
        return known;
      } finally {
        pending = null;
      }
    })();
  }
  return pending;
}

export function forgetConfig() {
  known = null;
  pending = null;
}

/* The settings, or null until the first answer is in. */
export function useConfig() {
  const [config, setConfig] = useState(knownConfig);
  useEffect(() => {
    let live = true;
    if (!config) loadConfig().then(
      (value) => live && setConfig(value),
      () => live && setConfig({ knowledgeHome: false, apps: {}, unavailable: true, retry: () => setConfig(null) }),
    );
    return () => {
      live = false;
    };
  }, [config]);
  return config;
}

export function useShortName() {
  return shortNameOf(useConfig());
}
