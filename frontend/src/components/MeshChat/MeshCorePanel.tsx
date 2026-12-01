'use client';

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { Bluetooth, BluetoothOff, Send } from 'lucide-react';
import { useTx } from '@/i18n';
import {
  getMeshCoreClient,
  isWebBluetoothAvailable,
  MESHCORE_CHAT_CONTACT,
  MESHCORE_MAX_TEXT,
  type MeshCoreMessage,
} from '@/lib/meshcore/client';

const SERVER_STATE = {
  status: 'idle' as const,
  error: null,
  reconnectAttempt: 0,
  self: null,
  contacts: [],
  channels: [],
  messages: [] as MeshCoreMessage[],
};

function formatTime(epochSecs: number): string {
  if (!epochSecs) return '--:--';
  return new Date(epochSecs * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** MeshCore tab of the comms panel: a Companion BLE radio paired from this browser. */
export default function MeshCorePanel() {
  const tx = useTx();
  const client = getMeshCoreClient();
  const state = useSyncExternalStore(client.subscribe, client.getState, () => SERVER_STATE);
  const [conversation, setConversation] = useState('ch:0');
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const supported = typeof window === 'undefined' ? true : isWebBluetoothAvailable();

  const chatContacts = useMemo(
    () => state.contacts.filter((contact) => contact.type === MESHCORE_CHAT_CONTACT),
    [state.contacts],
  );
  const visible = useMemo(
    () => state.messages.filter((message) => message.conversation === conversation),
    [state.messages, conversation],
  );

  useEffect(() => {
    if (state.channels.length && conversation.startsWith('ch:')) {
      const idx = Number(conversation.slice(3));
      if (!state.channels.some((channel) => channel.idx === idx)) setConversation(`ch:${state.channels[0].idx}`);
    }
  }, [state.channels, conversation]);

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [visible.length]);

  const connected = state.status === 'connected';

  const submit = async () => {
    if (!draft.trim() || !connected) return;
    setSending(true);
    setSendError(null);
    try {
      await client.send(conversation, draft);
      setDraft('');
    } catch {
      setSendError(tx('The radio did not accept the message.'));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col min-h-0 text-[11px] font-mono">
      <div className="flex items-center gap-2 px-3 py-1.5 border-b border-[var(--border-primary)]/30 shrink-0">
        {connected || state.status === 'connecting' || state.status === 'reconnecting' ? (
          <button
            type="button"
            onClick={() => void client.disconnect()}
            className="flex items-center gap-1 px-2 py-0.5 border border-cyan-700/50 text-cyan-300 hover:text-cyan-100 tracking-wider"
          >
            <BluetoothOff size={11} aria-hidden="true" />
            {tx('DISCONNECT')}
          </button>
        ) : (
          <button
            type="button"
            disabled={!supported}
            onClick={() => void client.connect()}
            className="flex items-center gap-1 px-2 py-0.5 border border-cyan-500/50 text-cyan-200 hover:text-white tracking-wider disabled:opacity-40"
          >
            <Bluetooth size={11} aria-hidden="true" />
            {tx('CONNECT RADIO')}
          </button>
        )}
        <span className="min-w-0 truncate text-[var(--text-muted)]">
          {state.status === 'connecting' && tx('Connecting…')}
          {state.status === 'reconnecting' && (
            <span className="text-amber-300">
              {tx('Connection lost, reconnecting…')} ({tx('attempt')} {state.reconnectAttempt})
            </span>
          )}
          {connected && state.self && (
            <>
              <span className="text-green-400">● </span>
              {state.self.name} · {state.self.radioFreqMHz.toFixed(3)} MHz SF{state.self.radioSf}
            </>
          )}
          {state.status === 'idle' && tx('Not connected')}
        </span>
      </div>

      {!supported && (
        <div className="m-3 border border-amber-600/40 bg-amber-950/20 p-2 text-amber-300 leading-[1.5]">
          {tx('This browser cannot use Bluetooth. Open the dashboard in Chrome or Edge on a computer or Android phone.')}
        </div>
      )}
      {state.status === 'error' && state.error && state.error !== 'unsupported' && (
        <div className="m-3 border border-red-700/40 bg-red-950/20 p-2 text-red-300 leading-[1.5]">
          {tx('Connection failed:')} {state.error}
        </div>
      )}

      {connected ? (
        <>
          <div className="px-3 py-1.5 border-b border-[var(--border-primary)]/20 shrink-0">
            <select
              value={conversation}
              onChange={(e) => setConversation(e.target.value)}
              aria-label={tx('Channel or contact')}
              className="w-full bg-[var(--bg-secondary)]/50 border border-[var(--border-primary)] text-[12px] text-green-400 px-2 py-1 outline-none focus:border-cyan-700/50"
            >
              <optgroup label={tx('Channels')}>
                {state.channels.map((channel) => (
                  <option key={`ch:${channel.idx}`} value={`ch:${channel.idx}`}>
                    # {channel.name}
                  </option>
                ))}
              </optgroup>
              {chatContacts.length > 0 && (
                <optgroup label={tx('Contacts')}>
                  {chatContacts.map((contact) => (
                    <option key={contact.publicKeyHex} value={`dm:${contact.publicKeyHex}`}>
                      @ {contact.name || contact.publicKeyHex.slice(0, 12)}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </div>

          <div ref={listRef} className="flex-1 overflow-y-auto styled-scrollbar px-3 py-1.5 space-y-1">
            {visible.length === 0 && (
              <div className="py-4 text-center text-[var(--text-muted)]">{tx('No messages yet.')}</div>
            )}
            {visible.map((message) => (
              <div key={message.id} className="leading-[1.45] break-words">
                <span className="text-[var(--text-muted)]">{formatTime(message.timestamp)} </span>
                <span className={message.outgoing ? 'text-cyan-300' : 'text-green-400'}>
                  {message.sender || '?'}
                </span>
                <span className="text-[var(--text-secondary)]">: {message.text}</span>
                {message.hops != null && (
                  <span className="ml-1 text-[10px] text-[var(--text-muted)]">
                    · {message.hops} {tx('hops')}
                  </span>
                )}
              </div>
            ))}
          </div>

          <form
            className="mx-2 mb-2 mt-1 flex items-center gap-1 border border-cyan-800/40 bg-black/30 px-2 py-1 shrink-0"
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            <input
              value={draft}
              maxLength={MESHCORE_MAX_TEXT}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={tx('Message over MeshCore…')}
              className="flex-1 min-w-0 bg-transparent text-[12px] text-[var(--text-primary)] outline-none placeholder:text-[var(--text-muted)]"
            />
            <span className="text-[10px] text-[var(--text-muted)]">
              {draft.length}/{MESHCORE_MAX_TEXT}
            </span>
            <button
              type="submit"
              disabled={sending || !draft.trim()}
              aria-label={tx('Send')}
              className="p-1 text-cyan-300 hover:text-cyan-100 disabled:opacity-40"
            >
              <Send size={12} aria-hidden="true" />
            </button>
          </form>
          {sendError && <div className="px-3 pb-2 text-red-300">{sendError}</div>}
        </>
      ) : (
        supported &&
        state.status !== 'connecting' &&
        state.status !== 'reconnecting' && (
          <div className="m-3 space-y-2 leading-[1.5] text-[var(--text-muted)]">
            <div>{tx('Pair a MeshCore radio running the Companion BLE firmware, such as a Wio Tracker L1.')}</div>
            <div>
              {tx('Messages go only between this browser and the radio. The radio stays connected while this tab is open; history is kept in this browser.')}
            </div>
            <div>{tx('If the radio asks for a PIN, use the one shown on its screen (default 123456).')}</div>
            <div>{tx('If the link drops, this tab reconnects by itself. Close the MeshCore phone app first, or it will take the radio back.')}</div>
          </div>
        )
      )}
    </div>
  );
}
