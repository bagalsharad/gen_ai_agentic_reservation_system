import type { Metadata } from 'next'
import './globals.css'
import NavBar from '@/components/NavBar'

export const metadata: Metadata = {
  title: 'Marriott Times Square — Reserve Your Stay',
  description: 'Book your stay at Marriott Times Square, New York City.',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <NavBar />
        <main>{children}</main>
        <footer className="bg-navy text-white mt-20">
          <div className="max-w-7xl mx-auto px-6 py-12 grid grid-cols-1 md:grid-cols-3 gap-8">
            <div>
              <p className="text-gold font-serif text-lg mb-3">Marriott Times Square</p>
              <p className="text-gray-400 text-sm leading-relaxed">
                1535 Broadway, New York, NY 10036<br />
                +1 (212) 398-1900
              </p>
            </div>
            <div>
              <p className="text-white font-semibold mb-3 uppercase tracking-wide text-sm">Quick Links</p>
              <ul className="space-y-2 text-gray-400 text-sm">
                <li><a href="/" className="hover:text-gold transition-colors">Home</a></li>
                <li><a href="/manage" className="hover:text-gold transition-colors">Manage Reservation</a></li>
              </ul>
            </div>
            <div>
              <p className="text-white font-semibold mb-3 uppercase tracking-wide text-sm">Bonvoy Members</p>
              <p className="text-gray-400 text-sm">Members receive exclusive rates and loyalty points on every stay.</p>
            </div>
          </div>
          <div className="border-t border-gray-700 py-4">
            <p className="text-center text-gray-500 text-xs">© 2026 Marriott International. All rights reserved.</p>
          </div>
        </footer>
      </body>
    </html>
  )
}
