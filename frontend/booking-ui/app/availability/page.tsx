'use client'
import { Suspense } from 'react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import SearchBar from '@/components/SearchBar'
import RoomCard from '@/components/RoomCard'
import { checkAvailability } from '@/lib/api'
import type { AvailabilitySlot } from '@/lib/types'
import { PROPERTY_ID, PROPERTY_NAME } from '@/lib/types'
import { Loader2 } from 'lucide-react'

function AvailabilityContent() {
  const searchParams = useSearchParams()
  const checkIn   = searchParams.get('check_in')  ?? ''
  const checkOut  = searchParams.get('check_out') ?? ''
  const adults    = Number(searchParams.get('adults')   ?? 2)
  const children  = Number(searchParams.get('children') ?? 0)

  const [slots, setSlots]     = useState<AvailabilitySlot[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError]     = useState('')

  useEffect(() => {
    if (!checkIn || !checkOut) { setLoading(false); return }
    setLoading(true)
    setError('')
    checkAvailability({ property_id: PROPERTY_ID, check_in: checkIn, check_out: checkOut, adults, children })
      .then(setSlots)
      .catch(e => setError(e.message ?? 'Failed to load availability'))
      .finally(() => setLoading(false))
  }, [checkIn, checkOut, adults, children])

  const nights = checkIn && checkOut
    ? Math.max(0, (new Date(checkOut).getTime() - new Date(checkIn).getTime()) / 86400000)
    : 0

  function fmt(d: string) {
    return new Date(d + 'T00:00:00').toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' })
  }

  return (
    <div>
      {/* Sub-hero */}
      <section className="bg-navy py-10 px-6">
        <div className="max-w-7xl mx-auto">
          <p className="text-gold text-xs tracking-widest uppercase mb-1">{PROPERTY_NAME}</p>
          <h1 className="text-white font-serif text-3xl mb-1">Select Your Room</h1>
          {checkIn && checkOut && (
            <p className="text-gray-400 text-sm">
              {fmt(checkIn)} — {fmt(checkOut)} &nbsp;·&nbsp; {nights} night{nights !== 1 ? 's' : ''} &nbsp;·&nbsp; {adults} adult{adults !== 1 ? 's' : ''}{children > 0 ? `, ${children} child${children !== 1 ? 'ren' : ''}` : ''}
            </p>
          )}
        </div>
      </section>

      {/* Search bar */}
      <section className="bg-gray-50 border-b border-gray-200 px-6 py-4">
        <div className="max-w-7xl mx-auto">
          <SearchBar defaults={{ checkIn, checkOut, adults, children }} />
        </div>
      </section>

      {/* Results */}
      <section className="max-w-7xl mx-auto px-6 py-12">
        {loading && (
          <div className="flex flex-col items-center justify-center py-20 text-muted">
            <Loader2 size={36} className="animate-spin mb-4 text-navy" />
            <p className="text-sm tracking-wide">Checking availability...</p>
          </div>
        )}

        {!loading && error && (
          <div className="text-center py-20">
            <p className="text-red-600 text-lg mb-2">Unable to load rooms</p>
            <p className="text-muted text-sm">{error}</p>
          </div>
        )}

        {!loading && !error && slots.length === 0 && (
          <div className="text-center py-20">
            <p className="text-navy font-serif text-2xl mb-2">No rooms available</p>
            <div className="gold-divider mx-auto" />
            <p className="text-muted">Please try different dates.</p>
          </div>
        )}

        {!loading && slots.length > 0 && (
          <>
            <div className="flex items-baseline justify-between mb-8">
              <div>
                <p className="text-gold text-xs tracking-widest uppercase mb-1">Available Rooms</p>
                <h2 className="section-title">{slots.length} Option{slots.length !== 1 ? 's' : ''} Found</h2>
                <div className="gold-divider" />
              </div>
              <p className="text-muted text-sm hidden md:block">Rates shown are per night, taxes not included</p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
              {slots.map(slot => (
                <RoomCard key={slot.room_type} slot={slot} searchParams={searchParams} />
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  )
}

export default function AvailabilityPage() {
  return (
    <Suspense fallback={
      <div className="flex flex-col items-center justify-center py-40 text-muted">
        <Loader2 size={36} className="animate-spin mb-4 text-navy" />
        <p className="text-sm tracking-wide">Loading...</p>
      </div>
    }>
      <AvailabilityContent />
    </Suspense>
  )
}
