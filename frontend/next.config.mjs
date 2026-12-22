/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  images: { unoptimized: true },
  // Static export for the free Render static site (CDN, no spin-down, no
  // instance-hours). Enabled only with NEXT_STATIC_EXPORT=1 so the Docker image
  // keeps running `next start` unchanged.
  ...(process.env.NEXT_STATIC_EXPORT === "1" ? { output: "export" } : {}),
};

export default nextConfig;
