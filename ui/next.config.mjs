/** @type {import('next').NextConfig} */
// The UI is exported as static files (ui/out) and served by the Farocast API on one port: no Node at run time.
const nextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
