import type { NextConfig } from 'next'

const INVENTORY_URL = process.env.INVENTORY_SERVICE_URL ?? 'http://localhost:8001'
const BOOKING_URL   = process.env.BOOKING_SERVICE_URL   ?? 'http://localhost:8002'

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      { source: '/api/inventory/:path*', destination: `${INVENTORY_URL}/:path*` },
      { source: '/api/booking/:path*',   destination: `${BOOKING_URL}/:path*`   },
    ]
  },
}

export default nextConfig
