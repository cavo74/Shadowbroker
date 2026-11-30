import { describe, expect, it, vi } from 'vitest';

import { MeshCoreClient, splitChannelText, toHex } from '@/lib/meshcore/client';

const alicePub = Uint8Array.from({ length: 32 }, (_, i) => i + 1);

function fakeRadio() {
  const queue = [
    { channelMessage: { channelIdx: 0, pathLen: 2, txtType: 0, senderTimestamp: 1700000000, text: 'Bob: ahoj', snr: 5 } },
    { contactMessage: { pubKeyPrefix: alicePub.slice(0, 6), pathLen: 0xff, txtType: 0, senderTimestamp: 1700000060, text: 'tajne', snr: null } },
  ];
  return {
    on: vi.fn(),
    off: vi.fn(),
    close: vi.fn(async () => undefined),
    getSelfInfo: vi.fn(async () => ({ name: 'Tracker', publicKey: new Uint8Array(32), radioFreq: 869525, radioBw: 250000, radioSf: 11, radioCr: 5, txPower: 22 })),
    setDeviceTime: vi.fn(async () => undefined),
    getContacts: vi.fn(async () => [{ publicKey: alicePub, type: 1, advName: 'Alice', lastAdvert: 1, advLat: 48148600, advLon: 17107700 }]),
    getChannel: vi.fn(async (idx: number) => {
      if (idx > 1) throw new Error('no slot');
      return { channelIdx: idx, name: idx === 0 ? 'Public' : '' };
    }),
    syncNextMessage: vi.fn(async () => queue.shift() ?? null),
    sendTextMessage: vi.fn(async () => ({ result: 0 })),
    sendChannelTextMessage: vi.fn(async () => undefined),
  };
}

describe('MeshCoreClient', () => {
  it('splits "Sender: text" channel posts', () => {
    expect(splitChannelText('Bob: ahoj: svet')).toEqual({ sender: 'Bob', text: 'ahoj: svet' });
    expect(splitChannelText('bez odosielatela')).toEqual({ sender: '', text: 'bez odosielatela' });
  });

  it('loads the radio, maps channel and direct messages, and sends', async () => {
    localStorage.clear();
    const client = new MeshCoreClient();
    const radio = fakeRadio();
    (client as unknown as { connection: unknown }).connection = radio;
    await (client as unknown as { loadDevice: () => Promise<void> }).loadDevice();

    const state = client.getState();
    expect(state.status).toBe('connected');
    expect(state.self?.radioFreqMHz).toBeCloseTo(869.525);
    expect(state.channels).toEqual([{ idx: 0, name: 'Public' }]);
    expect(state.contacts[0]).toMatchObject({ name: 'Alice', lat: 48.1486, lon: 17.1077 });
    expect(state.messages.map((m) => [m.conversation, m.sender, m.text, m.hops])).toEqual([
      ['ch:0', 'Bob', 'ahoj', 2],
      [`dm:${toHex(alicePub)}`, 'Alice', 'tajne', null],
    ]);

    await client.send('ch:0', '  test  ');
    expect(radio.sendChannelTextMessage).toHaveBeenCalledWith(0, 'test');
    await client.send(`dm:${toHex(alicePub)}`, 'ahoj Alice');
    expect(radio.sendTextMessage).toHaveBeenCalledWith(alicePub, 'ahoj Alice');
    expect(client.getState().messages.filter((m) => m.outgoing)).toHaveLength(2);
  });
});
