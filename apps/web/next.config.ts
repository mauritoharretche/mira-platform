import type { NextConfig } from "next";

// These are the complete operator proxy surface, never an arbitrary URL proxy.
const storefrontEndpoints = ['csrf', 'session', 'session/rotate', 'session/logout', 'catalog', 'categories',
  'products/:slug', 'estimate', 'quotes', 'quotes/:quoteId', 'orders', 'orders/:orderId', 'orders/:orderId/payment', 'checkout-orders', 'orders/:orderId/checkout', 'checkout-operations/:operationId', 'operations/:operationId'];
const endpoints = [
  "payments/commands", "payments/orders/:orderId", "payments/operations/:operationId",
  "catalog/products/:productId/storefront", "customer-orders", "customer-orders/:orderId",
  "customer-orders/operations/:operationId", "customer-orders/:orderId/prepare", "customer-orders/:orderId/ready",
  "customer-orders/:orderId/fulfill", "customer-orders/:orderId/cancel", "customer-orders/:orderId/reconcile",
  "orders/products", "orders/quotes", "orders/quotes/:quoteId", "orders", "orders/:orderId",
  "orders/:orderId/prepare", "orders/:orderId/ready", "orders/:orderId/fulfill", "orders/:orderId/cancel",
  "orders/:orderId/reconcile", "orders/operations/:operationId",
  "pos/peripherals", "pos/peripherals/:deviceId/connection", "pos/measurements", "pos/sales/:saleId/receipt",
  "pos/outputs", "pos/outputs/:jobId/resolve", "pos/peripheral-operations/:operationId", "catalog/pos-lookups", "pos/label-profiles", "pos/scans",
  "pos/registers", "pos/sessions", "pos/sessions/:sessionId", "pos/sessions/:sessionId/movements",
    "pos/sessions/:sessionId/counts", "pos/sessions/:sessionId/close", "pos/settlements", "pos/returns",
    "pos/financial-operations/:operationId", "pos/sales/:saleId/financials", "pos/financial-history", "pos/return-locations", "pos/sales/:saleId/return-preview",
    "pos/products", "pos/quotes", "pos/quotes/:quoteId", "pos/sales", "pos/sales/:saleId", "pos/operations/:operationId",
  "catalog/variants/:variantId/active",
  "auth/csrf", "auth/login", "auth/session", "auth/logout",
  "catalog/products", "catalog/products/:productId", "catalog/products/:productId/variants",
  "catalog/variants/:variantId/price", "catalog/variants/:variantId/price/revisions",
  "catalog/variants/:variantId/measurement-spec",
  "catalog/variants/search",
  "catalog/categories", "catalog/products/:productId/category", "catalog/products/:productId/active",
  "inventory/variants/:variantId/initial-receipt",
  "inventory/variants/:variantId/adjustments",
  "inventory/variants/:variantId/stock", "inventory/variants/:variantId/movements",
  "inventory/counts", "inventory/counts/:countId", "inventory/counts/:countId/lines/:lineId",
  "inventory/counts/:countId/review", "inventory/counts/:countId/complete",
  "inventory/losses", "inventory/physical-operations/:operationId",
  "inventory/locations", "inventory/variants/:variantId/lots",
  "inventory/variants/:variantId/availability", "inventory/reservations",
  "inventory/reservations/:reservationId", "inventory/reservations/:reservationId/release",
  "inventory/reservations/:reservationId/expire", "inventory/reservations/:reservationId/consume",
  "inventory/operations/:operationId", "inventory/classifications", "inventory/locations/:locationId/eligibility",
  "inventory/lots/:lotId/status", "inventory/lots/:lotId/transfer", "inventory/lots/:lotId/correction",
  "procurement/suppliers", "procurement/suppliers/:supplierId",
  "procurement/orders", "procurement/orders/:orderId",
  "procurement/orders/:orderId/confirm", "procurement/orders/:orderId/receipts",
  "procurement/receipts/operations/:operationId",
];

const nextConfig: NextConfig = {
  output: "standalone",
  env: { MIRA_STOREFRONT_BUILD_DISABLED: process.env.MIRA_DEPLOYMENT_BUILD === "1" ? "1" : "0" },
  async rewrites() {
    const origin = new URL(process.env.MIRA_API_BASE_URL ?? "http://127.0.0.1:8000");
    if (!["http:", "https:"].includes(origin.protocol) || origin.username || origin.password ||
        origin.pathname !== "/" || origin.search || origin.hash ||
        !["localhost", "127.0.0.1", "[::1]"].includes(origin.hostname)) {
      throw new Error("The operator demo requires a loopback API origin.");
    }
    if (process.env.MIRA_DEPLOYMENT_BUILD === "1") return [];
    return [...storefrontEndpoints.map((endpoint) => ({ source: `/api/v1/storefront/${endpoint}`, destination: `${origin.origin}/api/v1/storefront/${endpoint}` })), ...endpoints.map((endpoint) => ({
      source: `/api/v1/operator/${endpoint}`,
      destination: `${origin.origin}/api/v1/operator/${endpoint}`,
    }))];
  },
  async headers() {
    return [{ source: "/tienda/:path*", headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }, { key: "Cache-Control", value: "private, no-store" }] }, { source: "/:path*", headers: [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Referrer-Policy", value: "same-origin" },
    ] }];
  },
};

export default nextConfig;
