'use client'
import { useRouter } from 'next/navigation'
import type { AvailabilitySlot } from '@/lib/types'
import { ROOM_CONFIG } from '@/lib/types'
import { Check, Users } from 'lucide-react'

interface Props {
  slot: AvailabilitySlot
  searchParams: URLSearchParams
}

export default function RoomCard({ slot, searchParams }: Props) {
  const router = useRouter()
  const config = ROOM_CONFIG[slot.room_type]

  function handleBook() {
    const params = new URLSearchParams(searchParams)
    params.set('room_type', slot.room_type)
    params.set('rate_plan_id', slot.rate_plan_id)
    params.set('rate', String(slot.rate_per_night))
    params.set('total', String(slot.total_rate))
    params.set('nights', String(slot.nights))
    params.set('rate_plan_name', slot.rate_plan_name)
    router.push(`/booking?${params}`)
  }

  return (
    <div className="bg-white border border-gray-100 shadow-sm hover:shadow-lg transition-shadow duration-300 overflow-hidden flex flex-col">
      {/* Room image placeholder */}
      <div className={`bg-gradient-to-br ${config.gradient} h-52 relative flex items-end p-6`}>
        <div>
          <p className="text-gold text-xs tracking-widest uppercase mb-1">{slot.rate_plan_name}</p>
          <h3 className="text-white font-serif text-2xl">{config.label}</h3>
        </div>
        {slot.rooms_available <= 3 && (
          <span className="absolute top-4 right-4 bg-red-600 text-white text-xs px-3 py-1 uppercase tracking-wide font-semibold">
            Only {slot.rooms_available} left
          </span>
        )}
      </div>

      {/* Details */}
      <div className="p-6 flex flex-col flex-1">
        {/* Amenities */}
        <ul className="grid grid-cols-2 gap-x-4 gap-y-2 mb-6">
          {config.amenities.map(a => (
            <li key={a} className="flex items-center gap-2 text-sm text-muted">
              <Check size={13} className="text-gold flex-shrink-0" />
              {a}
            </li>
          ))}
        </ul>

        <div className="mt-auto">
          {/* Availability badge */}
          <div className="flex items-center gap-2 mb-4">
            <Users size={14} className="text-muted" />
            <span className="text-sm text-muted">{slot.rooms_available} rooms available</span>
          </div>

          {/* Price + CTA */}
          <div className="border-t border-gray-100 pt-4 flex items-end justify-between">
            <div>
              <p className="text-3xl font-serif text-navy">
                ${slot.rate_per_night.toFixed(2)}
                <span className="text-muted text-sm font-sans"> /night</span>
              </p>
              <p className="text-muted text-xs mt-0.5">
                Total: <span className="text-dark font-semibold">${slot.total_rate.toFixed(2)}</span> for {slot.nights} night{slot.nights > 1 ? 's' : ''}
              </p>
            </div>
            <button onClick={handleBook} className="btn-primary text-xs py-3 px-5">
              Book Now
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
