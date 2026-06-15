'use client'
import { Suspense } from 'react'
import { useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { ROOM_CONFIG, type RoomType } from '@/lib/types'
import { CheckCircle, Printer, CalendarDays, Users } from 'lucide-react'

function ConfirmationContent() {
  const sp       = useSearchParams()
  const conf     = sp.get('conf')      ?? ''
  const roomType = (sp.get('room_type') ?? 'deluxe') as RoomType
  const checkIn  = sp.get('check_in')  ?? ''
  const checkOut = sp.get('check_out') ?? ''
  const adults   = Number(sp.get('adults') ?? 1)
  const rate     = Number(sp.get('rate')   ?? 0)
  const nights   = Number(sp.get('nights') ?? 1)
  const name     = sp.get('name')       ?? 'Guest'

  const config  = ROOM_CONFIG[roomType]
  const taxes   = Math.round(rate * nights * 0.15 * 100) / 100
  const total   = rate * nights + taxes

  function fmt(d: string) {
    return new Date(d + 'T00:00:00').toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
  }

  return (
    <div className="min-h-screen bg-cream">
      {/* Hero band */}
      <section className="bg-navy py-16 text-center">
        <CheckCircle size={56} className="text-gold mx-auto mb-4" />
        <h1 className="text-white font-serif text-4xl mb-2">Reservation Confirmed</h1>
        <div className="w-16 h-0.5 bg-gold mx-auto mb-4" />
        <p className="text-gray-300 text-lg">Thank you, {decodeURIComponent(name)}. We look forward to welcoming you.</p>
      </section>

      <section className="max-w-3xl mx-auto px-6 py-12">
        {/* Confirmation number card */}
        <div className="bg-white border border-gold shadow-lg p-8 text-center mb-8">
          <p className="text-muted text-xs tracking-widest uppercase mb-2">Confirmation Number</p>
          <p className="font-serif text-4xl text-navy tracking-widest">{conf}</p>
          <p className="text-muted text-sm mt-2">Please save this number to manage your booking</p>
        </div>

        {/* Booking summary */}
        <div className="bg-white border border-gray-100 shadow-sm p-8 mb-8">
          <h2 className="section-title text-xl mb-1">Booking Summary</h2>
          <div className="gold-divider" />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            <div>
              <p className="text-xs tracking-widest uppercase text-muted mb-1">Property</p>
              <p className="font-semibold text-dark">Marriott Times Square</p>
              <p className="text-muted text-sm">1535 Broadway, New York, NY</p>
            </div>
            <div>
              <p className="text-xs tracking-widest uppercase text-muted mb-1">Room</p>
              <p className="font-semibold text-dark">{config.label}</p>
            </div>
            <div>
              <p className="text-xs tracking-widest uppercase text-muted mb-1 flex items-center gap-1"><CalendarDays size={11} /> Check-in</p>
              <p className="font-semibold text-dark">{fmt(checkIn)}</p>
              <p className="text-muted text-sm">From 3:00 PM</p>
            </div>
            <div>
              <p className="text-xs tracking-widest uppercase text-muted mb-1 flex items-center gap-1"><CalendarDays size={11} /> Check-out</p>
              <p className="font-semibold text-dark">{fmt(checkOut)}</p>
              <p className="text-muted text-sm">By 12:00 PM</p>
            </div>
            <div>
              <p className="text-xs tracking-widest uppercase text-muted mb-1 flex items-center gap-1"><Users size={11} /> Guests</p>
              <p className="font-semibold text-dark">{adults} adult{adults > 1 ? 's' : ''}</p>
            </div>
            <div>
              <p className="text-xs tracking-widest uppercase text-muted mb-1">Status</p>
              <span className="inline-block bg-green-50 text-green-700 border border-green-200 px-3 py-1 text-xs font-semibold uppercase tracking-wide">
                Confirmed
              </span>
            </div>
          </div>

          {/* Price breakdown */}
          <div className="border-t border-gray-100 mt-6 pt-6 space-y-2 text-sm">
            <div className="flex justify-between text-muted">
              <span>${rate.toFixed(2)} × {nights} night{nights > 1 ? 's' : ''}</span>
              <span>${(rate * nights).toFixed(2)}</span>
            </div>
            <div className="flex justify-between text-muted">
              <span>Taxes & fees (15%)</span>
              <span>${taxes.toFixed(2)}</span>
            </div>
            <div className="flex justify-between font-semibold text-navy text-base border-t border-gray-200 pt-2 mt-2">
              <span>Total</span>
              <span>${total.toFixed(2)} USD</span>
            </div>
          </div>
        </div>

        {/* Actions */}
        <div className="flex flex-col sm:flex-row gap-4">
          <button onClick={() => window.print()}
            className="btn-outline flex items-center justify-center gap-2 flex-1">
            <Printer size={16} /> Print Confirmation
          </button>
          <Link href={`/manage?conf=${conf}`} className="btn-primary flex items-center justify-center gap-2 flex-1 text-center">
            Manage Booking
          </Link>
          <Link href="/" className="btn-gold flex items-center justify-center gap-2 flex-1 text-center">
            Back to Home
          </Link>
        </div>
      </section>
    </div>
  )
}

export default function ConfirmationPage() {
  return (
    <Suspense fallback={<div className="flex items-center justify-center py-40"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-navy" /></div>}>
      <ConfirmationContent />
    </Suspense>
  )
}
