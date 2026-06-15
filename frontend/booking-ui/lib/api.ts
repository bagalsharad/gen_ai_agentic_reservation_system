import type { AvailabilitySlot, CreateReservationBody, Reservation, SearchParams } from './types'

const INVENTORY = '/api/inventory'
const BOOKING = '/api/booking'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, { ...options, headers: { 'Content-Type': 'application/json', ...options?.headers } })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export async function checkAvailability(params: SearchParams): Promise<AvailabilitySlot[]> {
  const q = new URLSearchParams({
    property_id: params.property_id,
    check_in: params.check_in,
    check_out: params.check_out,
    adults: String(params.adults),
    children: String(params.children),
    ...(params.room_type ? { room_type: params.room_type } : {}),
  })
  return request<AvailabilitySlot[]>(`${INVENTORY}/availability?${q}`)
}

export async function createReservation(body: CreateReservationBody): Promise<Reservation> {
  return request<Reservation>(`${BOOKING}/reservations`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export async function getReservationById(id: string): Promise<Reservation> {
  return request<Reservation>(`${BOOKING}/reservations/${id}`)
}

export async function searchByConfirmation(confirmationNumber: string): Promise<Reservation[]> {
  return request<Reservation[]>(
    `${BOOKING}/reservations?confirmation_number=${encodeURIComponent(confirmationNumber)}`
  )
}

export async function modifyReservation(
  id: string,
  body: { special_requests?: string; adults?: number; check_in?: string; check_out?: string }
): Promise<Reservation> {
  return request<Reservation>(`${BOOKING}/reservations/${id}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })
}

export async function cancelReservation(
  id: string,
  reason: string
): Promise<{ success: boolean; confirmation_number: string; status: string }> {
  return request(`${BOOKING}/reservations/${id}`, {
    method: 'DELETE',
    body: JSON.stringify({ reason, cancelled_by: 'guest' }),
  })
}
