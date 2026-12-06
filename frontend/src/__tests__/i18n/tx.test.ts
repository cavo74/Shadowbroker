import { describe, expect, it } from 'vitest';

import { txKey } from '@/i18n';
import sk from '@/i18n/translations/sk.json';

const skTx = (sk as unknown as { tx: Record<string, string> }).tx;

describe('txKey', () => {
  it('separates strings that share a slug', () => {
    expect(txKey('SOURCES')).not.toBe(txKey('sources.'));
    expect(txKey('click')).not.toBe(txKey('→ click'));
  });

  it('resolves Slovak translations for wrapped Settings and Legend strings', () => {
    for (const english of ['ICON REFERENCE KEY', 'SETTINGS & DATA SOURCES', 'Cargo / Tanker (red)']) {
      expect(skTx[txKey(english).slice('tx.'.length)]).toBeTruthy();
    }
  });
});
