'use client'
import Link from 'next/link'
import { useState } from 'react'
import { Menu, X } from 'lucide-react'

export default function NavBar() {
  const [open, setOpen] = useState(false)

  return (
    <nav className="bg-navy text-white sticky top-0 z-50 shadow-lg">
      <div className="max-w-7xl mx-auto px-6 flex items-center justify-between h-16">
        {/* Logo */}
        <Link href="/" className="flex items-center gap-3">
          <span className="text-gold font-serif text-xl tracking-widest uppercase">Marriott</span>
          <span className="hidden sm:block w-px h-5 bg-gold opacity-50" />
          <span className="hidden sm:block text-white text-xs tracking-[0.2em] uppercase opacity-80">Times Square</span>
        </Link>

        {/* Desktop links */}
        <div className="hidden md:flex items-center gap-8 text-xs tracking-widest uppercase">
          <Link href="/" className="text-gray-300 hover:text-gold transition-colors">Rooms</Link>
          <Link href="/manage" className="text-gray-300 hover:text-gold transition-colors">Manage Booking</Link>
          <Link href="/" className="btn-gold text-xs py-2 px-5">
            Book Now
          </Link>
        </div>

        {/* Mobile toggle */}
        <button className="md:hidden text-white" onClick={() => setOpen(!open)}>
          {open ? <X size={22} /> : <Menu size={22} />}
        </button>
      </div>

      {/* Mobile menu */}
      {open && (
        <div className="md:hidden bg-navy-light border-t border-gray-700 px-6 py-4 space-y-4">
          <Link href="/" className="block text-xs tracking-widest uppercase text-gray-300 hover:text-gold" onClick={() => setOpen(false)}>Rooms</Link>
          <Link href="/manage" className="block text-xs tracking-widest uppercase text-gray-300 hover:text-gold" onClick={() => setOpen(false)}>Manage Booking</Link>
          <Link href="/" className="block btn-gold text-center text-xs py-2" onClick={() => setOpen(false)}>Book Now</Link>
        </div>
      )}
    </nav>
  )
}
