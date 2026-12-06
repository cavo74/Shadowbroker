import { describe, expect, it } from 'vitest';
import { sortLines } from '@/components/StopTimetable';
import { delayClass, statusLabel } from '@/components/AirportBoard';

describe('timetable and board helpers', () => {
  it('sorts lines naturally and drops duplicates', () => {
    expect(sortLines(['10', '2', 'N33', '2', '1', '21'])).toEqual(['1', '2', '10', '21', 'N33']);
  });

  it('colours delays and labels statuses', () => {
    expect(delayClass({ delay_min: 23, status: 'Departed' })).toBe('text-red-400');
    expect(delayClass({ delay_min: 6, status: 'Delayed' })).toBe('text-amber-300');
    expect(delayClass({ delay_min: -3, status: 'Arrived' })).toBe('text-emerald-300');
    expect(delayClass({ delay_min: null, status: 'Canceled' })).toBe('text-red-400');
    expect(statusLabel('Expected')).toBe('on schedule');
    expect(statusLabel('Departed')).toBe('Departed');
  });
});
