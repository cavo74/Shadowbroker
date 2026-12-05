import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

type Handler = (data?: unknown) => void;

class FakeConn {
  static opened: FakeConn[] = [];
  handlers = new Map<string | number, Handler[]>();
  disposed = false;
  closed = false;
  constructor(public bleDevice: object) {
    FakeConn.opened.push(this);
  }
  on(event: string | number, cb: Handler) {
    this.handlers.set(event, [...(this.handlers.get(event) ?? []), cb]);
  }
  off() {}
  emit(event: string | number, data?: unknown) {
    (this.handlers.get(event) ?? []).forEach((cb) => cb(data));
  }
  async close() {
    this.closed = true;
  }
  dispose() {
    this.disposed = true;
  }
}

const device = { name: 'Wio Tracker' };

vi.mock('@/lib/meshcore/vendor/connection/web_ble_connection.js', () => ({
  default: {
    open: vi.fn(async () => new FakeConn(device)),
    fromDevice: vi.fn((d: object) => new FakeConn(d)),
  },
}));

import { MeshCoreClient, reconnectDelayMs } from '@/lib/meshcore/client';

describe('MeshCore reconnect', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeConn.opened = [];
    Object.defineProperty(navigator, 'bluetooth', { value: {}, configurable: true });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('backs off 2 s, 4 s, 8 s up to 30 s', () => {
    expect([1, 2, 3, 4, 5, 6, 9].map(reconnectDelayMs)).toEqual([2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  });

  it('reconnects to the same device after a drop and stops on disconnect', async () => {
    const client = new MeshCoreClient();
    await client.connect();
    expect(FakeConn.opened).toHaveLength(1);
    const first = FakeConn.opened[0];

    first.emit('disconnected');
    expect(client.getState()).toMatchObject({ status: 'reconnecting', reconnectAttempt: 1 });
    expect(first.disposed).toBe(true);

    await vi.advanceTimersByTimeAsync(1999);
    expect(FakeConn.opened).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(FakeConn.opened).toHaveLength(2);
    expect(FakeConn.opened[1].bleDevice).toBe(device);

    // A stale event from the old link is ignored.
    first.emit('disconnected');
    expect(client.getState().reconnectAttempt).toBe(1);

    FakeConn.opened[1].emit('connect_error', new Error('GATT busy'));
    expect(client.getState()).toMatchObject({ status: 'reconnecting', reconnectAttempt: 2, error: 'GATT busy' });
    await vi.advanceTimersByTimeAsync(4000);
    expect(FakeConn.opened).toHaveLength(3);

    await client.disconnect();
    expect(client.getState()).toMatchObject({ status: 'idle', reconnectAttempt: 0 });
    FakeConn.opened[2].emit('disconnected');
    await vi.advanceTimersByTimeAsync(60_000);
    expect(FakeConn.opened).toHaveLength(3);
  });

  it('treats a hung GATT connect as a drop', async () => {
    const client = new MeshCoreClient();
    await client.connect();
    await vi.advanceTimersByTimeAsync(20_000);
    expect(client.getState()).toMatchObject({ status: 'reconnecting', reconnectAttempt: 1 });
    await client.disconnect();
  });
});
