'use client'
import { useRouter } from 'next/navigation'
import { useState } from 'react'
import { Search, Users, Calendar } from 'lucide-react'

interface Props {
  defaults?: { checkIn?: string; checkOut?: string; adults?: number; children?: number }
}

function tomorrow() {
  const d = new Date(); d.setDate(d.getDate() + 1); return d.toISOString().split('T')[0]
}
function dayAfter(date: string, n = 3) {
  const d = new Date(date); d.setDate(d.getDate() + n); return d.toISOString().split('T')[0]
}

export default function SearchBar({ defaults }: Props) {
  const router = useRouter()
  const [checkIn,  setCheckIn]  = useState(defaults?.checkIn  ?? tomorrow())
  const [checkOut, setCheckOut] = useState(defaults?.checkOut ?? dayAfter(defaults?.checkIn ?? tomorrow()))
  const [adults,   setAdults]   = useState(defaults?.adults   ?? 2)
  const [children, setChildren] = useState(defaults?.children ?? 0)
  const [error, setError] = useState('')

  function handleSearch(e: React.FormEvent) {
    e.preventDefault()
    if (new Date(checkOut) <= new Date(checkIn)) {
      setError('Check-out must be after check-in.')
      return
    }
    setError('')
    const params = new URLSearchParams({ check_in: checkIn, check_out: checkOut, adults: String(adults), children: String(children) })
    router.push(`/availability?${params}`)
  }

  return (
    <form onSubmit={handleSearch} className="w-full">
      <div className="bg-white shadow-xl border border-gray-100 grid grid-cols-1 md:grid-cols-5 divide-y md:divide-y-0 md:divide-x divide-gray-200">

        {/* Check-in */}
        <label className="flex flex-col px-5 py-4 cursor-pointer group">
          <span className="flex items-center gap-1.5 text-xs font-semibold tracking-widest uppercase text-muted mb-1">
            <Calendar size={12} /> Check-in
          </span>
          <input
            type="date"
            value={checkIn}
            min={tomorrow()}
            onChange={e => { setCheckIn(e.target.value); if (e.target.value >= checkOut) setCheckOut(dayAfter(e.target.value)) }}
            className="text-dark font-semibold bg-transparent focus:outline-none text-sm"
            required
          />
        </label>

        {/* Check-out */}
        <label className="flex flex-col px-5 py-4 cursor-pointer">
          <span className="flex items-center gap-1.5 text-xs font-semibold tracking-widest uppercase text-muted mb-1">
            <Calendar size={12} /> Check-out
          </span>
          <input
            type="date"
            value={checkOut}
            min={dayAfter(checkIn, 1)}
            onChange={e => setCheckOut(e.target.value)}
            className="text-dark font-semibold bg-transparent focus:outline-none text-sm"
            required
          />
        </label>

        {/* Adults */}
        <label className="flex flex-col px-5 py-4">
          <span className="flex items-center gap-1.5 text-xs font-semibold tracking-widest uppercase text-muted mb-1">
            <Users size={12} /> Adults
          </span>
          <select value={adults} onChange={e => setAdults(Number(e.target.value))}
            className="text-dark font-semibold bg-transparent focus:outline-none text-sm">
            {[1,2,3,4].map(n => <option key={n} value={n}>{n} {n === 1 ? 'Adult' : 'Adults'}</option>)}
          </select>
        </label>

        {/* Children */}
        <label className="flex flex-col px-5 py-4">
          <span className="flex items-center gap-1.5 text-xs font-semibold tracking-widest uppercase text-muted mb-1">
            <Users size={12} /> Children
          </span>
          <select value={children} onChange={e => setChildren(Number(e.target.value))}
            className="text-dark font-semibold bg-transparent focus:outline-none text-sm">
            {[0,1,2,3].map(n => <option key={n} value={n}>{n} {n === 1 ? 'Child' : 'Children'}</option>)}
          </select>
        </label>

        {/* Search button */}
        <button type="submit" className="bg-navy hover:bg-navy-light text-white flex items-center justify-center gap-2 px-6 py-4 font-semibold tracking-widest uppercase text-sm transition-colors duration-200">
          <Search size={16} /> Search
        </button>
      </div>
      {error && <p className="text-red-600 text-sm mt-2 px-1">{error}</p>}
    </form>
  )
}
