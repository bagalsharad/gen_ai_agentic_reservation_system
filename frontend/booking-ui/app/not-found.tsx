import Link from 'next/link'

export default function NotFound() {
  return (
    <div className="min-h-screen bg-cream flex items-center justify-center px-6">
      <div className="text-center max-w-md">
        <p className="text-gold text-xs tracking-widest uppercase mb-2">404</p>
        <h1 className="font-serif text-4xl text-navy mb-2">Page Not Found</h1>
        <div className="w-16 h-0.5 bg-gold mx-auto mb-4" />
        <p className="text-muted text-sm mb-8">
          The page you are looking for does not exist or has been moved.
        </p>
        <div className="flex flex-col sm:flex-row gap-3 justify-center">
          <Link href="/" className="btn-primary">Return Home</Link>
          <Link href="/manage" className="btn-outline">Manage Booking</Link>
        </div>
      </div>
    </div>
  )
}
