import {describe, expect, it, vi} from 'vitest';
import {runGuestPayment, type PaymentIO} from './payment-coordinator';

const owner = '11111111-1111-4111-8111-111111111111';
const id = '22222222-2222-4222-8222-222222222222';
const operation = '33333333-3333-4333-8333-333333333333';
const order = {id, version: '1', total_ars: '25.00', web_payment: 'REQUIRED' as const, effective_state: 'RESERVED'};
const receipt = {order_id: id, operation_id: operation, expected_version: '1', provenance: 'SIMULATOR', outcome: 'ACCEPTED'};
const raw = JSON.stringify({owner, order: id, operation, version: '1'});

function fixture() {
  let stored: string | null = null;
  let locked = false;
  const io: PaymentIO = {
    session: vi.fn(async () => ({owner_id: owner, expires_at: '2099-01-01T00:00:00Z'})),
    order: vi.fn(async () => ({...order})),
    post: vi.fn(async () => receipt), uuid: () => operation,
    read: () => stored, write: (_, value) => {stored = value;},
    locked: async work => {
      if (locked) throw new Error('Another tab owns the writer');
      locked = true;
      try {return await work();} finally {locked = false;}
    },
  };
  return {io, pending: () => stored, seed: (value = raw) => {stored = value;}};
}

describe('guest financial operation coordination', () => {
  it('persists identity before transmission, without client-controlled money', async () => {
    const f = fixture();
    f.io.post = vi.fn(async (path, body) => {
      expect(f.pending()).toBe(raw);
      expect(path).toBe('/orders/' + id + '/payment');
      expect(body).toEqual({operation_id: operation, payload: {action: 'pay', expected_version: '1'}});
      return receipt;
    });
    await runGuestPayment(order, false, f.io);
    expect(f.pending()).toBe(raw); // Acceptance is not coverage.
  });
  it('keeps uncertainty after a lost response and recovers the same identity after reload', async () => {
    const f = fixture();
    vi.mocked(f.io.post).mockRejectedValueOnce(new Error('Response lost'));
    await expect(runGuestPayment(order, false, f.io)).rejects.toThrow();
    expect(f.pending()).toBe(raw);
    await expect(runGuestPayment(order, false, f.io)).rejects.toThrow();
    expect(f.io.post).toHaveBeenCalledTimes(1);
    vi.mocked(f.io.order).mockResolvedValue({...order, version: '2', web_payment: 'COVERED'});
    await runGuestPayment(order, true, f.io);
    expect(f.io.post).toHaveBeenLastCalledWith('/orders/' + id + '/payment', {
      operation_id: operation, payload: {action: 'recover', expected_version: '1'},
    });
    expect(f.pending()).toBeNull();
  });
  it('retains a malformed successful response instead of reporting payment', async () => {
    const f = fixture();
    vi.mocked(f.io.post).mockResolvedValue({...receipt, outcome: 'CAPTURED'});
    await expect(runGuestPayment(order, false, f.io)).rejects.toThrow();
    expect(f.pending()).toBe(raw);
  });
  it('does not treat a covered GET alone as confirmation of the pending command', async () => {
    const f = fixture(); f.seed();
    vi.mocked(f.io.order).mockResolvedValue({...order, web_payment: 'COVERED'});
    vi.mocked(f.io.post).mockRejectedValue(new Error('No receipt observed'));
    await expect(runGuestPayment(order, true, f.io)).rejects.toThrow();
    expect(f.pending()).toBe(raw);
  });
  it('blocks transmission when durable storage is unavailable', async () => {
    const f = fixture(); f.io.write = () => {throw new Error('Storage denied');};
    await expect(runGuestPayment(order, false, f.io)).rejects.toThrow();
    expect(f.io.post).not.toHaveBeenCalled();
  });
  it('blocks absent recovery without constructing a new economic identity', async () => {
    const f = fixture();
    await expect(runGuestPayment(order, true, f.io)).rejects.toThrow();
    expect(f.io.post).not.toHaveBeenCalled();
  });
  it.each(['different owner', 'expired session'])('seals pending state after %s', async kind => {
    const f = fixture(); f.seed();
    vi.mocked(f.io.session).mockResolvedValue({owner_id: kind === 'different owner' ? id : owner,
      expires_at: kind === 'expired session' ? '2000-01-01T00:00:00Z' : '2099-01-01T00:00:00Z'});
    await expect(runGuestPayment(order, true, f.io)).rejects.toThrow();
    expect(f.pending()).toBe(raw); expect(f.io.post).not.toHaveBeenCalled();
  });
  it('preserves the record if the session changes after the server accepts', async () => {
    const f = fixture();
    vi.mocked(f.io.post).mockImplementation(async () => {
      vi.mocked(f.io.session).mockResolvedValue({owner_id: id, expires_at: '2099-01-01T00:00:00Z'});
      return receipt;
    });
    await expect(runGuestPayment(order, false, f.io)).rejects.toThrow();
    expect(f.pending()).toBe(raw);
  });
  it('requires explicit review when a new order snapshot differs', async () => {
    const f = fixture();
    vi.mocked(f.io.order).mockResolvedValue({...order, version: '2'});
    expect(await runGuestPayment(order, false, f.io)).toContain('pedido cambió');
    expect(f.io.post).not.toHaveBeenCalled(); expect(f.pending()).toBeNull();
  });
  it('rejects stale reads after a matched receipt', async () => {
    const f = fixture(); f.seed(JSON.stringify({owner, order: id, operation, version: '2'}));
    vi.mocked(f.io.post).mockResolvedValue({...receipt, expected_version: '2'});
    vi.mocked(f.io.order).mockResolvedValue({...order, web_payment: 'COVERED'});
    await expect(runGuestPayment({...order, version: '2'}, true, f.io)).rejects.toThrow('Stale');
    expect(f.pending()).not.toBeNull();
  });
  it('does not let another tab clear or send while the first writer is active', async () => {
    const f = fixture(); let release!: () => void;
    const held = new Promise<void>(resolve => {release = resolve;});
    let entered!: () => void;
    const started = new Promise<void>(resolve => {entered = resolve;});
    vi.mocked(f.io.post).mockImplementation(async () => {entered(); await held; return receipt;});
    const first = runGuestPayment(order, false, f.io); await started;
    await expect(runGuestPayment(order, true, f.io)).rejects.toThrow('Another tab');
    expect(f.io.post).toHaveBeenCalledTimes(1); expect(f.pending()).toBe(raw);
    release(); await first;
    await runGuestPayment(order, true, f.io); // Lock is released; recovery stays explicit.
    expect(f.io.post).toHaveBeenCalledTimes(2);
  });
  it('resolves only a bound definitive rejection', async () => {
    const f = fixture();
    vi.mocked(f.io.post).mockResolvedValue({...receipt, outcome: 'REJECTED'});
    expect(await runGuestPayment(order, false, f.io)).toContain('rechazada');
    expect(f.pending()).toBeNull();
  });
});
