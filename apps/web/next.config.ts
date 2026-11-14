import type { NextConfig } from "next";
const config: NextConfig = {
  // Explicit offline acceptance harness; keep running user instances/data separate.
  distDir:
    process.env.EVANS_ISOLATED_TEST === "1" ? ".next-verification" : ".next",
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `http://127.0.0.1:${process.env.EVANS_ISOLATED_TEST === "1" ? "8766" : "8765"}/api/:path*`,
      },
    ];
  },
  // Local CPU inference can outlast the proxy's default 30-second socket limit.
  experimental: { proxyClientMaxBodySize: "520mb", proxyTimeout: 330_000 },
};
export default config;
