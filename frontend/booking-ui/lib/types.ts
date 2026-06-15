export type RoomType = 'standard' | 'deluxe' | 'suite' | 'junior_suite' | 'presidential'

export interface AvailabilitySlot {
  property_id: string
  room_type: RoomType
  check_in: string
  check_out: string
  rooms_available: number
  rate_per_night: number
  total_rate: number
  rate_plan_id: string
  rate_plan_name: string
  nights: number
}

export interface Reservation {
  id: string
  confirmation_number: string
  property_id: string
  room_type: RoomType
  rate_plan_id: string
  guest_id: string
  check_in: string
  check_out: string
  adults: number
  children: number
  status: 'pending' | 'confirmed' | 'checked_in' | 'checked_out' | 'cancelled' | 'no_show'
  channel: string
  rate_per_night: number
  total_amount: number
  currency_code: string
  special_requests: string
  created_at: string
}

export interface CreateReservationBody {
  property_id: string
  room_type: RoomType
  rate_plan_id: string
  guest_id: string
  check_in: string
  check_out: string
  adults: number
  children: number
  channel: string
  special_requests: string
  hold_id: string
  rate_per_night: number
}

export interface SearchParams {
  property_id: string
  check_in: string
  check_out: string
  adults: number
  children: number
  room_type?: RoomType
}

export const ROOM_CONFIG: Record<RoomType, { label: string; amenities: string[]; gradient: string }> = {
  standard: {
    label: 'Standard Room',
    amenities: ['Free WiFi', 'City View', 'King Bed', 'Smart TV'],
    gradient: 'from-slate-700 to-slate-900',
  },
  deluxe: {
    label: 'Deluxe Room',
    amenities: ['Free WiFi', 'Times Square View', 'King Bed', 'Mini Bar', 'Marble Bath'],
    gradient: 'from-navy to-slate-800',
  },
  suite: {
    label: 'Suite',
    amenities: ['Free WiFi', 'Panoramic View', 'King Bed', 'Living Area', 'Whirlpool'],
    gradient: 'from-navy-light to-navy',
  },
  junior_suite: {
    label: 'Junior Suite',
    amenities: ['Free WiFi', 'Corner View', 'Separate Living Room', 'Butler Service', 'Espresso Machine'],
    gradient: 'from-amber-900 to-stone-900',
  },
  presidential: {
    label: 'Presidential Suite',
    amenities: ['Free WiFi', 'Full Floor View', 'Grand Piano', 'Personal Butler', 'Private Dining Room'],
    gradient: 'from-stone-800 to-zinc-900',
  },
}

export const PROPERTY_ID = 'a1b2c3d4-0000-0000-0000-000000000001'
export const PROPERTY_NAME = 'Marriott Times Square'
