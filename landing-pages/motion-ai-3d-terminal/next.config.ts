import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async redirects() {
    return [
      {
        source: "/aether-mock",
        destination: "/aether-mock/index.html",
        permanent: false,
      },
    ];
  },
  turbopack: {
    rules: {
      // Vite-style `?raw` imports in the vendored ThreeUI sources.
      // The loader emits the HTML file contents verbatim as a default export.
      "*.html": {
        loaders: ["./tools/raw-loader.cjs"],
        as: "*.js",
      },
    },
  },
};

export default nextConfig;
