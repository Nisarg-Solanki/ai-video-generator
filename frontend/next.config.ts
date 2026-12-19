import type { NextConfig } from "next";

// A client-rendered studio UI talking to the local FastAPI backend.
// cacheComponents/partialPrefetching are off: every page reads live data at request time.
const nextConfig: NextConfig = {
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
