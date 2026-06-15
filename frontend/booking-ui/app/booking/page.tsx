'use client'
import { useState, Suspense } from 'react'
import { useSearchParams, useRouter } from 'next/navigation'
import PriceSummary from '@/components/PriceSummary'
import { createReservation } from '@/lib/api'
import { PROPERTY_ID, type RoomType } from '@/lib/types'
import { Loader2, ShieldCheck } from 'lucide-react'

function uuid() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
    const r = Math.random() * 16 | 0
    return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16)
  })
}

function BookingContent() {
  const sp        = useSearchParams()
  const router    = useRouter()
  const roomType  = (sp.get('room_type') ?? 'deluxe') as RoomType
  const ratePlanId = sp.get('rate_plan_id') ?? ''
  const rate      = Number(sp.get('rate') ?? 0)
  const nights    = Number(sp.get('nights') ?? 1)
  const checkIn   = sp.get('check_in') ?? ''
  const checkOut  = sp.get('check_out') ?? ''
  const adults    = Number(sp.get('adults') ?? 1)
  const children  = Number(sp.get('children') ?? 0)
  const ratePlanName = sp.get('rate_plan_name') ?? 'Best Available Rate'

  const [firstName,       setFirstName]       = useState('')
  const [lastName,        setLastName]        = useState('')
  const [email,           setEmail]           = useState('')
  const [phone,           setPhone]           = useState('')
  const [specialRequests, setSpecialRequests] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError]           = useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setSubmitting(true)
    setError('')
    try {
      const res = await createReservation({
        property_id:      PROPERTY_ID,
        room_type:        roomType,
        rate_plan_id:     ratePlanId,
        guest_id:         uuid(),
        check_in:         checkIn,
        check_out:        checkOut,
        adults,
        children,
        channel:          'direct',
        special_requests: specialRequests,
        hold_id:          `ui-direct-${uuid()}`,
        rate_per_night:   rate,
      })
      router.push(`/confirmation?id=${res.id}&conf=${res.confirmation_number}&room_type=${roomType}&check_in=${checkIn}&check_out=${checkOut}&adults=${adults}&rate=${rate}&nights=${nights}&name=${encodeURIComponent(firstName + ' ' + lastName)}`)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Booking failed. Please try again.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div>
      {/* Header */}
      <section className="bg-navy py-10 px-6">
        <div className="max-w-7xl mx-auto">
          <p className="text-gold text-xs tracking-widest uppercase mb-1">Step 2 of 2</p>
          <h1 className="text-white font-serif text-3xl">Guest Details</h1>
        </div>
      </section>

      <section className="max-w-7xl mx-auto px-6 py-12">
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-12">
          {/* Form */}
          <form onSubmit={handleSubmit} className="lg:col-span-2 space-y-8">
            {/* Personal info */}
            <div>
              <h2 className="section-title text-xl mb-1">Personal Information</h2>
              <div className="gold-divider" />
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold tracking-widest uppercase text-muted mb-2">First Name *</label>
                  <input value={firstName} onChange={e => setFirstName(e.target.value)}
                    className="input-field" placeholder="John" required />
                </div>
                <div>
                  <label className="block text-xs font-semibold tracking-widest uppercase text-muted mb-2">Last Name *</label>
                  <input value={lastName} onChange={e => setLastName(e.target.value)}
                    className="input-field" placeholder="Smith" required />
                </div>
                <div>
                  <label className="block text-xs font-semibold tracking-widest uppercase text-muted mb-2">Email Address *</label>
                  <input type="email" value={email} onChange={e => setEmail(e.target.value)}
                    className="input-field" placeholder="john@example.com" required />
                </div>
                <div>
                  <label className="block text-xs font-semibold tracking-widest uppercase text-muted mb-2">Phone Number</label>
                  <input type="tel" value={phone} onChange={e => setPhone(e.target.value)}
                    className="input-field" placeholder="+1 (555) 000-0000" />
                </div>
              </div>
            </div>

            {/* Special requests */}
            <div>
              <h2 className="section-title text-xl mb-1">Special Requests</h2>
              <div className="gold-divider" />
              <label className="block text-xs font-semibold tracking-widest uppercase text-muted mb-2">
                Optional — we will do our best to accommodate
              </label>
              <textarea value={specialRequests} onChange={e => setSpecialRequests(e.target.value)}
                className="input-field resize-none" rows={4}
                placeholder="High floor, away from elevator, early check-in, extra pillows..." />
            </div>

            {/* Payment notice */}
            <div className="bg-cream border border-gold/30 p-5">
              <div className="flex items-start gap-3">
                <ShieldCheck size={20} className="text-gold flex-shrink-0 mt-0.5" />
                <div>
                  <p className="font-semibold text-navy text-sm mb-1">Payment collected at the hotel</p>
                  <p className="text-muted text-xs leading-relaxed">
                    No payment required now. Your credit card will be charged at check-in.
                    Free cancellation up to 24 hours before arrival.
                  </p>
                </div>
              </div>
            </div>

            {error && (
              <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 text-sm">
                {error}
              </div>
            )}

            <button type="submit" disabled={submitting}
              className="btn-primary w-full py-4 text-base flex items-center justify-center gap-2">
              {submitting ? <><Loader2 size={18} className="animate-spin" /> Processing...</> : 'Confirm Reservation'}
            </button>
          </form>

          {/* Price summary */}
          <div>
            <PriceSummary
              roomType={roomType}
              ratePlanName={ratePlanName}
              ratePerNight={rate}
              nights={nights}
              checkIn={checkIn}
              checkOut={checkOut}
              adults={adults}
              children={children}
            />
          </div>
        </div>
      </section>
    </div>
  )
}

export default function BookingPage() {
  return (
    <Suspense fallback={<div className="flex items-center justify-center py-40"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-navy" /></div>}>
      <BookingContent />
    </Suspense>
  )
}
