import SearchBar from '@/components/SearchBar'
import Link from 'next/link'

export default function HomePage() {
  return (
    <div>
      {/* Hero */}
      <section className="relative bg-navy overflow-hidden" style={{ minHeight: '520px' }}>
        {/* Background pattern */}
        <div className="absolute inset-0 opacity-10"
          style={{ backgroundImage: 'repeating-linear-gradient(45deg, #c9a84c 0, #c9a84c 1px, transparent 0, transparent 50%)', backgroundSize: '20px 20px' }} />

        <div className="relative max-w-7xl mx-auto px-6 pt-20 pb-40">
          <p className="text-gold text-xs tracking-[0.3em] uppercase mb-3">New York City</p>
          <h1 className="text-white font-serif text-4xl md:text-6xl leading-tight mb-4">
            Marriott<br />Times Square
          </h1>
          <div className="w-16 h-0.5 bg-gold mb-6" />
          <p className="text-gray-300 text-lg max-w-lg leading-relaxed">
            Steps from Broadway, Central Park, and the energy of Midtown Manhattan.
            Where luxury meets the city that never sleeps.
          </p>
          <div className="flex gap-4 mt-8">
            <span className="text-gold text-xs tracking-widest uppercase border border-gold px-4 py-1.5">⭐⭐⭐⭐⭐ 5-Star</span>
            <span className="text-gray-300 text-xs tracking-widest uppercase border border-gray-600 px-4 py-1.5">1,700+ Rooms</span>
            <span className="text-gray-300 text-xs tracking-widest uppercase border border-gray-600 px-4 py-1.5">Times Square</span>
          </div>
        </div>
      </section>

      {/* Search bar — overlapping hero */}
      <section className="max-w-7xl mx-auto px-6 -mt-16 relative z-10">
        <SearchBar />
      </section>

      {/* Features strip */}
      <section className="max-w-7xl mx-auto px-6 mt-20">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-8 text-center">
          {[
            { icon: '🏙️', title: 'Prime Location', desc: 'Heart of Times Square, steps from Broadway shows and iconic landmarks' },
            { icon: '✨', title: 'Bonvoy Rewards', desc: 'Earn points on every stay. Members enjoy exclusive rates and upgrades' },
            { icon: '🔑', title: 'Flexible Booking', desc: 'Free cancellation on most rates. Modify or cancel up to 24 hours before arrival' },
          ].map(f => (
            <div key={f.title} className="p-8 bg-white border border-gray-100 shadow-sm hover:shadow-md transition-shadow">
              <div className="text-4xl mb-4">{f.icon}</div>
              <h3 className="font-serif text-navy text-lg mb-2">{f.title}</h3>
              <div className="w-8 h-0.5 bg-gold mx-auto mb-3" />
              <p className="text-muted text-sm leading-relaxed">{f.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Room highlights */}
      <section className="max-w-7xl mx-auto px-6 mt-20">
        <div className="text-center mb-12">
          <p className="text-gold text-xs tracking-[0.3em] uppercase mb-2">Accommodations</p>
          <h2 className="section-title text-3xl">Our Rooms & Suites</h2>
          <div className="gold-divider mx-auto" />
          <p className="text-muted max-w-xl mx-auto">From classic city-view rooms to the iconic Presidential Suite, every stay is crafted for comfort and elegance.</p>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
          {[
            { type: 'standard',      label: 'Standard Room',     from: 199 },
            { type: 'deluxe',        label: 'Deluxe Room',       from: 299 },
            { type: 'suite',         label: 'Suite',             from: 499 },
            { type: 'junior_suite',  label: 'Junior Suite',      from: 699 },
            { type: 'presidential',  label: 'Presidential Suite',from: 1499 },
          ].map(r => (
            <div key={r.type} className={`relative group overflow-hidden cursor-pointer ${r.type === 'presidential' ? 'col-span-2 md:col-span-1' : ''}`}>
              <div className="bg-gradient-to-br from-navy to-slate-800 h-48 flex items-end p-5">
                <div>
                  <p className="text-white font-serif text-lg">{r.label}</p>
                  <p className="text-gold text-sm">From ${r.from}/night</p>
                </div>
              </div>
              <div className="absolute inset-0 bg-gold opacity-0 group-hover:opacity-10 transition-opacity" />
            </div>
          ))}
        </div>
        <div className="text-center mt-8">
          <Link href="/availability" className="btn-primary inline-block">
            Check Availability
          </Link>
        </div>
      </section>

      {/* Manage booking CTA */}
      <section className="mt-20 bg-navy">
        <div className="max-w-7xl mx-auto px-6 py-14 flex flex-col md:flex-row items-center justify-between gap-6">
          <div>
            <h2 className="text-white font-serif text-2xl mb-2">Already have a reservation?</h2>
            <p className="text-gray-400 text-sm">Retrieve your booking to modify dates, update special requests, or cancel.</p>
          </div>
          <Link href="/manage" className="btn-gold whitespace-nowrap">
            Manage Booking
          </Link>
        </div>
      </section>
    </div>
  )
}
