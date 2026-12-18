// HealthSphere AI - CareConnect AI Frontend Configuration
// NEVER put AWS keys, secrets, or SMTP passwords in this file.
//
// 1. When hosted on Netlify with netlify.toml /api/* proxy configured, leave API_BASE as ""
//    so requests use HTTPS same-origin (/api/...) and proxy securely to EC2.
// 2. When testing netlify-frontend locally on another port (e.g. 5500 or 8080),
//    it automatically targets the local Flask server at http://127.0.0.1:5000.
// 3. If your EC2 backend has its own HTTPS domain, set window.CARECONNECT_API_BASE below.

(function () {
  if (window.CARECONNECT_API_BASE !== undefined) return;
  const host = window.location.hostname;
  const port = window.location.port;
  const isLocalHost = host === "localhost" || host === "127.0.0.1" || window.location.protocol === "file:";
  window.CARECONNECT_API_BASE = isLocalHost && port !== "5000" ? "http://127.0.0.1:5000" : "";
})();
