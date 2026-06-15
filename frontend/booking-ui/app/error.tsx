'use client'
import { useEffect } from 'react'
import Link from 'next/link'
import { AlertTriangle } from 'lucide-react'

export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    console.error(error)
  }, [error])

  return (
    <div className="min-h-screen bg-cream flex items-center justify-center px-6">
      <div className="text-center max-w-md">
        <AlertTriangle size={48} className="text-gold mx-auto mb-6" />
        <h1 className="font-serif text-3xl text-navy mb-2">Something went wrong</h1>
        <div className="w-16 h-0.5 bg-gold mx-auto mb-4" />
        <p className="text-muted text-sm mb-8">
          We encountered an unexpected error. Our team has been notified. Please try again or contact
          the front desk if the issue persists.
        </p>
        <div className="flex flex-col sm:flex-row gap-3 justify-center">
          <button onClick={reset} className="btn-primary">Try Again</button>
          <Link href="/" className="btn-outline">Return Home</Link>
        </div>
      </div>
    </div>
  )
}
