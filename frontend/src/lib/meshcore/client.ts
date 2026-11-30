/**
 * MeshCore companion radio over Web Bluetooth.
 *
 * Talks to a MeshCore "Companion BLE" device (for example a Wio Tracker L1)
 * straight from the browser through the vendored meshcore.js connection. No
 * backend or broker is involved: messages stay between this tab and the radio,
 * and the message history is kept only in this browser's localStorage.
 */
import Constants from './vendor/constants.js';
import WebBleConnection from './vendor/connection/web_ble_connection.js';

export type MeshCoreStatus = 'idle' | 'connecting' | 'connected' | 'error';

export interface MeshCoreSelf {
  name: string;
  publicKeyHex: string;
  radioFreqMHz: number;
  radioBwKHz: number;
  radioSf: number;
  radioCr: number;
  txPower: number;
}

export interface MeshCoreContact {
  publicKeyHex: string;
  publicKey: Uint8Array;
  name: string;
  /** 1 chat node, 2 repeater, 3 room server, 4 sensor. */
  type: number;
  lastAdvert: number;
  lat: number | null;
  lon: number | null;
}

export interface MeshCoreChannel {
  idx: number;
  name: string;
}

export interface MeshCoreMessage {
  id: string;
  /** `ch:<index>` for a channel, `dm:<public key hex>` for a contact. */
  conversation: string;
  sender: string;
  text: string;
  timestamp: number;
  outgoing: boolean;
  snr: number | null;
  hops: number | null;
}

export interface MeshCoreState {
  status: MeshCoreStatus;
  error: string | null;
  self: MeshCoreSelf | null;
  contacts: MeshCoreContact[];
  channels: MeshCoreChannel[];
  messages: MeshCoreMessage[];
}

export const MESHCORE_CHAT_CONTACT = 1;
export const MESHCORE_MAX_TEXT = 140;

const HISTORY_KEY = 'sb_meshcore_messages';
const HISTORY_LIMIT = 300;
const OP_TIMEOUT_MS = 15_000;

// The vendored connection is untyped JavaScript; this is the part we use.
interface BleConnection {
  on(event: string | number, cb: (data: any) => void): void;
  off(event: string | number, cb: (data: any) => void): void;
  close(): Promise<void>;
  getSelfInfo(timeoutMillis?: number | null): Promise<any>;
  setDeviceTime(epochSecs: number): Promise<unknown>;
  getContacts(): Promise<any[]>;
  getChannel(idx: number): Promise<any>;
  syncNextMessage(): Promise<any>;
  sendTextMessage(publicKey: Uint8Array, text: string, type?: number): Promise<unknown>;
  sendChannelTextMessage(idx: number, text: string): Promise<unknown>;
}

const MAX_CHANNEL_SLOTS = 40;

export function isWebBluetoothAvailable(): boolean {
  return typeof navigator !== 'undefined' && 'bluetooth' in navigator;
}

export function toHex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

/** Channel posts arrive as "Sender: text"; split them for display. */
export function splitChannelText(text: string): { sender: string; text: string } {
  const sep = text.indexOf(': ');
  if (sep > 0 && sep <= 32) return { sender: text.slice(0, sep), text: text.slice(sep + 2) };
  return { sender: '', text };
}

function withTimeout<T>(promise: Promise<T>, label: string): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`${label} timed out`)), OP_TIMEOUT_MS);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (err) => {
        clearTimeout(timer);
        reject(err instanceof Error ? err : new Error(`${label} failed`));
      },
    );
  });
}

function loadHistory(): MeshCoreMessage[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.slice(-HISTORY_LIMIT) : [];
  } catch {
    return [];
  }
}

function saveHistory(messages: MeshCoreMessage[]): void {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(messages.slice(-HISTORY_LIMIT)));
  } catch {
    // Private mode or full storage: history just is not kept.
  }
}

export class MeshCoreClient {
  private state: MeshCoreState = {
    status: 'idle',
    error: null,
    self: null,
    contacts: [],
    channels: [],
    messages: [],
  };
  private listeners = new Set<() => void>();
  private connection: BleConnection | null = null;
  // Responses are matched to requests by order, so radio operations run one at a time.
  private queue: Promise<unknown> = Promise.resolve();
  private historyLoaded = false;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getState = (): MeshCoreState => {
    if (!this.historyLoaded && typeof window !== 'undefined') {
      this.historyLoaded = true;
      this.state = { ...this.state, messages: loadHistory() };
    }
    return this.state;
  };

  private set(patch: Partial<MeshCoreState>): void {
    this.state = { ...this.state, ...patch };
    if (patch.messages) saveHistory(this.state.messages);
    this.listeners.forEach((listener) => listener());
  }

  private run<T>(label: string, op: (conn: BleConnection) => Promise<T>): Promise<T> {
    const next = this.queue.then(() => {
      const conn = this.connection;
      if (!conn) throw new Error('Not connected');
      return withTimeout(op(conn), label);
    });
    this.queue = next.catch(() => undefined);
    return next;
  }

  /** Must be called from a click handler: the browser only shows the device picker on a user gesture. */
  async connect(): Promise<void> {
    if (!isWebBluetoothAvailable()) {
      this.set({ status: 'error', error: 'unsupported' });
      return;
    }
    this.set({ status: 'connecting', error: null });
    let conn: BleConnection | null = null;
    try {
      conn = (await WebBleConnection.open()) as BleConnection | null;
    } catch (err) {
      const cancelled = err instanceof Error && err.name === 'NotFoundError';
      this.set({ status: cancelled ? 'idle' : 'error', error: cancelled ? null : String((err as Error)?.message || err) });
      return;
    }
    if (!conn) {
      this.set({ status: 'idle' });
      return;
    }
    this.connection = conn;
    conn.on('connected', () => {
      void this.loadDevice();
    });
    conn.on('disconnected', () => {
      if (this.connection === conn) this.connection = null;
      this.set({ status: 'idle', self: null });
    });
    conn.on(Constants.PushCodes.MsgWaiting, () => {
      void this.drainMessages();
    });
    const onAdvert = () => this.scheduleContactRefresh();
    conn.on(Constants.PushCodes.Advert, onAdvert);
    conn.on(Constants.PushCodes.NewAdvert, onAdvert);
  }

  async disconnect(): Promise<void> {
    const conn = this.connection;
    this.connection = null;
    this.set({ status: 'idle', self: null });
    await conn?.close();
  }

  private async loadDevice(): Promise<void> {
    try {
      const info = await this.run('Device info', (c) => c.getSelfInfo(OP_TIMEOUT_MS));
      this.set({
        self: {
          name: String(info.name || ''),
          publicKeyHex: toHex(info.publicKey),
          radioFreqMHz: info.radioFreq / 1000,
          radioBwKHz: info.radioBw / 1000,
          radioSf: info.radioSf,
          radioCr: info.radioCr,
          txPower: info.txPower,
        },
      });
      // Keep the radio clock right so message timestamps make sense.
      await this.run('Set time', (c) => c.setDeviceTime(Math.floor(Date.now() / 1000))).catch(() => undefined);
      await this.refreshContacts();
      await this.refreshChannels();
      this.set({ status: 'connected' });
      await this.drainMessages();
    } catch (err) {
      this.set({ status: 'error', error: String((err as Error)?.message || err) });
    }
  }

  private contactRefreshTimer: ReturnType<typeof setTimeout> | null = null;

  // Adverts arrive often; reload the contact list at most every few seconds.
  private scheduleContactRefresh(): void {
    if (this.contactRefreshTimer) return;
    this.contactRefreshTimer = setTimeout(() => {
      this.contactRefreshTimer = null;
      void this.refreshContacts().catch(() => undefined);
    }, 5000);
  }

  async refreshContacts(): Promise<void> {
    const raw = await this.run('Contacts', (c) => c.getContacts());
    const contacts: MeshCoreContact[] = raw.map((contact) => ({
      publicKey: contact.publicKey,
      publicKeyHex: toHex(contact.publicKey),
      name: String(contact.advName || ''),
      type: contact.type,
      lastAdvert: contact.lastAdvert,
      lat: contact.advLat ? contact.advLat / 1e6 : null,
      lon: contact.advLon ? contact.advLon / 1e6 : null,
    }));
    contacts.sort((a, b) => b.lastAdvert - a.lastAdvert);
    this.set({ contacts });
  }

  private async refreshChannels(): Promise<void> {
    const channels: MeshCoreChannel[] = [];
    for (let idx = 0; idx < MAX_CHANNEL_SLOTS; idx += 1) {
      let info: any;
      try {
        info = await this.run('Channel', (c) => c.getChannel(idx));
      } catch {
        break; // the radio answers with an error past its last slot
      }
      const name = String(info?.name || '').trim();
      if (name) channels.push({ idx, name });
    }
    this.set({ channels });
  }

  private contactName(prefix: Uint8Array): { name: string; key: string } {
    const hex = toHex(prefix);
    const contact = this.state.contacts.find((c) => c.publicKeyHex.startsWith(hex));
    return contact ? { name: contact.name, key: contact.publicKeyHex } : { name: hex, key: hex };
  }

  private addMessage(message: MeshCoreMessage): void {
    if (this.state.messages.some((m) => m.id === message.id)) return;
    this.set({ messages: [...this.state.messages, message].slice(-HISTORY_LIMIT) });
  }

  async drainMessages(): Promise<void> {
    for (let i = 0; i < 100; i += 1) {
      const next = await this.run('Sync messages', (c) => c.syncNextMessage()).catch(() => null);
      if (!next) return;
      if (next.channelMessage) {
        const m = next.channelMessage;
        const { sender, text } = splitChannelText(String(m.text || ''));
        this.addMessage({
          id: `ch:${m.channelIdx}:${m.senderTimestamp}:${m.text}`,
          conversation: `ch:${m.channelIdx}`,
          sender,
          text,
          timestamp: m.senderTimestamp,
          outgoing: false,
          snr: m.snr ?? null,
          hops: m.pathLen === 0xff ? null : m.pathLen,
        });
      } else if (next.contactMessage) {
        const m = next.contactMessage;
        const from = this.contactName(m.pubKeyPrefix);
        this.addMessage({
          id: `dm:${from.key}:${m.senderTimestamp}:${m.text}`,
          conversation: `dm:${from.key}`,
          sender: from.name,
          text: String(m.text || ''),
          timestamp: m.senderTimestamp,
          outgoing: false,
          snr: m.snr ?? null,
          hops: m.pathLen === 0xff ? null : m.pathLen,
        });
      }
    }
  }

  async send(conversation: string, text: string): Promise<void> {
    const body = text.trim().slice(0, MESHCORE_MAX_TEXT);
    if (!body) return;
    if (conversation.startsWith('ch:')) {
      const idx = Number(conversation.slice(3));
      await this.run('Send', (c) => c.sendChannelTextMessage(idx, body));
    } else {
      const key = conversation.slice(3);
      const contact = this.state.contacts.find((c) => c.publicKeyHex === key);
      if (!contact) throw new Error('Unknown contact');
      await this.run('Send', (c) => c.sendTextMessage(contact.publicKey, body));
    }
    const now = Math.floor(Date.now() / 1000);
    this.addMessage({
      id: `out:${conversation}:${now}:${body}`,
      conversation,
      sender: this.state.self?.name || '',
      text: body,
      timestamp: now,
      outgoing: true,
      snr: null,
      hops: null,
    });
  }
}

let shared: MeshCoreClient | null = null;

/** One radio connection per tab, kept while the panel is closed. */
export function getMeshCoreClient(): MeshCoreClient {
  if (!shared) shared = new MeshCoreClient();
  return shared;
}
