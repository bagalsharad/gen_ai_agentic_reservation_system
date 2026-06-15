'use client'
import { useState, useEffect, Suspense } from 'react'
import { useSearchParams } from 'next/navigation'
import { searchByConfirmation, modifyReservation, cancelReservation } from '@/lib/api'
import type { Reservation } from '@/lib/types'
import { ROOM_CONFIG, type RoomType } from '@/lib/types'
import { Search, AlertTriangle, CheckCircle, Loader2, X } from 'lucide-react'

function ManageContent() {
  const sp = useSearchParams()
  const [confInput, setConfInput]       = useState(sp.get('conf') ?? '')
  const [reservation, setReservation]   = useState<Reservation | null>(null)
  const [loading, setLoading]           = useState(false)
  const [error, setError]               = useState('')
  const [specialReqs, setSpecialReqs]   = useState('')
  const [modifyOpen, setModifyOpen]     = useState(false)
  const [cancelOpen, setCancelOpen]     = useState(false)
  const [cancelReason, setCancelReason] = useState('')
  const [actionLoading, setActionLoading] = useState(false)
  const [actionSuccess, setActionSuccess] = useState('')

  async function handleSearch(e?: React.FormEvent) {
    e?.preventDefault()
    if (!confInput.trim()) return
    setLoading(true)
    setError('')
    setReservation(null)
    setActionSuccess('')
    try {
      const results = await searchByConfirmation(confInput.trim())
      if (!results.length) throw new Error('No reservation found with that confirmation number.')
      setReservation(results[0])
      setSpecialReqs(results[0].special_requests ?? '')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Not found')
    } finally {
      setLoading(false)
    }
  }

  // Auto-search if conf pre-filled from URL
  useEffect(() => { if (sp.get('conf')) handleSearch() }, [])

  async function handleModify() {
    if (!reservation) return
    setActionLoading(true)
    try {
      const updated = await modifyReservation(reservation.id, { special_requests: specialReqs })
      setReservation(updated)
      setModifyOpen(false)
      setActionSuccess('Special requests updated successfully.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Modification failed')
    } finally {
      setActionLoading(false)
    }
  }

  async function handleCancel() {
    if (!reservation) return
    setActionLoading(true)
    try {
      await cancelReservation(reservation.id, cancelReason)
      setReservation({ ...reservation, status: 'cancelled' })
      setCancelOpen(false)
      setActionSuccess('Reservation cancelled successfully.')
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Cancellation failed')
    } finally {
      setActionLoading(false)
    }
  }

  function fmt(d: string) {
    return new Date(d + 'T00:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
  }

  const config = reservation ? ROOM_CONFIG[reservation.room_type as RoomType] : null

  return (
    <div>
      <section className="bg-navy py-10 px-6">
        <div className="max-w-3xl mx-auto">
          <p className="text-gold text-xs tracking-widest uppercase mb-1">Reservations</p>
          <h1 className="text-white font-serif text-3xl">Manage My Booking</h1>
        </div>
      </section>

      <section className="max-w-3xl mx-auto px-6 py-12">
        {/* Search */}
        <form onSubmit={handleSearch} className="mb-10">
          <label className="block text-xs font-semibold tracking-widest uppercase text-muted mb-2">
            Enter Confirmation Number
          </label>
          <div className="flex gap-0">
            <input
              value={confInput}
              onChange={e => setConfInput(e.target.value)}
              className="input-field flex-1 border-r-0"
              placeholder="MRS-20260618-XXXX"
            />
            <button type="submit" className="btn-primary px-6 flex items-center gap-2 whitespace-nowrap">
              <Search size={16} /> Find Booking
            </button>
          </div>
        </form>

        {loading && (
          <div className="flex items-center justify-center py-16 text-muted">
            <Loader2 size={28} className="animate-spin mr-3 text-navy" />
            Looking up your reservation...
          </div>
        )}

        {error && (
          <div className="flex items-start gap-3 bg-red-50 border border-red-200 text-red-700 px-5 py-4 text-sm">
            <AlertTriangle size={18} className="flex-shrink-0 mt-0.5" />
            {error}
          </div>
        )}

        {actionSuccess && (
          <div className="flex items-center gap-3 bg-green-50 border border-green-200 text-green-700 px-5 py-4 text-sm mb-6">
            <CheckCircle size={18} /> {actionSuccess}
          </div>
        )}

        {reservation && config && (
          <div className="bg-white border border-gray-100 shadow-sm">
            {/* Status banner */}
            <div className={`px-6 py-3 text-xs font-semibold uppercase tracking-widest ${
              reservation.status === 'cancelled' ? 'bg-red-600 text-white' :
              reservation.status === 'confirmed' ? 'bg-green-600 text-white' :
              'bg-navy text-white'
            }`}>
              {reservation.status.replace('_', ' ')} &nbsp;·&nbsp; {reservation.confirmation_number}
            </div>

            <div className="p-8">
              <div className="flex items-start justify-between mb-6">
                <div>
                  <h2 className="font-serif text-2xl text-navy">{config.label}</h2>
                  <p className="text-muted text-sm">Marriott Times Square, New York</p>
                </div>
                <div className="text-right">
                  <p className="text-2xl font-serif text-navy">${reservation.total_amount.toFixed(2)}</p>
                  <p className="text-muted text-xs">Total charged</p>
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 gap-6 text-sm border-t border-gray-100 pt-6">
                <div>
                  <p className="text-xs tracking-widest uppercase text-muted mb-1">Check-in</p>
                  <p className="font-semibold">{fmt(reservation.check_in)}</p>
                </div>
                <div>
                  <p className="text-xs tracking-widest uppercase text-muted mb-1">Check-out</p>
                  <p className="font-semibold">{fmt(reservation.check_out)}</p>
                </div>
                <div>
                  <p className="text-xs tracking-widest uppercase text-muted mb-1">Guests</p>
                  <p className="font-semibold">{reservation.adults} adult{reservation.adults > 1 ? 's' : ''}</p>
                </div>
                <div>
                  <p className="text-xs tracking-widest uppercase text-muted mb-1">Rate / night</p>
                  <p className="font-semibold">${reservation.rate_per_night.toFixed(2)}</p>
                </div>
                <div>
                  <p className="text-xs tracking-widest uppercase text-muted mb-1">Channel</p>
                  <p className="font-semibold capitalize">{reservation.channel}</p>
                </div>
                <div>
                  <p className="text-xs tracking-widest uppercase text-muted mb-1">Booked on</p>
                  <p className="font-semibold">{new Date(reservation.created_at).toLocaleDateString()}</p>
                </div>
              </div>

              {reservation.special_requests && (
                <div className="border-t border-gray-100 mt-6 pt-6">
                  <p className="text-xs tracking-widest uppercase text-muted mb-1">Special Requests</p>
                  <p className="text-sm text-dark">{reservation.special_requests}</p>
                </div>
              )}

              {/* Actions */}
              {reservation.status === 'confirmed' && (
                <div className="border-t border-gray-100 mt-6 pt-6 flex flex-col sm:flex-row gap-3">
                  <button onClick={() => setModifyOpen(true)} className="btn-outline flex-1 text-sm py-2.5">
                    Update Special Requests
                  </button>
                  <button onClick={() => setCancelOpen(true)} className="flex-1 border border-red-300 text-red-600 px-6 py-2.5 font-semibold tracking-wide uppercase text-sm hover:bg-red-50 transition-colors">
                    Cancel Reservation
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Modify modal */}
        {modifyOpen && (
          <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
            <div className="bg-white max-w-md w-full p-8">
              <div className="flex items-center justify-between mb-6">
                <h3 className="font-serif text-xl text-navy">Update Special Requests</h3>
                <button onClick={() => setModifyOpen(false)}><X size={20} className="text-muted" /></button>
              </div>
              <textarea value={specialReqs} onChange={e => setSpecialReqs(e.target.value)}
                className="input-field resize-none mb-6" rows={4}
                placeholder="e.g. High floor, away from elevator, extra pillows..." />
              <div className="flex gap-3">
                <button onClick={() => setModifyOpen(false)} className="btn-outline flex-1">Cancel</button>
                <button onClick={handleModify} disabled={actionLoading} className="btn-primary flex-1 flex items-center justify-center gap-2">
                  {actionLoading ? <Loader2 size={16} className="animate-spin" /> : null} Save
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Cancel modal */}
        {cancelOpen && (
          <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
            <div className="bg-white max-w-md w-full p-8">
              <div className="flex items-center justify-between mb-4">
                <h3 className="font-serif text-xl text-navy">Cancel Reservation</h3>
                <button onClick={() => setCancelOpen(false)}><X size={20} className="text-muted" /></button>
              </div>
              <p className="text-muted text-sm mb-6">Are you sure? This action cannot be undone. If cancelled within 24 hours of check-in, a fee may apply.</p>
              <div className="mb-4">
                <label className="block text-xs font-semibold tracking-widest uppercase text-muted mb-2">Reason (optional)</label>
                <input value={cancelReason} onChange={e => setCancelReason(e.target.value)}
                  className="input-field" placeholder="Change of plans..." />
              </div>
              <div className="flex gap-3">
                <button onClick={() => setCancelOpen(false)} className="btn-outline flex-1">Keep Booking</button>
                <button onClick={handleCancel} disabled={actionLoading}
                  className="flex-1 bg-red-600 hover:bg-red-700 text-white px-6 py-3 font-semibold tracking-wide uppercase text-sm transition-colors flex items-center justify-center gap-2">
                  {actionLoading ? <Loader2 size={16} className="animate-spin" /> : null} Confirm Cancel
                </button>
              </div>
            </div>
          </div>
        )}
      </section>
    </div>
  )
}

export default function ManagePage() {
  return (
    <Suspense fallback={<div className="flex items-center justify-center py-40"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-navy" /></div>}>
      <ManageContent />
    </Suspense>
  )
}
