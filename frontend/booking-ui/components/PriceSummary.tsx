import { ROOM_CONFIG, type RoomType } from '@/lib/types'

interface Props {
  roomType: RoomType
  ratePlanName: string
  ratePerNight: number
  nights: number
  checkIn: string
  checkOut: string
  adults: number
  children: number
}

export default function PriceSummary({ roomType, ratePlanName, ratePerNight, nights, checkIn, checkOut, adults, children }: Props) {
  const config  = ROOM_CONFIG[roomType]
  const subtotal = ratePerNight * nights
  const taxes    = Math.round(subtotal * 0.15 * 100) / 100
  const total    = subtotal + taxes

  function fmt(d: string) {
    return new Date(d + 'T00:00:00').toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
  }

  return (
    <div className="bg-navy text-white p-8 sticky top-20">
      <p className="text-gold text-xs tracking-widest uppercase mb-1">Your Selection</p>
      <h3 className="font-serif text-2xl mb-1">{config.label}</h3>
      <p className="text-gray-400 text-xs mb-6">{ratePlanName}</p>

      <div className="border-t border-gray-600 pt-4 space-y-3 text-sm">
        <div className="flex justify-between">
          <span className="text-gray-400">Check-in</span>
          <span className="font-semibold">{fmt(checkIn)}</span>
        </div>
        <div className="flex justify-between">
          <span className="text-gray-400">Check-out</span>
          <span className="font-semibold">{fmt(checkOut)}</span>
        </div>
        <div className="flex justify-between">
          <span className="text-gray-400">Duration</span>
          <span className="font-semibold">{nights} night{nights > 1 ? 's' : ''}</span>
        </div>
        <div className="flex justify-between">
          <span className="text-gray-400">Guests</span>
          <span className="font-semibold">{adults} adult{adults > 1 ? 's' : ''}{children > 0 ? `, ${children} child${children > 1 ? 'ren' : ''}` : ''}</span>
        </div>
      </div>

      <div className="border-t border-gray-600 mt-6 pt-4 space-y-3 text-sm">
        <div className="flex justify-between">
          <span className="text-gray-400">${ratePerNight.toFixed(2)} × {nights} nights</span>
          <span>${subtotal.toFixed(2)}</span>
        </div>
        <div className="flex justify-between">
          <span className="text-gray-400">Taxes & fees (15%)</span>
          <span>${taxes.toFixed(2)}</span>
        </div>
      </div>

      <div className="border-t border-gold mt-4 pt-4 flex justify-between items-baseline">
        <span className="text-gold text-sm uppercase tracking-wider font-semibold">Total</span>
        <div className="text-right">
          <span className="text-2xl font-serif">${total.toFixed(2)}</span>
          <p className="text-gray-400 text-xs">USD, all inclusive</p>
        </div>
      </div>

      <div className="mt-6 p-3 bg-white/5 border border-white/10 text-xs text-gray-400 leading-relaxed">
        Free cancellation up to 24 hours before check-in. Rate subject to availability.
      </div>
    </div>
  )
}
