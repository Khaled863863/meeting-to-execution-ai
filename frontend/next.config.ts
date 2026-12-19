import type { NextConfig } from "next";

// The browser only talks to this Next.js origin; /api/* is proxied to the FastAPI backend so the
// session cookie stays same-origin (httpOnly) and no backend URL or credential is exposed to the client.
const backend = process.env.BACKEND_URL || "http://localhost:8000";

const nextConfig: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
  poweredByHeader: false,
};

export default nextConfig;
